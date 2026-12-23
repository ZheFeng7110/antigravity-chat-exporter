"""Parse Antigravity JSONL transcripts and render Markdown."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from .discovery import clean_user_text, get_entry_text, get_text_value, is_user_entry
from .models import (
    ConversationSession,
    DetailedEvent,
    ExportOptions,
    ToolCallRecord,
    Turn,
)

_RE_MODEL_TYPE = re.compile(
    r"PLANNER_RESPONSE|MODEL_RESPONSE|ASSISTANT", re.IGNORECASE
)
_RE_MODEL_SOURCE = re.compile(r"MODEL|ASSISTANT", re.IGNORECASE)
_RE_EXCLUDED_MODEL_TYPE = re.compile(
    r"TOOL|COMMAND|THOUGHT|GENERIC|SYSTEM", re.IGNORECASE
)
_RE_TOOL_OUTPUT_TYPE = re.compile(r"GENERIC|TOOL|COMMAND", re.IGNORECASE)
_RE_BACKTICK_RUNS = re.compile(r"`+")
_RE_MD_BLOCK_START = re.compile(
    r"^(?:#{1,6}\s|```|~~~|>\s?|[-*+]\s|\d+\.\s|\||(?:---+|\*\*\*+|___+)\s*$)"
)
_RE_FILE_LINK = re.compile(
    r"(?<!!)\[((?:\\[\[\]]|[^\[\]\n]|\[[^\[\]\n]*\])+)\]"
    r"\(\s*(?:<file://[^>\n]+>|file://(?:[^\s()\n]|\([^\s()\n]*\))+)"
    r"(?:\s+(?:\"[^\"\n]*\"|'[^'\n]*'))?\s*\)",
    re.IGNORECASE,
)

THINKING_KEYS = ("thinking", "reasoning", "analysis", "thought")


def strip_file_links(text: str) -> str:
    """Replace Markdown file:// links with their plain link text."""
    if not text or "file://" not in text.lower():
        return text
    return _RE_FILE_LINK.sub(r"\1", text)


def wrap_in_code_block(text: str, language: str = "") -> str:
    """Wrap text in a Markdown fenced code block with a safe fence length."""
    if not text or not text.strip():
        return ""

    clean_text = text.replace("\r\n", "\n").strip()
    max_ticks = max(
        (len(m.group(0)) for m in _RE_BACKTICK_RUNS.finditer(clean_text)),
        default=0,
    )
    fence = "`" * max(3, max_ticks + 1)
    header = f"{fence}{language}" if language else fence
    return f"{header}\n{clean_text}\n{fence}"


def _extract_thinking(entry: dict[str, Any]) -> str | None:
    for key in THINKING_KEYS:
        if key in entry:
            text = get_text_value(entry[key])
            if text:
                return text
    return None


def _extract_tool_calls(entry: dict[str, Any]) -> list[ToolCallRecord]:
    raw_calls = entry.get("tool_calls")
    if not isinstance(raw_calls, list):
        return []

    records: list[ToolCallRecord] = []
    for item in raw_calls:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or item.get("tool_name") or "unknown_tool")
        args = item.get("args", item.get("arguments"))
        records.append(ToolCallRecord(name=name, args=args))
    return records


def _format_tool_calls(tool_calls: list[ToolCallRecord]) -> str:
    blocks: list[str] = []
    for idx, call in enumerate(tool_calls, start=1):
        lines = [f"{idx}. `{call.name}`"]
        if call.args is not None:
            if isinstance(call.args, (dict, list)):
                formatted = json.dumps(call.args, ensure_ascii=False, indent=2)
                lines.append(wrap_in_code_block(formatted, language="json"))
            else:
                text = str(call.args).strip()
                if text:
                    lines.append(wrap_in_code_block(text))
        blocks.append("\n\n".join(lines))
    return "\n\n".join(blocks)


