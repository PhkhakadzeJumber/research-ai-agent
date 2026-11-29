"""The research workspace (Figma page 9): a small project started from a research package, edited and run in the
browser. Code never runs on the server; these routes store the files and hand them out.

POST /candidates/{id}/workspace      create it from the latest research package (Pro), or return the existing one
GET  /workspaces                     your workspaces (the Library's Workspaces tab)
GET  /workspaces/{id}                its files and folders
POST /workspaces/{id}/files          create or save a file (research/ is read-only)
POST /workspaces/{id}/folders        create a folder
POST /workspaces/{id}/move           rename or move a file or folder
POST /workspaces/{id}/delete         delete a file or folder (with what's inside)
POST /workspaces/{id}/run            record the last run, for the Library list
GET  /workspaces/{id}/export         download as .zip or as a notebook (.ipynb)

All of them answer "not found" for another user's workspace. POST is used for every change, like the rest of the
API (the cross-site check and CORS allow GET and POST).
"""

from __future__ import annotations

import io
import json
import re
import uuid
import zipfile
from typing import Literal

from fastapi import APIRouter, Response
from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.ai.workflows.workspace import RESEARCH_DIR, workspace_files
from src.api import billing
from src.api.auth import CurrentUser
from src.api.deps import SessionDep
from src.api.errors import ApiError, not_found
from src.api.routes.candidates import get_candidate
from src.api.schemas.common import ERRORS
from src.api.schemas.workspaces import (
    LastRun,
    MoveIn,
    PathIn,
    RunIn,
    SaveFile,
    WorkspaceFileOut,
    WorkspaceOut,
    WorkspaceSummary,
)
from src.db.models import Candidate, Investigation, ResearchPackage, User, Workspace, WorkspaceFile
from src.timeutil import now

router = APIRouter(tags=["workspaces"])

MAX_ENTRIES = 100
MAX_FILE_BYTES = 200_000
MAX_TOTAL_BYTES = 3_000_000
MAX_DEPTH = 6
_SEGMENT = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_. -]{0,79}$")


def clean_path(raw: str) -> str:
    """A workspace path, checked: segments of letters, digits, '_', '-', '.', ' ' (not starting with '.'), at most
    MAX_DEPTH deep; no absolute paths, no '..'."""
    path = raw.strip().strip("/").replace("\\", "/")
    parts = path.split("/") if path else []
    if not parts or len(parts) > MAX_DEPTH or any(not _SEGMENT.match(p) or p.endswith((" ", ".")) for p in parts):
        raise ApiError(422, "bad_path", "Use letters, digits, '-', '_', '.' and spaces, with '/' between folders "
                                        f"(at most {MAX_DEPTH} levels).")
    return "/".join(parts)


def _is_research(path: str) -> bool:
    return path == RESEARCH_DIR or path.startswith(RESEARCH_DIR + "/")


def _not_research(path: str) -> None:
    if _is_research(path):
        raise ApiError(403, "read_only", "research/ holds the run's evidence and can't be changed.")


async def _owned(session: AsyncSession, workspace_id: uuid.UUID, user: User) -> Workspace:
    workspace = await session.get(Workspace, workspace_id)
    if workspace is None or workspace.user_id != user.id:
        raise not_found("Workspace")
    return workspace


async def _entries(session: AsyncSession, workspace_id: uuid.UUID) -> list[WorkspaceFile]:
    return list((await session.execute(select(WorkspaceFile).where(WorkspaceFile.workspace_id == workspace_id)
                                       .order_by(WorkspaceFile.path))).scalars())


def _last_run(workspace: Workspace) -> LastRun | None:
    run = workspace.last_run or {}
    return LastRun(path=run["path"], status=run["status"], seconds=run.get("seconds"), at=run["at"]) if run else None


async def _summary(session: AsyncSession, workspace: Workspace) -> WorkspaceSummary:
    candidate = await session.get(Candidate, workspace.candidate_id)
    investigation = await session.get(Investigation, candidate.investigation_id)
    files = (await session.execute(select(func.count()).select_from(WorkspaceFile).where(
        WorkspaceFile.workspace_id == workspace.id, WorkspaceFile.kind == "file"))).scalar_one()
    return WorkspaceSummary(id=workspace.id, title=workspace.title, candidate_id=candidate.id,
                            investigation_id=investigation.id, mode=investigation.mode, files=files,
                            last_run=_last_run(workspace), updated_at=workspace.updated_at)


def _file_out(row: WorkspaceFile) -> WorkspaceFileOut:
    return WorkspaceFileOut(path=row.path, kind=row.kind, content=row.content, readonly=row.readonly,
                            updated_at=row.updated_at)


async def _out(session: AsyncSession, workspace: Workspace) -> WorkspaceOut:
    summary = await _summary(session, workspace)
    return WorkspaceOut(**summary.model_dump(), package_id=workspace.package_id,
                        entries=[_file_out(r) for r in await _entries(session, workspace.id)])


