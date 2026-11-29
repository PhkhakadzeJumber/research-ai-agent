"""The research workspace's first files, written by code from a finished run (Figma page 9; no AI call).

workspace_files(session, candidate, package) -> [WorkspaceFileSpec]:
  - starter files the user edits and runs in the browser: README.md (the question, method, datasets, experiment
    design and the timeline as a checklist), data.py, baseline.py, evaluate.py, experiment.py (runs at once on
    synthetic data, so Run works from the first click) and requirements.txt;
  - research/, read-only: the evidence the run gathered, for the user and later the coding agent:
    plan.md (the research package), verdict.md, papers.md (the closest works and every paper read, with its
    findings and quotes), skeptic.md, evidence.json (claims, quotes and papers as data) and idea.md.

Everything comes from the database: titles and links from the papers' stored metadata, quotes as stored (the
verifier discarded the ones that didn't match the paper). An uploaded document is never copied in: idea.md has the
idea's reading (title, question, facets), not the document's text.
"""

from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass

from sqlalchemy import select

from src.ai.citations import cite, paper_links
from src.ai.evidence.verdicts import LABELS
from src.ai.reporting import package_markdown
from src.ai.workflows.concluding import stored_verdicts
from src.ai.workflows.proposal import package_glance, package_sections, timeline_phases, week_range
from src.db.models import (
    Candidate,
    Challenge,
    Claim,
    ClaimEvidence,
    Evaluation,
    Facet,
    Paper,
    PaperAnalysis,
    Quote,
    ResearchPackage,
    RetrievalHit,
)

RESEARCH_DIR = "research"
STARTER_FILES = ("README.md", "data.py", "baseline.py", "evaluate.py", "experiment.py", "requirements.txt")


@dataclass(frozen=True)
class WorkspaceFileSpec:
    path: str
    content: str
    readonly: bool = False


def _items(sections: list[dict], number: int) -> list[str]:
    return [i for i in next((s["items"] for s in sections if s["number"] == number), []) if i]


def _plain(item: str) -> str:
    """A package line without its "[evidence]" tag and " — sources: ..." tail."""
    item = re.sub(r"^\[[^\]]+\]\s*", "", item)
    return item.split(" — sources:")[0].strip()


def _one_line(text: str) -> str:
    return " ".join(text.split())


def _comment_block(lines: list[str], prefix: str = "- ") -> str:
    return "\n".join(f"{prefix}{_one_line(line)}" for line in lines) if lines else f"{prefix}(none in the plan)"


def _py_comments(heading: str, lines: list[str]) -> str:
    """Plan text for a .py file, as # comments: always valid Python, whatever the text holds."""
    return "\n".join([f"# {heading}", *(f"#   - {_one_line(line)}" for line in lines or ["(none in the plan)"])])


