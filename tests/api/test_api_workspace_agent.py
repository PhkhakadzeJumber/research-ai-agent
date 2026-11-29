"""The coding agent in the research workspace (src/ai/workflows/coding_agent.py, src/api/routes/workspace_agent.py;
Figma page 9, W5), with a fake model: it gets the research and the files as context, reads what it asks for, proposes
changes that are NOT applied until the user accepts (Undo puts the file back, research/ is never written), cites
papers only by the run's labels, gets the output of a file the user ran, and stays within the daily limit. No real
AI call."""

from __future__ import annotations

import json

import pytest

from src.api.routes import workspace_agent
from src.config import RoleLlmSettings
from tests.api.test_api_workspaces import started
from tests.fakes import ScriptedLlm, answer

pytestmark = [pytest.mark.anyio, pytest.mark.db]

AGENT_SETTINGS = RoleLlmSettings("coding_agent", "claude-haiku-5-5", "medium", 16000)
NEW_EVALUATE = "import numpy as np\n\n\ndef mae(y_true, y_pred):\n    return float(np.mean(np.abs(np.asarray(y_true) - np.asarray(y_pred))))\n"


def step(**fields):
    return answer(json.dumps({"reply": "ok", **fields}))


def text_of(request) -> str:
    return "".join(part.text or "" for content in request.contents for part in content.parts or [])


def use(runs, *answers) -> ScriptedLlm:
    model = ScriptedLlm.with_answers(*answers)
    runs.models.agent_model, runs.models.agent_settings = model, AGENT_SETTINGS
    return model


async def files_of(client, ws_id):
    return {e["path"]: e["content"] for e in (await client.get(f"/api/v1/workspaces/{ws_id}")).json()["entries"]}


async def test_the_agent_reads_proposes_and_only_accept_writes(client, db_session, runs):
    _, ws = await started(client, db_session)
    base = f"/api/v1/workspaces/{ws['id']}/agent"
    before = await files_of(client, ws["id"])
    model = use(runs,
                step(read=["evaluate.py"], reply="Let me look at evaluate.py first."),
                step(reply="I filled in the metric [P1].", summary="I changed 1 file: evaluate.py.", run="experiment.py",
                     edits=[{"path": "evaluate.py", "content": NEW_EVALUATE, "what": "mae() now returns the mean absolute error",
                             "why": "the plan measures error this way", "papers": ["P1", "P999"]},
                            {"path": "research/plan.md", "content": "rewritten", "what": "x", "why": "y"}]))
    sent = await client.post(f"{base}/messages", json={"text": "Fill in evaluate.py", "open_path": "experiment.py"})
    assert sent.status_code == 202
    assert [(m["role"], m["status"]) for m in sent.json()["messages"]] == [("user", "done"), ("agent", "thinking")]
    busy = await client.post(f"{base}/messages", json={"text": "again"})
    assert (busy.status_code, busy.json()["error"]["code"]) == (409, "agent_busy")

    await runs.drain()
    convo = (await client.get(base)).json()
    agent = convo["messages"][-1]
    assert agent["status"] == "done" and agent["reads"] == ["evaluate.py"] and agent["run"] == "experiment.py"
    assert [e["path"] for e in agent["edits"]] == ["evaluate.py"] and agent["dropped"] == 1  # research/ dropped by code
    labels = {p["label"] for p in convo["papers"]}
    assert set(agent["edits"][0]["papers"]) <= labels and "P999" not in agent["edits"][0]["papers"]
    # the agent saw the research and the open file, then the file it asked for
    first, second = text_of(model.requests[0]), text_of(model.requests[1])
    assert "<research>" in first and "<open_file path=\"experiment.py\">" in first and "USER: Fill in evaluate.py" in first
    assert '<read path="evaluate.py">' in second
    # nothing written until Accept
    assert await files_of(client, ws["id"]) == before

    decide = f"{base}/decide"
    accepted = await client.post(decide, json={"message_id": agent["id"], "index": 0, "action": "accept"})
    assert accepted.status_code == 200 and accepted.json()["edits"][0]["status"] == "accepted"
    assert (await files_of(client, ws["id"]))["evaluate.py"] == NEW_EVALUATE
    again = await client.post(decide, json={"message_id": agent["id"], "index": 0, "action": "accept"})
    assert again.json()["error"]["code"] == "cannot_decide"
    undone = await client.post(decide, json={"message_id": agent["id"], "index": 0, "action": "undo"})
    assert undone.json()["edits"][0]["status"] == "undone"
    assert (await files_of(client, ws["id"]))["evaluate.py"] == before["evaluate.py"]


async def test_a_run_goes_back_to_the_agent_and_rejections_carry_their_reason(client, db_session, runs):
    _, ws = await started(client, db_session)
    base = f"/api/v1/workspaces/{ws['id']}/agent"
    model = use(runs,
                step(reply="Try this.", run="experiment.py",
                     edits=[{"path": "analysis/new.py", "content": "print(1)\n", "what": "a new script", "why": "to explore"}]),
                step(reply="The baseline wins here: the model's MAE is higher."))
    await client.post(f"{base}/messages", json={"text": "Add an exploration script"})
    await runs.drain()
    agent = (await client.get(base)).json()["messages"][-1]
    rejected = await client.post(f"{base}/decide", json={"message_id": agent["id"], "index": 0, "action": "reject",
                                                        "reason": "keep it in experiment.py"})
    assert rejected.json()["edits"][0] == {**agent["edits"][0], "status": "rejected", "reason": "keep it in experiment.py"}
    assert "analysis/new.py" not in await files_of(client, ws["id"])

    ran = await client.post(f"{base}/run", json={"message_id": agent["id"], "path": "experiment.py", "ok": True,
                                                 "output": "baseline MAE: 0.161\nmodel MAE: 0.190"})
    assert ran.status_code == 202 and [m["role"] for m in ran.json()["messages"]][-2:] == ["run", "agent"]
    await runs.drain()
    convo = (await client.get(base)).json()["messages"]
    assert convo[-1]["reply"].startswith("The baseline wins")
    seen = text_of(model.requests[-1])
    assert "RUN experiment.py (ok):\nbaseline MAE: 0.161" in seen and "reason: keep it in experiment.py" in seen
    twice = await client.post(f"{base}/run", json={"message_id": agent["id"], "path": "experiment.py", "ok": True, "output": ""})
    assert twice.json()["error"]["code"] == "not_suggested"


async def test_limits_plan_and_failures(client, db_session, runs, user, monkeypatch):
    from datetime import timedelta

    from src.timeutil import now
    _, ws = await started(client, db_session)
    base = f"/api/v1/workspaces/{ws['id']}/agent"
    use(runs, answer("not json"), answer("still not json"))  # the answer and its repair both fail
    await client.post(f"{base}/messages", json={"text": "hello"})
    await runs.drain()
    failed = (await client.get(base)).json()["messages"][-1]
    assert failed["status"] == "failed" and failed["error"]

    monkeypatch.setattr(workspace_agent, "AGENT_DAILY_LIMIT", 1)
    limited = await client.post(f"{base}/messages", json={"text": "more"})
    assert (limited.status_code, limited.json()["error"]["code"]) == (429, "agent_limit")
    monkeypatch.setattr(workspace_agent, "AGENT_DAILY_LIMIT", 30)
    user.plan_until = now() - timedelta(minutes=1)
    await db_session.flush()
    free = await client.post(f"{base}/messages", json={"text": "more"})
    assert (free.status_code, free.json()["error"]["code"]) == (403, "pro_only")
