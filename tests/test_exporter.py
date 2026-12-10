"""Tests for Antigravity Chat Exporter."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path

import pytest

from antigravity_chat_exporter.cli import main
from antigravity_chat_exporter.discovery import (
    clean_user_text,
    discover_sessions,
    get_plain_text,
    load_summary_index,
    workspace_uri_to_path,
)
from antigravity_chat_exporter.exporter import (
    export_session,
    parse_transcript,
    wrap_in_code_block,
)
from antigravity_chat_exporter.models import ConversationSession, ExportOptions


def _create_mock_data_root(tmp_path: Path) -> Path:
    data_root = tmp_path / "antigravity-cli"
    conv_id = "abcdef12-3456-7890-abcd-ef1234567890"
    logs_dir = data_root / "brain" / conv_id / ".system_generated" / "logs"
    logs_dir.mkdir(parents=True)

    # Create read-only SQLite summary DB
    db_path = data_root / "conversation_summaries.db"
    conn = sqlite3.connect(db_path)
    conn.execute(
        """
        CREATE TABLE conversation_summaries (
            conversation_id TEXT PRIMARY KEY,
            title TEXT,
            preview TEXT,
            workspace_uris TEXT,
            project_id TEXT
        )
        """
    )
    conn.execute(
        "INSERT INTO conversation_summaries VALUES (?, ?, ?, ?, ?)",
        (
            conv_id,
            "Linux Migration Discussion",
            "Fallback preview",
            json.dumps(["file:///home/tester/my%20project"]),
            "proj-1",
        ),
    )
    conn.commit()
    conn.close()

    entries = [
        {
            "step_index": 0,
            "source": "USER_EXPLICIT",
            "type": "USER_INPUT",
            "content": (
                "<USER_REQUEST>\n请帮我检查 Linux 兼容性\n</USER_REQUEST>\n"
                "<ADDITIONAL_METADATA>ts=123</ADDITIONAL_METADATA>"
            ),
        },
        {
            "step_index": 1,
            "source": "MODEL",
            "type": "PLANNER_RESPONSE",
            "thinking": "Let me inspect the workspace files first.",
            "tool_calls": [
                {
                    "name": "run_command",
                    "args": {"CommandLine": "ls -la"},
                }
            ],
        },
        {
            "step_index": 2,
            "source": "MODEL",
            "type": "GENERIC",
            "content": "Command exited with code 0.\nREADME.md",
        },
        {
            "step_index": 3,
            "source": "MODEL",
            "type": "PLANNER_RESPONSE",
            "content": "中间进度回复。",
        },
        {
            "step_index": 4,
            "source": "MODEL",
            "type": "PLANNER_RESPONSE",
            "thinking": "Everything looks ready.",
            "content": "已完成检查，包含代码块：\n```python\nprint('ok')\n```",
        },
    ]

    transcript = logs_dir / "transcript_full.jsonl"
    transcript.write_text(
        "\n".join(json.dumps(e, ensure_ascii=False) for e in entries) + "\n",
        encoding="utf-8",
    )
    return data_root


def test_workspace_uri_to_path_linux_and_windows() -> None:
    assert (
        workspace_uri_to_path("file:///home/user/my%20repo")
        == "/home/user/my repo"
    )
    win_result = workspace_uri_to_path("file:///C:/Users/Alice/Desktop")
    assert win_result in ("C:/Users/Alice/Desktop", "C:\\Users\\Alice\\Desktop")
    assert workspace_uri_to_path("") == ""


def test_clean_user_text_and_plain_text() -> None:
    raw = (
        "<USER_REQUEST>\n你好\n世界\n</USER_REQUEST>\n"
        "<ADDITIONAL_METADATA>meta</ADDITIONAL_METADATA>\n"
        "<USER_SETTINGS_CHANGE>cfg</USER_SETTINGS_CHANGE>"
    )
    assert clean_user_text(raw) == "你好\n世界"
    assert get_plain_text(raw) == "你好 世界"
    assert get_plain_text("a" * 100, max_length=10) == "aaaaaaaaaa..."


def test_wrap_in_code_block_adjusts_fence_length() -> None:
    block = wrap_in_code_block("hello\n```python\nx = 1\n```")
    assert block.startswith("````\n")
    assert block.endswith("\n````")


def test_load_summary_index_and_discover_sessions(tmp_path: Path) -> None:
    data_root = _create_mock_data_root(tmp_path)
    index = load_summary_index(data_root)
    assert "abcdef12-3456-7890-abcd-ef1234567890" in index

    sessions = discover_sessions(data_roots=[data_root])
    assert len(sessions) == 1
    s = sessions[0]
    assert s.title == "Linux Migration Discussion"
    assert s.workspace_path == "/home/tester/my project"
    assert s.workspace_name == "my project"
    assert s.first_user_message == "请帮我检查 Linux 兼容性"
    assert s.source == "antigravity-cli"


def test_export_concise_and_detailed_modes(tmp_path: Path) -> None:
    data_root = _create_mock_data_root(tmp_path)
    session = discover_sessions(data_roots=[data_root])[0]

    # Concise mode (default: only final response)
    md_concise, count = export_session(
        session, ExportOptions(detailed=False, only_final_response=True)
    )
    assert count == 1
    assert "# Linux Migration Discussion" in md_concise
    assert "> 工作区：/home/tester/my project" in md_concise
    assert "请帮我检查 Linux 兼容性" in md_concise
    assert "已完成检查" in md_concise
    assert "中间进度回复。" not in md_concise
    assert "模型详细过程" not in md_concise

    # Concise mode with all responses
    md_all, _ = export_session(
        session, ExportOptions(detailed=False, only_final_response=False)
    )
    assert "中间进度回复。" in md_all
    assert "---" in md_all
    assert "已完成检查" in md_all

    # Detailed mode
    md_detailed, _ = export_session(
        session, ExportOptions(detailed=True)
    )
    assert "#### 模型详细过程 (Thinking)" in md_detailed
    assert "Let me inspect the workspace files first." in md_detailed
    assert "#### 工具调用记录" in md_detailed
    assert "`run_command`" in md_detailed
    assert "#### 工具输出" in md_detailed
    assert "Command exited with code 0." in md_detailed
    assert "中间进度回复。" in md_detailed
    assert "已完成检查" in md_detailed


def test_cli_list_and_non_interactive_export(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    data_root = _create_mock_data_root(tmp_path)
    out_file = tmp_path / "out.md"

    rc = main(["--data-dir", str(data_root), "--list"])
    assert rc == 0
    captured = capsys.readouterr()
    assert "Linux Migration Discussion" in captured.out
    assert "abcdef12..." in captured.out

    rc = main(
        [
            "--data-dir",
            str(data_root),
            "--session",
            "abcdef12",
            "--detailed",
            "--output",
            str(out_file),
            "--no-clipboard",
        ]
    )
    assert rc == 0
    assert out_file.is_file()
    content = out_file.read_text(encoding="utf-8")
    assert "#### 工具调用记录" in content

    # Output to stdout with -o -
    rc = main(
        [
            "--data-dir",
            str(data_root),
            "--session",
            "1",
            "--output",
            "-",
            "--no-clipboard",
        ]
    )
    assert rc == 0
    captured = capsys.readouterr()
    assert "# Linux Migration Discussion" in captured.out


def test_parse_empty_transcript_raises(tmp_path: Path) -> None:
    empty_file = tmp_path / "transcript.jsonl"
    empty_file.write_text("\n", encoding="utf-8")
    session = ConversationSession(
        conversation_id="12345678",
        transcript_path=empty_file,
        title="Empty",
        first_user_message="",
        workspace_name="未关联工作区",
        workspace_path="",
        last_modified=datetime.now(),
        source="antigravity-cli",
    )
    assert parse_transcript(empty_file) == []
    with pytest.raises(ValueError, match="未识别到可导出"):
        export_session(session)
