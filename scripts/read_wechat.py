#!/usr/bin/env python3
"""
wechat-reader: 微信本地聊天记录查询工具
支持 macOS 和 Windows，自动检测平台并使用对应的 DB 结构和加密参数。
"""

import argparse
import json
import os
import platform
import subprocess
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

CONFIG_PATH = Path.home() / ".wechat-reader" / "config.json"


def get_adapter():
    """根据平台返回对应的适配器"""
    if platform.system() == "Darwin":
        from platform_mac import MacAdapter
        return MacAdapter()
    else:
        from platform_win import WinAdapter
        return WinAdapter()


def load_config(config_path=None):
    p = Path(config_path) if config_path else CONFIG_PATH
    if not p.exists():
        print(f"错误: 配置文件不存在: {p}", file=sys.stderr)
        print("请先运行 init 命令或手动创建配置文件", file=sys.stderr)
        sys.exit(1)
    with open(p) as f:
        return json.load(f)


def run_sqlcipher(db_path, key, sql, sqlcipher_bin="sqlcipher", json_mode=False, cipher_compat=4):
    """执行 sqlcipher 查询，返回输出行"""
    mode_cmd = ".mode json\n" if json_mode else ""
    full_sql = f"PRAGMA key = \"x'{key}'\";\nPRAGMA cipher_compatibility = {cipher_compat};\n{mode_cmd}{sql}"
    result = subprocess.run(
        [sqlcipher_bin, db_path],
        input=full_sql,
        capture_output=True,
        text=True,
        timeout=30,
    )
    if json_mode:
        output = result.stdout.strip()
        idx = output.find("[")
        if idx >= 0:
            try:
                return json.loads(output[idx:])
            except json.JSONDecodeError:
                return []
        return []
    lines = result.stdout.strip().split("\n")
    return [l for l in lines if l and l != "ok"]


def find_sqlcipher(adapter):
    """查找 sqlcipher 可执行文件"""
    for path in adapter.find_sqlcipher():
        try:
            subprocess.run([path, "--version"], capture_output=True, timeout=5)
            return path
        except (FileNotFoundError, subprocess.TimeoutExpired):
            continue
    return None


def get_chatrooms(config, adapter):
    """获取所有群聊列表"""
    lines = run_sqlcipher(
        config["contact_db"], config["contact_key"], adapter.sql_chatrooms(),
        config.get("sqlcipher_bin", "sqlcipher"),
        cipher_compat=adapter.cipher_compat,
    )
    rooms = []
    for line in lines:
        parsed = adapter.parse_chatroom_row(line)
        if parsed:
            wxid, name, table = parsed
            rooms.append({"wxid": wxid, "name": name, "table": table})
    return rooms


def get_contacts(config, adapter):
    """获取联系人映射 wxid -> nickname"""
    lines = run_sqlcipher(
        config["contact_db"], config["contact_key"], adapter.sql_contacts(),
        config.get("sqlcipher_bin", "sqlcipher"),
        cipher_compat=adapter.cipher_compat,
    )
    contacts = {}
    for line in lines:
        parsed = adapter.parse_contact_row(line)
        if parsed:
            contacts[parsed[0]] = parsed[1]
    return contacts


def get_msg_tables(config, adapter):
    """获取所有消息 DB 中的消息表，返回 {table_or_talker: db_path}"""
    table_map = {}
    for db_path in adapter.get_all_msg_dbs(config["db_path"]):
        lines = run_sqlcipher(
            db_path, config["key"], adapter.sql_msg_tables(),
            config.get("sqlcipher_bin", "sqlcipher"),
            cipher_compat=adapter.cipher_compat,
        )
        for l in lines:
            name = l.strip()
            if adapter.filter_msg_table(name):
                table_map[name] = db_path
    # Windows: 统一 MSG 表，群聊通过 StrTalker 过滤
    # 需要为每个群聊的 wxid 也注册到 table_map
    if adapter.platform == "win32" and "MSG" in table_map:
        msg_db = table_map["MSG"]
        # 所有 MSG*.db 都有 MSG 表，记录每个 db 的路径
        for db_path in adapter.get_all_msg_dbs(config["db_path"]):
            table_map[db_path] = db_path  # 自引用，用于后续查询
    return table_map


