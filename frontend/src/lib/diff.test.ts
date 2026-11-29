import { describe, expect, it } from "vitest";

import { diffCounts, lineDiff, withContext } from "@/lib/diff";

describe("lineDiff", () => {
  it("keeps the unchanged lines and marks what went and what came", () => {
    const before = "def gap(x):\n    raise NotImplementedError('TODO')\n";
    const after = "def gap(x):\n    s = np.asarray(x)\n    return s - 1\n";
    expect(lineDiff(before, after)).toEqual([
      { kind: "same", text: "def gap(x):" },
      { kind: "remove", text: "    raise NotImplementedError('TODO')" },
      { kind: "add", text: "    s = np.asarray(x)" },
      { kind: "add", text: "    return s - 1" },
    ]);
    expect(diffCounts(lineDiff(before, after))).toEqual({ added: 2, removed: 1 });
  });
  it("treats a new file as all added", () => {
    expect(lineDiff(null, "a\nb")).toEqual([{ kind: "add", text: "a" }, { kind: "add", text: "b" }]);
  });
});

describe("withContext", () => {
  it("folds long unchanged runs into a gap", () => {
    const lines = lineDiff(Array.from({ length: 10 }, (_, n) => `l${n}`).join("\n"),
      Array.from({ length: 10 }, (_, n) => (n === 8 ? "changed" : `l${n}`)).join("\n"));
    const shown = withContext(lines, 1);
    expect(shown[0]).toEqual({ kind: "gap", count: 7 });
    expect(shown.filter((l) => l.kind !== "gap").map((l) => (l as { text: string }).text)).toEqual(["l7", "l8", "changed", "l9"]);
  });
});
