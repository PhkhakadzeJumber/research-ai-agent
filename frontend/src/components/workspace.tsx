/**
 * Screen W1–W4 · Research workspace (Figma page 9): a small project started from a research package.
 *
 * Left: the files (folders open and close; new file, new folder, rename, delete; research/ is read-only, the run's
 * evidence). Centre: the editor (CodeMirror, autosaved 0.8 s after typing stops) and the output of Run (the open
 * file, run with Python in the browser: printed text, plots, errors with their line). Right: the plan (question and
 * timeline from the research package) and what research/ holds. Top: save state, Download (.zip / notebook), Run.
 * On a phone: the files to read and the downloads; editing and running are for a computer.
 */
"use client";

import dynamic from "next/dynamic";
import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { AgentPanel } from "@/components/agent-panel";
import { Button, Card, ErrorNote, MonoLabel, Pill, buttonClass, cx } from "@/components/ui";
import { API } from "@/lib/api/client";
import {
  usePackage,
  useRecordRun,
  useSaveWorkspaceFile,
  useWorkspace,
  useWorkspaceChange,
  type Workspace,
  type WorkspaceEntry,
} from "@/lib/api/hooks";
import { PythonRunner, type RunEvent } from "@/lib/runner";
import { buildTree, checkPath, errorLine, isResearch, languageOf, runTime, type TreeNode } from "@/lib/workspace";

const CodeEditor = dynamic(() => import("@/components/code-editor"), {
  ssr: false,
  loading: () => <p className="body-s p-4 text-ink-3">Loading the editor…</p>,
});

const SAVE_DELAY_MS = 800;
const FIRST_FILE = "experiment.py";

type OutputItem = { kind: "status" | "out" | "err" | "error" | "image"; text: string };
type SaveState = "saved" | "saving" | "error";

export function WorkspaceScreen({ id }: { id: string }) {
  const ws = useWorkspace(id);
  if (ws.isPending) return <p className="body-s text-ink-3">Loading the workspace…</p>;
  if (ws.error) return <ErrorNote error={ws.error} />;
  return <WorkspaceLoaded ws={ws.data} />;
}

