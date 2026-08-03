#!/usr/bin/env python3
"""
Codex (ChatGPT) Conversation Markdown Exporter (cxexport)

将 Codex/ChatGPT 桌面客户端的对话导出为 Markdown 文件。
支持交互式浏览和命令行参数两种模式。

Usage:
    python cxexport.py                    # 交互模式
    python cxexport.py --list             # 列出所有会话
    python cxexport.py --session <id> --output out.md  # 直接导出
"""

import argparse
import json
import os
import re
import sys
import textwrap
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional, Union


# ═══════════════════════════════════════════════════════════════════════════════
# Configuration
# ═══════════════════════════════════════════════════════════════════════════════

CODEX_DIR = Path.home() / ".codex"
SESSIONS_DIR = CODEX_DIR / "sessions"
HISTORY_FILE = CODEX_DIR / "history.jsonl"
SESSION_INDEX_FILE = CODEX_DIR / "session_index.jsonl"
DEFAULT_OUTPUT_DIR = Path.cwd() / "exports"


# ═══════════════════════════════════════════════════════════════════════════════
# Data Models
# ═══════════════════════════════════════════════════════════════════════════════

@dataclass
class RenderOptions:
    """Markdown 渲染选项"""
    include_metadata: bool = True
    include_system_messages: bool = False  # developer/system instructions
    clean_mode: bool = False               # 仅用户问题和 AI 回复


@dataclass
class SessionInfo:
    """会话摘要信息"""
    session_id: str
    title: str = ""
    cwd: str = ""
    model_provider: str = ""
    cli_version: str = ""
    first_message_at: Optional[datetime] = None
    last_message_at: Optional[datetime] = None
    message_count: int = 0
    jsonl_path: Optional[Path] = None


@dataclass
class TextBlock:
    text: str


@dataclass
class ToolUseBlock:
    call_id: str = ""
    tool_name: str = ""
    input: dict = field(default_factory=dict)
    output: str = ""


@dataclass
class Message:
    """单条消息"""
    role: str = ""          # "user" | "assistant" | "system"
    content: str = ""
    timestamp: Optional[datetime] = None
    model: str = ""


# ═══════════════════════════════════════════════════════════════════════════════
# Session Discovery
# ═══════════════════════════════════════════════════════════════════════════════

