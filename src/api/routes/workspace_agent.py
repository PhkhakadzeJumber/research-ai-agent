"""The research workspace's coding agent (Figma page 9, W5; src/ai/workflows/coding_agent.py).

GET  /workspaces/{id}/agent              the conversation, the run's papers (P1, P2, ...) and today's count
POST /workspaces/{id}/agent/messages     ask the agent (it answers in the background: an agent message "thinking")
POST /workspaces/{id}/agent/run          the output of a file the agent suggested and the user ran in the browser
POST /workspaces/{id}/agent/decide       Accept, Reject (with a reason) or Undo one proposed change

Pro only, like the workspace; at most AGENT_DAILY_LIMIT agent answers per user and day (the costs stay small and are
logged with every call). The page checks the conversation again while an answer is "thinking".
"""

from __future__ import annotations

import uuid
from datetime import timedelta

from fastapi import APIRouter
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.ai.workflows.coding_agent import DecisionError, agent_turn, decide, papers_index
from src.api import billing
from src.api.auth import CurrentUser
from src.api.deps import RunsDep, SessionDep
from src.api.errors import ApiError, not_found
from src.api.routes.workspaces import _owned
from src.api.runs import Runs
from src.api.schemas.common import ERRORS
from src.api.schemas.workspaces import (
    AgentConversation,
    AgentDecisionIn,
    AgentMessageIn,
    AgentMessageOut,
    AgentPaper,
    AgentRunIn,
)
from src.db.models import User, Workspace, WorkspaceFile, WorkspaceMessage
from src.timeutil import now

router = APIRouter(tags=["workspace agent"])

AGENT_DAILY_LIMIT = 30
RUN_OUTPUT_CHARS = 8_000


def _out(m: WorkspaceMessage) -> AgentMessageOut:
    c = m.content or {}
    return AgentMessageOut(
        id=m.id, role=m.role, status=m.status, created_at=m.created_at, text=c.get("text"), reply=c.get("reply"),
        reads=c.get("reads", []), searches=c.get("searches", []),
        edits=[{k: e.get(k) for k in ("path", "content", "what", "why", "papers", "status", "reason")} for e in c.get("edits", [])],
        summary=c.get("summary"), run=c.get("run"), ran=bool(c.get("ran")), path=c.get("path"), ok=c.get("ok"),
        output=c.get("output"), error=c.get("error"), dropped=c.get("dropped", 0))


async def _used_today(session: AsyncSession, user: User) -> int:
    start = now().replace(hour=0, minute=0, second=0, microsecond=0)
    return (await session.execute(select(func.count()).select_from(WorkspaceMessage).join(
        Workspace, Workspace.id == WorkspaceMessage.workspace_id).where(
        Workspace.user_id == user.id, WorkspaceMessage.role == "agent",
        WorkspaceMessage.created_at >= start, WorkspaceMessage.created_at < start + timedelta(days=1)))).scalar_one()


async def _conversation(session: AsyncSession, workspace: Workspace, user: User) -> AgentConversation:
    messages = list((await session.execute(select(WorkspaceMessage).where(
        WorkspaceMessage.workspace_id == workspace.id).order_by(WorkspaceMessage.created_at))).scalars())
    files = {f.path: f for f in (await session.execute(
        select(WorkspaceFile).where(WorkspaceFile.workspace_id == workspace.id))).scalars()}
    return AgentConversation(messages=[_out(m) for m in messages],
                             papers=[AgentPaper(label=p.label, id=p.id, title=p.title, year=p.year) for p in papers_index(files)],
                             used_today=await _used_today(session, user), per_day=AGENT_DAILY_LIMIT)


async def _allowed(session: AsyncSession, workspace: Workspace, user: User) -> None:
    if not billing.is_pro(user):
        raise ApiError(403, "pro_only", "The coding agent is part of Pro.")
    if await _used_today(session, user) >= AGENT_DAILY_LIMIT:
        raise ApiError(429, "agent_limit", f"The agent answers up to {AGENT_DAILY_LIMIT} messages a day. Try again tomorrow.")
    thinking = (await session.execute(select(WorkspaceMessage.id).where(
        WorkspaceMessage.workspace_id == workspace.id, WorkspaceMessage.status == "thinking").limit(1))).first()
    if thinking:
        raise ApiError(409, "agent_busy", "The agent is still answering the last message.")


