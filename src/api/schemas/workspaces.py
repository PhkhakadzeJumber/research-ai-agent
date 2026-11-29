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
