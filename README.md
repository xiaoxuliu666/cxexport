# cxexport — Codex/ChatGPT 对话 Markdown 导出工具

将 Codex (ChatGPT 桌面客户端) 的对话记录导出为 Markdown 文件。

## 安装

```bash
cp cxexport.py ~/bin/cxexport
chmod +x ~/bin/cxexport
```

要求: **Python 3.10+**，零外部依赖。

## 跨平台

支持 Linux / macOS / Windows。数据目录自动检测：

| 系统 | 默认数据目录 |
|------|-------------|
| Linux / macOS | `~/.codex/` |
| Windows | `%USERPROFILE%\.codex\` |

如果数据不在默认位置，使用 `--data-dir` 指定：

```bash
python cxexport.py --data-dir /mnt/data/.codex --list
```

## 快速开始

```bash
# 交互模式
python cxexport.py

# 列出所有会话
python cxexport.py --list

# 搜索会话
python cxexport.py --search "关键词"

# 导出指定会话
python cxexport.py --session <session-id> --output out.md

# 导出最近 N 个
python cxexport.py --last 5 --output-dir ./exports/

# 简洁模式
python cxexport.py --session <id> --clean
```

## 命令行选项

| 选项 | 说明 |
|------|------|
| `--session <id>` | 会话 ID（支持前缀匹配） |
| `--list`, `-l` | 列出所有会话 |
| `--search <关键词>` | 搜索会话 |
| `--last <N>` | 最近 N 个会话 |
| `--all` | 导出所有会话 |
| `--output`, `-o` | 输出文件 |
| `--output-dir`, `-d` | 输出目录 |
| `--clean` | 简洁模式 |
| `--no-metadata` | 不含元信息头部 |
| `--data-dir <目录>` | 指定 Codex 数据目录（默认: `~/.codex`） |
| `--quiet`, `-q` | 静默模式 |

## 数据来源

读取 Codex 本地数据：`~/.codex/sessions/YYYY/MM/DD/rollout-*.jsonl`

**不会修改或删除任何 Codex 数据。**