async def _ask(session: AsyncSession, runs: Runs, workspace: Workspace) -> None:
    """Adds the agent's "thinking" message, saves, and lets the agent answer in the background."""
    pending = WorkspaceMessage(workspace_id=workspace.id, role="agent", status="thinking", content={})
    session.add(pending)
    workspace.updated_at = now()
    await session.commit()  # the background work reads with its own session
    models = runs.models
    runs.background(lambda: agent_turn(runs.sessions, pending.id, model=models.agent_model,
                                       settings=models.agent_settings), f"coding agent {pending.id}")


@router.get("/workspaces/{workspace_id}/agent", response_model=AgentConversation, responses=ERRORS)
async def conversation(workspace_id: uuid.UUID, session: SessionDep, user: CurrentUser) -> AgentConversation:
    return await _conversation(session, await _owned(session, workspace_id, user), user)


@router.post("/workspaces/{workspace_id}/agent/messages", status_code=202, response_model=AgentConversation,
             responses=ERRORS)
async def send(workspace_id: uuid.UUID, body: AgentMessageIn, session: SessionDep, user: CurrentUser,
               runs: RunsDep) -> AgentConversation:
    workspace = await _owned(session, workspace_id, user)
    await _allowed(session, workspace, user)
    session.add(WorkspaceMessage(workspace_id=workspace.id, role="user", content={
        "text": body.text.strip(), "open_path": body.open_path}))
    await session.flush()
    await _ask(session, runs, workspace)
    return await _conversation(session, workspace, user)


@router.post("/workspaces/{workspace_id}/agent/run", status_code=202, response_model=AgentConversation,
             responses=ERRORS)
async def run_result(workspace_id: uuid.UUID, body: AgentRunIn, session: SessionDep, user: CurrentUser,
                     runs: RunsDep) -> AgentConversation:
    """The user ran the file the agent suggested: its output goes to the agent, which explains it or proposes a fix."""
    workspace = await _owned(session, workspace_id, user)
    suggested = await session.get(WorkspaceMessage, body.message_id)
    if suggested is None or suggested.workspace_id != workspace.id or suggested.role != "agent":
        raise not_found("Message")
    if suggested.content.get("run") != body.path or suggested.content.get("ran"):
        raise ApiError(409, "not_suggested", "The agent didn't suggest running this file, or it already ran.")
    await _allowed(session, workspace, user)
    suggested.content = {**suggested.content, "ran": True}
    output = body.output if len(body.output) <= RUN_OUTPUT_CHARS else f"{body.output[:RUN_OUTPUT_CHARS]}\n… (cut)"
    session.add(WorkspaceMessage(workspace_id=workspace.id, role="run", content={
        "path": body.path, "ok": body.ok, "output": output}))
    await session.flush()
    await _ask(session, runs, workspace)
    return await _conversation(session, workspace, user)


@router.post("/workspaces/{workspace_id}/agent/decide", response_model=AgentMessageOut, responses=ERRORS)
async def decide_change(workspace_id: uuid.UUID, body: AgentDecisionIn, session: SessionDep,
                        user: CurrentUser) -> AgentMessageOut:
    """Accept writes the proposed file (keeping its previous content for Undo); Reject keeps it unwritten, with the
    reason the agent sees next time; Undo puts the previous content back."""
    workspace = await _owned(session, workspace_id, user)
    message = await session.get(WorkspaceMessage, body.message_id)
    if message is None or message.workspace_id != workspace.id or message.role != "agent":
        raise not_found("Message")
    try:
        await decide(session, workspace, message, body.index, body.action, body.reason)
    except DecisionError as error:
        raise ApiError(409, "cannot_decide", str(error)) from None
    return _out(message)