class SessionDiscovery:
    """发现和索引所有 Codex 会话"""

    def __init__(self, codex_dir: Optional[Path] = None):
        self.codex_dir = Path(codex_dir) if codex_dir else Path.home() / ".codex"
        self.sessions_dir = self.codex_dir / "sessions"
        self.history_file = self.codex_dir / "history.jsonl"
        self.session_index_file = self.codex_dir / "session_index.jsonl"
        self._history_index: dict[str, list[dict]] = {}
        self._session_index: dict[str, dict] = {}
        self._build_history_index()
        self._build_session_index()

    def _build_history_index(self):
        if not self.history_file.exists():
            return
        try:
            with open(self.history_file, 'r') as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        entry = json.loads(line)
                        sid = entry.get('session_id', '')
                        if sid not in self._history_index:
                            self._history_index[sid] = []
                        self._history_index[sid].append(entry)
                    except json.JSONDecodeError:
                        continue
        except Exception:
            pass

    def _build_session_index(self):
        if not self.session_index_file.exists():
            return
        try:
            with open(self.session_index_file, 'r') as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        entry = json.loads(line)
                        sid = entry.get('id', '')
                        if sid:
                            self._session_index[sid] = entry
                    except json.JSONDecodeError:
                        continue
        except Exception:
            pass

    def _scan_session_files(self) -> dict[str, Path]:
        """扫描 sessions 目录下的所有 JSONL 文件"""
        result: dict[str, Path] = {}
        if not self.sessions_dir.exists():
            return result

        for jsonl_file in sorted(self.sessions_dir.rglob('*.jsonl'), reverse=True):
            # 从文件名提取 session id
            # rollout-2026-08-03T14-18-25-019fc646-03c7-7023-b693-748cef425ebf.jsonl
            fname = jsonl_file.stem
            parts = fname.rsplit('-', 5)  # split last 5 UUID segments
            if len(parts) >= 6:
                sid = '-'.join(parts[-5:])
                if sid not in result:
                    result[sid] = jsonl_file
        return result

    def list_sessions(self) -> list[SessionInfo]:
        """列出所有可用会话"""
        file_map = self._scan_session_files()
        sessions: dict[str, SessionInfo] = {}

        for sid, jsonl_path in file_map.items():
            info = SessionInfo(
                session_id=sid,
                title=sid[:8] + "...",
                jsonl_path=jsonl_path,
            )
            self._enrich_session_info(info)
            sessions[sid] = info

        result = sorted(
            sessions.values(),
            key=lambda s: s.first_message_at or datetime.min.replace(tzinfo=timezone.utc),
            reverse=True,
        )
        return result

    def _enrich_session_info(self, info: SessionInfo):
        """从 JSONL 文件和历史记录中丰富会话信息"""
        jsonl_path = info.jsonl_path
        if not jsonl_path or not jsonl_path.exists():
            return

        try:
            with open(jsonl_path, 'r') as f:
                msg_count = 0
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        entry = json.loads(line)
                    except json.JSONDecodeError:
                        continue

                    etype = entry.get('type', '')
                    payload = entry.get('payload', {})

                    if etype == 'session_meta':
                        ts = payload.get('timestamp', '')
                        if ts:
                            info.first_message_at = _parse_timestamp(ts)
                        info.cwd = payload.get('cwd', '')
                        info.cli_version = payload.get('cli_version', '')
                        info.model_provider = payload.get('model_provider', '')

                    if etype == 'event_msg' and payload.get('type') == 'user_message':
                        msg_count += 1
                        if info.title == info.session_id[:8] + "...":
                            info.title = payload.get('message', info.title)

                    if etype == 'response_item' and payload.get('role') == 'assistant':
                        msg_count += 1

                    info.last_message_at = _parse_timestamp(entry.get('timestamp', ''))

                info.message_count = msg_count

        except Exception:
            pass

        # 从 session_index 获取 thread_name
        if info.title == info.session_id[:8] + "...":
            se = self._session_index.get(info.session_id)
            if se:
                tn = se.get('thread_name', '')
                if tn:
                    info.title = tn

        # 从 history 获取
        if info.title == info.session_id[:8] + "...":
            hist = self._history_index.get(info.session_id, [])
            if hist:
                info.title = hist[0].get('text', info.title)

    def search_sessions(self, keyword: str = "", cwd: str = "",
                        limit: int = 0) -> list[SessionInfo]:
        results = self.list_sessions()
        kw = keyword.lower() if keyword else ""
        cd = cwd.lower() if cwd else ""

        if kw:
            results = [s for s in results
                       if kw in s.title.lower() or kw in s.session_id.lower() or kw in s.cwd.lower()]
        if cd:
            results = [s for s in results if cd in s.cwd.lower()]
        if limit > 0:
            results = results[:limit]
        return results

    def find_by_session_id(self, session_id: str) -> Optional[SessionInfo]:
        for s in self.list_sessions():
            if s.session_id == session_id or s.session_id.startswith(session_id):
                return s
        return None


# ═══════════════════════════════════════════════════════════════════════════════
# Conversation Reader
# ═══════════════════════════════════════════════════════════════════════════════

