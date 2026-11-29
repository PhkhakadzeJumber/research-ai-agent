/**
 * The workspace's Agent tab (Figma page 9, W5): a conversation with the coding agent, which knows the run's research
 * (plan, verdicts, Skeptic, papers) and the project's files.
 *
 * It proposes changes; nothing is written until the user accepts. Each change shows what it does and why, the papers
 * it follows, and a line-by-line diff, with Accept / Reject (a reason helps the agent's next try) and Undo after
 * accepting; "Accept all" / "Reject all" decide a batch. When it suggests running a file, a Run button runs it in the
 * browser and the output goes back to the agent. Papers appear as [P3] chips with their titles from the database.
 */
"use client";

import Link from "next/link";
import { Fragment, useEffect, useRef, useState } from "react";

import { Button, Pill, cx } from "@/components/ui";
import { useAgent, useAgentDecide, useAgentRun, useAgentSend, type AgentConversation, type AgentMessage } from "@/lib/api/hooks";
import { diffCounts, lineDiff, withContext } from "@/lib/diff";

type Paper = AgentConversation["papers"][number];

export function AgentPanel({ workspaceId, openPath, contentOf, runFile, beforeDecide, afterWrite }: {
  workspaceId: string;
  openPath: string | null;
  /** A file's current content (unsaved edits included), or null if it doesn't exist. */
  contentOf: (path: string) => string | null;
  /** Runs a file in the browser (the workspace's runner, its output shown below the editor too). */
  runFile: (path: string) => Promise<{ ok: boolean; output: string }>;
  /** Saves pending edits before a change is written over them. */
  beforeDecide: () => Promise<void>;
  /** A file the agent's change wrote (accepted or undone): the editor shows the new content. */
  afterWrite: (path: string) => void;
}) {
  const agent = useAgent(workspaceId);
  const send = useAgentSend(workspaceId);
  const [text, setText] = useState("");
  const bottom = useRef<HTMLDivElement | null>(null);
  const messages = agent.data?.messages ?? [];
  const thinking = messages.some((m) => m.status === "thinking");
  useEffect(() => { bottom.current?.scrollIntoView({ block: "nearest" }); }, [messages.length, thinking]);

  const submit = () => {
    if (!text.trim() || thinking) return;
    send.mutate({ text: text.trim(), open_path: openPath }, { onSuccess: () => setText("") });
  };
  const papers = new Map((agent.data?.papers ?? []).map((p) => [p.label, p]));
  const limit = agent.data ? `${agent.data.used_today} of ${agent.data.per_day} answers today` : "";

  return (
    <div className="flex flex-col gap-3">
      <div className="flex max-h-[680px] min-h-[260px] flex-col gap-3 overflow-y-auto pr-1">
        {agent.isPending ? <p className="body-s text-ink-3">Loading…</p> : null}
        {!agent.isPending && messages.length === 0 ? (
          <div className="flex flex-col gap-2 rounded-md bg-paper p-3 body-s text-ink-2">
            <span className="font-semibold text-ink">Ask the agent to build the research with you.</span>
            <span>It knows your plan, the verdicts, the Skeptic&apos;s challenges, every paper read, and your files. Try:</span>
            {["Fill in evaluate.py from the plan's experiment design", "Explain what experiment.py does", "Why might the baseline win? Check the papers"].map((s) => (
              <button key={s} className="text-left text-indigo hover:underline" onClick={() => setText(s)}>“{s}”</button>
            ))}
          </div>
        ) : null}
        {messages.map((m) => (
          <MessageView key={m.id} m={m} papers={papers} workspaceId={workspaceId} contentOf={contentOf} runFile={runFile}
            beforeDecide={beforeDecide} afterWrite={afterWrite} busy={thinking} />
        ))}
        <div ref={bottom} />
      </div>
      {send.error ? <p role="alert" className="body-s text-red">{send.error instanceof Error ? send.error.message : "That didn't work."}</p> : null}
      <form className="flex items-end gap-2 rounded-md border border-line bg-surface p-2" onSubmit={(e) => { e.preventDefault(); submit(); }}>
        <textarea value={text} onChange={(e) => setText(e.target.value)} rows={2} maxLength={2000} aria-label="Ask the agent"
          onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); submit(); } }}
          placeholder="Ask the agent… it reads your plan, the papers and your files, proposes changes and suggests runs"
          className="min-w-0 flex-1 resize-none bg-transparent px-1.5 py-1 body-s focus:outline-none" />
        <Button type="submit" disabled={!text.trim() || thinking || send.isPending} aria-label="Send">↑</Button>
      </form>
      <p className="body-s text-ink-3">Every change waits for your Accept. The agent cites papers only from research/. {limit}</p>
    </div>
  );
}