def starter_files(title: str, sections: list[dict], phases: list[dict], data_checks: list[dict]) -> list[WorkspaceFileSpec]:
    """The editable project: everything the plan says, as files to fill in, plus one experiment that runs now."""
    question = (_items(sections, 3) or [title])[0]
    hypotheses = [_plain(i) for i in _items(sections, 10)]
    method = [_plain(i) for i in _items(sections, 9)]
    design = [_plain(i) for i in _items(sections, 13)]
    tools = [_plain(i) for i in _items(sections, 12)]
    references = _items(sections, 16)
    datasets = [f"{d['name']}: {d['status'].replace('_', ' ')}" for d in data_checks]
    timeline = [f"- [ ] {week_range(p)}: {p['phase']}" for p in phases] or ["- [ ] (no timeline in the plan)"]

    readme = "\n".join([
        f"# {title}", "",
        "A starter project built from your research package: fill in the TODOs, then run the files in the browser.",
        "", "## Research question", "", question, "",
        "## Hypotheses", "", _comment_block(hypotheses), "",
        "## Method (from the plan)", "", _comment_block(method), "",
        "## Datasets", "", _comment_block(datasets), "",
        "## Experiment design", "", _comment_block(design), "",
        "## Tools", "", _comment_block(tools), "",
        "## Timeline", "", *timeline, "",
        "## How to work here", "",
        "- `experiment.py` runs at once on synthetic data, so you can check the pipeline before the real data exists.",
        "- Put the real data loaders in `data.py`, the baselines in `baseline.py`, the metrics in `evaluate.py`.",
        "- `research/` holds the evidence Eureka gathered (read-only): the full plan, the verdicts, the papers with "
        "their quotes, and the Skeptic's challenges.",
        "- Runs happen in your browser (numpy, pandas, scikit-learn, matplotlib). For GPUs, download the notebook and "
        "open it in Colab.", "",
        "## References", "", _comment_block(references), "",
    ])
    data_py = "\n".join([
        '"""Data for the project. Replace load_synthetic() with a loader per dataset in your plan; it makes a small',
        'fake dataset so experiment.py runs from the start."""', "",
        _py_comments("The datasets your plan names:", datasets), "",
        "import numpy as np", "", "",
        "def load_synthetic(n=200, seed=0):",
        '    """A fake dataset: one input x and an outcome y that partly depends on it."""',
        "    rng = np.random.default_rng(seed)",
        "    x = rng.uniform(0, 1, n)",
        "    y = 0.6 * x + rng.normal(0, 0.15, n)",
        "    return x, y", "", "",
        "# TODO: one loader per dataset in your plan, returning arrays experiment.py can use.", "",
    ])
    baseline_py = "\n".join([
        '"""Baselines: the simplest one to beat, and room for the ones your plan names."""', "",
        _py_comments("From the plan's experiment design:", design), "",
        "import numpy as np", "", "",
        "def mean_baseline(y_train, n):",
        '    """Predicts the training mean for everything: the simplest baseline to beat."""',
        "    return np.full(n, float(np.mean(y_train)))", "", "",
        "# TODO: the baselines your plan names.", "",
    ])
    evaluate_py = "\n".join([
        '"""Metrics: how results are measured, with room for the ones your plan names."""', "",
        _py_comments("From the plan's experiment design:", design), "",
        "import numpy as np", "", "",
        "def mae(y_true, y_pred):",
        '    """Mean absolute error: how far the predictions are from the truth, on average."""',
        "    return float(np.mean(np.abs(np.asarray(y_true) - np.asarray(y_pred))))", "", "",
        "# TODO: the metrics your plan names.", "",
    ])
    first_hypothesis = hypotheses[0] if hypotheses else question
    experiment_py = "\n".join([
        '"""Starter experiment. Synthetic data first; the real data goes in data.py."""', "",
        f"# Project: {_one_line(title)}",
        "import matplotlib.pyplot as plt", "import numpy as np", "",
        "from baseline import mean_baseline", "from data import load_synthetic", "from evaluate import mae", "",
        f"# To test (from your plan): {_one_line(first_hypothesis)[:200]}", "",
        "x, y = load_synthetic(n=200, seed=0)",
        "train, test = slice(0, 150), slice(150, 200)", "",
        "# the simplest baseline: predict the training mean",
        "baseline_pred = mean_baseline(y[train], len(y[test]))",
        "# a first model: a straight line fitted on the training part",
        "slope, intercept = np.polyfit(x[train], y[train], 1)",
        "model_pred = slope * x[test] + intercept", "",
        'print(f"baseline MAE: {mae(y[test], baseline_pred):.3f}")',
        'print(f"model MAE:    {mae(y[test], model_pred):.3f}")', "",
        'plt.scatter(x[test], y[test], label="test data")',
        "order = np.argsort(x[test])",
        'plt.plot(x[test][order], model_pred[order], label="model")',
        'plt.legend()', 'plt.title("First check on synthetic data")', "plt.show()", "",
    ])
    requirements = "numpy\nmatplotlib\n# add the libraries your plan uses (README, Tools)\n"
    return [WorkspaceFileSpec("README.md", readme), WorkspaceFileSpec("data.py", data_py),
            WorkspaceFileSpec("baseline.py", baseline_py), WorkspaceFileSpec("evaluate.py", evaluate_py),
            WorkspaceFileSpec("experiment.py", experiment_py), WorkspaceFileSpec("requirements.txt", requirements)]


