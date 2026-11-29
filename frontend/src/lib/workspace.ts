/**
 * The research workspace's small rules (Figma page 9), kept out of the components so they can be tested: the file
 * tree built from paths, path checks (the same as the server's), and where a Python error points.
 */

export const RESEARCH_DIR = "research";

export type TreeNode = { name: string; path: string; kind: "file" | "folder"; readonly: boolean; children: TreeNode[] };

export const isResearch = (path: string) => path === RESEARCH_DIR || path.startsWith(`${RESEARCH_DIR}/`);

/** Files and folders from their paths: folders first, then files, each alphabetical, with research/ last (the
 * user's own work first). Folders that only hold files are implied by the paths. */
export function buildTree(entries: { path: string; kind: "file" | "folder"; readonly: boolean }[]): TreeNode[] {
  const root: TreeNode = { name: "", path: "", kind: "folder", readonly: false, children: [] };
  const folder = (path: string): TreeNode => {
    if (!path) return root;
    const cut = path.lastIndexOf("/");
    const parent = folder(cut < 0 ? "" : path.slice(0, cut));
    let node = parent.children.find((c) => c.path === path && c.kind === "folder");
    if (!node) {
      node = { name: path.slice(cut + 1), path, kind: "folder", readonly: isResearch(path), children: [] };
      parent.children.push(node);
    }
    return node;
  };
  for (const e of entries) {
    if (e.kind === "folder") {
      folder(e.path);
      continue;
    }
    const cut = e.path.lastIndexOf("/");
    folder(cut < 0 ? "" : e.path.slice(0, cut)).children.push(
      { name: e.path.slice(cut + 1), path: e.path, kind: "file", readonly: e.readonly, children: [] });
  }
  const sort = (node: TreeNode) => {
    node.children.sort((a, b) => (a.kind === b.kind ? a.name.localeCompare(b.name) : a.kind === "folder" ? -1 : 1));
    node.children.forEach(sort);
  };
  sort(root);
  root.children.sort((a, b) => Number(a.path === RESEARCH_DIR) - Number(b.path === RESEARCH_DIR));
  return root.children;
}

const SEGMENT = /^[A-Za-z0-9_][A-Za-z0-9_. -]{0,79}$/;

/** The path to create, or why not (the server checks the same rules). */
export function checkPath(raw: string, existing: string[]): { path: string } | { error: string } {
  const path = raw.trim().replace(/\\/g, "/").replace(/^\/+|\/+$/g, "");
  const parts = path ? path.split("/") : [];
  if (!parts.length || parts.length > 6 || parts.some((p) => !SEGMENT.test(p) || /[ .]$/.test(p))) {
    return { error: "Use letters, digits, '-', '_', '.' and spaces, with '/' between folders." };
  }
  if (isResearch(path)) return { error: "research/ holds the run's evidence and can't be changed." };
  if (existing.some((e) => e === path || e.startsWith(`${path}/`))) return { error: `${path} already exists.` };
  return { path };
}

/** The editor's language, from the file name. */
export const languageOf = (path: string): "python" | "markdown" | "text" =>
  path.endsWith(".py") ? "python" : path.endsWith(".md") ? "markdown" : "text";

/** Where a Python traceback points in the file that was run: the last `File "...<name>", line N` for that file. */
export function errorLine(traceback: string, file: string): number | null {
  const name = file.split("/").pop() ?? file;
  const hits = [...traceback.matchAll(/File "([^"]+)", line (\d+)/g)].filter((m) => m[1].endsWith(`/${name}`) || m[1] === name);
  return hits.length ? Number(hits[hits.length - 1][2]) : null;
}

/** "3.2 s" / "1 min 05 s". */
export function runTime(seconds: number): string {
  if (seconds < 60) return `${seconds.toFixed(1)} s`;
  return `${Math.floor(seconds / 60)} min ${String(Math.round(seconds % 60)).padStart(2, "0")} s`;
}
