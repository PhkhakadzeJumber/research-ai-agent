"""The coding agent in the research workspace (Figma page 9, W5): code orchestrates, the agent thinks.

agent_turn(sessions, message_id) answers the user's latest message (or a run's output) in the background:
  1. builds the agent's context from the workspace itself: the research (idea, the plan's question, hypotheses,
     method and experiment design, the verdicts, the Skeptic's open challenges, the run's papers as P1, P2, ...),
     the files (tree and the open file) and the recent conversation;
  2. asks the agent for one structured answer (src/ai/schemas/coding_agent.py). If it asks to read files or search
     research/, code does that and asks again (at most MAX_STEPS answers per message);
  3. stores the answer: the reply, and the proposed changes, which are NOT applied.

decide(session, workspace, message, index, action) is the user's Accept, Reject (with a reason the agent sees next
time) or Undo of one proposed change: only Accept writes a file, and the file's previous content is kept for Undo.
research/ is never written. Code never runs on the server: the agent can only suggest a file to run, the user clicks
Run in the browser, and the output comes back as a message.
"""

from __future__ import annotations

import json
import logging
import re
import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select

from src.ai.prompts import system_prompt
from src.ai.schemas.coding_agent import AgentStep
from src.ai.workflows.workspace import RESEARCH_DIR
from src.db.models import Workspace, WorkspaceFile, WorkspaceMessage
from src.db.repositories.llm_calls import record_llm_calls
from src.llm import LlmError, run_structured
from src.timeutil import now

logger = logging.getLogger(__name__)

ROLE = "coding_agent"
MAX_STEPS = 3
"""Answers per message: up to two rounds of reading or searching, then the reply."""
HISTORY = 10
OPEN_FILE_CHARS = 12_000
READ_FILE_CHARS = 15_000
RUN_OUTPUT_CHARS = 4_000
SECTION_CHARS = 3_500
MAX_FILE_BYTES = 200_000
_SEGMENT = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_. -]{0,79}$")


def editable_path(path: str) -> str | None:
    """The path if the agent may write it (the workspace's path rules, never research/), else None."""
    path = path.strip().strip("/").replace("\\", "/")
    parts = path.split("/") if path else []
    if not parts or len(parts) > 6 or any(not _SEGMENT.match(p) or p.endswith((" ", ".")) for p in parts):
        return None
    if parts[0] == RESEARCH_DIR:
        return None
    return path


def _clip(text: str, limit: int) -> str:
    return text if len(text) <= limit else f"{text[:limit]}\n… (cut: {len(text) - limit} more characters)"


def _section(markdown: str, heading: str, limit: int = SECTION_CHARS) -> str:
    """The text under a '## ...' heading that starts with `heading`."""
    match = re.search(rf"^## {re.escape(heading)}[^\n]*\n(.*?)(?=^## |\Z)", markdown, flags=re.S | re.M)
    return _clip(match.group(1).strip(), limit) if match else ""


@dataclass(frozen=True)
class PaperRef:
    label: str
    id: str
    title: str
    year: int | None


def papers_index(files: dict[str, WorkspaceFile]) -> list[PaperRef]:
    """The run's papers as P1, P2, ... (from research/evidence.json, rendered from the database)."""
    evidence = files.get(f"{RESEARCH_DIR}/evidence.json")
    try:
        papers = json.loads(evidence.content).get("papers", []) if evidence else []
    except ValueError:
        papers = []
    return [PaperRef(f"P{n}", str(p["id"]), p.get("title", ""), p.get("year")) for n, p in enumerate(papers, start=1)]