function Chip({ children, tone = "indigo" }: { children: React.ReactNode; tone?: "indigo" | "green" | "red" }) {
  return (
    <span className={cx("inline-flex w-fit rounded-sm px-2 py-0.5 font-mono text-[11.5px]",
      { indigo: "bg-indigo-soft text-indigo", green: "bg-green-soft text-green", red: "bg-red-soft text-red" }[tone])}>
      {children}
    </span>
  );
}

/** The reply with each [P3] shown as a chip naming the paper (its title from the database). */
function Reply({ text, papers }: { text: string; papers: Map<string, Paper> }) {
  const parts = text.split(/(\[P\d{1,3}\])/g);
  return (
    <p className="whitespace-pre-wrap body-s">
      {parts.map((part, n) => {
        const label = part.match(/^\[(P\d{1,3})\]$/)?.[1];
        const paper = label ? papers.get(label) : undefined;
        if (!label) return <Fragment key={n}>{part}</Fragment>;
        return paper ? (
          <Link key={n} href={`/library/${paper.id}`} title={paper.title} className="mx-0.5 rounded-sm bg-indigo-soft px-1.5 py-0.5 font-mono text-[11px] text-indigo hover:underline">
            {label} · {paper.title.length > 38 ? `${paper.title.slice(0, 38)}…` : paper.title} ({paper.year ?? "n.d."})
          </Link>
        ) : <Fragment key={n}>{part}</Fragment>;
      })}
    </p>
  );
}

function MessageView({ m, papers, workspaceId, contentOf, runFile, beforeDecide, afterWrite, busy }: {
  m: AgentMessage; papers: Map<string, Paper>; workspaceId: string; contentOf: (path: string) => string | null;
  runFile: (path: string) => Promise<{ ok: boolean; output: string }>; beforeDecide: () => Promise<void>;
  afterWrite: (path: string) => void; busy: boolean;
}) {
  const decide = useAgentDecide(workspaceId);
  const sendRun = useAgentRun(workspaceId);
  const [running, setRunning] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);

  if (m.role === "user") return <div className="ml-6 rounded-md bg-surface-muted px-3 py-2 body-s whitespace-pre-wrap">{m.text}</div>;
  if (m.role === "run") {
    return (
      <details className="flex flex-col gap-1">
        <summary className="cursor-pointer"><Chip tone={m.ok ? "green" : "red"}>ran {m.path} · {m.ok ? "no errors" : "error"}</Chip></summary>
        <pre className="mt-1.5 max-h-48 overflow-auto rounded-sm bg-paper p-2 font-mono text-[11.5px] whitespace-pre-wrap">{m.output}</pre>
      </details>
    );
  }
  if (m.status === "thinking") {
    return <p role="status" className="body-s text-ink-3">Eureka agent is thinking… reading your plan, the evidence and your files.</p>;
  }
  if (m.status === "failed") return <p role="alert" className="body-s text-red">{m.error ?? "The agent couldn't answer."}</p>;

  const pending = m.edits.map((e, n) => (e.status === "proposed" ? n : -1)).filter((n) => n >= 0);
  const act = async (index: number, action: "accept" | "reject" | "undo", reason?: string) => {
    setProblem(null);
    if (action !== "reject") await beforeDecide();
    try {
      const updated = await decide.mutateAsync({ message_id: m.id, index, action, reason });
      if (action !== "reject") afterWrite(updated.edits[index].path);
    } catch (error) {
      setProblem(error instanceof Error ? error.message : "That didn't work.");
    }
  };
  const all = async (action: "accept" | "reject") => { for (const n of pending) await act(n, action); };
  const run = async () => {
    if (!m.run) return;
    setRunning(true);
    const result = await runFile(m.run);
    setRunning(false);
    sendRun.mutate({ message_id: m.id, path: m.run, ok: result.ok, output: result.output.slice(-20_000) });
  };

  return (
    <div className="flex flex-col gap-2">
      <span className="font-mono text-[11px] uppercase tracking-wide text-ink-3">Eureka agent</span>
      {m.reads.length || m.searches.length ? (
        <div className="flex flex-wrap gap-1.5">
          {m.reads.map((r) => <Chip key={r}>read {r}</Chip>)}
          {m.searches.map((s) => <Chip key={s}>searched research/ for “{s}”</Chip>)}
        </div>
      ) : null}
      <Reply text={m.reply ?? ""} papers={papers} />
      {m.dropped ? <p className="body-s text-amber">{m.dropped} change{m.dropped === 1 ? "" : "s"} to research/ or too large were left out.</p> : null}
      {m.edits.length ? (
        <div className="flex flex-col gap-2">
          {m.summary ? <p className="body-s font-semibold">{m.summary}</p> : null}
          {pending.length > 1 ? (
            <div className="flex gap-2">
              <Button kind="primary" disabled={decide.isPending} onClick={() => void all("accept")}>Accept all</Button>
              <Button kind="secondary" disabled={decide.isPending} onClick={() => void all("reject")}>Reject all</Button>
            </div>
          ) : null}
          {m.edits.map((e, n) => (
            <ChangeCard key={n} index={n} total={m.edits.length} edit={e} before={contentOf(e.path)} papers={papers}
              busy={decide.isPending} onDecide={(action, reason) => void act(n, action, reason)} />
          ))}
        </div>
      ) : null}
      {problem ? <p role="alert" className="body-s text-red">{problem}</p> : null}
      {m.run && !m.ran ? (
        <div className="flex flex-wrap items-center gap-2">
          <Button kind="secondary" disabled={running || busy || sendRun.isPending} onClick={() => void run()}>
            {running ? "Running…" : `▶ Run ${m.run}`}
          </Button>
          <span className="body-s text-ink-3">{pending.length ? "Decide the changes first, or run as it is." : "The output goes back to the agent."}</span>
        </div>
      ) : null}
    </div>
  );
}