def parse_transcript(transcript_path: Path) -> list[Turn]:
    """Parse a transcript JSONL file into structured conversation turns."""
    turns: list[Turn] = []
    current_turn: Turn | None = None

    def ensure_turn() -> Turn:
        nonlocal current_turn
        if current_turn is None:
            current_turn = Turn(user_text="会话开始")
            turns.append(current_turn)
        return current_turn

    with transcript_path.open("r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if not line.strip():
                continue

            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue

            if not isinstance(entry, dict):
                continue

            entry_type = str(entry.get("type") or "")
            source = str(entry.get("source") or "")
            text = get_entry_text(entry)

            if is_user_entry(entry):
                if not text:
                    continue
                cleaned_user = clean_user_text(text) or text
                current_turn = Turn(user_text=cleaned_user)
                turns.append(current_turn)
                continue

            is_model_source = bool(_RE_MODEL_SOURCE.search(source))
            is_model_type = bool(_RE_MODEL_TYPE.search(entry_type))
            is_excluded_type = bool(_RE_EXCLUDED_MODEL_TYPE.search(entry_type))

            if is_model_type or (is_model_source and not is_excluded_type):
                thinking = _extract_thinking(entry)
                tool_calls = _extract_tool_calls(entry)

                if thinking or tool_calls or text:
                    turn = ensure_turn()
                    if thinking:
                        turn.events.append(
                            DetailedEvent(kind="thinking", content=thinking)
                        )
                    if tool_calls:
                        turn.events.append(
                            DetailedEvent(kind="tool_calls", tool_calls=tool_calls)
                        )
                    if text:
                        turn.model_responses.append(text)
                        turn.events.append(
                            DetailedEvent(kind="model_response", content=text)
                        )
                continue

            # Tool outputs / generic model step outputs (used in detailed mode)
            if is_model_source and _RE_TOOL_OUTPUT_TYPE.search(entry_type) and text:
                turn = ensure_turn()
                turn.events.append(
                    DetailedEvent(kind="tool_output", content=text)
                )

    return turns


def _format_human_read_message(marker: str, text: str) -> str:
    """Format a message with a leading marker while keeping Markdown renderable."""
    clean_text = text.replace("\r\n", "\n").strip()
    if not clean_text:
        return ""
    first_line = clean_text.split("\n", 1)[0]
    if _RE_MD_BLOCK_START.match(first_line):
        return f"{marker}\n\n{clean_text}"
    return f"{marker} {clean_text}"


def _render_human_read_markdown(
    session: ConversationSession,
    turns: list[Turn],
    opts: ExportOptions,
) -> str:
    def process_text(text: str) -> str:
        return strip_file_links(text) if opts.strip_file_links else text

    lines: list[str] = [f"# {session.title}", ""]

    if session.workspace_path:
        lines.append(f"> 工作区：{session.workspace_path}")
        lines.append("")

    for turn in turns:
        user_block = _format_human_read_message("❯", process_text(turn.user_text))
        if user_block:
            lines.append(user_block)
            lines.append("")

        if opts.detailed:
            for event in turn.events:
                if event.kind == "thinking":
                    body = wrap_in_code_block(process_text(event.content))
                    if body:
                        lines.extend(
                            [
                                "<details>",
                                "<summary>Thinking</summary>",
                                "",
                                body,
                                "",
                                "</details>",
                                "",
                            ]
                        )
                elif event.kind == "tool_calls":
                    names = ", ".join(f"`{c.name}`" for c in event.tool_calls)
                    summary = f"Tool Calls: {names}" if names else "Tool Calls"
                    lines.extend(
                        [
                            "<details>",
                            f"<summary>{summary}</summary>",
                            "",
                            _format_tool_calls(event.tool_calls),
                            "",
                            "</details>",
                            "",
                        ]
                    )
                elif event.kind == "tool_output":
                    body = wrap_in_code_block(event.content)
                    if body:
                        lines.extend(
                            [
                                "<details>",
                                "<summary>Tool Output</summary>",
                                "",
                                body,
                                "",
                                "</details>",
                                "",
                            ]
                        )
                elif event.kind == "model_response":
                    model_block = _format_human_read_message(
                        "●", process_text(event.content)
                    )
                    if model_block:
                        lines.append(model_block)
                        lines.append("")
        elif turn.model_responses:
            responses = (
                [turn.model_responses[-1]]
                if opts.only_final_response
                else turn.model_responses
            )
            for response in responses:
                model_block = _format_human_read_message("●", process_text(response))
                if model_block:
                    lines.append(model_block)
                    lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def render_markdown(
    session: ConversationSession,
    turns: list[Turn],
    options: ExportOptions | None = None,
) -> str:
    """Render parsed conversation turns into Markdown."""
    opts = options or ExportOptions()
    if opts.human_read:
        return _render_human_read_markdown(session, turns, opts)

    def process_text(text: str) -> str:
        return strip_file_links(text) if opts.strip_file_links else text

    lines: list[str] = [f"# {session.title}", ""]

    if session.workspace_path:
        lines.append(f"> 工作区：{session.workspace_path}")
        lines.append("")

    for turn_number, turn in enumerate(turns, start=1):
        lines.append(f"## 第 {turn_number} 轮对话")
        lines.append("")
        lines.append("### 用户")
        lines.append("")
        lines.append(wrap_in_code_block(process_text(turn.user_text)))
        lines.append("")

        if opts.detailed:
            for event in turn.events:
                if event.kind == "thinking":
                    lines.append("#### 模型详细过程 (Thinking)")
                    lines.append("")
                    lines.append(wrap_in_code_block(process_text(event.content)))
                    lines.append("")
                elif event.kind == "tool_calls":
                    lines.append("#### 工具调用记录")
                    lines.append("")
                    lines.append(_format_tool_calls(event.tool_calls))
                    lines.append("")
                elif event.kind == "tool_output":
                    lines.append("#### 工具输出")
                    lines.append("")
                    lines.append(wrap_in_code_block(event.content))
                    lines.append("")
                elif event.kind == "model_response":
                    lines.append("### Antigravity")
                    lines.append("")
                    lines.append(wrap_in_code_block(process_text(event.content)))
                    lines.append("")
        elif turn.model_responses:
            if opts.only_final_response:
                model_text = process_text(turn.model_responses[-1])
            else:
                model_text = "\n\n---\n\n".join(
                    process_text(r) for r in turn.model_responses
                )

            lines.append("### Antigravity")
            lines.append("")
            lines.append(wrap_in_code_block(model_text))
            lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def export_session(
    session: ConversationSession,
    options: ExportOptions | None = None,
) -> tuple[str, int]:
    """Parse and render a session, returning (markdown_text, turn_count)."""
    turns = parse_transcript(session.transcript_path)
    if not turns:
        raise ValueError("日志已找到，但未识别到可导出的用户或模型消息。")

    markdown = render_markdown(session, turns, options=options)
    if not markdown.strip():
        raise ValueError("导出结果为空，已停止写入文件。")

    return markdown, len(turns)
