"""
macOS 微信平台适配器
DB 结构：message_0~N.db 中按联系人分表 Msg_<MD5(wxid)>，contact.db 中 contact 表
加密：cipher_compatibility = 4
"""

import hashlib
from pathlib import Path


class MacAdapter:
    platform = "darwin"
    cipher_compat = 4

    # --- 路径发现 ---

    @staticmethod
    def find_sqlcipher():
        """macOS sqlcipher 候选路径"""
        return ["sqlcipher", "/opt/homebrew/bin/sqlcipher", "/usr/local/bin/sqlcipher"]

    @staticmethod
    def find_wechat_base():
        return Path.home() / "Library/Containers/com.tencent.xinWeChat/Data/Documents/xwechat_files"

    @staticmethod
    def find_wxid_dirs(base):
        """找所有 wxid 账号目录"""
        return [d for d in base.iterdir() if d.is_dir() and "wxid_" in d.name]

    @staticmethod
    def get_db_paths(wxid_dir):
        """返回 {msg_db, contact_db} 路径"""
        return {
            "msg_db": wxid_dir / "db_storage/message/message_0.db",
            "contact_db": wxid_dir / "db_storage/contact/contact.db",
        }

    @staticmethod
    def get_all_msg_dbs(msg_db_path):
        """获取所有消息 DB（message_0.db, message_1.db, ...）"""
        db_dir = Path(msg_db_path).parent
        dbs = sorted(db_dir.glob("message_*.db"))
        if not dbs:
            dbs = [Path(msg_db_path)]
        return [str(p) for p in dbs]

    # --- 联系人查询 SQL ---

    @staticmethod
    def sql_chatrooms():
        return "SELECT username, nick_name, remark FROM contact WHERE username LIKE '%@chatroom';"

    @staticmethod
    def sql_contacts():
        return "SELECT username, nick_name, remark FROM contact;"

    @staticmethod
    def parse_contact_row(line):
        """解析联系人行（pipe 分隔），返回 (wxid, display_name)"""
        parts = line.split("|")
        if len(parts) < 2:
            return None
        wxid = parts[0]
        name = (parts[2] or parts[1]) if len(parts) > 2 else parts[1]
        return wxid, name

    @staticmethod
    def parse_chatroom_row(line):
        """解析群聊行，返回 (wxid, display_name, table_name)"""
        parts = line.split("|")
        if len(parts) < 2:
            return None
        wxid = parts[0]
        name = (parts[2] or parts[1]) if len(parts) > 2 else parts[1]
        table = "Msg_" + hashlib.md5(wxid.encode()).hexdigest()
        return wxid, name, table

    # --- 消息表发现 ---

    @staticmethod
    def sql_msg_tables():
        """查找消息表的 SQL"""
        return "SELECT name FROM sqlite_master WHERE type='table' AND name LIKE 'Msg_%';"

    @staticmethod
    def filter_msg_table(name):
        """判断是否是有效的消息表名"""
        return name.startswith("Msg_")

    # --- 消息查询 ---

    @staticmethod
    def sql_query_messages(table, where_clause, limit):
        return f"SELECT local_id, create_time, message_content FROM {table} WHERE {where_clause} ORDER BY create_time DESC LIMIT {limit};"

    @staticmethod
    def msg_time_column():
        return "create_time"

    @staticmethod
    def msg_content_column():
        return "message_content"

    @staticmethod
    def msg_type_filter():
        """只查文本消息的条件"""
        return "local_type = 1"

    @staticmethod
    def parse_msg_row(row):
        """解析 JSON 模式的消息行，返回 (local_id, timestamp, content)"""
        return (
            str(row.get("local_id", "")),
            row.get("create_time", 0),
            row.get("message_content", ""),
        )

    # --- init 提示 ---

    @staticmethod
    def install_hint():
        return "brew install sqlcipher"

    @staticmethod
    def key_extract_hint():
        return "参考 SKILL.md 中的 LLDB 提取教程（需关闭 SIP）"