def query_messages(config, adapter, table, days=7, keyword=None, sender=None, limit=50, db_path=None):
    """查询指定表的消息"""
    since = int((datetime.now() - timedelta(days=days)).timestamp())
    msg_db = db_path or config["db_path"]

    conditions = [f"{adapter.msg_time_column()} > {since}", adapter.msg_type_filter()]
    if keyword:
        col = adapter.msg_content_column()
        kw_conds = " OR ".join(
            f"{col} LIKE '%{k.replace(chr(39), chr(39)+chr(39))}%'"
            for k in keyword.split(",")
        )
        conditions.append(f"({kw_conds})")

    where = " AND ".join(conditions)
    sql = adapter.sql_query_messages(table, where, limit)

    rows = run_sqlcipher(
        msg_db, config["key"], sql,
        config.get("sqlcipher_bin", "sqlcipher"),
        json_mode=True,
        cipher_compat=adapter.cipher_compat,
    )

    messages = []
    for row in rows:
        local_id, ts, content = adapter.parse_msg_row(row)

        # 群消息格式: "wxid:\ncontent"，私聊消息无前缀
        sender_id = ""
        text = content
        if ":\n" in content:
            first_line, rest = content.split(":\n", 1)
            if " " not in first_line and len(first_line) < 80:
                sender_id = first_line
                text = rest

        if sender and sender not in sender_id:
            continue

        messages.append({
            "id": local_id,
            "time": datetime.fromtimestamp(int(ts)).strftime("%Y-%m-%d %H:%M:%S"),
            "timestamp": int(ts),
            "sender_wxid": sender_id,
            "content": text,
        })

    return messages


def _resolve_targets(rooms, msg_tables, adapter, group_filter=None):
    """
    解析目标表列表。
    macOS: room["table"] 是 Msg_xxx 表名，直接在 msg_tables 中查找。
    Windows: room["table"] 是 chatroom wxid，所有消息在 MSG 表中，按 StrTalker 过滤。
    返回 [(table_or_talker, group_name, db_path), ...]
    """
    targets = []
    if adapter.platform == "win32":
        # Windows: 所有群都查 MSG 表，用 StrTalker 过滤
        msg_dbs = adapter.get_all_msg_dbs("")  # 需要从 config 获取，这里先用 msg_tables
        for room in rooms:
            if group_filter and group_filter.lower() not in room["name"].lower():
                continue
            # 在每个 MSG*.db 中都可能有该群的消息
            for table_name, db_path in msg_tables.items():
                if adapter.filter_msg_table(table_name):
                    targets.append((room["table"], room["name"], db_path))
    else:
        # macOS: 每个群有独立的 Msg_xxx 表
        for room in rooms:
            if group_filter and group_filter.lower() not in room["name"].lower():
                continue
            if room["table"] in msg_tables:
                targets.append((room["table"], room["name"], msg_tables[room["table"]]))
    return targets


def cmd_groups(args):
    """列出所有群聊"""
    adapter = get_adapter()
    config = load_config(args.config)
    rooms = get_chatrooms(config, adapter)
    msg_tables = get_msg_tables(config, adapter)

    results = []
    for room in rooms:
        if adapter.platform == "win32":
            has_msgs = any(adapter.filter_msg_table(t) for t in msg_tables)
        else:
            has_msgs = room["table"] in msg_tables
        results.append({
            "wxid": room["wxid"],
            "name": room["name"],
            "has_messages": has_msgs,
        })

    print(json.dumps(results, ensure_ascii=False, indent=2))


