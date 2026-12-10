"""Command-line interface for Antigravity Chat Exporter."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Sequence

from . import __version__
from .clipboard import copy_to_clipboard
from .discovery import discover_sessions, get_default_data_roots
from .exporter import export_session
from .models import ConversationSession, ExportOptions

# ANSI color helpers
_CYAN = "\033[36m"
_GREEN = "\033[32m"
_YELLOW = "\033[33m"
_RED = "\033[31m"
_DIM = "\033[90m"
_BOLD = "\033[1m"
_RESET = "\033[0m"


def _use_color(stream) -> bool:
    return hasattr(stream, "isatty") and stream.isatty()


def _style(text: str, code: str, *, color: bool) -> str:
    return f"{code}{text}{_RESET}" if color else text


def default_output_path(detailed: bool, human_read: bool = False) -> Path:
    """Resolve default Markdown export path (~/Desktop if present, else cwd)."""
    parts = ["Antigravity_Chat_Export"]
    if detailed:
        parts.append("Detailed")
    if human_read:
        parts.append("HumanRead")
    filename = "_".join(parts) + ".md"
    desktop = Path.home() / "Desktop"
    if desktop.is_dir():
        return desktop / filename
    return Path.cwd() / filename


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="antigravity-chat-exporter",
        description="导出本地 Google Antigravity 会话记录为 Markdown（支持 Linux / macOS / Windows）。",
    )
    parser.add_argument(
        "-l",
        "--list",
        action="store_true",
        help="列出本地可导出的会话后退出",
    )
    parser.add_argument(
        "-s",
        "--session",
        metavar="INDEX_OR_ID",
        help="非交互模式：按列表编号（从 1 开始）或会话 ID 前缀指定要导出的会话",
    )
    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument(
        "-d",
        "--detailed",
        action="store_true",
        help="详尽模式：导出 Thinking 推理过程、工具调用与输出、中间回复及最终回复",
    )
    mode_group.add_argument(
        "-c",
        "--concise",
        action="store_true",
        help="简洁模式：仅导出用户提问与模型回复（跳过交互模式询问）",
    )
    parser.add_argument(
        "--all-responses",
        action="store_true",
        help="简洁模式下保留每轮所有模型回复（默认每轮仅保留最后一条回复）",
    )
    parser.add_argument(
        "--human-read",
        action="store_true",
        help="人类可读格式：使用 '❯' / '●' 标记对话并直接输出原生 Markdown（便于 Obsidian 等软件渲染）",
    )
    parser.add_argument(
        "-o",
        "--output",
        metavar="PATH",
        help="导出 Markdown 文件路径；传入 '-' 可直接输出到标准输出",
    )
    parser.add_argument(
        "-n",
        "--limit",
        type=int,
        default=30,
        help="列表中最多显示的最近会话数（默认 30，设为 0 表示全部）",
    )
    parser.add_argument(
        "--data-dir",
        action="append",
        type=Path,
        default=None,
        help="指定 Antigravity 数据目录（可重复传入；默认扫描 ~/.gemini/antigravity*）",
    )
    parser.add_argument(
        "--no-clipboard",
        action="store_true",
        help="导出后不复制到系统剪贴板",
    )
    parser.add_argument(
        "-V",
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    return parser


def print_session_list(
    sessions: list[ConversationSession],
    *,
    stream=None,
) -> None:
    out = stream or sys.stdout
    color = _use_color(out)

    print("", file=out)
    print(_style("可导出的最近会话：", _CYAN, color=color), file=out)

    for idx, session in enumerate(sessions, start=1):
        ts = session.last_modified.strftime("%Y-%m-%d %H:%M")
        short_id = session.conversation_id[:8]

        print("", file=out)
        print(
            _style(
                f"[{idx}] {ts}  [{session.workspace_name}]",
                _CYAN,
                color=color,
            ),
            file=out,
        )
        print(
            _style(f"    {session.title}", _BOLD, color=color),
            file=out,
        )
        if session.workspace_path:
            print(
                _style(f"    工作区：{session.workspace_path}", _DIM, color=color),
                file=out,
            )
        if (
            session.first_user_message
            and session.first_user_message != session.title
        ):
            print(
                _style(
                    f"    首句：{session.first_user_message}",
                    _DIM,
                    color=color,
                ),
                file=out,
            )
        print(
            _style(
                f"    来源：{session.source}，ID：{short_id}...",
                _DIM,
                color=color,
            ),
            file=out,
        )


def resolve_session_selector(
    selector: str,
    shown_sessions: list[ConversationSession],
    all_sessions: list[ConversationSession],
) -> ConversationSession:
    raw = selector.strip()
    if not raw:
        raise ValueError("会话编号或 ID 不能为空。")

    if raw.isdigit():
        idx = int(raw)
        if 1 <= idx <= len(shown_sessions):
            return shown_sessions[idx - 1]
        raise ValueError(f"编号超出范围（有效范围：1-{len(shown_sessions)}）。")

    matches = [
        s
        for s in all_sessions
        if s.conversation_id.lower().startswith(raw.lower())
    ]
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        raise ValueError(
            f"ID 前缀 '{raw}' 匹配到 {len(matches)} 个会话，请提供更长的前缀。"
        )
    raise ValueError(f"未找到编号或 ID 匹配 '{raw}' 的会话。")


def prompt_export_mode() -> bool:
    """Prompt user for detailed vs concise mode interactively."""
    answer = input(
        "是否导出详尽模式（包含 Thinking 推理和工具调用记录）？[y/N] "
    ).strip().lower()
    return answer in ("y", "yes")


def prompt_human_read_mode() -> bool:
    """Prompt user for human-read Markdown format interactively."""
    answer = input(
        "是否输出为人类可读、Markdown 渲染友好的风格（使用 ❯ / ● 标记，适配 Obsidian 等软件）？[y/N] "
    ).strip().lower()
    return answer in ("y", "yes")


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    to_stdout = args.output == "-"
    status_stream = sys.stderr if to_stdout else sys.stdout
    color = _use_color(status_stream)

    try:
        data_roots = (
            [p.expanduser() for p in args.data_dir]
            if args.data_dir
            else get_default_data_roots()
        )
        sessions = discover_sessions(data_roots=data_roots)

        if not sessions:
            raise FileNotFoundError(
                "未找到会话日志。已检查 ~/.gemini/antigravity、antigravity-ide、antigravity-cli 下的 brain 目录。"
            )

        shown_sessions = (
            sessions if args.limit <= 0 else sessions[: args.limit]
        )

        if args.list:
            print_session_list(shown_sessions, stream=sys.stdout)
            return 0

        interactive = args.session is None

        if args.detailed:
            detailed = True
        elif args.concise or not interactive:
            detailed = False
        else:
            detailed = prompt_export_mode()

        if args.human_read:
            human_read = True
        elif not interactive:
            human_read = False
        else:
            human_read = prompt_human_read_mode()

        if interactive:
            print_session_list(shown_sessions, stream=status_stream)
            print("", file=status_stream)
            selection = input(
                "请输入要导出的会话编号或 ID 前缀（输入 q 取消）："
            ).strip()
            if selection.lower() == "q":
                print(_style("已取消。", _YELLOW, color=color), file=status_stream)
                return 0
            selected = resolve_session_selector(
                selection, shown_sessions, sessions
            )
        else:
            selected = resolve_session_selector(
                args.session, shown_sessions, sessions
            )

        print("", file=status_stream)
        print(
            _style(f"正在导出：{selected.title}", _CYAN, color=color),
            file=status_stream,
        )
        print(
            _style(f"读取日志：{selected.transcript_path}", _DIM, color=color),
            file=status_stream,
        )

        options = ExportOptions(
            detailed=detailed,
            only_final_response=not args.all_responses,
            human_read=human_read,
        )
        markdown, turn_count = export_session(selected, options=options)

        if to_stdout:
            sys.stdout.write(markdown)
            sys.stdout.flush()
        else:
            output_path = (
                Path(args.output).expanduser()
                if args.output
                else default_output_path(
                    detailed=detailed, human_read=human_read
                )
            )
            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_text(markdown, encoding="utf-8")

            print("", file=status_stream)
            print(
                _style(
                    f"导出完成：共 {turn_count} 轮对话。",
                    _GREEN,
                    color=color,
                ),
                file=status_stream,
            )
            print(
                _style(f"文件位置：{output_path}", _GREEN, color=color),
                file=status_stream,
            )

        if not args.no_clipboard and not to_stdout:
            ok, clip_msg = copy_to_clipboard(markdown)
            print(
                _style(clip_msg, _GREEN if ok else _YELLOW, color=color),
                file=status_stream,
            )

        return 0

    except KeyboardInterrupt:
        print("", file=status_stream)
        print(_style("已取消。", _YELLOW, color=color), file=status_stream)
        return 130
    except Exception as exc:
        print("", file=status_stream)
        print(
            _style(f"导出失败：{exc}", _RED, color=color),
            file=sys.stderr,
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
