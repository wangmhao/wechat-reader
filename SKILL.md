---
name: wechat-reader
description: "读取本地微信聊天记录（macOS + Windows）。支持搜索消息、按群/关键词/时间过滤、AI 分析、导出。当用户提到「读微信消息」「搜索聊天记录」「查看群消息」「微信群招工信息」时触发。"
---

# wechat-reader：微信本地聊天记录读取器

直接读取微信本地 SQLCipher 数据库，无需导出，实时查询。支持 macOS 和 Windows。

## 前置条件

1. **微信桌面版已登录**
2. **sqlcipher 已安装**
   - macOS: `brew install sqlcipher`
   - Windows: `scoop install sqlcipher` 或下载预编译版
3. **已提取 SQLCipher key**（首次使用需按教程提取，之后可复用）

用户的配置文件：`~/.wechat-reader/config.json`

```json
{
  "db_path": "<消息库路径>",
  "key": "<64位hex key>",
  "contact_db": "<联系人库路径>",
  "contact_key": "<64位hex key>",
  "self_wxid": "<自己的wxid>",
  "sqlcipher_bin": "sqlcipher"
}
```

## 平台差异

| | macOS | Windows |
|---|---|---|
| 消息 DB | `message_0~N.db`，按联系人分表 `Msg_<MD5>` | `MSG0~N.db`，统一 `MSG` 表 |
| 联系人 DB | `contact.db` → `contact` 表 | `MicroMsg.db` → `Contact` 表 |
| 加密参数 | `cipher_compatibility = 4` | `cipher_compatibility = 1` |
| Key 提取 | LLDB attach（需关 SIP） | PyWxDump 内存偏移（无需特殊权限） |

脚本自动检测平台，使用对应适配器，用户无需关心差异。

## 使用方式

### 1. 首次配置

如果 `~/.wechat-reader/config.json` 不存在：

```bash
python3 ~/.claude/skills/wechat-reader/scripts/read_wechat.py init
```

会自动查找微信 DB 路径并生成配置模板。

### 2. 搜索消息

```bash
python3 ~/.claude/skills/wechat-reader/scripts/read_wechat.py search \
  --keyword "招工" --days 7 --limit 50
```

参数：
- `--keyword`：搜索关键词（逗号分隔多个）
- `--group`：群名过滤（模糊匹配）
- `--sender`：发送者过滤
- `--days`：最近 N 天（默认 7）
- `--limit`：最多返回条数（默认 50）

### 3. 列出群聊

```bash
python3 ~/.claude/skills/wechat-reader/scripts/read_wechat.py groups
```

### 4. 查看群消息

```bash
python3 ~/.claude/skills/wechat-reader/scripts/read_wechat.py messages \
  --group "招工群" --days 1 --limit 100
```

### 5. 导出为 ChatLab 格式

```bash
python3 ~/.claude/skills/wechat-reader/scripts/read_wechat.py export \
  --group "招工群" --output ~/Desktop/chatlab-export/
```

### 6. AI 分析

查询结果返回后，Claude 直接对 JSON 结果做分析：
- 「帮我从XX群里提取最近一周的招工信息，整理成表格」
- 「总结一下这个群最近在聊什么」
- 「找出群里所有提到薪资的消息」

## Key 提取教程

### macOS（LLDB 方式）

**前置准备：**
1. 关闭 SIP：关机 → 长按开机键进入恢复模式 → 终端输入 `csrutil disable` → 重启
2. 开启 DevToolsSecurity：`sudo DevToolsSecurity -enable`

**提取步骤：**
1. 确保微信桌面版正在运行
2. 运行：`python3 ~/.claude/skills/wechat-reader/scripts/extract_keys.py`
3. 脚本自动 attach 微信进程、扫描内存、验证 key、写入 config.json
4. 提取完成后建议恢复 SIP：恢复模式 → `csrutil enable`

### Windows（PyWxDump 方式）

1. 安装：`pip install pywxdump`
2. 确保微信桌面版正在运行
3. 获取 key：`pywxdump bias`（会输出数据库路径和 key）
4. 手动创建 `~/.wechat-reader/config.json`，填入 key 和路径

PyWxDump 项目（16k+ stars）通过版本特定的内存偏移表提取 key，无需关闭系统保护。

## 脚本列表

| 脚本 | 用途 |
|---|---|
| `scripts/read_wechat.py` | 核心查询脚本（search/groups/messages/export） |
| `scripts/platform_mac.py` | macOS 平台适配器 |
| `scripts/platform_win.py` | Windows 平台适配器 |
| `scripts/extract_keys.py` | macOS LLDB 自动化 key 提取 |

## 安全说明

- 所有数据本地处理，不上传任何内容
- key 存储在 `~/.wechat-reader/config.json`，自动设置 chmod 600
- 脚本不会修改微信数据库（只读操作）
- key 输出已脱敏，终端仅显示首尾片段
