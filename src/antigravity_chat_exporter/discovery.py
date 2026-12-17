"""Discover local Antigravity conversation logs and metadata."""

from __future__ import annotations

import json
import os
import re
import sqlite3
from dataclasses import dataclass
from datetime import datetime
from functools import cached_property
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

from .models import ConversationSession, ConversationSummary

DEFAULT_DATA_SUBDIRS = (
    "antigravity",
    "antigravity-ide",
    "antigravity-cli",
)

TEXT_PROPERTY_CANDIDATES = (
    "content",
    "text",
    "message",
    "user_input",
    "response",
    "prompt",
    "output",
    "model_response",
)

_RE_ADDITIONAL_METADATA = re.compile(
    r"<ADDITIONAL_METADATA>.*?</ADDITIONAL_METADATA>", re.DOTALL
)
_RE_USER_SETTINGS_CHANGE = re.compile(
    r"<USER_SETTINGS_CHANGE>.*?</USER_SETTINGS_CHANGE>", re.DOTALL
)
_RE_USER_REQUEST_TAG = re.compile(r"</?USER_REQUEST>")
_RE_USER_TYPE = re.compile(r"USER_INPUT|USER_MESSAGE", re.IGNORECASE)
_RE_USER_SOURCE = re.compile(r"USER|USER_EXPLICIT", re.IGNORECASE)


def get_text_value(value: Any) -> str | None:
    """Extract a non-empty string from a value or nested dict."""
    if isinstance(value, str):
        stripped = value.strip()
        return stripped if stripped else None

    if isinstance(value, dict):
        for key in ("text", "content"):
            if key in value:
                result = get_text_value(value[key])
                if result:
                    return result

    return None


def get_entry_text(entry: dict[str, Any]) -> str | None:
    """Extract primary text content from a transcript JSONL entry."""
    for prop in TEXT_PROPERTY_CANDIDATES:
        if prop in entry:
            text = get_text_value(entry[prop])
            if text:
                return text
    return None


def clean_user_text(text: str) -> str:
    """Remove internal Antigravity metadata wrapper tags from user text."""
    cleaned = _RE_ADDITIONAL_METADATA.sub("", text)
    cleaned = _RE_USER_SETTINGS_CHANGE.sub("", cleaned)
    cleaned = _RE_USER_REQUEST_TAG.sub("", cleaned)
    return cleaned.strip()


