"""Tests for the first evaluation steps (src/ai/workflows/evaluation.py), evaluation state changes,
and the command's evaluation flow. Real test database (rolled back), fake Claude and fake sources."""

import json
import uuid
from contextlib import asynccontextmanager

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from scripts.evaluate import evaluate
from src.ai.workflows.clarification import confirm_idea, load_pending
from src.ai.workflows.evaluation import begin_evaluation, plan_step, retrieve_step
from src.ai.workflows.states import IllegalTransition
from src.ai.workflows.transitions import (
    StaleState,
    advance_evaluation,
    end_evaluation,
    note_degraded,
    start_evaluation,
)
from src.config import RoleLlmSettings
from src.db.models import Candidate, Evaluation, Investigation, LlmCall, RetrievalHit, SearchQuery
from src.db.repositories.candidates import FacetToStore, create_root_candidate
from src.db.repositories.runs import create_investigation
from src.retrieval.records import ExternalIds, PaperRecord, SearchResult, SourceReport
from tests.ai.test_query_plan import SETTINGS, full_plan
from tests.db.test_clarification_workflow import sessions_on, waiting
from tests.fakes import ScriptedLlm, answer

pytestmark = [pytest.mark.anyio, pytest.mark.db]


class FakeSearch:
    """Answers every query from a table of {query text: [paper titles]}; others find nothing.
    `fail` lists sources that fail on every query."""

    def __init__(self, papers_by_query=None, *, fail=(), sources=("openalex", "arxiv")):
        self.papers_by_query = papers_by_query or {}
        self.fail, self.sources, self.requests = set(fail), sources, []

    async def search(self, request):
        self.requests.append(request)
        titles = self.papers_by_query.get(request.query, [])
        records = tuple(PaperRecord(ids=ExternalIds(openalex_id=f"W{abs(hash(t)) % 10**8}"), title=t,
                                    sources=("openalex",), tier=1, abstract=f"We study {t}.") for t in titles)
        reports = tuple(SourceReport(source=s, ok=False, error="timed out") if s in self.fail
                        else SourceReport(source=s, ok=True, result_count=len(records) if s == "openalex" else 0)
                        for s in self.sources)
        found = () if "openalex" in self.fail else records
        return SearchResult(request=request, papers=found, reports=reports, retrieved_count=len(found))

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return None


async def confirmed(db_session):
    """An investigation whose idea was confirmed: Candidate v1 is full_evaluating."""
    investigation = await waiting(db_session)
    sessions = sessions_on(db_session)
    pending = await load_pending(sessions, investigation.id)
    candidate_id = await confirm_idea(sessions, investigation.id, final=pending.reading, explicit=True)
    return investigation, candidate_id


async def planned(db_session):
    investigation, candidate_id = await confirmed(db_session)
    sessions = sessions_on(db_session)
    evaluation_id = await begin_evaluation(sessions, candidate_id, depth="full")
    llm = ScriptedLlm.with_answers(answer(json.dumps(full_plan())))
    await plan_step(sessions, evaluation_id, settings=SETTINGS, model=llm)
    return investigation, evaluation_id


async def rows(db_session, model, **where):
    statement = select(model)
    for name, value in where.items():
        statement = statement.where(getattr(model, name) == value)
    return (await db_session.execute(statement)).scalars().all()


# --- evaluation state changes ---------------------------------------------------------------------------

async def a_candidate(db_session):
    investigation = await create_investigation(db_session, mode="evaluate", complexity="beginner", input={})
    return await create_root_candidate(db_session, investigation_id=investigation.id, origin="user", title="T",
                                       research_question="Q?", facets=[FacetToStore("problem", "p", True, True)])


