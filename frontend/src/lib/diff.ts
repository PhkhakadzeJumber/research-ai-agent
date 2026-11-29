/**
 * A line-by-line diff for the coding agent's proposed changes (Figma page 9, W5): which lines stay, which go, which
 * come in, and the +/- counts shown on each change. Longest common subsequence; for very large files it falls back to
 * "everything replaced" rather than spending seconds on the comparison.
 */

export type DiffLine = { kind: "same" | "add" | "remove"; text: string };

const MAX_CELLS = 400_000;

export function lineDiff(before: string | null, after: string): DiffLine[] {
  const a = before === null || before === "" ? [] : before.replace(/\n$/, "").split("\n");
  const b = after === "" ? [] : after.replace(/\n$/, "").split("\n");
  if (a.length * b.length > MAX_CELLS) {
    return [...a.map((text) => ({ kind: "remove" as const, text })), ...b.map((text) => ({ kind: "add" as const, text }))];
  }
  // lcs[i][j]: length of the longest common subsequence of a[i:] and b[j:]
  const lcs = Array.from({ length: a.length + 1 }, () => new Array<number>(b.length + 1).fill(0));
  for (let i = a.length - 1; i >= 0; i--) {
    for (let j = b.length - 1; j >= 0; j--) {
      lcs[i][j] = a[i] === b[j] ? lcs[i + 1][j + 1] + 1 : Math.max(lcs[i + 1][j], lcs[i][j + 1]);
    }
  }
  const out: DiffLine[] = [];
  let i = 0;
  let j = 0;
  while (i < a.length && j < b.length) {
    if (a[i] === b[j]) {
      out.push({ kind: "same", text: a[i] });
      i++;
      j++;
    } else if (lcs[i + 1][j] >= lcs[i][j + 1]) {
      out.push({ kind: "remove", text: a[i++] });
    } else {
      out.push({ kind: "add", text: b[j++] });
    }
  }
  while (i < a.length) out.push({ kind: "remove", text: a[i++] });
  while (j < b.length) out.push({ kind: "add", text: b[j++] });
  return out;
}

export function diffCounts(lines: DiffLine[]): { added: number; removed: number } {
  return { added: lines.filter((l) => l.kind === "add").length, removed: lines.filter((l) => l.kind === "remove").length };
}

/** The changed lines with up to `context` unchanged lines around them; longer unchanged runs fold into a gap. */
export function withContext(lines: DiffLine[], context = 2): (DiffLine | { kind: "gap"; count: number })[] {
  const keep = lines.map((l, n) => l.kind !== "same"
    || lines.slice(Math.max(0, n - context), n + context + 1).some((x) => x.kind !== "same"));
  const out: (DiffLine | { kind: "gap"; count: number })[] = [];
  let hidden = 0;
  lines.forEach((line, n) => {
    if (keep[n]) {
      if (hidden) out.push({ kind: "gap", count: hidden });
      hidden = 0;
      out.push(line);
    } else hidden++;
  });
  if (hidden) out.push({ kind: "gap", count: hidden });
  return out;
}
