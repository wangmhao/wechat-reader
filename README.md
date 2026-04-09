# wechat-reader

Claude Code skill for reading local WeChat chat history. Queries WeChat's encrypted SQLCipher databases directly — no export needed.

## Features

- Search messages by keyword, group, sender, time range
- List all group chats
- View group messages
- Export to ChatLab WeFlow JSON format
- AI-powered analysis via Claude

## Supported Platforms

| | macOS | Windows |
|---|---|---|
| DB encryption | cipher_compatibility=4 | cipher_compatibility=1 |
| Key extraction | LLDB (requires SIP off) | PyWxDump (no special permissions) |
| Message DB | message_0~N.db, per-contact tables | MSG0~N.db, unified MSG table |

## Install

```bash
npx skills add wangmhao/wechat-reader
```

## Prerequisites

1. **WeChat desktop** installed and logged in
2. **sqlcipher** installed
   - macOS: `brew install sqlcipher`
   - Windows: `scoop install sqlcipher`
3. **SQLCipher key extracted** (one-time setup, see SKILL.md)

## Quick Start

```bash
# 1. Initialize config (auto-detects WeChat DB paths)
python3 ~/.claude/skills/wechat-reader/scripts/read_wechat.py init

# 2. Search messages
python3 ~/.claude/skills/wechat-reader/scripts/read_wechat.py search --keyword "招工" --days 7

# 3. View group messages
python3 ~/.claude/skills/wechat-reader/scripts/read_wechat.py messages --group "招工群" --days 1
```

Or just tell Claude: "帮我搜索微信群里最近的招工信息"

## Key Extraction

### macOS
```bash
# Requires SIP disabled + sudo
python3 ~/.claude/skills/wechat-reader/scripts/extract_keys.py
```

### Windows
```bash
pip install pywxdump
pywxdump bias
# Copy the key into ~/.wechat-reader/config.json
```

## Security

- All data processed locally, nothing uploaded
- Keys stored in `~/.wechat-reader/config.json` with chmod 600
- Read-only database access
- Key output is masked in terminal

## License

MIT