def research_block(files: dict[str, WorkspaceFile], papers: list[PaperRef]) -> str:
    text = lambda path: files[path].content if path in files else ""  # noqa: E731
    plan = text(f"{RESEARCH_DIR}/plan.md")
    skeptic = text(f"{RESEARCH_DIR}/skeptic.md")
    open_challenges = "\n\n".join(c for c in re.split(r"(?=^## Round )", skeptic, flags=re.M) if "· unresolved" in c[:200])
    parts = [
        ("idea", _clip(text(f"{RESEARCH_DIR}/idea.md"), 2_000)),
        ("plan_at_a_glance", _section(plan, "At a glance")),
        ("hypotheses", _section(plan, "10. Hypotheses")),
        ("methodology", _section(plan, "9. Methodology")),
        ("experiment_design", _section(plan, "13. Experiment design")),
        ("datasets", _section(plan, "11. Datasets")),
        ("verdicts", _clip(text(f"{RESEARCH_DIR}/verdict.md"), 2_500)),
        ("open_skeptic_challenges", _clip(open_challenges, 2_500) or "none"),
        ("papers", "\n".join(f"{p.label}: {p.title} ({p.year or 'n.d.'})" for p in papers[:60]) or "none"),
    ]
    return "<research>\n" + "\n".join(f"<{name}>\n{body}\n</{name}>" for name, body in parts if body) + "\n</research>"


def files_block(files: dict[str, WorkspaceFile], open_path: str | None) -> str:
    tree = "\n".join(f"{f.path}{'/' if f.kind == 'folder' else ''}  ({len(f.content)} chars){'  [read-only]' if f.readonly else ''}"
                     for f in sorted(files.values(), key=lambda f: f.path))
    opened = files.get(open_path or "")
    body = f"<tree>\n{tree}\n</tree>"
    if opened is not None and opened.kind == "file":
        body += f'\n<open_file path="{opened.path}">\n{_clip(opened.content, OPEN_FILE_CHARS)}\n</open_file>'
    return f"<files>\n{body}\n</files>"


def conversation_block(messages: list[WorkspaceMessage]) -> str:
    lines = []
    for m in messages[-HISTORY:]:
        c = m.content or {}
        if m.role == "user":
            lines.append(f"USER: {c.get('text', '')}")
        elif m.role == "run":
            lines.append(f"RUN {c.get('path')} ({'ok' if c.get('ok') else 'error'}):\n{_clip(c.get('output', ''), RUN_OUTPUT_CHARS)}")
        elif m.status == "done":
            lines.append(f"YOU: {c.get('reply', '')}")
            for e in c.get("edits", []):
                reason = f" (reason: {e['reason']})" if e.get("reason") else ""
                lines.append(f"  - proposed change to {e['path']}: {e['what']} [{e['status']}{reason}]")
            if c.get("run"):
                lines.append(f"  - suggested running {c['run']}{' (ran)' if c.get('ran') else ''}")
    return "<conversation>\n" + "\n".join(lines) + "\n</conversation>"


def search_research(files: dict[str, WorkspaceFile], phrases: list[str], limit: int = 20) -> str:
    hits = []
    for phrase in phrases:
        needle = phrase.lower()
        for f in files.values():
            if not f.path.startswith(f"{RESEARCH_DIR}/") or f.kind != "file":
                continue
            for n, line in enumerate(f.content.splitlines(), start=1):
                if needle in line.lower():
                    hits.append(f"{f.path}:{n}: {line.strip()[:300]}")
                    if len(hits) >= limit:
                        break
    return "\n".join(hits) or "no matches"


async def _load(session, workspace_id: uuid.UUID):
    files = {f.path: f for f in (await session.execute(
        select(WorkspaceFile).where(WorkspaceFile.workspace_id == workspace_id))).scalars()}
    messages = list((await session.execute(select(WorkspaceMessage).where(
        WorkspaceMessage.workspace_id == workspace_id).order_by(WorkspaceMessage.created_at))).scalars())
    return files, messages


