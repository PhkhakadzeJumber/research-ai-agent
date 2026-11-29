"""The research workspace (src/api/routes/workspaces.py, Figma page 9): created from a research package with the
starter project and the read-only research/ evidence; files and folders created, saved, moved and deleted; limits;
another user's workspace never shows; downloads as .zip and notebook. No AI call anywhere."""

from __future__ import annotations

import io
import json
import zipfile

import pytest

from src.ai.workflows.workspace import STARTER_FILES
from src.api.routes import workspaces as routes
from src.db.models import Workspace
from tests.api.test_api_billing import new_user
from tests.api.test_api_investigations import with_package

pytestmark = [pytest.mark.anyio, pytest.mark.db]

RESEARCH = ["research/evidence.json", "research/idea.md", "research/papers.md", "research/plan.md",
            "research/skeptic.md", "research/verdict.md"]


async def started(client, db_session):
    _, candidate_id = await with_package(db_session)
    response = await client.post(f"/api/v1/candidates/{candidate_id}/workspace")
    assert response.status_code == 200, response.text
    return candidate_id, response.json()


def paths(workspace, kind="file"):
    return sorted(e["path"] for e in workspace["entries"] if e["kind"] == kind)


async def test_starting_the_research_builds_the_project_and_the_evidence(client, db_session):
    candidate_id, ws = await started(client, db_session)
    assert paths(ws) == sorted([*STARTER_FILES, *RESEARCH]) and paths(ws, "folder") == ["research"]
    files = {e["path"]: e for e in ws["entries"]}
    assert all(files[p]["readonly"] for p in RESEARCH) and not any(files[p]["readonly"] for p in STARTER_FILES)
    assert ws["files"] == len(STARTER_FILES) + len(RESEARCH) and ws["last_run"] is None and ws["mode"]
    # the starter project is built from the package: the question, the plan's timeline, a runnable experiment
    readme, plan = files["README.md"]["content"], files["research/plan.md"]["content"]
    assert "## Research question" in readme and "RAG for Georgian QA" in readme
    assert "## At a glance" in plan and "## 2. Research problem and background" in plan
    assert "from data import load_synthetic" in files["experiment.py"]["content"]
    compile(files["experiment.py"]["content"], "experiment.py", "exec")  # valid Python
    evidence = json.loads(files["research/evidence.json"]["content"])
    assert evidence["idea"]["title"] and isinstance(evidence["claims"], list)
    # asking again returns the same workspace
    again = (await client.post(f"/api/v1/candidates/{candidate_id}/workspace")).json()
    assert again["id"] == ws["id"]
    assert [w["id"] for w in (await client.get("/api/v1/workspaces")).json()] == [ws["id"]]


async def test_files_and_folders_like_a_normal_project(client, db_session):
    _, ws = await started(client, db_session)
    base = f"/api/v1/workspaces/{ws['id']}"
    assert (await client.post(f"{base}/folders", json={"path": "analysis"})).status_code == 200
    saved = await client.post(f"{base}/files", json={"path": "analysis/explore.py", "content": "print('hi')\n"})
    assert saved.status_code == 200 and saved.json()["content"] == "print('hi')\n"
    resaved = await client.post(f"{base}/files", json={"path": "analysis/explore.py", "content": "print(2)\n"})
    assert resaved.json()["content"] == "print(2)\n"
    moved = (await client.post(f"{base}/move", json={"from_path": "analysis", "to_path": "notebooks/first"})).json()
    assert "notebooks/first/explore.py" in paths(moved) and "notebooks/first" in paths(moved, "folder")
    assert not any(p.startswith("analysis") for p in paths(moved) + paths(moved, "folder"))
    assert (await client.post(f"{base}/delete", json={"path": "notebooks"})).status_code == 204
    after = (await client.get(base)).json()
    assert not any(p.startswith("notebooks") for p in paths(after) + paths(after, "folder"))
    run = (await client.post(f"{base}/run", json={"path": "experiment.py", "status": "ok", "seconds": 3.2})).json()
    assert run["last_run"]["path"] == "experiment.py" and run["last_run"]["status"] == "ok"


