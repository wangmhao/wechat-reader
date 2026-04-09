#!/usr/bin/env python3
"""
微信 SQLCipher Key 提取器
通过 LLDB attach 微信进程，从内存中扫描 SQLCipher key。

前提:
- macOS, 微信桌面版运行中
- SIP 已关闭 (csrutil disable)
- DevToolsSecurity 已开启 (sudo DevToolsSecurity -enable)
- sqlcipher 已安装 (brew install sqlcipher)

用法: sudo python3 extract_keys.py
"""

import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

CONFIG_PATH = Path.home() / ".wechat-reader" / "config.json"
SQLCIPHER_PATHS = ["sqlcipher", "/opt/homebrew/bin/sqlcipher", "/usr/local/bin/sqlcipher"]


def find_sqlcipher():
    for p in SQLCIPHER_PATHS:
        try:
            subprocess.run([p, "--version"], capture_output=True, timeout=5)
            return p
        except (FileNotFoundError, subprocess.TimeoutExpired):
            continue
    return None


def find_wechat_pid():
    result = subprocess.run(["pgrep", "-x", "WeChat"], capture_output=True, text=True)
    pids = result.stdout.strip().split("\n")
    pids = [p for p in pids if p]
    if not pids:
        print("错误: 微信未运行", file=sys.stderr)
        sys.exit(1)
    return pids[0]


def find_wechat_dbs():
    """查找所有微信数据库文件"""
    base = Path.home() / "Library/Containers/com.tencent.xinWeChat/Data/Documents/xwechat_files"
    if not base.exists():
        print("错误: 未找到微信数据目录", file=sys.stderr)
        sys.exit(1)

    dbs = {}
    for wxid_dir in base.iterdir():
        if not wxid_dir.is_dir() or "wxid_" not in wxid_dir.name:
            continue
        db_storage = wxid_dir / "db_storage"
        if not db_storage.exists():
            continue

        wxid = wxid_dir.name
        dbs[wxid] = {}
        for db_type in ["message/message_0.db", "contact/contact.db", "session/session.db", "general/general.db"]:
            db_path = db_storage / db_type
            if db_path.exists():
                # 读取前 16 字节作为 salt
                with open(db_path, "rb") as f:
                    salt = f.read(16).hex()
                dbs[wxid][db_type] = {"path": str(db_path), "salt": salt}

    return dbs


def extract_keys_via_lldb(pid):
    """通过 LLDB 从微信进程内存中提取 key 候选"""
    print(f"[*] Attaching LLDB to PID {pid}...")

    # LLDB 脚本：扫描内存中的 hex key 模式
    lldb_script = f"""
import lldb
import re

debugger = lldb.SBDebugger.Create()
target = debugger.CreateTarget("")
error = lldb.SBError()
process = target.AttachToProcessWithID(debugger.GetListener(), {pid}, error)

if error.Fail():
    print("ATTACH_FAILED:" + error.GetCString())
else:
    print("ATTACHED")
    # 读取内存区域
    keys = set()
    for region in process:
        if region.IsReadable() and region.GetRegionSize() < 100 * 1024 * 1024:
            addr = region.GetRegionBase()
            size = region.GetRegionSize()
            buf_error = lldb.SBError()
            data = process.ReadMemory(addr, min(size, 10 * 1024 * 1024), buf_error)
            if data:
                # 查找 64 字节 hex 模式（32 字节 key）
                for m in re.finditer(rb'[0-9a-f]{{64}}', data):
                    keys.add(m.group().decode())

    for k in keys:
        print(f"KEY_CANDIDATE:{{k}}")

    process.Detach()
    print("DETACHED")
"""

    result = subprocess.run(
        ["python3", "-c", lldb_script],
        capture_output=True, text=True, timeout=120
    )

    candidates = set()
    for line in result.stdout.split("\n"):
        if line.startswith("KEY_CANDIDATE:"):
            candidates.add(line.split(":", 1)[1])

    if "ATTACH_FAILED" in result.stdout:
        print("错误: 无法 attach 微信进程。请确认:", file=sys.stderr)
        print("  1. SIP 已关闭 (csrutil disable)", file=sys.stderr)
        print("  2. 使用 sudo 运行本脚本", file=sys.stderr)
        print("  3. DevToolsSecurity 已开启", file=sys.stderr)
        sys.exit(1)

    return candidates


