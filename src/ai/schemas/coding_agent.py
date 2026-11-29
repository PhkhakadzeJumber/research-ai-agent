"""The coding agent's answer (the research workspace's Agent tab; Figma page 9, W5).

One structured answer per step: what it says to the user, what it wants to read or search first, the file changes it
proposes (each with what it does and why, for the user to accept or reject), and the file it would like the user to
run. Code orchestrates the rest (src/ai/workflows/coding_agent.py): it reads and searches for the agent, stores the
proposals without applying them, and only the user's Accept writes a file.

Papers are cited only by the labels of the run's paper list (P1, P2, ...); the API shows their titles from the
database, never a title the model wrote.
"""

from __future__ import annotations

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

PaperLabel = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^P\d{1,3}$")]
Path = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
MAX_EDIT_CHARS = 60_000


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class FileEdit(_Strict):
    path: Path = Field(description="The file to create or replace, e.g. evaluate.py or analysis/explore.py. Never research/.")
    content: Annotated[str, StringConstraints(max_length=MAX_EDIT_CHARS)] = Field(
        description="The file's complete new content (not a fragment).")
    what: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)] = Field(
        description="One sentence: what this change does, concretely (which function, what it now computes).")
    why: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=400)] = Field(
        description="One sentence: why, tied to the plan, the evidence or the user's request.")
    papers: list[PaperLabel] = Field(default_factory=list, max_length=5,
                                     description="Labels of the papers this change follows, if any.")


class AgentStep(_Strict):
    read: list[Path] = Field(default_factory=list, max_length=3, description=(
        "Files to read before answering (project files or research/ files you don't have yet). If you ask to read, "
        "leave edits empty: you will get the files and answer again."))
    search: list[Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=80)]] = Field(
        default_factory=list, max_length=3,
        description="Words or phrases to look up in research/ (the plan, the papers, the verdicts) before answering.")
    reply: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=3000)] = Field(
        description="What you tell the user, plainly. Cite papers as [P3]. If you propose changes, say what and why.")
    edits: list[FileEdit] = Field(default_factory=list, max_length=4, description=(
        "Changes you propose. They are NOT applied: the user accepts or rejects each one."))
    summary: Annotated[str, StringConstraints(strip_whitespace=True, max_length=400)] | None = Field(
        default=None, description="With edits: one line summing all of them up, e.g. 'I changed 2 files: ...'.")
    run: Path | None = Field(default=None, description=(
        "A .py file you suggest the user runs next (after accepting your changes). They click Run; you then get the "
        "output."))