async def test_research_is_read_only_and_paths_are_checked(client, db_session):
    _, ws = await started(client, db_session)
    base = f"/api/v1/workspaces/{ws['id']}"
    for call, body in [("files", {"path": "research/plan.md", "content": "x"}), ("delete", {"path": "research"}),
                       ("move", {"from_path": "research/plan.md", "to_path": "plan.md"}),
                       ("move", {"from_path": "README.md", "to_path": "research/readme.md"})]:
        refused = await client.post(f"{base}/{call}", json=body)
        assert (refused.status_code, refused.json()["error"]["code"]) == (403, "read_only"), (call, body)
    for bad in ["../etc/passwd", "a//b.py", ".hidden", "a/b/c/d/e/f/g.py", "what?.py"]:
        refused = await client.post(f"{base}/files", json={"path": bad, "content": ""})
        assert (refused.status_code, refused.json()["error"]["code"]) == (422, "bad_path"), bad
    exists = await client.post(f"{base}/folders", json={"path": "README.md"})
    assert exists.json()["error"]["code"] == "exists"
    missing = await client.post(f"{base}/delete", json={"path": "nothing.py"})
    assert missing.status_code == 404


async def test_limits(client, db_session, monkeypatch):
    _, ws = await started(client, db_session)
    base = f"/api/v1/workspaces/{ws['id']}"
    big = await client.post(f"{base}/files", json={"path": "big.txt", "content": "x" * (routes.MAX_FILE_BYTES + 1)})
    assert (big.status_code, big.json()["error"]["code"]) == (413, "too_large")
    monkeypatch.setattr(routes, "MAX_ENTRIES", len(ws["entries"]))
    full = await client.post(f"{base}/files", json={"path": "one-more.py", "content": ""})
    assert full.json()["error"]["code"] == "too_large"


async def test_downloads(client, db_session):
    _, ws = await started(client, db_session)
    base = f"/api/v1/workspaces/{ws['id']}"
    await client.post(f"{base}/files", json={"path": "analysis/explore.py", "content": "print(1)\n"})
    zipped = await client.get(f"{base}/export?format=zip")
    assert zipped.status_code == 200 and zipped.headers["content-type"] == "application/zip"
    names = zipfile.ZipFile(io.BytesIO(zipped.content)).namelist()
    assert any(n.endswith("/experiment.py") for n in names) and any(n.endswith("/research/plan.md") for n in names)
    assert any(n.endswith("/analysis/explore.py") for n in names)
    nb = (await client.get(f"{base}/export?format=ipynb")).json()
    sources = ["".join(c["source"]) for c in nb["cells"]]
    assert nb["nbformat"] == 4 and sources[0].startswith("# ")  # the README first
    assert any(s.startswith("%%writefile experiment.py") for s in sources) and sources[-1] == "%run experiment.py"
    assert any(s.startswith("!mkdir -p") and "analysis" in s for s in sources)


async def test_another_users_workspace_never_shows(client, db_session):
    _, ws = await started(client, db_session)
    other = await new_user(db_session, "ws-other@example.com")
    row = await db_session.get(Workspace, ws["id"])
    row.user_id = other.id
    await db_session.flush()
    assert (await client.get(f"/api/v1/workspaces/{ws['id']}")).status_code == 404
    assert (await client.post(f"/api/v1/workspaces/{ws['id']}/files", json={"path": "a.py", "content": ""})).status_code == 404
    assert (await client.get("/api/v1/workspaces")).json() == []


async def test_free_accounts_and_ideas_without_a_package(client, db_session, user):
    from datetime import timedelta

    from src.timeutil import now
    _, candidate_id = await with_package(db_session)
    user.plan_until = now() - timedelta(minutes=1)  # Pro ended
    await db_session.flush()
    refused = await client.post(f"/api/v1/candidates/{candidate_id}/workspace")
    assert (refused.status_code, refused.json()["error"]["code"]) == (403, "pro_only")

    # Pro again, but the idea has no research package yet: the workspace is built from one
    from sqlalchemy import delete

    from src.db.models import ResearchPackage
    user.plan_until = now() + timedelta(days=30)
    await db_session.execute(delete(ResearchPackage).where(ResearchPackage.candidate_id == candidate_id))
    await db_session.flush()
    refused = await client.post(f"/api/v1/candidates/{candidate_id}/workspace")
    assert (refused.status_code, refused.json()["error"]["code"]) == (409, "no_package")
