"""
Windows 微信平台适配器
DB 结构：MSG0.db~MSGn.db 中统一 MSG 表（StrTalker 区分联系人），MicroMsg.db 中 Contact 表
加密：cipher_compatibility = 1
Key 提取：推荐 PyWxDump（pip install pywxdump）
"""

from pathlib import Path


class WinAdapter:
    platform = "win32"
    cipher_compat = 1

    # --- 路径发现 ---

    @staticmethod
    def find_sqlcipher():
        """Windows sqlcipher 候选路径"""
        return [
            "sqlcipher",
            "sqlcipher.exe",
            str(Path.home() / "scoop/shims/sqlcipher.exe"),
            r"C:\tools\sqlcipher\sqlcipher.exe",
        ]

    @staticmethod
    def find_wechat_base():
        # 默认路径，也可能被用户改到其他盘
        default = Path.home() / "Documents/WeChat Files"
        if default.exists():
            return default
        # 尝试从注册表或常见路径查找
        for drive in ["C:", "D:", "E:"]:
            alt = Path(drive) / "WeChat Files"
            if alt.exists():
                return alt
        return default

    @staticmethod
    def find_wxid_dirs(base):
        return [d for d in base.iterdir() if d.is_dir() and d.name.startswith("wxid_")]

    @staticmethod
    def get_db_paths(wxid_dir):
        return {
            "msg_db": wxid_dir / "Msg/Multi/MSG0.db",
            "contact_db": wxid_dir / "Msg/MicroMsg.db",
        }

    @staticmethod
    def get_all_msg_dbs(msg_db_path):
        """获取所有消息 DB（MSG0.db, MSG1.db, ...）"""
        db_dir = Path(msg_db_path).parent
        dbs = sorted(db_dir.glob("MSG*.db"))
        if not dbs:
            dbs = [Path(msg_db_path)]
        return [str(p) for p in dbs]

    # --- 联系人查询 SQL ---

    @staticmethod
    def sql_chatrooms():
        return "SELECT UserName, NickName, Remark FROM Contact WHERE UserName LIKE '%@chatroom';"

    @staticmethod
    def sql_contacts():
        return "SELECT UserName, NickName, Remark FROM Contact;"

    @staticmethod
    def parse_contact_row(line):
        parts = line.split("|")
        if len(parts) < 2:
            return None
        wxid = parts[0]
        name = (parts[2] or parts[1]) if len(parts) > 2 else parts[1]
        return wxid, name

    @staticmethod
    def parse_chatroom_row(line):
        """Windows 没有 per-contact 分表，群聊也在统一 MSG 表中"""
        parts = line.split("|")
        if len(parts) < 2:
            return None
        wxid = parts[0]
        name = (parts[2] or parts[1]) if len(parts) > 2 else parts[1]
        # Windows 用统一 MSG 表，table 字段存的是 StrTalker 值（即 chatroom wxid）
        return wxid, name, wxid  # table = wxid（用于 WHERE StrTalker = 'xxx'）

    # --- 消息表发现 ---

    @staticmethod
    def sql_msg_tables():
        """Windows 用统一 MSG 表"""
        return "SELECT name FROM sqlite_master WHERE type='table' AND name = 'MSG';"

    @staticmethod
    def filter_msg_table(name):
        return name == "MSG"

    # --- 消息查询 ---

    @staticmethod
    def sql_query_messages(table_or_talker, where_clause, limit):
        """
        Windows 的 table_or_talker 实际上是 StrTalker 值（chatroom wxid）。
        统一查 MSG 表，用 StrTalker 过滤。
        """
        # 如果是 MSG 表名（全库扫描场景），直接查
        if table_or_talker == "MSG":
            return f"SELECT localId, CreateTime, StrContent, StrTalker FROM MSG WHERE {where_clause} ORDER BY CreateTime DESC LIMIT {limit};"
        # 否则按 StrTalker 过滤（群聊/私聊场景）
        talker_escaped = table_or_talker.replace("'", "''")
        return f"SELECT localId, CreateTime, StrContent, StrTalker FROM MSG WHERE StrTalker = '{talker_escaped}' AND {where_clause} ORDER BY CreateTime DESC LIMIT {limit};"

    @staticmethod
    def msg_time_column():
        return "CreateTime"

    @staticmethod
    def msg_content_column():
        return "StrContent"

    @staticmethod
    def msg_type_filter():
        return "Type = 1"

    @staticmethod
    def parse_msg_row(row):
        return (
            str(row.get("localId", "")),
            row.get("CreateTime", 0),
            row.get("StrContent", ""),
        )

    # --- init 提示 ---

    @staticmethod
    def install_hint():
        return "下载 sqlcipher Windows 版，或使用 scoop install sqlcipher"

    @staticmethod
    def key_extract_hint():
        return "推荐使用 PyWxDump: pip install pywxdump && pywxdump bias（无需特殊权限）"