def cmd_search(args):
    """搜索消息"""
    adapter = get_adapter()
    config = load_config(args.config)
    rooms = get_chatrooms(config, adapter)
    contacts = get_contacts(config, adapter)
    msg_tables = get_msg_tables(config, adapter)

    targets = _resolve_targets(rooms, msg_tables, adapter, args.group)

    if not targets:
        print("[]")
        return

    all_messages = []
    for table, group_name, db_path in targets:
        msgs = query_messages(config, adapter, table, args.days, args.keyword, args.sender, args.limit, db_path=db_path)
        for m in msgs:
            m["group"] = group_name
            m["sender"] = contacts.get(m["sender_wxid"], m["sender_wxid"])
        all_messages.extend(msgs)

    all_messages.sort(key=lambda x: x["timestamp"], reverse=True)
    all_messages = all_messages[:args.limit]

    for m in all_messages:
        del m["timestamp"]

    print(json.dumps(all_messages, ensure_ascii=False, indent=2))


def cmd_messages(args):
    """查看群消息"""
    adapter = get_adapter()
    config = load_config(args.config)
    rooms = get_chatrooms(config, adapter)
    contacts = get_contacts(config, adapter)
    msg_tables = get_msg_tables(config, adapter)

    targets = _resolve_targets(rooms, msg_tables, adapter, args.group)

    if not targets:
        print(f"错误: 找不到群聊 '{args.group}'", file=sys.stderr)
        sys.exit(1)

    # 取第一个匹配的群
    table, group_name, db_path = targets[0]
    msgs = query_messages(config, adapter, table, args.days, args.keyword, args.sender, args.limit, db_path=db_path)
    for m in msgs:
        m["group"] = group_name
        m["sender"] = contacts.get(m["sender_wxid"], m["sender_wxid"])
        del m["timestamp"]

    msgs.reverse()
    print(json.dumps(msgs, ensure_ascii=False, indent=2))