class ConversationReader:
    """读取并解析 Codex JSONL 对话文件"""

    def __init__(self, session_info: SessionInfo):
        self.session_info = session_info

    def read(self) -> list[Message]:
        messages = []
        jsonl_path = self.session_info.jsonl_path
        if not jsonl_path or not jsonl_path.exists():
            return messages

        # 收集 user_message 事件
        user_messages: list[tuple[str, Optional[datetime]]] = []
        # 收集 assistant response 文本
        assistant_texts: list[str] = []
        current_assistant: list[str] = []
        last_role = None
        model = ""

        with open(jsonl_path, 'r') as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    entry = json.loads(line)
                except json.JSONDecodeError:
                    continue

                etype = entry.get('type', '')
                payload = entry.get('payload', {})
                ts = _parse_timestamp(entry.get('timestamp', ''))

                if etype == 'session_meta':
                    mp = payload.get('model_provider', '')
                    if mp:
                        model = mp

                elif etype == 'event_msg' and payload.get('type') == 'user_message':
                    text = payload.get('message', '').strip()
                    if text:
                        # 保存上一个 assistant 回复
                        if current_assistant:
                            assistant_texts.append('\n'.join(current_assistant))
                            current_assistant = []
                        user_messages.append((text, ts))

                elif etype == 'response_item' and payload.get('role') == 'assistant':
                    for c in payload.get('content', []):
                        if c.get('type') == 'output_text':
                            text = c.get('text', '').strip()
                            if text:
                                current_assistant.append(text)

                elif etype == 'event_msg' and payload.get('type') == 'thread_settings_applied':
                    ts_model = payload.get('thread_settings', {}).get('model', '')
                    if ts_model:
                        model = ts_model

        # 保存最后的 assistant 回复
        if current_assistant:
            assistant_texts.append('\n'.join(current_assistant))

        # 合并为 Message 列表
        for i, (user_text, ts) in enumerate(user_messages):
            messages.append(Message(
                role='user',
                content=user_text,
                timestamp=ts,
            ))
            if i < len(assistant_texts):
                messages.append(Message(
                    role='assistant',
                    content=assistant_texts[i],
                    model=model,
                ))

        return messages


# ═══════════════════════════════════════════════════════════════════════════════
# Markdown Renderer
# ═══════════════════════════════════════════════════════════════════════════════

class MarkdownRenderer:
    """将对话渲染为 Markdown"""

    def __init__(self, options: Optional[RenderOptions] = None):
        self.options = options or RenderOptions()

    def render(self, session: SessionInfo, messages: list[Message]) -> str:
        parts = []

        if self.options.include_metadata:
            parts.append(self._render_frontmatter(session))
            parts.append(self._render_header(session))

        for msg in messages:
            rendered = self._render_message(msg)
            if rendered:
                parts.append(rendered)

        return '\n\n'.join(parts) + '\n'

    def _render_frontmatter(self, session: SessionInfo) -> str:
        lines = ['---']
        lines.append(f'title: "{session.title}"')
        if session.first_message_at:
            lines.append(f'date: {session.first_message_at.strftime("%Y-%m-%d %H:%M:%S")}')
        if session.cwd:
            lines.append(f'project: {session.cwd}')
        lines.append(f'session_id: {session.session_id}')
        if session.model_provider:
            lines.append(f'model_provider: {session.model_provider}')
        lines.append(f'message_count: {session.message_count}')
        lines.append('---')
        return '\n'.join(lines)

    def _render_header(self, session: SessionInfo) -> str:
        parts = [f'# {session.title}']
        meta = []
        if session.cwd:
            meta.append(f'**项目**: {session.cwd}')
        if session.first_message_at:
            meta.append(f'**时间**: {session.first_message_at.strftime("%Y-%m-%d %H:%M")}')
        if session.model_provider:
            meta.append(f'**模型提供商**: {session.model_provider}')
        if meta:
            parts.append('> ' + ' | '.join(meta))
        return '\n'.join(parts)

    def _render_message(self, msg: Message) -> str:
        if not msg.content.strip():
            return ''
        if msg.role == 'user':
            return self._render_user_message(msg)
        elif msg.role == 'assistant':
            return self._render_assistant_message(msg)
        return ''

    def _render_user_message(self, msg: Message) -> str:
        return f'---\n## 👤 User\n\n{msg.content}'

    def _render_assistant_message(self, msg: Message) -> str:
        model_badge = f' ({msg.model})' if msg.model else ''
        return f'---\n## 🤖 ChatGPT{model_badge}\n\n{msg.content}'


# ═══════════════════════════════════════════════════════════════════════════════
# CLI Interface
# ═══════════════════════════════════════════════════════════════════════════════