async def test_an_evaluation_walks_its_steps_and_ends_done(db_session):
    candidate = await a_candidate(db_session)
    evaluation = await start_evaluation(db_session, candidate.id, depth="light")
    assert (evaluation.step, evaluation.status) == ("normalizing", "running")
    path = ["normalizing", "planning_queries", "retrieving", "screening", "reading", "assessing_novelty",
            "skeptic_review", "assessing_value_feasibility", "concluding", "done"]
    for current, target in zip(path, path[1:]):
        await advance_evaluation(db_session, evaluation.id, to=target, expected_from=current)
    await db_session.refresh(evaluation)
    assert (evaluation.step, evaluation.status) == ("done", "done") and evaluation.finished_at is not None
    with pytest.raises(IllegalTransition, match="has ended"):
        await advance_evaluation(db_session, evaluation.id, to="concluding", expected_from="done")


async def test_illegal_and_stale_steps_are_refused(db_session):
    candidate = await a_candidate(db_session)
    evaluation = await start_evaluation(db_session, candidate.id, depth="full")
    with pytest.raises(IllegalTransition, match="normalizing -> reading"):
        await advance_evaluation(db_session, evaluation.id, to="reading", expected_from="normalizing")
    with pytest.raises(StaleState, match="at normalizing, not retrieving"):
        await advance_evaluation(db_session, evaluation.id, to="screening", expected_from="retrieving")


async def test_a_degraded_step_ends_the_evaluation_partial(db_session):
    candidate = await a_candidate(db_session)
    evaluation = await start_evaluation(db_session, candidate.id, depth="light")
    await note_degraded(db_session, evaluation.id, "retrieving", "arXiv was down")
    await advance_evaluation(db_session, evaluation.id, to="planning_queries", expected_from="normalizing")
    for current, target in [("planning_queries", "retrieving"), ("retrieving", "screening"),
                            ("screening", "reading"), ("reading", "assessing_novelty"),
                            ("assessing_novelty", "skeptic_review"),
                            ("skeptic_review", "assessing_value_feasibility"),
                            ("assessing_value_feasibility", "concluding"), ("concluding", "done")]:
        await advance_evaluation(db_session, evaluation.id, to=target, expected_from=current)
    await db_session.refresh(evaluation)
    assert evaluation.status == "partial"
    assert evaluation.counters["degraded_steps"] == [{"step": "retrieving", "reason": "arXiv was down"}]


async def test_extending_a_light_evaluation_starts_at_planning(db_session):
    candidate = await a_candidate(db_session)
    light = await start_evaluation(db_session, candidate.id, depth="light")
    await end_evaluation(db_session, light.id, status="done")
    full = await start_evaluation(db_session, candidate.id, depth="full", extends_id=light.id)
    assert (full.step, full.extends_id) == ("planning_queries", light.id)
    with pytest.raises(IllegalTransition):
        await end_evaluation(db_session, full.id, status="running")


async def test_search_rows_need_a_real_evaluation(db_session):
    investigation = await create_investigation(db_session, mode="evaluate", complexity="beginner", input={})
    savepoint = await db_session.begin_nested()
    db_session.add(SearchQuery(investigation_id=investigation.id, evaluation_id=uuid.uuid4(), origin="analyst",
                               source="arxiv", query_text="x"))
    with pytest.raises(IntegrityError, match="fk_search_queries_evaluation_id_evaluations"):
        await db_session.flush()
    await savepoint.rollback()


# --- normalizing + planning -----------------------------------------------------------------------------

async def test_the_users_idea_skips_normalizing(db_session):
    _, candidate_id = await confirmed(db_session)
    evaluation_id = await begin_evaluation(sessions_on(db_session), candidate_id, depth="full")
    evaluation = await db_session.get(Evaluation, evaluation_id)
    assert (evaluation.step, evaluation.depth) == ("planning_queries", "full")
    assert "skipped" in evaluation.counters["normalizing"]


async def test_scout_candidates_skip_normalizing_because_the_scout_wrote_their_facets(db_session):
    # Step 5.3 (approved design change): the Scout writes facets itself, so there is nothing to normalize.
    investigation = await create_investigation(db_session, mode="discover", complexity="beginner", input={})
    scout = await create_root_candidate(db_session, investigation_id=investigation.id, origin="discover",
                                        title="T", research_question="Q?",
                                        facets=[FacetToStore("problem", "p", True, False)])
    evaluation_id = await begin_evaluation(sessions_on(db_session), scout.id, depth="light")
    evaluation = await db_session.get(Evaluation, evaluation_id)
    assert (evaluation.step, evaluation.depth) == ("planning_queries", "light")
    assert evaluation.counters["normalizing"] == "skipped: the facets were written by the Scout"

    empty = await create_root_candidate(db_session, investigation_id=investigation.id, origin="discover",
                                        title="No facets", research_question="Q?", facets=[])
    with pytest.raises(ValueError, match="no facets"):
        await begin_evaluation(sessions_on(db_session), empty.id, depth="light")