def cmd_export(args):
    """导出为 ChatLab WeFlow JSON 格式"""
    adapter = get_adapter()
    config = load_config(args.config)
    rooms = get_chatrooms(config, adapter)
    contacts = get_contacts(config, adapter)
    msg_tables = get_msg_tables(config, adapter)

    targets = _resolve_targets(rooms, msg_tables, adapter, args.group)

    output_dir = Path(args.output)
    output_dir.mkdir(parents=True, exist_ok=True)

    # 按群名去重（Windows 下同一群可能出现在多个 MSG*.db）
    seen_groups = set()
    for table, group_name, db_path in targets:
        if group_name in seen_groups:
            continue
        seen_groups.add(group_name)

        # 找到该群对应的 room 信息
        room = next((r for r in rooms if r["name"] == group_name), None)
        if not room:
            continue

        msgs = query_messages(config, adapter, table, days=args.days, limit=999999, db_path=db_path)
        if not msgs:
            continue

        msgs.reverse()
        weflow_msgs = []
        for i, m in enumerate(msgs):
            sender_wxid = m["sender_wxid"]
            weflow_msgs.append({
                "localId": i + 1,
                "createTime": m["timestamp"],
                "formattedTime": m["time"],
                "type": "文本消息",
                "content": m["content"],
                "isSend": 1 if sender_wxid == config.get("self_wxid", "") else 0,
                "senderUsername": sender_wxid,
                "senderDisplayName": contacts.get(sender_wxid, sender_wxid),
            })

        result = {
            "weflow": {"version": "1.0.0", "exportedAt": int(time.time())},
            "session": {
                "wxid": room["wxid"],
                "nickname": room["name"],
                "displayName": room["name"],
                "type": "群聊",
                "lastTimestamp": msgs[-1]["timestamp"] if msgs else 0,
                "messageCount": len(weflow_msgs),
            },
            "avatars": {},
            "messages": weflow_msgs,
        }

        safe_name = room["name"][:20].replace("/", "_").replace("\\", "_") or room["wxid"][:20]
        filepath = output_dir / f"{safe_name}.json"
        with open(filepath, "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False, indent=2)
        print(f"✓ {room['name']} ({len(weflow_msgs)} 条) → {filepath}")

    print(f"\n导出完成: {output_dir}")


def cmd_init(args):
    """初始化配置"""
    adapter = get_adapter()

    sqlcipher_bin = find_sqlcipher(adapter)
    if not sqlcipher_bin:
        print(f"错误: 未找到 sqlcipher，请先安装: {adapter.install_hint()}", file=sys.stderr)
        sys.exit(1)
    print(f"✓ sqlcipher: {sqlcipher_bin}")

    wechat_base = adapter.find_wechat_base()
    if not wechat_base.exists():
        print("错误: 未找到微信数据目录，请确认微信桌面版已登录", file=sys.stderr)
        sys.exit(1)

    wxid_dirs = adapter.find_wxid_dirs(wechat_base)
    if not wxid_dirs:
        print("错误: 未找到微信账号目录", file=sys.stderr)
        sys.exit(1)

    for d in wxid_dirs:
        paths = adapter.get_db_paths(d)
        if paths["msg_db"].exists():
            print(f"✓ 找到账号: {d.name}")
            print(f"  消息 DB: {paths['msg_db']}")
            print(f"  联系人 DB: {paths['contact_db']}")

    print(f"\n{adapter.key_extract_hint()}")
    print("提供 key 后将写入配置文件:", CONFIG_PATH)

    paths = adapter.get_db_paths(wxid_dirs[0])
    template = {
        "db_path": str(paths["msg_db"]),
        "key": "<MESSAGE_DB_KEY_HERE>",
        "contact_db": str(paths["contact_db"]),
        "contact_key": "<CONTACT_DB_KEY_HERE>",
        "self_wxid": wxid_dirs[0].name.split("_b")[0] if "_b" in wxid_dirs[0].name else wxid_dirs[0].name,
        "sqlcipher_bin": sqlcipher_bin,
    }
    print("\n配置模板:")
    print(json.dumps(template, indent=2, ensure_ascii=False))


def main():
    parser = argparse.ArgumentParser(description="微信本地聊天记录查询工具（macOS / Windows）")
    parser.add_argument("--config", default=str(CONFIG_PATH), help="配置文件路径")
    sub = parser.add_subparsers(dest="command")

    sub.add_parser("init", help="初始化配置")
    sub.add_parser("groups", help="列出所有群聊")

    p_search = sub.add_parser("search", help="搜索消息")
    p_search.add_argument("--keyword", required=True, help="搜索关键词（逗号分隔多个）")
    p_search.add_argument("--group", help="群名过滤（模糊匹配）")
    p_search.add_argument("--sender", help="发送者过滤")
    p_search.add_argument("--days", type=int, default=7, help="最近 N 天（默认7）")
    p_search.add_argument("--limit", type=int, default=50, help="最大返回条数（默认50）")

    p_msg = sub.add_parser("messages", help="查看群消息")
    p_msg.add_argument("--group", required=True, help="群名（模糊匹配）")
    p_msg.add_argument("--keyword", help="关键词过滤")
    p_msg.add_argument("--sender", help="发送者过滤")
    p_msg.add_argument("--days", type=int, default=1, help="最近 N 天（默认1）")
    p_msg.add_argument("--limit", type=int, default=100, help="最大返回条数（默认100）")

    p_export = sub.add_parser("export", help="导出为 ChatLab 格式")
    p_export.add_argument("--group", help="群名过滤（不指定则导出全部）")
    p_export.add_argument("--output", default="./chatlab-export", help="输出目录")
    p_export.add_argument("--days", type=int, default=365, help="最近 N 天（默认365）")

    args = parser.parse_args()
    if not args.command:
        parser.print_help()
        sys.exit(1)

    cmd_map = {
        "init": cmd_init,
        "groups": cmd_groups,
        "search": cmd_search,
        "messages": cmd_messages,
        "export": cmd_export,
    }
    cmd_map[args.command](args)


if __name__ == "__main__":
    main()