def _touch(workspace: Workspace) -> None:
    workspace.updated_at = now()


@router.post("/candidates/{candidate_id}/workspace", response_model=WorkspaceOut, responses=ERRORS)
async def create_workspace(candidate_id: uuid.UUID, session: SessionDep, user: CurrentUser) -> WorkspaceOut:
    """Start the research: the workspace for this idea, created from its latest research package (Pro, like the
    package), or the one that already exists."""
    candidate = await get_candidate(session, candidate_id, user)
    existing = (await session.execute(select(Workspace).where(
        Workspace.user_id == user.id, Workspace.candidate_id == candidate.id))).scalar_one_or_none()
    if existing is not None:
        return await _out(session, existing)
    if not billing.is_pro(user):
        raise ApiError(403, "pro_only", "Workspaces are part of Pro. Upgrade to use them.")
    package = (await session.execute(select(ResearchPackage).where(ResearchPackage.candidate_id == candidate.id)
                                     .order_by(ResearchPackage.revision.desc()).limit(1))).scalar_one_or_none()
    if package is None:
        raise ApiError(409, "no_package", "Write the research package first: the workspace is built from it.")
    workspace = Workspace(user_id=user.id, candidate_id=candidate.id, package_id=package.id, title=candidate.title)
    session.add(workspace)
    await session.flush()
    for spec in await workspace_files(session, candidate, package):
        session.add(WorkspaceFile(workspace_id=workspace.id, path=spec.path, kind="file", content=spec.content,
                                  readonly=spec.readonly))
    session.add(WorkspaceFile(workspace_id=workspace.id, path=RESEARCH_DIR, kind="folder", readonly=True))
    await session.flush()
    return await _out(session, workspace)


@router.get("/workspaces", response_model=list[WorkspaceSummary], responses=ERRORS)
async def list_workspaces(session: SessionDep, user: CurrentUser) -> list[WorkspaceSummary]:
    rows = (await session.execute(select(Workspace).where(Workspace.user_id == user.id)
                                  .order_by(Workspace.updated_at.desc()))).scalars()
    return [await _summary(session, w) for w in rows]


@router.get("/workspaces/{workspace_id}", response_model=WorkspaceOut, responses=ERRORS)
async def get_workspace(workspace_id: uuid.UUID, session: SessionDep, user: CurrentUser) -> WorkspaceOut:
    return await _out(session, await _owned(session, workspace_id, user))


async def _check_room(session: AsyncSession, workspace_id: uuid.UUID, path: str, new_bytes: int) -> None:
    entries = await _entries(session, workspace_id)
    others = [e for e in entries if e.path != path]
    if len(others) + 1 > MAX_ENTRIES:
        raise ApiError(413, "too_large", f"A workspace holds at most {MAX_ENTRIES} files and folders.")
    if new_bytes > MAX_FILE_BYTES:
        raise ApiError(413, "too_large", f"A file can be at most {MAX_FILE_BYTES // 1000} KB.")
    if sum(len(e.content.encode()) for e in others) + new_bytes > MAX_TOTAL_BYTES:
        raise ApiError(413, "too_large", f"A workspace can hold at most {MAX_TOTAL_BYTES // 1_000_000} MB.")


@router.post("/workspaces/{workspace_id}/files", response_model=WorkspaceFileOut, responses=ERRORS)
async def save_file(workspace_id: uuid.UUID, body: SaveFile, session: SessionDep, user: CurrentUser) -> WorkspaceFileOut:
    workspace = await _owned(session, workspace_id, user)
    path = clean_path(body.path)
    _not_research(path)
    await _check_room(session, workspace.id, path, len(body.content.encode()))
    row = (await session.execute(select(WorkspaceFile).where(WorkspaceFile.workspace_id == workspace.id,
                                                             WorkspaceFile.path == path))).scalar_one_or_none()
    if row is not None and row.kind == "folder":
        raise ApiError(409, "exists", f"{path} is a folder.")
    if row is None:
        row = WorkspaceFile(workspace_id=workspace.id, path=path, kind="file", content=body.content)
        session.add(row)
    else:
        row.content = body.content
        row.updated_at = now()
    _touch(workspace)
    await session.flush()
    return _file_out(row)


@router.post("/workspaces/{workspace_id}/folders", response_model=WorkspaceFileOut, responses=ERRORS)
async def create_folder(workspace_id: uuid.UUID, body: PathIn, session: SessionDep, user: CurrentUser) -> WorkspaceFileOut:
    workspace = await _owned(session, workspace_id, user)
    path = clean_path(body.path)
    _not_research(path)
    entries = await _entries(session, workspace.id)
    if any(e.path == path or e.path.startswith(path + "/") for e in entries):
        raise ApiError(409, "exists", f"{path} already exists.")
    await _check_room(session, workspace.id, path, 0)
    row = WorkspaceFile(workspace_id=workspace.id, path=path, kind="folder")
    session.add(row)
    _touch(workspace)
    await session.flush()
    return _file_out(row)