async def test_the_plan_is_stored_with_its_cost_and_the_step_moves_on(db_session):
    investigation, evaluation_id = await planned(db_session)
    evaluation = await db_session.get(Evaluation, evaluation_id)
    await db_session.refresh(evaluation)
    assert evaluation.step == "retrieving"
    assert evaluation.query_plan == full_plan() and evaluation.counters["queries_planned"] == 16
    [call] = await rows(db_session, LlmCall, evaluation_id=evaluation_id)
    assert (call.investigation_id, call.prompt_version) == (investigation.id,
                                                            "shared_preamble@1+idea_analyst_query_plan@2")


async def test_a_failed_plan_falls_back_and_degrades_the_evaluation(db_session):
    _, candidate_id = await confirmed(db_session)
    sessions = sessions_on(db_session)
    evaluation_id = await begin_evaluation(sessions, candidate_id, depth="full")
    broken = json.dumps({"queries": []})
    outcome = await plan_step(sessions, evaluation_id, settings=SETTINGS,
                              model=ScriptedLlm.with_answers(answer(broken), answer(broken)))

    assert outcome.fallback_reason.startswith("LlmOutputInvalid") and outcome.plan.queries
    evaluation = await db_session.get(Evaluation, evaluation_id)
    await db_session.refresh(evaluation)
    assert evaluation.step == "retrieving" and evaluation.status == "running"  # the investigation goes on
    assert evaluation.counters["degraded_steps"][0]["step"] == "planning_queries"
    assert len(await rows(db_session, LlmCall, evaluation_id=evaluation_id)) == 2  # the failed calls still cost


async def test_steps_refuse_to_run_out_of_order(db_session):
    _, evaluation_id = await planned(db_session)
    with pytest.raises(StaleState, match="not planning_queries"):
        await plan_step(sessions_on(db_session), evaluation_id, model=ScriptedLlm.with_answers())


# --- retrieving -----------------------------------------------------------------------------------------

async def test_searches_are_stored_with_their_kind_and_papers_deduplicated(db_session):
    investigation, evaluation_id = await planned(db_session)
    search = FakeSearch({
        "rag hallucination georgian question answering": ["Paper A", "Paper B"],
        "retrieval augmented generation": ["Paper B", "Paper C"],  # B again: one paper, one hit
    })

    outcome = await retrieve_step(sessions_on(db_session), evaluation_id, search)

    assert (outcome.searches, outcome.retrieved, outcome.unique_papers) == (16, 4, 3)
    assert {request.limit for request in search.requests} == {30}  # full depth
    queries = await rows(db_session, SearchQuery, evaluation_id=evaluation_id)
    assert len(queries) == 32  # 16 searches x 2 sources
    assert {(q.origin, q.query_type) for q in queries if q.query_text == "retrieval augmented generation"} == {
        ("analyst", "terminology_variant")}
    hits = await rows(db_session, RetrievalHit, evaluation_id=evaluation_id)
    assert len(hits) == 3 and all(hit.investigation_id == investigation.id for hit in hits)

    evaluation = await db_session.get(Evaluation, evaluation_id)
    await db_session.refresh(evaluation)
    assert evaluation.step == "screening"
    counters = evaluation.counters
    assert (counters["searches"], counters["retrieved"], counters["unique_papers"],
            counters["failed_source_searches"]) == (16, 4, 3, 0)