function WorkspaceLoaded({ ws }: { ws: Workspace }) {
  const save = useSaveWorkspaceFile(ws.id);
  const change = useWorkspaceChange(ws.id);
  const record = useRecordRun(ws.id);
  const files = useMemo(() => ws.entries.filter((e) => e.kind === "file"), [ws.entries]);
  const [openPath, setOpenPath] = useState(() => (files.some((f) => f.path === FIRST_FILE) ? FIRST_FILE : files[0]?.path ?? ""));
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const [saveState, setSaveState] = useState<SaveState>("saved");
  const timers = useRef<Record<string, ReturnType<typeof setTimeout>>>({});
  const draftsRef = useRef(drafts); // the latest drafts, for the save timers
  useEffect(() => { draftsRef.current = drafts; }, [drafts]);

  const open = files.find((f) => f.path === openPath) ?? null;
  const contentOf = useCallback((entry: WorkspaceEntry) => drafts[entry.path] ?? entry.content, [drafts]);

  const saveNow = useCallback(async (path: string) => {
    const content = draftsRef.current[path];
    if (content === undefined) return;
    clearTimeout(timers.current[path]);
    setSaveState("saving");
    try {
      await save.mutateAsync({ path, content });
      setDrafts((d) => {
        if (d[path] !== content) return d; // typed again meanwhile: that draft saves next
        const rest = { ...d };
        delete rest[path];
        return rest;
      });
      setSaveState("saved");
    } catch {
      setSaveState("error");
    }
  }, [save]);

  const saveAll = useCallback(async () => {
    for (const path of Object.keys(draftsRef.current)) await saveNow(path);
  }, [saveNow]);

  const edit = (path: string, content: string) => {
    setDrafts((d) => ({ ...d, [path]: content }));
    setSaveState("saving");
    clearTimeout(timers.current[path]);
    timers.current[path] = setTimeout(() => void saveNow(path), SAVE_DELAY_MS);
  };

  useEffect(() => {
    const pending = () => Object.keys(draftsRef.current).length > 0;
    const warn = (e: BeforeUnloadEvent) => { if (pending()) e.preventDefault(); };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, []);

  // --- running ---------------------------------------------------------------------------------------------------
  const runner = useRef<PythonRunner | null>(null);
  const [output, setOutput] = useState<OutputItem[]>([]);
  const [running, setRunning] = useState(false);
  const [lastRun, setLastRun] = useState<{ path: string; seconds: number; ok: boolean; stopped?: string } | null>(null);
  const [errorAt, setErrorAt] = useState<{ path: string; line: number } | null>(null);
  const [jump, setJump] = useState<{ line: number } | null>(null);
  useEffect(() => () => runner.current?.dispose(), []);

  const runnable = Boolean(open && open.path.endsWith(".py"));
  /** Runs a file in the browser and shows its output below the editor; resolves with what it printed, for the agent. */
  const execute = (entry: string) => new Promise<{ ok: boolean; output: string }>((resolve) => {
    if (runner.current?.busy) return resolve({ ok: false, output: "Another run is still going." });
    runner.current ??= new PythonRunner();
    const printed: string[] = [];
    setOutput([]);
    setErrorAt(null);
    setLastRun(null);
    setRunning(true);
    const payload = files.map((f) => ({ path: f.path, content: contentOf(f) }));
    runner.current.run(payload, entry, (e: RunEvent) => {
      if (e.type === "status") {
        setOutput((o) => [...o.filter((x) => x.kind !== "status"), ...(e.text ? [{ kind: "status" as const, text: e.text }] : [])]);
      } else if (e.type === "stdout" || e.type === "stderr") {
        printed.push(e.text);
        setOutput((o) => [...o.filter((x) => x.kind !== "status"), { kind: e.type === "stdout" ? "out" : "err", text: e.text }]);
      } else if (e.type === "image") {
        printed.push("[a plot was drawn]");
        setOutput((o) => [...o, { kind: "image", text: e.data }]);
      } else if (e.type === "error") {
        printed.push(e.traceback);
        setOutput((o) => [...o.filter((x) => x.kind !== "status"), { kind: "error", text: e.traceback }]);
        const line = errorLine(e.traceback, entry);
        if (line) setErrorAt({ path: entry, line });
      } else if (e.type === "done") {
        setRunning(false);
        setOutput((o) => o.filter((x) => x.kind !== "status"));
        setLastRun({ path: entry, seconds: e.seconds, ok: e.ok, stopped: e.stopped });
        if (!e.stopped) record.mutate({ path: entry, status: e.ok ? "ok" : "error", seconds: Math.round(e.seconds * 10) / 10 });
        const text = printed.join("\n");
        resolve({ ok: e.ok, output: e.stopped ? `${text}\n(stopped${e.stopped === "timeout" ? " after 60 s" : ""})` : text });
      }
    });
  });
  const run = () => { if (open && runnable && !running) void execute(open.path); };

  // --- the coding agent ------------------------------------------------------------------------------------------
  const [side, setSide] = useState<"plan" | "agent">("plan");
  const [editorVersion, setEditorVersion] = useState(0);
  const agentContentOf = (path: string) => { const f = files.find((x) => x.path === path); return f ? contentOf(f) : null; };
  const afterWrite = (path: string) => {
    setDrafts((d) => { const rest = { ...d }; delete rest[path]; return rest; });
    setEditorVersion((v) => v + 1); // the editor shows the written content
  };

  // --- file changes ----------------------------------------------------------------------------------------------
  const allPaths = ws.entries.map((e) => e.path);
  const [creating, setCreating] = useState<"file" | "folder" | null>(null);
  const [problem, setProblem] = useState<string | null>(null);

  const create = async (kind: "file" | "folder", raw: string) => {
    const checked = checkPath(raw, allPaths);
    if ("error" in checked) return setProblem(checked.error);
    setProblem(null);
    try {
      if (kind === "file") {
        await save.mutateAsync({ path: checked.path, content: "" });
        setOpenPath(checked.path);
      } else {
        await change.mutateAsync({ action: "folders", body: { path: checked.path } });
      }
      setCreating(null);
    } catch (error) {
      setProblem(error instanceof Error ? error.message : "That didn't work.");
    }
  };

  const rename = async (from: string, raw: string) => {
    const checked = checkPath(raw, allPaths.filter((p) => p !== from && !p.startsWith(`${from}/`)));
    if ("error" in checked) return setProblem(checked.error);
    if (checked.path === from) return;
    await saveAll();
    try {
      await change.mutateAsync({ action: "move", body: { from_path: from, to_path: checked.path } });
      setProblem(null);
      if (openPath === from || openPath.startsWith(`${from}/`)) setOpenPath(checked.path + openPath.slice(from.length));
    } catch (error) {
      setProblem(error instanceof Error ? error.message : "That didn't work.");
    }
  };

  const remove = async (path: string, kind: "file" | "folder") => {
    if (!window.confirm(kind === "folder" ? `Delete the folder ${path} and everything in it?` : `Delete ${path}?`)) return;
    clearTimeout(timers.current[path]);
    setDrafts((d) => Object.fromEntries(Object.entries(d).filter(([p]) => p !== path && !p.startsWith(`${path}/`))));
    await change.mutateAsync({ action: "delete", body: { path } });
    if (openPath === path || openPath.startsWith(`${path}/`)) setOpenPath(files.find((f) => f.path === "README.md")?.path ?? "");
  };

  const tree = useMemo(() => buildTree(ws.entries), [ws.entries]);

  return (
    <div className="flex flex-col gap-5">
      <header className="flex flex-col gap-4 lg:flex-row lg:items-end lg:justify-between">
        <div className="flex min-w-0 flex-col gap-1.5">
          <MonoLabel>
            <Link href={`/investigations/${ws.investigation_id}`} className="hover:text-ink">Results</Link> /{" "}
            <Link href={`/ideas/${ws.candidate_id}`} className="hover:text-ink">{ws.title.length > 48 ? `${ws.title.slice(0, 48)}…` : ws.title}</Link> /{" "}
            <span className="text-ink">Workspace</span>
          </MonoLabel>
          <h1 className="display-m leading-tight">{ws.title}</h1>
          <p className="body-s text-ink-3">A starter project built from your research plan: fill in the TODOs, then run it.</p>
        </div>
        <div className="hidden flex-wrap items-center gap-2.5 lg:flex">
          <SaveBadge state={saveState} onRetry={() => void saveAll()} />
          <Downloads id={ws.id} />
          {running ? (
            <Button kind="secondary" onClick={() => runner.current?.stop()}>■ Stop</Button>
          ) : (
            <Button onClick={run} disabled={!runnable} title={runnable ? undefined : "Open a .py file to run it"}>
              ▶ Run {open && runnable ? open.path.split("/").pop() : ""}
            </Button>
          )}
        </div>
      </header>

      {/* phone: read and download */}
      <PhoneView ws={ws} files={files} />

      <div className={cx("hidden gap-4 lg:grid", side === "agent" ? "lg:grid-cols-[220px_minmax(0,1fr)_420px]" : "lg:grid-cols-[240px_minmax(0,1fr)_300px]")}>
        <Card className="flex flex-col gap-0.5 self-start p-2.5">
          <MonoLabel className="px-2.5 pb-1.5 pt-1">Files</MonoLabel>
          <Tree nodes={tree} openPath={openPath} onOpen={setOpenPath} onRename={rename} onDelete={remove} depth={0} />
          {creating ? (
            <NameInput placeholder={creating === "file" ? "analysis/explore.py" : "analysis"} onDone={(name) => void create(creating, name)}
              onCancel={() => { setCreating(null); setProblem(null); }} />
          ) : null}
          {problem ? <p role="alert" className="px-2.5 py-1 body-s text-red">{problem}</p> : null}
          <div className="flex flex-wrap gap-x-3.5 gap-y-1 px-2.5 pt-2">
            <button className="whitespace-nowrap body-s text-indigo hover:underline" onClick={() => setCreating("file")}>+ New file</button>
            <button className="whitespace-nowrap body-s text-indigo hover:underline" onClick={() => setCreating("folder")}>+ New folder</button>
          </div>
        </Card>

        <div className="flex min-w-0 flex-col gap-3">
          <Card className="overflow-hidden p-0">
            <div className="flex items-center gap-2 border-b border-line px-3.5 py-2">
              <span className="rounded-sm bg-surface-muted px-2.5 py-1 font-mono text-[12px]">{open?.path ?? "No file open"}</span>
              {open?.readonly ? <Pill>read-only · the run&apos;s evidence</Pill> : null}
              <span className="ml-auto body-s text-ink-3">{open ? `${languageOf(open.path) === "python" ? "Python" : languageOf(open.path) === "markdown" ? "Markdown" : "Text"}` : ""}</span>
            </div>
            {open ? (
              <CodeEditor key={`${open.path}:${editorVersion}`} value={contentOf(open)} language={languageOf(open.path)} readOnly={open.readonly}
                onChange={(value) => edit(open.path, value)} jump={errorAt && errorAt.path === open.path ? jump : null} />
            ) : <p className="body-m p-6 text-ink-3">Pick a file on the left, or make a new one.</p>}
          </Card>

          <Card className="flex flex-col gap-2.5 p-4">
            <div className="flex items-center gap-2">
              <MonoLabel>Output{lastRun ? ` · ${lastRun.path} · ${lastRun.stopped ? (lastRun.stopped === "timeout" ? "stopped after 60 s" : "stopped") : runTime(lastRun.seconds)}` : ""}</MonoLabel>
              <span className="ml-auto body-s text-ink-3">Python 3.13 in your browser</span>
            </div>
            <OutputView items={output} running={running} errorAt={errorAt}
              onGoTo={(line) => { if (errorAt) { setOpenPath(errorAt.path); setJump({ line }); } }} />
          </Card>
        </div>

        <div className="flex min-w-0 flex-col gap-3 self-start">
          <div role="tablist" className="flex gap-1">
            {(["plan", "agent"] as const).map((key) => (
              <button key={key} role="tab" aria-selected={side === key} onClick={() => setSide(key)}
                className={cx("rounded-pill px-3.5 py-1.5 label-s", side === key ? "bg-ink text-paper" : "text-ink-3 hover:text-ink")}>
                {key === "plan" ? "Plan" : "Agent"}
              </button>
            ))}
          </div>
          {side === "plan" ? <PlanPanel ws={ws} /> : (
            <Card className="p-3.5">
              <AgentPanel workspaceId={ws.id} openPath={open?.path ?? null} contentOf={agentContentOf} runFile={execute}
                beforeDecide={saveAll} afterWrite={afterWrite} />
            </Card>
          )}
        </div>
      </div>
    </div>
  );
}

function SaveBadge({ state, onRetry }: { state: SaveState; onRetry: () => void }) {
  if (state === "saving") return <Pill>Saving…</Pill>;
  if (state === "error") return <button onClick={onRetry}><Pill tone="red">Not saved · retry</Pill></button>;
  return <Pill tone="green">Saved</Pill>;
}

function Downloads({ id }: { id: string }) {
  return (
    <>
      <a href={`${API}/workspaces/${id}/export?format=zip`} className={buttonClass("secondary")}>Download .zip</a>
      <a href={`${API}/workspaces/${id}/export?format=ipynb`} className={buttonClass("ghost")} title="For Google Colab or Jupyter">Notebook</a>
    </>
  );
}

function Tree({ nodes, openPath, onOpen, onRename, onDelete, depth }: {
  nodes: TreeNode[];
  openPath: string;
  onOpen: (path: string) => void;
  onRename: (from: string, to: string) => Promise<void>;
  onDelete: (path: string, kind: "file" | "folder") => Promise<void>;
  depth: number;
}) {
  const [closed, setClosed] = useState<Set<string>>(new Set());
  const [renaming, setRenaming] = useState<string | null>(null);
  return (
    <ul className="flex flex-col">
      {nodes.map((n) => {
        const editable = !n.readonly && !isResearch(n.path);
        const isOpen = !closed.has(n.path);
        return (
          <li key={`${n.kind}:${n.path}`}>
            {renaming === n.path ? (
              <NameInput initial={n.path} onDone={(to) => { setRenaming(null); void onRename(n.path, to); }} onCancel={() => setRenaming(null)} />
            ) : (
              <div className={cx("group flex items-center gap-1.5 rounded-sm py-1.5 pr-1.5", n.kind === "file" && n.path === openPath ? "bg-accent-soft" : "hover:bg-paper")}
                style={{ paddingLeft: 10 + depth * 14 }}>
                <button className={cx("flex min-w-0 flex-1 items-center gap-1.5 text-left body-s", n.readonly ? "text-ink-2" : "text-ink",
                  n.kind === "file" && n.path === openPath && "font-semibold")}
                  onClick={() => (n.kind === "folder" ? setClosed((s) => { const next = new Set(s); if (next.has(n.path)) next.delete(n.path); else next.add(n.path); return next; }) : onOpen(n.path))}>
                  {n.kind === "folder" ? <span aria-hidden className="w-3 text-ink-3">{isOpen ? "▾" : "▸"}</span> : null}
                  <span className="truncate">{n.kind === "folder" ? `${n.name}/` : n.name}</span>
                  {n.kind === "folder" && n.readonly ? <span className="font-mono text-[10px] uppercase tracking-wide text-ink-3">read-only</span> : null}
                </button>
                {editable ? (
                  <span className="hidden gap-1 group-hover:flex group-focus-within:flex">
                    <button aria-label={`Rename ${n.path}`} title="Rename or move" className="px-1 text-ink-3 hover:text-ink" onClick={() => setRenaming(n.path)}>✎</button>
                    <button aria-label={`Delete ${n.path}`} title="Delete" className="px-1 text-ink-3 hover:text-red" onClick={() => void onDelete(n.path, n.kind)}>×</button>
                  </span>
                ) : null}
              </div>
            )}
            {n.kind === "folder" && isOpen && n.children.length ? (
              <Tree nodes={n.children} openPath={openPath} onOpen={onOpen} onRename={onRename} onDelete={onDelete} depth={depth + 1} />
            ) : null}
          </li>
        );
      })}
    </ul>
  );
}

function NameInput({ initial = "", placeholder, onDone, onCancel }: {
  initial?: string; placeholder?: string; onDone: (value: string) => void; onCancel: () => void;
}) {
  const [value, setValue] = useState(initial);
  return (
    <form className="px-1.5 py-1" onSubmit={(e) => { e.preventDefault(); onDone(value); }}>
      <input autoFocus value={value} placeholder={placeholder} onChange={(e) => setValue(e.target.value)}
        onKeyDown={(e) => { if (e.key === "Escape") onCancel(); }} onBlur={() => (value.trim() && value !== initial ? onDone(value) : onCancel())}
        aria-label="Name" className="w-full rounded-sm border border-line bg-surface px-2 py-1 font-mono text-[12px] focus:border-ink-3 focus:outline-none" />
    </form>
  );
}

function OutputView({ items, running, errorAt, onGoTo }: {
  items: OutputItem[]; running: boolean; errorAt: { path: string; line: number } | null; onGoTo: (line: number) => void;
}) {
  if (!items.length && !running) return <p className="body-s text-ink-3">Press Run to run the open file. What it prints and plots shows here.</p>;
  return (
    <div className="flex flex-col gap-2" aria-live="polite">
      {items.map((item, n) => item.kind === "image" ? (
        // eslint-disable-next-line @next/next/no-img-element
        <img key={n} src={`data:image/png;base64,${item.text}`} alt={`Figure ${n + 1}`} className="max-w-[520px] rounded-md border border-line bg-white" />
      ) : item.kind === "status" ? (
        <p key={n} role="status" className="body-s text-ink-2">{item.text}</p>
      ) : (
        <pre key={n} className={cx("whitespace-pre-wrap break-words font-mono text-[12.5px] leading-[1.6]",
          item.kind === "error" ? "text-red" : item.kind === "err" ? "text-amber" : "text-ink")}>{item.text}</pre>
      ))}
      {errorAt ? (
        <div><button className="body-s text-indigo hover:underline" onClick={() => onGoTo(errorAt.line)}>Go to line {errorAt.line} in {errorAt.path} →</button></div>
      ) : null}
      {running && !items.some((i) => i.kind === "status") ? <p className="body-s text-ink-3">Running…</p> : null}
    </div>
  );
}

function PlanPanel({ ws }: { ws: Workspace }) {
  const pkg = usePackage(ws.candidate_id, false);
  const question = pkg.data?.glance.find((r) => r.key === "Question")?.value;
  const timeline = pkg.data?.timeline ?? [];
  const week = (p: { first_week: number; last_week: number }) => (p.first_week === p.last_week ? `Wk ${p.first_week}` : `Wk ${p.first_week}–${p.last_week}`);
  return (
    <div className="flex flex-col gap-3">
      <Card className="flex flex-col gap-2.5 p-4">
        <MonoLabel>Your plan</MonoLabel>
        {question ? <p className="body-s">{question}</p> : <p className="body-s text-ink-3">{pkg.isPending ? "Loading…" : "The plan is in research/plan.md."}</p>}
        {timeline.length ? (
          <>
            <MonoLabel className="pt-1">Timeline · {timeline.reduce((s, p) => s + p.weeks, 0)} weeks</MonoLabel>
            <ul className="flex flex-col gap-1.5">
              {timeline.map((p, n) => (
                <li key={n} className="flex items-baseline gap-2 body-s">
                  <span className="w-[62px] shrink-0 font-mono text-[11px] text-ink-3">{week(p)}</span>
                  <span className="min-w-0">{p.phase.length > 70 ? `${p.phase.slice(0, 70)}…` : p.phase}</span>
                </li>
              ))}
            </ul>
          </>
        ) : null}
        <Link href={`/ideas/${ws.candidate_id}/package`} className="body-s text-indigo hover:underline">Open the research package →</Link>
      </Card>
      <Card className="flex flex-col gap-2 p-4">
        <MonoLabel>Research context</MonoLabel>
        <p className="body-s text-ink-2">
          research/ holds the run&apos;s evidence, read-only: the plan, the verdicts, every paper read with its quotes, and the
          Skeptic&apos;s challenges. The coding agent (the Agent tab) works from it too.
        </p>
      </Card>
      <p className="rounded-md bg-amber-soft px-3.5 py-3 body-s text-ink-2">
        Runs in your browser: numpy, pandas, scikit-learn, matplotlib. For GPUs or big data, download the notebook and open it in Colab.
      </p>
    </div>
  );
}

function PhoneView({ ws, files }: { ws: Workspace; files: WorkspaceEntry[] }) {
  const [open, setOpen] = useState<string | null>(null);
  const shown = files.find((f) => f.path === open);
  return (
    <div className="flex flex-col gap-3 lg:hidden">
      <p className="rounded-md bg-amber-soft px-3.5 py-3 body-s text-ink-2">Editing and running work best on a computer. Here you can read the files and download the project.</p>
      <Card className="flex flex-col p-1.5">
        {files.map((f) => (
          <button key={f.path} className="flex items-center justify-between rounded-sm px-3 py-2.5 text-left body-m hover:bg-paper" onClick={() => setOpen(open === f.path ? null : f.path)}>
            <span className={cx("truncate", f.readonly && "text-ink-2")}>{f.path}</span><span aria-hidden className="text-ink-3">{open === f.path ? "▾" : "›"}</span>
          </button>
        ))}
      </Card>
      {shown ? <pre className="max-h-[420px] overflow-auto rounded-md border border-line bg-surface p-3 font-mono text-[12px]">{shown.content}</pre> : null}
      <a href={`${API}/workspaces/${ws.id}/export?format=zip`} className={buttonClass("primary", "justify-center")}>Download the project (.zip)</a>
      <a href={`${API}/workspaces/${ws.id}/export?format=ipynb`} className="body-s text-indigo">Or as a notebook, to open in Google Colab →</a>
    </div>
  );
}
