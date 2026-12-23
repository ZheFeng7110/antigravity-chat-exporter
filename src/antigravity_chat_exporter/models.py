"""Data models for Antigravity Chat Exporter."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path


@dataclass(slots=True)
class ConversationSummary:
    """Metadata loaded from conversation_summaries.db."""

    conversation_id: str
    title: str = ""
    preview: str = ""
    workspace_path: str = ""
    project_id: str = ""


@dataclass(slots=True)
class ConversationSession:
    """A discovered local Antigravity conversation session."""

    conversation_id: str
    transcript_path: Path
    title: str
    first_user_message: str
    workspace_name: str
    workspace_path: str
    last_modified: datetime
    source: str


@dataclass(slots=True)
class ToolCallRecord:
    """A single tool call made by the model."""

    name: str
    args: dict | str | None = None


@dataclass(slots=True)
class DetailedEvent:
    """A timeline event inside a turn for detailed export mode."""

    kind: str  # "thinking", "tool_calls", "tool_output", "model_response"
    content: str = ""
    tool_calls: list[ToolCallRecord] = field(default_factory=list)


@dataclass(slots=True)
class Turn:
    """One conversational turn starting with user input."""

    user_text: str
    model_responses: list[str] = field(default_factory=list)
    events: list[DetailedEvent] = field(default_factory=list)


@dataclass(slots=True)
class ExportOptions:
    """Options controlling Markdown export."""

    detailed: bool = False
    only_final_response: bool = True
    human_read: bool = False
    strip_file_links: bool = True