async def test_a_failing_source_is_recorded_not_fatal(db_session):
    _, evaluation_id = await planned(db_session)
    search = FakeSearch({"rag hallucination georgian question answering": ["Paper A"]}, fail=("arxiv",))
    outcome = await retrieve_step(sessions_on(db_session), evaluation_id, search)
    assert outcome.failed_source_searches == 16 and outcome.unique_papers == 1 and not outcome.failed
    failed = [q for q in await rows(db_session, SearchQuery, evaluation_id=evaluation_id) if q.error]
    assert {q.source for q in failed} == {"arxiv"}


async def test_if_nothing_could_be_searched_the_investigation_fails(db_session):
    investigation, evaluation_id = await planned(db_session)
    outcome = await retrieve_step(sessions_on(db_session), evaluation_id, FakeSearch(fail=("openalex", "arxiv")))
    assert outcome.failed
    evaluation = await db_session.get(Evaluation, evaluation_id)
    await db_session.refresh(evaluation)
    await db_session.refresh(investigation)
    assert (evaluation.status, evaluation.step) == ("failed", "retrieving")
    assert investigation.status == "failed"


# --- the command ----------------------------------------------------------------------------------------

SCREEN_SETTINGS = RoleLlmSettings(role="relevance_screening", model="claude-haiku-5-5", effort="low",
                                  max_tokens=16000)
READ_SETTINGS = RoleLlmSettings(role="paper_reader", model="claude-opus-5-5", effort="low", max_tokens=16000)
NOVELTY_SETTINGS = RoleLlmSettings(role="novelty", model="claude-opus-5-5", effort="high", max_tokens=16000)
SKEPTIC_SETTINGS = RoleLlmSettings(role="skeptic", model="claude-opus-5-5", effort="high", max_tokens=16000)
VALUE_SETTINGS = RoleLlmSettings(role="value_feasibility", model="claude-opus-5-5", effort="high", max_tokens=16000)


def value_answer(claims=(), data=(), timeline=(("experiments", 6),), blocking=(), simplifications=(),
                 skill_gaps=()):
    """A Value & Feasibility answer. claims: (text, paper, quote); data: (name, source)."""
    return answer(json.dumps({
        "significance": {"claims": [{"text": t, "evidence": [{"paper": p, "quote": q}]} for t, p, q in claims],
                         "beneficiaries": ["students"], "contribution_vs_closest": "c", "proposed_level": "moderate"},
        "feasibility": {"data_needed": [{"name": n, "use": "u", "source": src} for n, src in data],
                        "compute_needed": "one GPU", "skills_needed": [], "skill_gaps": list(skill_gaps),
                        "timeline": [{"phase": ph, "weeks": w} for ph, w in timeline], "ethics": [], "risks": [],
                        "blocking_requirements": list(blocking), "simplifications": list(simplifications),
                        "proposed_level": "feasible"}}))


def skeptic_queries_answer(*texts):
    texts = texts or ("attribution low-resource qa", "open-book qa georgian", "kartvelian grounding",
                      "small models retrieval faithfulness")
    return answer(json.dumps({"queries": [{"text": t, "angle": "other_terminology", "why": "w"} for t in texts]}))


def novelty_answer(cells=(), **extra):
    """A Novelty Investigator answer with the given (paper, facet, overlap, quote) cells."""
    return answer(json.dumps({
        "facet_matches": [{"paper": paper, "facet": facet, "overlap": overlap, "quote": quote, "rationale": "r"}
                          for paper, facet, overlap, quote in cells],
        "proposed_verdict": "potential_opportunity", **extra}))


def screening_answer(*scores):
    """A screener answer for P1, P2, ... with the given scores."""
    return answer(json.dumps({"judgements": [
        {"label": f"P{n}", "score": score, "reason": f"reason {n}"} for n, score in enumerate(scores, start=1)]}))


