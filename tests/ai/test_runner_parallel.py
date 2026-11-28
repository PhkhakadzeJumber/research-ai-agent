"""Mode 2's candidates evaluated in parallel (item 3a, src/ai/workflows/runner.py evaluate_candidates): at most
`concurrency` at once, results in the candidates' order, nothing new started after one stops short, an error raised
after the others ended, and each task knows its candidate (for the progress lines). No database: the evaluation run
itself is replaced by a fake."""

from __future__ import annotations

import asyncio
import uuid
from dataclasses import dataclass

import pytest

from src.ai.workflows import runner
from src.ai.workflows.runner import RunResult, current_candidate, evaluate_candidates

pytestmark = pytest.mark.anyio


@dataclass
class C:
    id: uuid.UUID
    title: str


def candidates(n):
    return [C(uuid.uuid4(), f"idea {i}") for i in range(1, n + 1)]


@pytest.fixture
def fake_runs(monkeypatch):
    state = {"running": 0, "peak": 0, "seen": [], "ends": {}}

    async def run_evaluation(sessions, evaluation_id, investigation_id, **kwargs):
        state["running"] += 1
        state["peak"] = max(state["peak"], state["running"])
        state["seen"].append(current_candidate.get())
        await asyncio.sleep(0.02)
        state["running"] -= 1
        end = state["ends"].get(evaluation_id, "done")
        if end == "boom":
            raise RuntimeError("the evaluation crashed")
        return RunResult(end, "concluding")

    monkeypatch.setattr(runner, "run_evaluation", run_evaluation)
    return state


async def start(candidate):
    return candidate.id  # the evaluation id is the candidate's, for the fake


async def test_three_at_a_time_in_order_and_each_task_knows_its_candidate(fake_runs):
    cs = candidates(5)
    runs = await evaluate_candidates(None, uuid.uuid4(), cs, start, concurrency=3, search_factory=lambda: None)
    assert fake_runs["peak"] == 3
    assert [r.candidate for r in runs] == cs and all(r.result.ended == "done" for r in runs)
    assert sorted(fake_runs["seen"]) == sorted(c.id for c in cs)
    assert current_candidate.get() is None  # reset after each task


async def test_one_at_a_time_by_default(fake_runs):
    await evaluate_candidates(None, uuid.uuid4(), candidates(3), start, search_factory=lambda: None)
    assert fake_runs["peak"] == 1


async def test_after_a_stop_nothing_new_starts(fake_runs):
    cs = candidates(4)
    fake_runs["ends"][cs[0].id] = "budget"
    runs = await evaluate_candidates(None, uuid.uuid4(), cs, start, concurrency=1, search_factory=lambda: None)
    assert runs[0].result.ended == "budget" and all(r.result is None for r in runs[1:])


async def test_an_error_is_raised_after_the_others_ended(fake_runs):
    cs = candidates(3)
    fake_runs["ends"][cs[1].id] = "boom"
    with pytest.raises(RuntimeError, match="crashed"):
        await evaluate_candidates(None, uuid.uuid4(), cs, start, concurrency=3, search_factory=lambda: None)
    assert fake_runs["running"] == 0  # every evaluation had ended


async def test_a_stop_request_starts_nothing(fake_runs):
    runs = await evaluate_candidates(None, uuid.uuid4(), candidates(2), start, concurrency=2,
                                     search_factory=lambda: None, should_stop=lambda: True)
    assert all(r.result is None for r in runs) and fake_runs["peak"] == 0
