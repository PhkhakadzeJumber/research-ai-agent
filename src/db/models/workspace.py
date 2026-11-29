"""The research workspace: a small project started from a research package, edited and run in the browser
(doc 12 §3.12, doc 10; Figma page 9). ER region 5, next to the package it was started from.

A Workspace belongs to one user and one idea (one workspace per user and idea). Its files live in WorkspaceFile rows,
one per path: folders are part of the path ("analysis/explore.py"), and an empty folder is a row of kind "folder".
The `research/` files are written by code from the run's stored data when the workspace is created and are read-only
(`readonly`): they are the evidence the user (and later the coding agent) works from. Code runs in the user's browser
(Pyodide), never on the server; `last_run` only records how the last run went, for the Library list.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import Boolean, CheckConstraint, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy import text as sql_text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from src.db.base import Base, Timestamps, UUIDPrimaryKey

FILE_KINDS = ("file", "folder")


class Workspace(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "workspaces"
    __table_args__ = (UniqueConstraint("user_id", "candidate_id"),)

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    candidate_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("candidates.id", ondelete="CASCADE"))
    package_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("research_packages.id", ondelete="SET NULL"))
    title: Mapped[str] = mapped_column(Text)
    last_run: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default=sql_text("'{}'::jsonb"))
    """{"path", "status": ok | error, "seconds", "at"} of the last run, or {} if never run."""


class WorkspaceFile(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "workspace_files"
    __table_args__ = (
        UniqueConstraint("workspace_id", "path"),
        CheckConstraint("kind IN ('file', 'folder')", name="kind_valid"),
    )

    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), index=True)
    path: Mapped[str] = mapped_column(String(255))
    kind: Mapped[str] = mapped_column(String(8), default="file", server_default="file")
    content: Mapped[str] = mapped_column(Text, default="", server_default="")
    readonly: Mapped[bool] = mapped_column(Boolean, default=False, server_default=sql_text("false"))


class WorkspaceMessage(UUIDPrimaryKey, Timestamps, Base):
    """One message of the workspace's conversation with the coding agent (Figma page 9, W5).

    role "user": {"text", "open_path"}; role "agent": {"reply", "reads", "searches", "edits": [{"path", "content",
    "what", "why", "papers", "status": proposed | accepted | rejected | undone, "previous" (the file before Accept;
    null for a new file), "reason" (why rejected)}], "summary", "run", "ran", "error"}; role "run": {"path", "ok",
    "output"}. An agent message is "thinking" while the agent works in the background, then "done" or "failed".
    """

    __tablename__ = "workspace_messages"
    __table_args__ = (
        CheckConstraint("role IN ('user', 'agent', 'run')", name="role_valid"),
        CheckConstraint("status IN ('thinking', 'done', 'failed')", name="status_valid"),
    )

    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), index=True)
    role: Mapped[str] = mapped_column(String(8))
    status: Mapped[str] = mapped_column(String(12), default="done", server_default="done")
    content: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default=sql_text("'{}'::jsonb"))