async def test_the_command_runs_the_evaluation_up_to_the_novelty_assessment(db_session, capsys):
    investigation, _ = await confirmed(db_session)
    planner = ScriptedLlm.with_answers(answer(json.dumps(full_plan())))
    screener = ScriptedLlm.with_answers(screening_answer(3, 1))  # Paper A direct prior work, Paper B tangential
    reader = ScriptedLlm.with_answers(answer(json.dumps({"contribution_type": "empirical_study"})))
    novelty = ScriptedLlm.with_answers(novelty_answer([("P1", 1, "same", "We study Paper A")]))
    skeptic = ScriptedLlm.with_answers(skeptic_queries_answer())  # its searches find nothing new
    value = ScriptedLlm.with_answers(value_answer())
    search = FakeSearch({"rag hallucination georgian question answering": ["Paper A", "Paper B"]})

    code = await evaluate(sessions_on(db_session), investigation.id, search_factory=lambda: search,
                          settings=SETTINGS, model=planner, screen_settings=SCREEN_SETTINGS, screen_model=screener,
                          read_settings=READ_SETTINGS, read_model=reader, novelty_settings=NOVELTY_SETTINGS,
                          novelty_model=novelty, skeptic_settings=SKEPTIC_SETTINGS, skeptic_model=skeptic,
                          value_settings=VALUE_SETTINGS, value_model=value)

    assert code == 0
    output = capsys.readouterr().out
    assert "Search plan: 16 queries" in output and "terminology_variant" in output
    assert "16 searches -> 2 results -> 2 unique papers" in output
    assert "1. Paper A" in output
    assert "scores: 3 (direct prior work) 1 | 2 (shares a key facet) 0 | 1 1 | 0 0" in output
    assert "selected for reading: 1" in output
    assert "[3] Paper A" in output and "reason 1 | read, quotes verified 0/0" in output
    assert "1 read now, 0 reused, 0 failed" in output
    assert "Prior-work matrix" in output and "P1 Paper A" in output
    assert "Novelty (preliminary, before the Skeptic): Insufficient evidence" in output  # 1 relevant paper < 20
    assert "Blind spots:" in output and "semantic_scholar was not searched." in output
    assert "Round 1" in output and "attribution low-resource qa" in output
    assert "4 searches -> 0 papers new to this evaluation -> 0 relevant -> 0 read" in output
    assert "Saturation statistic: 0 new relevant papers (saturated)" in output
    assert "Judging significance and feasibility for you" in output
    assert "timeline: experiments 6w = 6 weeks (available: ?)" in output
    assert "Concluding: freezing the coverage and the verdicts" in output
    assert "Novelty (final): Insufficient evidence" in output
    assert "Significance: Unclear" in output and "Feasibility: Feasible" in output
    assert "Recommendation: Reconsider   + needs further investigation" in output  # novelty insufficient
    assert "Triage: rule 7: expand_search" in output and "carried out with step 5" in output
    assert "Done. Total cost:" in output and f"python -m scripts.report {investigation.id}" in output
    assert (await db_session.get(Investigation, investigation.id)).stage == "results_ready"


async def test_the_command_resumes_where_the_evaluation_stopped(db_session, capsys):
    investigation, evaluation_id = await planned(db_session)  # already planned
    llm = ScriptedLlm.with_answers()  # planning must not run again
    code = await evaluate(sessions_on(db_session), investigation.id, search_factory=lambda: FakeSearch(), model=llm,
                          skeptic_settings=SKEPTIC_SETTINGS,
                          skeptic_model=ScriptedLlm.with_answers(skeptic_queries_answer()),
                          value_settings=VALUE_SETTINGS, value_model=ScriptedLlm.with_answers(value_answer()))
    assert code == 0 and llm.requests == []
    assert "Planning the searches" not in capsys.readouterr().out
    assert (await db_session.get(Candidate, (await db_session.get(Evaluation, evaluation_id)).candidate_id))
    assert (await db_session.get(Investigation, investigation.id)).stage == "results_ready"  # ran to the end


def test_arxiv_gets_a_varied_part_of_the_plan():
    # item 3c: round-robin over the query kinds, in plan order, up to the limit
    from src.ai.workflows.evaluation import arxiv_query_indexes
    kinds = ["terms", "terms", "terms", "older", "older", "facet", "domain", "domain"]
    assert arxiv_query_indexes(kinds, 4) == {0, 3, 5, 6}
    assert arxiv_query_indexes(kinds, 6) == {0, 3, 5, 6, 1, 4}
    assert arxiv_query_indexes(kinds, 20) == set(range(8))
