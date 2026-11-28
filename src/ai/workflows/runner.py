"""Running one evaluation through its steps (doc 05 §11.4), for both workflows.

run_evaluation(sessions, evaluation_id) picks the evaluation up wherever it stands and runs
step after step (planning_queries -> retrieving -> screening -> reading -> assessing_novelty
-> skeptic_review <-> revising_novelty -> assessing_value_feasibility -> concluding) until it
ends, fails, the investigation's budget is used up, or Anthropic refuses the account (usage limit, credit,
key): then it stops at that step, unchanged, so it resumes once access is back. Before every paid step the cost cap
is checked (doc 05 §6), so a run stops cleanly and can be resumed later.

It prints nothing. A `report(step, phase, outcome)` callback is told when each step starts
(phase "start", outcome None) and ends (phase "done", with that step's outcome), so Mode 1's
command shows the whole story and Mode 2's shows one line per step.

Models and settings per role are passed in an EvaluationModels (tests pass fakes); empty
fields mean the configured models.
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Awaitable, Callable, Sequence
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any

from src.ai.workflows.budget import budget_left
from src.ai.workflows.concluding import conclude_step
from src.ai.workflows.evaluation import (
    Sessions,
    novelty_step,
    plan_step,
    read_step,
    retrieve_step,
    screen_step,
)
from src.ai.workflows.skeptic_round import revision_step, skeptic_round_step
from src.ai.workflows.states import EvaluationStep
from src.ai.workflows.value_feasibility import value_step
from src.db.models import Evaluation, Investigation
from src.db.repositories.cache import DbResponseCache
from src.llm import LlmAccountError
from src.retrieval.search import LiteratureSearch

PAID_STEPS = {EvaluationStep.PLANNING_QUERIES, EvaluationStep.SCREENING, EvaluationStep.READING,
              EvaluationStep.ASSESSING_NOVELTY, EvaluationStep.SKEPTIC_REVIEW, EvaluationStep.REVISING_NOVELTY,
              EvaluationStep.ASSESSING_VALUE_FEASIBILITY}

Report = Callable[[str, str, Any], Awaitable[None]]
ShouldStop = Callable[[], bool]

CANDIDATE_CONCURRENCY = 3
"""Mode 2's light and full evaluations run this many candidates at once (item 3a) when the configured models are
used; tests with scripted fake models run them one at a time (scripted answers come in a fixed order)."""

current_candidate: ContextVar[uuid.UUID | None] = ContextVar("current_candidate", default=None)
"""The candidate whose evaluation the current task runs (set per parallel task), so progress lines name it."""


class SharedSearch:
    """One search for several evaluations at once: every source keeps one rate limiter (arXiv's 3 s between requests
    holds across the parallel candidates), and it is closed once, by its owner, not after each step."""

    def __init__(self, search: Any) -> None:
        self.search = search

    def __call__(self) -> SharedSearch:
        return self

    async def __aenter__(self) -> Any:
        return self.search

    async def __aexit__(self, *exc_info: object) -> None:
        return None
"""Asked before every step: True stops the run there, unchanged, so it can be resumed (the API's Stop, step 9b)."""


@dataclass
class EvaluationModels:
    """Settings and models per role; None means the configured one."""

    max_read: int | None = None
    settings: Any = None  # the Idea Analyst (query plan)
    model: Any = None
    screen_settings: Any = None
    screen_model: Any = None
    read_settings: Any = None
    read_model: Any = None
    novelty_settings: Any = None
    novelty_model: Any = None
    skeptic_settings: Any = None
    skeptic_model: Any = None
    value_settings: Any = None
    value_model: Any = None


@dataclass(frozen=True)
class RunResult:
    ended: str
    """done / partial (the evaluation ended), failed, retrieval_failed, budget (stopped before a paid step), or
    account_refused (Anthropic refused the account: the step was left as it was, to resume later), or stopped
    (should_stop asked for it before the step began; resumable the same way)."""
    step: str
    """The step it ended or stopped at."""


async def _no_report(step: str, phase: str, outcome: Any) -> None:
    return None


async def run_evaluation(
    sessions: Sessions,
    evaluation_id: uuid.UUID,
    investigation_id: uuid.UUID,
    *,
    models: EvaluationModels | None = None,
    search_factory=None,
    report: Report | None = None,
    should_stop: ShouldStop | None = None,
) -> RunResult:
    models = models or EvaluationModels()
    report = report or _no_report
    factory = search_factory or (lambda: LiteratureSearch.from_settings(cache=DbResponseCache(sessions)))
    while True:
        async with sessions() as session:
            evaluation = await session.get(Evaluation, evaluation_id)
            await session.refresh(evaluation)
            step, status = evaluation.step, evaluation.status
        if status == "failed":
            return RunResult("failed", step)
        if status != "running":
            return RunResult(status, step)
        if should_stop is not None and should_stop():
            return RunResult("stopped", step)
        if step in PAID_STEPS:
            async with sessions() as session:
                if not budget_left(await session.get(Investigation, investigation_id)):
                    return RunResult("budget", step)

        await report(step, "start", None)
        try:
            outcome = await _run_step(sessions, evaluation_id, step, models, factory)
        except LlmAccountError:
            return RunResult("account_refused", step)
        await report(step, "done", outcome)
        if step == EvaluationStep.RETRIEVING and outcome.failed:
            return RunResult("retrieval_failed", step)


async def _run_step(sessions: Sessions, evaluation_id: uuid.UUID, step: str, models: EvaluationModels, factory):
    """Runs one step and returns its outcome (for the report callback)."""
    if step == EvaluationStep.PLANNING_QUERIES:
        outcome = await plan_step(sessions, evaluation_id, settings=models.settings, model=models.model)
    elif step == EvaluationStep.RETRIEVING:
        async with factory() as search:
            outcome = await retrieve_step(sessions, evaluation_id, search)
    elif step == EvaluationStep.SCREENING:
        outcome = await screen_step(sessions, evaluation_id, max_read=models.max_read,
                                    settings=models.screen_settings, model=models.screen_model)
    elif step == EvaluationStep.READING:
        outcome = await read_step(sessions, evaluation_id, settings=models.read_settings, model=models.read_model)
    elif step == EvaluationStep.ASSESSING_NOVELTY:
        outcome = await novelty_step(sessions, evaluation_id, settings=models.novelty_settings,
                                     model=models.novelty_model)
    elif step == EvaluationStep.SKEPTIC_REVIEW:
        async with factory() as search:
            outcome = await skeptic_round_step(
                sessions, evaluation_id, search, settings=models.skeptic_settings, model=models.skeptic_model,
                screen_settings=models.screen_settings, screen_model=models.screen_model,
                read_settings=models.read_settings, read_model=models.read_model)
    elif step == EvaluationStep.REVISING_NOVELTY:
        outcome = await revision_step(sessions, evaluation_id, settings=models.novelty_settings,
                                      model=models.novelty_model)
    elif step == EvaluationStep.ASSESSING_VALUE_FEASIBILITY:
        outcome = await value_step(sessions, evaluation_id, settings=models.value_settings,
                                   model=models.value_model)
    elif step == EvaluationStep.CONCLUDING:
        outcome = await conclude_step(sessions, evaluation_id)
    else:
        raise ValueError(f"Evaluation {evaluation_id} is at {step}, which the runner can't run.")
    return outcome


@dataclass
class CandidateRun:
    candidate: Any
    evaluation_id: uuid.UUID | None = None
    result: RunResult | None = None
    """None: not started (another candidate had stopped, or the run was asked to stop)."""


async def evaluate_candidates(
    sessions: Sessions,
    investigation_id: uuid.UUID,
    candidates: Sequence[Any],
    start: Callable[[Any], Awaitable[uuid.UUID]],
    *,
    concurrency: int = 1,
    models: EvaluationModels | None = None,
    search_factory=None,
    report: Report | None = None,
    on_candidate: Callable[[Any, int, int], Awaitable[None]] | None = None,
    should_stop: ShouldStop | None = None,
) -> list[CandidateRun]:
    """Runs the candidates' evaluations, `concurrency` at a time (item 3a), and returns them in the given order.

    `start(candidate)` gives the evaluation to run (a new one or the one to resume). Once one stops short (budget,
    failure, a stop request), the candidates not started yet are left for the next run; the ones already running
    finish their current work. With the configured searches, all candidates share one search (one rate limiter per
    source). An exception from one evaluation is raised after the others have ended."""
    shared = None
    factory = search_factory
    if factory is None:
        shared = LiteratureSearch.from_settings(cache=DbResponseCache(sessions))
        factory = SharedSearch(shared)
    limiter = asyncio.Semaphore(max(1, concurrency))
    halted = False

    async def one(number: int, candidate: Any) -> CandidateRun:
        nonlocal halted
        async with limiter:
            if halted or (should_stop is not None and should_stop()):
                return CandidateRun(candidate)
            token = current_candidate.set(candidate.id)
            try:
                if on_candidate is not None:
                    await on_candidate(candidate, number, len(candidates))
                evaluation_id = await start(candidate)
                result = await run_evaluation(sessions, evaluation_id, investigation_id, models=models,
                                              search_factory=factory, report=report, should_stop=should_stop)
            finally:
                current_candidate.reset(token)
            if result.ended not in ("done", "partial"):
                halted = True
            return CandidateRun(candidate, evaluation_id, result)

    try:
        runs = await asyncio.gather(*(one(n, c) for n, c in enumerate(candidates, start=1)), return_exceptions=True)
    finally:
        if shared is not None:
            await shared.aclose()
    for run in runs:
        if isinstance(run, BaseException):
            raise run
    return list(runs)