function ChangeCard({ index, total, edit, before, papers, busy, onDecide }: {
  index: number; total: number; edit: AgentMessage["edits"][number]; before: string | null; papers: Map<string, Paper>;
  busy: boolean; onDecide: (action: "accept" | "reject" | "undo", reason?: string) => void;
}) {
  const [rejecting, setRejecting] = useState(false);
  const [reason, setReason] = useState("");
  const [showAll, setShowAll] = useState(false);
  const proposed = edit.status === "proposed";
  const lines = proposed ? lineDiff(before, edit.content) : [];
  const { added, removed } = diffCounts(lines);
  const shown = withContext(lines);
  const visible = showAll ? shown : shown.slice(0, 40);
  const status = { proposed: null, accepted: <Pill tone="green">accepted</Pill>, rejected: <Pill tone="red">rejected</Pill>, undone: <Pill>undone</Pill> }[edit.status];
  return (
    <div className="flex flex-col gap-1.5 rounded-md border border-line bg-surface p-2.5">
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-mono text-[11px] text-ink-3">Change {index + 1} of {total}</span>
        <span className="font-mono text-[12px] font-semibold">{edit.path}</span>
        {proposed ? <span className="font-mono text-[11px] text-ink-3">{before === null ? "new file · " : ""}<span className="text-green">+{added}</span> <span className="text-red">−{removed}</span></span> : null}
        <span className="ml-auto">{status}</span>
      </div>
      <p className="body-s"><span className="font-semibold">What:</span> {edit.what}</p>
      <p className="body-s text-ink-2"><span className="font-semibold text-ink">Why:</span> {edit.why}</p>
      {edit.papers.length ? (
        <div className="flex flex-wrap gap-1">{edit.papers.map((p) => {
          const paper = papers.get(p);
          return <span key={p} title={paper?.title} className="rounded-sm bg-indigo-soft px-1.5 py-0.5 font-mono text-[11px] text-indigo">{p}{paper ? ` · ${paper.title.slice(0, 30)}…` : ""}</span>;
        })}</div>
      ) : null}
      {edit.status === "rejected" && edit.reason ? <p className="body-s text-ink-3">Your reason: {edit.reason}</p> : null}
      {proposed ? (
        <>
          <pre className="max-h-72 overflow-auto rounded-sm border border-line font-mono text-[11.5px] leading-[1.55]" aria-label={`Changes to ${edit.path}`}>
            {visible.map((l, n) => l.kind === "gap" ? (
              <div key={n} className="bg-paper px-2 text-ink-3">⋯ {l.count} unchanged line{l.count === 1 ? "" : "s"}</div>
            ) : (
              <div key={n} className={cx("px-2 whitespace-pre-wrap", l.kind === "add" && "bg-green-soft text-green", l.kind === "remove" && "bg-red-soft text-red")}>
                {l.kind === "add" ? "+ " : l.kind === "remove" ? "− " : "  "}{l.text}
              </div>
            ))}
          </pre>
          {shown.length > 40 && !showAll ? <button className="w-fit body-s text-indigo hover:underline" onClick={() => setShowAll(true)}>Show all {shown.length} lines</button> : null}
          {rejecting ? (
            <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); onDecide("reject", reason); setRejecting(false); }}>
              <input autoFocus value={reason} onChange={(e) => setReason(e.target.value)} maxLength={300} aria-label="Why reject (optional)"
                placeholder="Why? (optional, helps the agent)" className="min-w-0 flex-1 rounded-sm border border-line px-2 py-1 body-s focus:border-ink-3 focus:outline-none" />
              <Button kind="secondary" type="submit">Reject</Button>
            </form>
          ) : (
            <div className="flex gap-2">
              <Button kind="primary" disabled={busy} onClick={() => onDecide("accept")}>Accept</Button>
              <Button kind="secondary" disabled={busy} onClick={() => setRejecting(true)}>Reject</Button>
            </div>
          )}
        </>
      ) : edit.status === "accepted" ? (
        <div><button className="body-s text-indigo hover:underline" disabled={busy} onClick={() => onDecide("undo")}>Undo this change</button></div>
      ) : null}
    </div>
  );
}