async def research_files(session, candidate: Candidate, package: ResearchPackage,
                         sections: list[dict]) -> list[WorkspaceFileSpec]:
    """research/: the run's evidence, read-only."""
    evaluation = await session.get(Evaluation, package.evaluation_id)
    glance = await package_glance(session, package, sections)
    plan = package_markdown(candidate, package, sections, glance)

    frozen = await stored_verdicts(session, evaluation.id)
    funnel = (evaluation.coverage or {}).get("funnel", {})
    verdict_lines = [f"# Verdicts: {candidate.title}", ""]
    for name in ("novelty", "significance", "feasibility", "recommendation"):
        v = frozen.get(name)
        if v is None:
            continue
        verdict_lines += [f"## {name.capitalize()}: {LABELS.get(v.category, v.category)} (rule {v.rule})", "",
                          *(f"- {line}" for line in v.rule_trace), *(f"- limit: {u}" for u in v.uncertainties), ""]
    verdict_lines += ["## What was searched", "",
                      f"- {funnel.get('unique', '?')} distinct papers found, {funnel.get('screened', '?')} screened, "
                      f"{funnel.get('relevant', '?')} relevant, {funnel.get('read', '?')} read closely", ""]

    papers: dict = {}

    async def paper(pid):
        if pid not in papers:
            papers[pid] = await session.get(Paper, pid)
        return papers[pid]

    paper_lines = [f"# Papers: {candidate.title}", "",
                   "Titles and links come from the papers' metadata; quotes are the passages Eureka's verifier found in "
                   "the paper's text (others were discarded).", "", "## The closest works", ""]
    for work in (evaluation.novelty_assessment or {}).get("closest_works", []):
        p = await paper(_uuid(work["paper_id"]))
        if p is not None:
            paper_lines += [f"### {cite(p)}", "", f"- What they did: {work.get('what_they_did', '')}",
                            f"- How the idea differs: {work.get('how_the_idea_differs', '')}", ""]
    read_ids = list((await session.execute(select(RetrievalHit.paper_id).where(
        RetrievalHit.evaluation_id == evaluation.id, RetrievalHit.selected_for_reading.is_(True)))).scalars())
    paper_lines += ["## Every paper read closely", ""]
    for pid in read_ids:
        p = await paper(pid)
        analysis = (await session.execute(select(PaperAnalysis).where(PaperAnalysis.paper_id == pid)
                                          .order_by(PaperAnalysis.created_at.desc()).limit(1))).scalar_one_or_none()
        if p is None:
            continue
        paper_lines += [f"### {cite(p)}", ""]
        content = (analysis.content if analysis else {}) or {}
        for f in content.get("findings", []):
            quote = (f.get("quote") or {}).get("text")
            paper_lines.append(f"- {f.get('claim', '')}" + (f' — "{quote}"' if quote else ""))
        for lim in content.get("limitations", []):
            paper_lines.append(f"- limitation: {lim.get('statement', '')}")
        if not content:
            paper_lines.append(f"- {(p.abstract or '')[:600]}")
        paper_lines.append("")

    challenges = list((await session.execute(select(Challenge).where(Challenge.evaluation_id == evaluation.id)
                                             .order_by(Challenge.round, Challenge.created_at))).scalars())
    skeptic_lines = [f"# The Skeptic's challenges: {candidate.title}", "",
                     "Each challenge was answered against the evidence: accepted, rebutted (with a verified quote) or "
                     "left unresolved (a limitation to keep in mind).", ""]
    for c in challenges:
        quotes = [q.text for q in (await session.execute(select(Quote).where(Quote.id.in_(c.evidence_quote_ids)))).scalars()] \
            if c.evidence_quote_ids else []
        skeptic_lines += [f"## Round {c.round} · {c.type.replace('_', ' ')} · {c.resolution}", "", c.argument,
                          *(f'> "{q}"' for q in quotes), ""]
    if not challenges:
        skeptic_lines.append("No challenges were recorded for this evaluation.")

    claims = list((await session.execute(select(Claim).where(Claim.evaluation_id == evaluation.id)
                                         .order_by(Claim.created_at))).scalars())
    evidence = {"idea": {"title": candidate.title, "research_question": candidate.research_question},
                "claims": [], "papers": []}
    for claim in claims:
        rows = (await session.execute(select(ClaimEvidence, Quote).join(Quote, Quote.id == ClaimEvidence.quote_id)
                                      .where(ClaimEvidence.claim_id == claim.id))).all()
        evidence["claims"].append({"id": str(claim.id), "kind": claim.kind, "text": claim.text, "status": claim.status,
                                   "quotes": [{"text": q.text, "stance": ce.stance, "paper_id": str(q.paper_id),
                                               "verified": q.verified} for ce, q in rows]})
        for _, q in rows:
            await paper(q.paper_id)
    for pid, p in papers.items():
        if p is not None:
            evidence["papers"].append({"id": str(pid), "title": p.title, "year": p.year, "doi": p.doi,
                                       "arxiv_id": p.arxiv_id, "links": paper_links(p),
                                       "open_access_pdf": p.open_access_pdf_url})

    facets = list((await session.execute(select(Facet).where(Facet.candidate_id == candidate.id)
                                         .order_by(Facet.position))).scalars())
    idea_lines = [f"# The idea: {candidate.title}", "", "## Research question", "", candidate.research_question, ""]
    if candidate.hypothesis:
        idea_lines += ["## Hypothesis", "", candidate.hypothesis, ""]
    if candidate.motivation:
        idea_lines += ["## Motivation", "", candidate.motivation, ""]
    idea_lines += ["## Its parts (as Eureka read them)", "",
                   *(f"- {f.kind.replace('_', ' ')}{' (key)' if f.is_key else ''}: {f.text}" for f in facets), ""]

    base = RESEARCH_DIR
    return [WorkspaceFileSpec(f"{base}/plan.md", plan, True),
            WorkspaceFileSpec(f"{base}/verdict.md", "\n".join(verdict_lines), True),
            WorkspaceFileSpec(f"{base}/papers.md", "\n".join(paper_lines), True),
            WorkspaceFileSpec(f"{base}/skeptic.md", "\n".join(skeptic_lines), True),
            WorkspaceFileSpec(f"{base}/evidence.json", json.dumps(evidence, indent=2, ensure_ascii=False), True),
            WorkspaceFileSpec(f"{base}/idea.md", "\n".join(idea_lines), True)]


def _uuid(value):
    return value if isinstance(value, uuid.UUID) else uuid.UUID(str(value))


async def workspace_files(session, candidate: Candidate, package: ResearchPackage) -> list[WorkspaceFileSpec]:
    """Every first file of a workspace started from `package`: the starter project, then research/."""
    sections = await package_sections(session, package)
    evaluation = await session.get(Evaluation, package.evaluation_id)
    value = evaluation.value_feasibility or {}
    title = (_items(sections, 1) or [candidate.title])[0]
    return [*starter_files(title, sections, timeline_phases(value), value.get("data_checks", [])),
            *await research_files(session, candidate, package, sections)]