def get_plain_text(text: str | None, max_length: int | None = 90) -> str:
    """Normalize text into a single line, with optional truncation."""
    if not text or not text.strip():
        return ""

    cleaned = clean_user_text(text)
    cleaned = re.sub(r"\r\n|\r|\n", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()

    if max_length is not None and len(cleaned) > max_length:
        return cleaned[:max_length] + "..."
    return cleaned


def is_user_entry(entry: dict[str, Any]) -> bool:
    """Return True if a transcript entry represents a user message."""
    entry_type = str(entry.get("type") or "")
    source = str(entry.get("source") or "")
    return bool(
        _RE_USER_TYPE.search(entry_type) or _RE_USER_SOURCE.search(source)
    )


def workspace_uri_to_path(workspace_uri: str | None) -> str:
    """Convert a file:// workspace URI into a local filesystem path."""
    if not workspace_uri or not workspace_uri.strip():
        return ""

    uri = workspace_uri.strip()
    if not uri.startswith("file://"):
        return unquote(uri)

    try:
        parsed = urlparse(uri)
        decoded_path = unquote(parsed.path)
        if parsed.netloc and parsed.netloc not in ("", "localhost"):
            decoded_path = f"//{parsed.netloc}{decoded_path}"

        # Windows drive letter encoded as /C:/Users/...
        if re.match(r"^/[A-Za-z]:/", decoded_path):
            win_path = decoded_path[1:]
            if os.name == "nt":
                return win_path.replace("/", "\\")
            return win_path

        return decoded_path
    except Exception:
        return uri


def get_first_user_message(transcript_path: Path) -> str:
    """Scan a transcript JSONL file and return a plain-text preview of the first user message."""
    try:
        with transcript_path.open("r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if not line.strip():
                    continue
                try:
                    entry = json.loads(line)
                except json.JSONDecodeError:
                    continue

                if not isinstance(entry, dict) or not is_user_entry(entry):
                    continue

                text = get_entry_text(entry)
                if text:
                    return get_plain_text(text)
    except OSError:
        return ""

    return ""


def load_summary_index(data_root: Path) -> dict[str, ConversationSummary]:
    """Read conversation_summaries.db in read-only mode."""
    index: dict[str, ConversationSummary] = {}
    db_path = data_root / "conversation_summaries.db"
    if not db_path.is_file():
        return index

    uri_path = db_path.resolve().as_uri()
    conn: sqlite3.Connection | None = None
    try:
        conn = sqlite3.connect(f"{uri_path}?mode=ro", uri=True, timeout=5.0)
        cursor = conn.cursor()
        rows = cursor.execute(
            """
            SELECT
                conversation_id,
                title,
                preview,
                workspace_uris,
                project_id
            FROM conversation_summaries
            """
        ).fetchall()

        for row in rows:
            conv_id = str(row[0] or "").strip()
            if not conv_id:
                continue

            title = str(row[1] or "")
            preview = str(row[2] or "")
            workspace_uris_raw = str(row[3] or "")
            project_id = str(row[4] or "")

            workspace_path = ""
            if workspace_uris_raw.strip():
                try:
                    uris = json.loads(workspace_uris_raw)
                    if isinstance(uris, list) and uris:
                        workspace_path = workspace_uri_to_path(str(uris[0]))
                    elif isinstance(uris, str):
                        workspace_path = workspace_uri_to_path(uris)
                except json.JSONDecodeError:
                    workspace_path = ""

            index[conv_id] = ConversationSummary(
                conversation_id=conv_id,
                title=title,
                preview=preview,
                workspace_path=workspace_path,
                project_id=project_id,
            )
    except sqlite3.Error:
        return index
    finally:
        if conn is not None:
            conn.close()

    return index


def get_default_data_roots(home: Path | None = None) -> list[Path]:
    """Return existing default Antigravity data directories under ~/.gemini."""
    base_home = home if home is not None else Path.home()
    gemini_dir = base_home / ".gemini"
    return [
        gemini_dir / subdir
        for subdir in DEFAULT_DATA_SUBDIRS
        if (gemini_dir / subdir).is_dir()
    ]


def _extract_workspace_name(workspace_path: str) -> str:
    if not workspace_path:
        return "未关联工作区"
    normalized = workspace_path.rstrip("/\\")
    if not normalized:
        return workspace_path
    # Handle both POSIX and Windows separators gracefully on Linux
    name = re.split(r"[/\\]", normalized)[-1]
    return name or "未关联工作区"


@dataclass
class SessionLog:
    conversation_id: str
    transcript_path: Path
    last_modified: datetime
    source: str
    summary: ConversationSummary | None

    @cached_property
    def session(self) -> ConversationSession:
        first_user_message = get_first_user_message(self.transcript_path)
        title = self.summary.title.strip() if self.summary else ""
        preview = self.summary.preview.strip() if self.summary else ""
        workspace_path = self.summary.workspace_path if self.summary else ""
        return ConversationSession(
            conversation_id=self.conversation_id,
            transcript_path=self.transcript_path,
            title=get_plain_text(title or preview or first_user_message, max_length=None)
            or "未命名对话",
            first_user_message=first_user_message,
            workspace_name=_extract_workspace_name(workspace_path),
            workspace_path=workspace_path,
            last_modified=self.last_modified,
            source=self.source,
        )


def find_session_logs(
    data_roots: list[Path] | None = None,
    prefer_full_transcript: bool = True,
) -> list[SessionLog]:
    """Index transcript paths and metadata without reading transcript contents."""
    roots = data_roots if data_roots is not None else get_default_data_roots()
    logs: list[SessionLog] = []

    for data_root in roots:
        if not data_root.is_dir():
            continue

        brain_root = data_root / "brain"
        if not brain_root.is_dir():
            continue

        summary_index = load_summary_index(data_root)

        try:
            session_dirs = [p for p in brain_root.iterdir() if p.is_dir()]
        except OSError:
            continue

        for session_dir in session_dirs:
            logs_dir = session_dir / ".system_generated" / "logs"
            full_log = logs_dir / "transcript_full.jsonl"
            compact_log = logs_dir / "transcript.jsonl"

            candidates = (
                (full_log, compact_log)
                if prefer_full_transcript
                else (compact_log, full_log)
            )
            transcript = next((p for p in candidates if p.is_file()), None)
            if transcript is None:
                continue

            conv_id = session_dir.name
            try:
                mtime = datetime.fromtimestamp(transcript.stat().st_mtime)
            except OSError:
                mtime = datetime.min

            logs.append(
                SessionLog(
                    conversation_id=conv_id,
                    transcript_path=transcript,
                    last_modified=mtime,
                    source=data_root.name,
                    summary=summary_index.get(conv_id),
                )
            )

    logs.sort(key=lambda log: log.last_modified, reverse=True)
    return logs


def discover_sessions(
    data_roots: list[Path] | None = None,
    prefer_full_transcript: bool = True,
) -> list[ConversationSession]:
    """Discover and read session details, sorted newest-first."""
    return [log.session for log in find_session_logs(data_roots, prefer_full_transcript)]