def verify_key(db_path, key, sqlcipher_bin):
    """验证 key 是否能打开数据库"""
    sql = f"PRAGMA key = \"x'{key}'\";\nPRAGMA cipher_compatibility = 4;\nSELECT count(*) FROM sqlite_master;"
    try:
        result = subprocess.run(
            [sqlcipher_bin, db_path],
            input=sql, capture_output=True, text=True, timeout=10
        )
        # 成功会输出 "ok\n<数字>"
        lines = [l for l in result.stdout.strip().split("\n") if l and l != "ok"]
        if lines and lines[0].isdigit() and int(lines[0]) > 0:
            return True
    except (subprocess.TimeoutExpired, Exception):
        pass
    return False


def match_key_by_salt(candidates, dbs, sqlcipher_bin):
    """通过 salt 匹配和验证，找到每个 DB 的正确 key"""
    results = {}

    for wxid, db_map in dbs.items():
        results[wxid] = {}
        for db_type, db_info in db_map.items():
            salt = db_info["salt"]
            db_path = db_info["path"]

            print(f"  [{db_type}] 尝试匹配 (salt: {salt[:16]}...)")

            # 优先尝试 salt 匹配：key 的后 32 hex 字符 == DB 文件前 16 字节的 hex
            salt_matches = [k for k in candidates if k.endswith(salt[:32]) or salt[:32] in k]

            # 对候选 key 逐个验证
            for key in salt_matches + list(candidates):
                if verify_key(db_path, key, sqlcipher_bin):
                    results[wxid][db_type] = key
                    print(f"    ✓ 找到 key: {key[:8]}...{key[-4:]}")
                    break
            else:
                print(f"    ✗ 未找到匹配的 key")

    return results


def main():
    if os.geteuid() != 0:
        print("提示: 建议使用 sudo 运行以获得 LLDB attach 权限", file=sys.stderr)

    sqlcipher_bin = find_sqlcipher()
    if not sqlcipher_bin:
        print("错误: 未找到 sqlcipher，请先安装: brew install sqlcipher", file=sys.stderr)
        sys.exit(1)
    print(f"✓ sqlcipher: {sqlcipher_bin}")

    pid = find_wechat_pid()
    print(f"✓ 微信 PID: {pid}")

    dbs = find_wechat_dbs()
    if not dbs:
        print("错误: 未找到微信数据库文件", file=sys.stderr)
        sys.exit(1)

    for wxid, db_map in dbs.items():
        print(f"✓ 账号: {wxid}")
        for db_type in db_map:
            print(f"  - {db_type}")

    print("\n[*] 从内存提取 key 候选...")
    candidates = extract_keys_via_lldb(pid)
    print(f"✓ 找到 {len(candidates)} 个候选 key")

    print("\n[*] 验证 key...")
    results = match_key_by_salt(candidates, dbs, sqlcipher_bin)

    # 生成配置
    for wxid, keys in results.items():
        if "message/message_0.db" in keys and "contact/contact.db" in keys:
            config = {
                "db_path": dbs[wxid]["message/message_0.db"]["path"],
                "key": keys["message/message_0.db"],
                "contact_db": dbs[wxid]["contact/contact.db"]["path"],
                "contact_key": keys["contact/contact.db"],
                "self_wxid": wxid.split("_b")[0] if "_b" in wxid else wxid,
                "sqlcipher_bin": sqlcipher_bin,
            }

            CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
            with open(CONFIG_PATH, "w") as f:
                json.dump(config, f, indent=2, ensure_ascii=False)
            os.chmod(CONFIG_PATH, 0o600)

            print(f"\n✓ 配置已写入: {CONFIG_PATH}")
            # 脱敏输出，不暴露完整 key
            safe_config = {
                k: (v[:8] + "..." + v[-4:] if k in ("key", "contact_key") else v)
                for k, v in config.items()
            }
            print(json.dumps(safe_config, indent=2, ensure_ascii=False))
        else:
            print(f"\n⚠ 账号 {wxid} 部分 key 未找到，请手动补充")

    # 输出所有找到的 key（脱敏）
    print("\n=== 所有提取到的 key ===")
    for wxid, keys in results.items():
        print(f"\n账号: {wxid}")
        for db_type, key in keys.items():
            print(f"  {db_type}: {key[:8]}...{key[-4:]}")


if __name__ == "__main__":
    main()
