import { describe, expect, it } from "vitest";

import { buildTree, checkPath, errorLine, languageOf, runTime } from "@/lib/workspace";

const file = (path: string, readonly = false) => ({ path, kind: "file" as const, readonly });

describe("buildTree", () => {
  it("nests by path, folders first, research/ last, and keeps empty folders", () => {
    const tree = buildTree([file("README.md"), file("analysis/explore.py"), file("research/plan.md", true),
      { path: "research", kind: "folder", readonly: true }, { path: "notes", kind: "folder", readonly: false }, file("data.py")]);
    expect(tree.map((n) => n.path)).toEqual(["analysis", "notes", "data.py", "README.md", "research"]);
    expect(tree[0].children.map((n) => n.path)).toEqual(["analysis/explore.py"]);
    expect(tree[1].children).toEqual([]);
    expect(tree[4].readonly && tree[4].children[0].readonly).toBe(true);
  });
});

describe("checkPath", () => {
  it("accepts project paths and refuses the rest, like the server", () => {
    expect(checkPath(" analysis/explore.py ", [])).toEqual({ path: "analysis/explore.py" });
    for (const bad of ["../x.py", ".hidden", "a//b.py", "what?.py", "a/b/c/d/e/f/g.py"]) expect("error" in checkPath(bad, [])).toBe(true);
    expect(checkPath("research/new.md", [])).toEqual({ error: "research/ holds the run's evidence and can't be changed." });
    expect(checkPath("data.py", ["data.py"])).toEqual({ error: "data.py already exists." });
  });
});

describe("errorLine, languageOf, runTime", () => {
  it("finds the failing line in the file that was run", () => {
    const tb = 'Traceback (most recent call last):\n  File "/home/pyodide/ws/experiment.py", line 13, in <module>\n'
      + '  File "/home/pyodide/ws/evaluate.py", line 9, in gap';
    expect(errorLine(tb, "experiment.py")).toBe(13);
    expect(errorLine(tb, "analysis/other.py")).toBeNull();
  });
  it("names languages and times", () => {
    expect([languageOf("a.py"), languageOf("README.md"), languageOf("req.txt")]).toEqual(["python", "markdown", "text"]);
    expect([runTime(3.24), runTime(65)]).toEqual(["3.2 s", "1 min 05 s"]);
  });
});
