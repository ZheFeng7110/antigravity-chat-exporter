"""Scrollable terminal session list."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import TextIO

from prompt_toolkit.application import Application
from prompt_toolkit.buffer import Buffer
from prompt_toolkit.filters import Condition
from prompt_toolkit.key_binding import KeyBindings
from prompt_toolkit.layout import Layout
from prompt_toolkit.layout.containers import ConditionalContainer, HSplit, Window
from prompt_toolkit.layout.controls import BufferControl, FormattedTextControl
from prompt_toolkit.layout.processors import BeforeInput
from prompt_toolkit.output import create_output
from prompt_toolkit.styles import Style
from prompt_toolkit.utils import get_cwidth

from .discovery import SessionLog
from .models import ConversationSession

_BATCH_SIZE = 10
_HELP = "↑/↓ 滚动  PgUp/PgDn 翻半屏  : 选择会话  q 退出"
_LIST_STYLE = Style.from_dict(
    {"header": "ansicyan", "title": "bold", "detail": "ansibrightblack"}
)


def session_lines(
    index: int, session: ConversationSession
) -> Iterator[tuple[str, str]]:
    """Format one session in the shared CLI list style."""
    date = session.last_modified.strftime("%Y-%m-%d %H:%M")
    yield "", ""
    yield "header", f"[{index}] {date}  [{session.workspace_name}]"
    yield "title", f"    {session.title}"
    if session.workspace_path:
        yield "detail", f"    工作区：{session.workspace_path}"
    if session.first_user_message and session.first_user_message != session.title:
        yield "detail", f"    首句：{session.first_user_message}"
    yield "detail", f"    来源：{session.source}，ID：{session.conversation_id[:8]}..."


def _wrap_line(text: str, width: int) -> Iterator[str]:
    """Wrap a list line at terminal column boundaries."""
    start = 0
    columns = 0
    for index, char in enumerate(text):
        char_width = get_cwidth(char)
        if columns and columns + char_width > width:
            yield text[start:index]
            start = index
            columns = 0
        columns += char_width
    yield text[start:]


def select_session(
    logs: list[SessionLog],
    resolve: Callable[[str], ConversationSession],
    *,
    stream: TextIO,
) -> ConversationSession | None:
    """Browse sessions, loading transcript previews in batches as needed."""
    lines = [("class:header", "可导出的最近会话：")]
    rows: list[tuple[str, str]] = []
    loaded = 0
    width = 0
    top = 0
    error = ""
    output = create_output(stdout=stream)
    buffer = Buffer()
    entry = BufferControl(buffer=buffer, input_processors=[BeforeInput(": ")])
    bindings = KeyBindings()

    @Condition
    def selecting() -> bool:
        return app.layout.has_focus(entry)

    def append_rows(new_lines: list[tuple[str, str]]) -> None:
        for style, line in new_lines:
            rows.extend((style, row) for row in _wrap_line(line, width))

    def update_width() -> None:
        nonlocal width
        columns = max(1, output.get_size().columns)
        if columns != width:
            width = columns
            rows.clear()
            append_rows(lines)

    def load_batch() -> None:
        nonlocal loaded
        end = min(loaded + _BATCH_SIZE, len(logs))
        new_lines: list[tuple[str, str]] = []
        for index in range(loaded, end):
            for style, line in session_lines(index + 1, logs[index].session):
                safe_line = "".join(char if char.isprintable() else " " for char in line)
                new_lines.append((f"class:{style}" if style else "", safe_line))
        lines.extend(new_lines)
        append_rows(new_lines)
        loaded = end

    def page_height() -> int:
        return max(1, output.get_size().rows - 1 - int(selecting()))

    def scroll(delta: int) -> None:
        nonlocal top
        update_width()
        height = page_height()
        # A tall terminal can initially show fewer rows than a half-page jump.
        start = min(top, max(0, len(rows) - height))
        target = min(max(0, start + delta), len(rows))
        while delta > 0 and loaded < len(logs) and target + height > len(rows):
            load_batch()
        top = min(target, max(0, len(rows) - height))

    def visible_rows() -> list[tuple[str, str]]:
        update_width()
        height = page_height()
        start = min(top, max(0, len(rows) - height))
        return [(style, row + "\n") for style, row in rows[start : start + height]]

    listing = FormattedTextControl(
        visible_rows,
        focusable=True,
        show_cursor=False,
    )

    @bindings.add("up", filter=~selecting)
    def up(event) -> None:
        scroll(-1)

    @bindings.add("down", filter=~selecting)
    def down(event) -> None:
        scroll(1)

    @bindings.add("pageup", filter=~selecting)
    def page_up(event) -> None:
        scroll(-max(1, page_height() // 2))

    @bindings.add("pagedown", filter=~selecting)
    def page_down(event) -> None:
        scroll(max(1, page_height() // 2))

    @bindings.add(":", filter=~selecting)
    def start_selection(event) -> None:
        event.app.layout.focus(entry)

    @bindings.add("escape", filter=selecting, eager=True)
    def cancel_selection(event) -> None:
        nonlocal error
        error = ""
        buffer.reset()
        event.app.layout.focus(listing)

    @bindings.add("enter", filter=selecting)
    def confirm_selection(event) -> None:
        nonlocal error
        try:
            session = resolve(buffer.text)
        except ValueError as exc:
            error = str(exc)
        else:
            event.app.exit(result=session)

    @bindings.add("q", filter=~selecting)
    def quit_pager(event) -> None:
        event.app.exit()

    @bindings.add("c-c")
    def interrupt(event) -> None:
        event.app.exit(exception=KeyboardInterrupt())

    def footer() -> str:
        if selecting():
            return error or "输入编号或会话 ID，Enter 确认，Esc 返回"
        return f"{_HELP}  |  已加载 {loaded}/{len(logs)}"

    app: Application[ConversationSession | None] = Application(
        layout=Layout(
            HSplit(
                [
                    Window(listing, wrap_lines=False, always_hide_cursor=True),
                    Window(FormattedTextControl(footer), height=1, style="reverse"),
                    ConditionalContainer(
                        Window(entry, height=1, wrap_lines=False), filter=selecting
                    ),
                ]
            ),
            focused_element=listing,
        ),
        key_bindings=bindings,
        output=output,
        style=_LIST_STYLE,
        full_screen=True,
    )
    update_width()
    load_batch()
    return app.run()