async def agent_turn(sessions, message_id: uuid.UUID, *, model: Any = None, settings: Any = None) -> None:
    """Fills the agent message `message_id` (status thinking) with the agent's answer; failed on an error."""
    async with sessions() as session:
        pending = await session.get(WorkspaceMessage, message_id)
        if pending is None or pending.status != "thinking":
            return
        workspace_id = pending.workspace_id
        files, messages = await _load(session, workspace_id)
        open_path = next((m.content.get("open_path") for m in reversed(messages) if m.role == "user"), None)
        history = [m for m in messages if m.id != message_id]
    papers = papers_index(files)
    labels = {p.label for p in papers}
    system = system_prompt(ROLE)
    base = "\n\n".join([research_block(files, papers), files_block(files, open_path), conversation_block(history)])
    extra, records, reads, searches = "", [], [], []
    try:
        output = None
        for step in range(MAX_STEPS):
            result = await run_structured(ROLE, system=system.text, prompt_version=system.version_id,
                                          user_message=base + extra, output_schema=AgentStep, settings=settings,
                                          model=model)
            records += result.records
            output = result.output
            wants = [p for p in output.read if p in files and p not in reads]
            new_searches = [s for s in output.search if s not in searches]
            if (wants or new_searches) and not output.edits and step < MAX_STEPS - 1:
                for path in wants:
                    reads.append(path)
                    extra += f'\n\n<read path="{path}">\n{_clip(files[path].content, READ_FILE_CHARS)}\n</read>'
                if new_searches:
                    searches += new_searches
                    extra += f"\n\n<search phrases=\"{'; '.join(new_searches)}\">\n{search_research(files, new_searches)}\n</search>"
                continue
            break
        edits, dropped = [], 0
        for e in output.edits:
            path = editable_path(e.path)
            if path is None or len(e.content.encode()) > MAX_FILE_BYTES:
                dropped += 1
                continue
            edits.append({"path": path, "content": e.content, "what": e.what, "why": e.why,
                          "papers": [p for p in e.papers if p in labels], "status": "proposed", "previous": None,
                          "reason": None})
        run = editable_path(output.run) if output.run else None
        content = {"reply": output.reply, "reads": reads, "searches": searches, "edits": edits,
                   "summary": output.summary, "run": run if run and run in files or any(e["path"] == run for e in edits) else None,
                   "ran": False, "dropped": dropped}
        status = "done"
    except LlmError as error:
        logger.warning("coding agent failed for message %s: %s", message_id, error)
        records += list(getattr(error, "records", []) or [])
        content, status = {"reply": "", "error": "The agent couldn't answer this time. Try again, or rephrase."}, "failed"
    async with sessions() as session:
        await record_llm_calls(session, records)
        pending = await session.get(WorkspaceMessage, message_id)
        pending.content, pending.status, pending.updated_at = content, status, now()
        workspace = await session.get(Workspace, workspace_id)
        workspace.updated_at = now()
        await session.commit()


class DecisionError(Exception):
    """A decision that doesn't apply (e.g. Undo of a change that wasn't accepted)."""


async def decide(session, workspace: Workspace, message: WorkspaceMessage, index: int, action: str,
                 reason: str | None = None) -> dict:
    """Accept, Reject or Undo one proposed change of an agent message; returns the change."""
    edits = list((message.content or {}).get("edits", []))
    if not 0 <= index < len(edits):
        raise DecisionError("No such change.")
    edit = dict(edits[index])
    row = (await session.execute(select(WorkspaceFile).where(WorkspaceFile.workspace_id == workspace.id,
                                                             WorkspaceFile.path == edit["path"]))).scalar_one_or_none()
    if action == "accept":
        if edit["status"] != "proposed":
            raise DecisionError("This change was already decided.")
        if row is not None and (row.kind == "folder" or row.readonly):
            raise DecisionError(f"{edit['path']} can't be written.")
        edit["previous"] = row.content if row is not None else None
        if row is None:
            session.add(WorkspaceFile(workspace_id=workspace.id, path=edit["path"], kind="file", content=edit["content"]))
        else:
            row.content, row.updated_at = edit["content"], now()
        edit["status"] = "accepted"
    elif action == "reject":
        if edit["status"] != "proposed":
            raise DecisionError("This change was already decided.")
        edit["status"], edit["reason"] = "rejected", (reason or "").strip()[:300] or None
    elif action == "undo":
        if edit["status"] != "accepted":
            raise DecisionError("Only an accepted change can be undone.")
        if edit["previous"] is None:
            if row is not None:
                await session.delete(row)
        elif row is None:
            session.add(WorkspaceFile(workspace_id=workspace.id, path=edit["path"], kind="file", content=edit["previous"]))
        else:
            row.content, row.updated_at = edit["previous"], now()
        edit["status"] = "undone"
    else:
        raise DecisionError("Unknown action.")
    edits[index] = edit
    message.content = {**message.content, "edits": edits}
    message.updated_at = now()
    workspace.updated_at = now()
    await session.flush()
    return edit