@router.post("/workspaces/{workspace_id}/move", response_model=WorkspaceOut, responses=ERRORS)
async def move(workspace_id: uuid.UUID, body: MoveIn, session: SessionDep, user: CurrentUser) -> WorkspaceOut:
    """Renames or moves a file, or a folder with everything in it."""
    workspace = await _owned(session, workspace_id, user)
    source, target = clean_path(body.from_path), clean_path(body.to_path)
    _not_research(source)
    _not_research(target)
    if target == source or target.startswith(source + "/"):
        raise ApiError(422, "bad_path", "A folder can't move into itself.")
    entries = await _entries(session, workspace.id)
    moving = [e for e in entries if e.path == source or e.path.startswith(source + "/")]
    if not moving:
        raise not_found("File or folder")
    if any(e.path == target or e.path.startswith(target + "/") for e in entries):
        raise ApiError(409, "exists", f"{target} already exists.")
    for e in moving:
        new_path = target + e.path[len(source):]
        clean_path(new_path)
        e.path = new_path
        e.updated_at = now()
    _touch(workspace)
    await session.flush()
    return await _out(session, workspace)


@router.post("/workspaces/{workspace_id}/delete", status_code=204, response_class=Response, responses=ERRORS)
async def delete_entry(workspace_id: uuid.UUID, body: PathIn, session: SessionDep, user: CurrentUser) -> Response:
    """Deletes a file, or a folder with everything in it."""
    workspace = await _owned(session, workspace_id, user)
    path = clean_path(body.path)
    _not_research(path)
    removed = await session.execute(delete(WorkspaceFile).where(
        WorkspaceFile.workspace_id == workspace.id,
        or_(WorkspaceFile.path == path, WorkspaceFile.path.startswith(path + "/"))))
    if not removed.rowcount:
        raise not_found("File or folder")
    _touch(workspace)
    await session.flush()
    return Response(status_code=204)


@router.post("/workspaces/{workspace_id}/run", response_model=WorkspaceSummary, responses=ERRORS)
async def record_run(workspace_id: uuid.UUID, body: RunIn, session: SessionDep, user: CurrentUser) -> WorkspaceSummary:
    """How the last run in the browser went, for the Library list (the code itself never reaches the server)."""
    workspace = await _owned(session, workspace_id, user)
    workspace.last_run = {"path": clean_path(body.path), "status": body.status, "seconds": body.seconds,
                          "at": now().isoformat()}
    _touch(workspace)
    await session.flush()
    return await _summary(session, workspace)


def notebook(title: str, files: list[WorkspaceFile]) -> dict:
    """A Jupyter notebook that recreates the project (each file written with %%writefile) and runs experiment.py,
    for Colab or Jupyter."""
    readme = next((f.content for f in files if f.path == "README.md"), f"# {title}")
    cells = [{"cell_type": "markdown", "metadata": {}, "source": readme.splitlines(keepends=True)}]
    folders = sorted({f.path.rsplit("/", 1)[0] for f in files if "/" in f.path})
    if folders:
        cells.append({"cell_type": "code", "metadata": {}, "execution_count": None, "outputs": [],
                      "source": [f"!mkdir -p {' '.join(json.dumps(d) for d in folders)}"]})
    for f in files:
        if f.path != "README.md":
            cells.append({"cell_type": "code", "metadata": {}, "execution_count": None, "outputs": [],
                          "source": [f"%%writefile {f.path}\n", *f.content.splitlines(keepends=True)]})
    if any(f.path == "experiment.py" for f in files):
        cells.append({"cell_type": "code", "metadata": {}, "execution_count": None, "outputs": [],
                      "source": ["%run experiment.py"]})
    return {"cells": cells, "metadata": {"kernelspec": {"name": "python3", "display_name": "Python 3"},
                                         "language_info": {"name": "python"}}, "nbformat": 4, "nbformat_minor": 5}


def _slug(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:60] or "workspace"


@router.get("/workspaces/{workspace_id}/export", response_class=Response, responses=ERRORS)
async def export(workspace_id: uuid.UUID, session: SessionDep, user: CurrentUser,
                 format: Literal["zip", "ipynb"] = "zip") -> Response:
    workspace = await _owned(session, workspace_id, user)
    files = [e for e in await _entries(session, workspace.id) if e.kind == "file"]
    name = _slug(workspace.title)
    if format == "ipynb":
        body = json.dumps(notebook(workspace.title, files), indent=1, ensure_ascii=False)
        return Response(body, media_type="application/x-ipynb+json",
                        headers={"Content-Disposition": f'attachment; filename="{name}.ipynb"'})
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for f in files:
            archive.writestr(f"{name}/{f.path}", f.content)
    return Response(buffer.getvalue(), media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="{name}.zip"'})
