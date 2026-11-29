"""Response and request models of the research workspace (Figma page 9; src/api/routes/workspaces.py)."""

from __future__ import annotations

import uuid
from typing import Literal

from pydantic import Field

from src.api.schemas.common import ApiModel, Timestamp


class LastRun(ApiModel):
    path: str
    status: Literal["ok", "error"]
    seconds: float | None
    at: Timestamp


class WorkspaceFileOut(ApiModel):
    path: str
    kind: Literal["file", "folder"]
    content: str
    readonly: bool
    """research/ files: the run's evidence, never edited."""
    updated_at: Timestamp


class WorkspaceSummary(ApiModel):
    id: uuid.UUID
    title: str
    candidate_id: uuid.UUID
    investigation_id: uuid.UUID
    mode: str
    files: int
    last_run: LastRun | None
    updated_at: Timestamp


class WorkspaceOut(WorkspaceSummary):
    package_id: uuid.UUID | None
    entries: list[WorkspaceFileOut]
    """Every file and folder, by path (folders that hold files are implied by their paths)."""


class SaveFile(ApiModel):
    path: str = Field(min_length=1, max_length=200)
    content: str


class PathIn(ApiModel):
    path: str = Field(min_length=1, max_length=200)


class MoveIn(ApiModel):
    from_path: str = Field(min_length=1, max_length=200)
    to_path: str = Field(min_length=1, max_length=200)


class RunIn(ApiModel):
    path: str = Field(min_length=1, max_length=200)
    status: Literal["ok", "error"]
    seconds: float | None = Field(default=None, ge=0, le=3600)


# --- the coding agent (Figma page 9, W5) ------------------------------------------------------------------------------

class AgentEdit(ApiModel):
    path: str
    content: str
    what: str
    why: str
    papers: list[str]
    status: Literal["proposed", "accepted", "rejected", "undone"]
    reason: str | None


class AgentMessageOut(ApiModel):
    id: uuid.UUID
    role: Literal["user", "agent", "run"]
    status: Literal["thinking", "done", "failed"]
    created_at: Timestamp
    text: str | None = None
    """user: what they wrote."""
    reply: str | None = None
    """agent: what it says (papers as [P3])."""
    reads: list[str] = []
    searches: list[str] = []
    edits: list[AgentEdit] = []
    summary: str | None = None
    run: str | None = None
    """agent: a file it suggests running (the user clicks Run)."""
    ran: bool = False
    path: str | None = None
    """run: the file that was run."""
    ok: bool | None = None
    output: str | None = None
    error: str | None = None
    dropped: int = 0
    """agent: changes dropped by code (to research/, or too large)."""


class AgentPaper(ApiModel):
    label: str
    id: str
    title: str
    year: int | None


class AgentConversation(ApiModel):
    messages: list[AgentMessageOut]
    papers: list[AgentPaper]
    """The run's papers the agent cites as [P1], [P2], ... (titles from the database)."""
    used_today: int
    per_day: int


class AgentMessageIn(ApiModel):
    text: str = Field(min_length=1, max_length=2000)
    open_path: str | None = Field(default=None, max_length=200)


class AgentRunIn(ApiModel):
    message_id: uuid.UUID
    path: str = Field(min_length=1, max_length=200)
    ok: bool
    output: str = Field(max_length=20_000)


class AgentDecisionIn(ApiModel):
    message_id: uuid.UUID
    index: int = Field(ge=0, le=10)
    action: Literal["accept", "reject", "undo"]
    reason: str | None = Field(default=None, max_length=300)