class CLI:
    """命令行界面"""

    def __init__(self, codex_dir: Optional[Path] = None):
        self.codex_dir = Path(codex_dir) if codex_dir else Path.home() / ".codex"
        self.discovery = SessionDiscovery(codex_dir=self.codex_dir)
        self.options = RenderOptions()
        self._current_list: list[SessionInfo] = []
        self._current_filter = ""

    def run(self, args=None):
        if args is None:
            args = sys.argv[1:]

        parser = self._build_argparser()

        if not args:
            self.run_interactive()
            return

        parsed = parser.parse_args(args)
        self._apply_args(parsed)

        # 自定义数据目录
        if hasattr(parsed, 'data_dir') and parsed.data_dir:
            self.codex_dir = Path(parsed.data_dir)
            self.discovery = SessionDiscovery(codex_dir=self.codex_dir)

        if parsed.list_sessions:
            self._cmd_list(parsed)
        elif parsed.session_id:
            self._cmd_export(parsed)
        elif parsed.search:
            self._cmd_search(parsed)
        elif parsed.all_sessions or parsed.last:
            self._cmd_export_all(parsed)
        else:
            self.run_interactive()

    def _build_argparser(self) -> argparse.ArgumentParser:
        p = argparse.ArgumentParser(
            description='Codex/ChatGPT 对话 Markdown 导出工具',
            formatter_class=argparse.RawDescriptionHelpFormatter,
            epilog=textwrap.dedent('''\
            示例:
              %(prog)s                          # 交互模式
              %(prog)s --list                   # 列出所有会话
              %(prog)s --search "关键词"         # 搜索会话
              %(prog)s --session <id> --output out.md  # 导出
              %(prog)s --last 5 --output-dir ./exports/
              %(prog)s --session <id> --clean    # 简洁模式
            '''),
        )

        g = p.add_argument_group('会话选择')
        g.add_argument('--session', dest='session_id', metavar='ID', help='会话 ID')
        g.add_argument('--last', type=int, metavar='N', help='最近 N 个会话')
        g.add_argument('--search', metavar='KEYWORD', help='搜索关键词')
        g.add_argument('--all', dest='all_sessions', action='store_true',
                       help='导出所有会话')

        g = p.add_argument_group('输出选项')
        g.add_argument('--output', '-o', metavar='FILE', help='输出文件')
        g.add_argument('--output-dir', '-d', metavar='DIR',
                       default=str(DEFAULT_OUTPUT_DIR), help=f'输出目录 (默认: {DEFAULT_OUTPUT_DIR})')

        g = p.add_argument_group('内容选项')
        g.add_argument('--clean', action='store_true', help='简洁模式')
        g.add_argument('--no-metadata', action='store_true', help='不包含元信息头部')

        g = p.add_argument_group('其他')
        g.add_argument('--data-dir', metavar='DIR',
                       help='Codex 数据目录 (默认: ~/.codex)')
        g.add_argument('--list', '-l', dest='list_sessions', action='store_true',
                       help='列出所有会话')
        g.add_argument('--quiet', '-q', action='store_true', help='静默模式')

        return p

    def _apply_args(self, args):
        if args.no_metadata:
            self.options.include_metadata = False
        if args.clean:
            self.options.clean_mode = True

    # ── 交互模式 ──────────────────────────────────────────────────────────

    def run_interactive(self):
        self._print_banner()
        sessions = self.discovery.list_sessions()
        if not sessions:
            print("📭 没有找到任何 Codex 会话记录。")
            return

        self._current_list = sessions
        self._current_filter = ""

        while True:
            self._print_list(self._current_list)
            print()
            print("输入序号或 Session ID 导出，或使用命令:")
            print("  /search <关键词>  — 搜索会话")
            print("  /last <N>         — 显示最近 N 个会话")
            print("  /options          — 配置导出选项")
            print("  /info <序号>      — 查看会话详情")
            print("  /list             — 显示全部")
            print("  /quit             — 退出")
            print()

            try:
                cmd = input("> ").strip()
            except (EOFError, KeyboardInterrupt):
                print("\n👋 再见！")
                break

            if not cmd:
                continue

            if cmd.startswith('/'):
                parts = cmd.split(maxsplit=1)
                command = parts[0].lower()
                arg = parts[1] if len(parts) > 1 else ""

                if command == '/quit':
                    print("👋 再见！")
                    break
                elif command == '/search':
                    self._current_list = self.discovery.search_sessions(keyword=arg)
                    self._current_filter = f'搜索: "{arg}"'
                elif command == '/last':
                    try:
                        n = int(arg)
                        self._current_list = self.discovery.list_sessions()[:n]
                        self._current_filter = f'最近 {n} 个'
                    except ValueError:
                        print("⚠️  请输入有效数字")
                elif command == '/options':
                    self._interactive_options()
                elif command == '/info':
                    self._show_info(arg)
                elif command == '/list':
                    self._current_list = self.discovery.list_sessions()
                    self._current_filter = ""
                else:
                    print(f"⚠️  未知命令: {command}")
            else:
                self._export_by_input(cmd)

    def _print_banner(self):
        print()
        print("╔══════════════════════════════════════════════════╗")
        print("║   Codex/ChatGPT 对话导出工具 (cxexport)       ║")
        print("╚══════════════════════════════════════════════════╝")
        print()

    def _print_list(self, sessions: list[SessionInfo]):
        fi = f' — {self._current_filter}' if self._current_filter else ''
        print(f"📁 会话列表 (共 {len(sessions)} 个会话){fi}")
        print()

        if not sessions:
            print("  (无匹配结果)")
            return

        print(f"  {'#':<4} {'日期':<12} {'项目':<22} {'Session ID':<38} {'标题'}")
        print(f"  {'─'*4} {'─'*12} {'─'*22} {'─'*38} {'─'*40}")

        for i, s in enumerate(sessions, 1):
            date_str = s.first_message_at.strftime('%m-%d %H:%M') if s.first_message_at else '???'
            cwd_name = Path(s.cwd).name if s.cwd else '?'
            cwd_name = cwd_name[:20] + '..' if len(cwd_name) > 22 else cwd_name
            sid = s.session_id[:36] + '..' if len(s.session_id) > 38 else s.session_id
            title = s.title[:38] + '..' if len(s.title) > 40 else s.title
            print(f"  {i:<4} {date_str:<12} {cwd_name:<22} {sid:<38} {title}")

    def _export_by_input(self, arg: str):
        """通过序号或 Session ID 导出"""
        try:
            idx = int(arg) - 1
            if 0 <= idx < len(self._current_list):
                self._do_export(self._current_list[idx])
                return
            print("⚠️  序号超出范围")
            return
        except ValueError:
            pass

        matches = [s for s in self._current_list
                   if s.session_id == arg or s.session_id.startswith(arg)]
        if not matches:
            found = self.discovery.find_by_session_id(arg)
            if found:
                self._do_export(found)
                return
            print(f"⚠️  未找到匹配的会话: {arg}")
            return

        if len(matches) == 1:
            self._do_export(matches[0])
        else:
            print(f"⚠️  匹配到 {len(matches)} 个会话，请使用更精确的 ID:")
            self._print_list(matches)

    def _show_info(self, arg: str):
        try:
            idx = int(arg) - 1
            if idx < 0 or idx >= len(self._current_list):
                print("⚠️  序号超出范围"); return
        except ValueError:
            print("⚠️  请输入有效序号"); return

        s = self._current_list[idx]
        print(f"\n  标题:     {s.title}")
        print(f"  Session:  {s.session_id}")
        print(f"  目录:     {s.cwd}")
        print(f"  模型:     {s.model_provider or '未知'}")
        print(f"  版本:     {s.cli_version or '未知'}")
        print(f"  消息数:   {s.message_count}")
        print(f"  时间:     {s.first_message_at or '未知'}")
        print()

    def _interactive_options(self):
        print("\n导出选项 (输入编号切换，回车确认):\n")
        opts = [
            ("include_metadata", "包含元信息头部"),
            ("clean_mode", "简洁模式（仅用户问题和 AI 回复）"),
        ]
        for i, (key, desc) in enumerate(opts, 1):
            mark = '✓' if getattr(self.options, key) else ' '
            print(f"  [{mark}] {i}. {desc}")
        print()
        try:
            choice = input("输入要切换的选项编号 (回车确认): ").strip()
            if choice:
                idx = int(choice) - 1
                if 0 <= idx < len(opts):
                    key = opts[idx][0]
                    setattr(self.options, key, not getattr(self.options, key))
        except (ValueError, EOFError, KeyboardInterrupt):
            pass
        print("✅ 选项已更新\n")

    # ── 命令行模式 ──────────────────────────────────────────────────────────

    def _cmd_list(self, args):
        sessions = self.discovery.list_sessions()
        if args.last:
            sessions = sessions[:args.last]
        if args.search:
            sessions = self.discovery.search_sessions(keyword=args.search)
        self._current_list = sessions
        self._print_banner()
        self._print_list(sessions)

    def _cmd_search(self, args):
        sessions = self.discovery.search_sessions(keyword=args.search)
        if not sessions:
            print(f"没有找到匹配 '{args.search}' 的会话。")
            return
        self._current_list = sessions
        self._current_filter = f'搜索: "{args.search}"'
        self._print_list(sessions)

    def _cmd_export(self, args):
        session = self.discovery.find_by_session_id(args.session_id)
        if not session:
            print(f"❌ 未找到会话: {args.session_id}")
            return
        output_path = Path(args.output) if args.output else None
        self._do_export(session, output_path, args.quiet)

    def _cmd_export_all(self, args):
        sessions = self.discovery.list_sessions()
        if args.last:
            sessions = sessions[:args.last]
        if not sessions:
            print("没有找到匹配的会话。"); return

        output_dir = Path(args.output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)

        success = 0
        for s in sessions:
            name = self._safe_filename(s.title)
            path = output_dir / f"{name}.md"
            if self._do_export(s, path, args.quiet):
                success += 1
        print(f"\n✅ 成功导出 {success}/{len(sessions)} 个会话到 {output_dir}")

    # ── 导出核心 ──────────────────────────────────────────────────────────

    def _do_export(self, session: SessionInfo, output_path: Optional[Path] = None,
                   quiet: bool = False) -> bool:
        if not quiet:
            print(f"\n📖 读取会话: {session.title}")

        reader = ConversationReader(session)
        try:
            messages = reader.read()
        except Exception as e:
            print(f"❌ 读取失败: {e}")
            return False

        if not messages:
            print("⚠️  会话为空")
            return False

        if not quiet:
            print(f"   消息数: {len(messages)}")

        renderer = MarkdownRenderer(self.options)
        md = renderer.render(session, messages)

        if output_path is None:
            output_dir = DEFAULT_OUTPUT_DIR
            output_dir.mkdir(parents=True, exist_ok=True)
            name = self._safe_filename(session.title)
            output_path = output_dir / f"{name}.md"

        output_path.parent.mkdir(parents=True, exist_ok=True)

        try:
            with open(output_path, 'w', encoding='utf-8') as f:
                f.write(md)
        except Exception as e:
            print(f"❌ 写入失败: {e}")
            return False

        print(f"✅ 已导出到: {output_path}")
        print(f"   大小: {len(md)} 字符")
        return True

    @staticmethod
    def _safe_filename(name: str, max_len: int = 80) -> str:
        safe = re.sub(r'[<>:"/\\|?*\n\r\t]', '_', name)
        safe = re.sub(r'[_\s]+', '_', safe).strip('_')
        return safe[:max_len] if len(safe) > max_len else (safe or 'untitled')


# ═══════════════════════════════════════════════════════════════════════════════
# Utility
# ═══════════════════════════════════════════════════════════════════════════════

def _parse_timestamp(ts) -> Optional[datetime]:
    if not ts:
        return None
    try:
        if isinstance(ts, (int, float)):
            return datetime.fromtimestamp(ts, tz=timezone.utc)
        if isinstance(ts, str):
            if ts.endswith('Z'):
                ts = ts[:-1] + '+00:00'
            return datetime.fromisoformat(ts)
    except (ValueError, TypeError):
        pass
    return None


# ═══════════════════════════════════════════════════════════════════════════════
# Main
# ═══════════════════════════════════════════════════════════════════════════════

def main():
    cli = CLI()
    cli.run()


if __name__ == '__main__':
    main()
