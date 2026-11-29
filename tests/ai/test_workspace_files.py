"""The research workspace's starter files (src/ai/workflows/workspace.py): built from the plan, always valid
Python whatever the plan's text holds. No database."""


def test_the_starter_files_are_valid_python_whatever_the_plan_says():
    from src.ai.workflows.workspace import starter_files
    nasty = 'He said """stop""" \ and "quoted" text\nacross lines'
    sections = [{"number": n, "items": [nasty]} for n in (3, 9, 10, 12, 13, 16)]
    files = starter_files(nasty, sections, [{"phase": "data", "weeks": 2, "first_week": 1, "last_week": 2}],
                          [{"name": nasty, "status": "to_collect"}])
    for f in files:
        if f.path.endswith(".py"):
            compile(f.content, f.path, "exec")
    assert "- [ ] Weeks 1–2: data" in next(f.content for f in files if f.path == "README.md")


def test_the_agent_never_writes_research_or_bad_paths():
    from src.ai.workflows.coding_agent import editable_path
    assert editable_path(" analysis/explore.py ") == "analysis/explore.py"
    for bad in ["research/plan.md", "research", "../x.py", ".hidden", "a//b.py"]:
        assert editable_path(bad) is None, bad
