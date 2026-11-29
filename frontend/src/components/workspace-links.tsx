/**
 * The ways into a research workspace (Figma pages 5 and 6): "Start the research →" on the research package, "Open
 * workspace" on the idea page, and the Library's Workspaces list. Kept apart from components/workspace.tsx, so those
 * pages don't load the editor.
 */
"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";

import { Button, ButtonLink, Card, ErrorNote, MonoLabel, Pill } from "@/components/ui";
import { useStartWorkspace, useWorkspaces, type WorkspaceSummary } from "@/lib/api/hooks";
import { runTime } from "@/lib/workspace";

/** Creates the idea's workspace from its research package (or opens the existing one) and goes there. */
export function StartResearch({ ideaId }: { ideaId: string }) {
  const start = useStartWorkspace(ideaId);
  const router = useRouter();
  return (
    <span className="flex flex-col items-start gap-1.5">
      <Button kind="accent" disabled={start.isPending} onClick={() => start.mutate(undefined, { onSuccess: (ws) => router.push(`/workspaces/${ws.id}`) })}>
        {start.isPending ? "Preparing the workspace…" : "Start the research →"}
      </Button>
      <ErrorNote error={start.error} />
    </span>
  );
}

/** "Open workspace", once the idea has one. */
export function OpenWorkspace({ ideaId }: { ideaId: string }) {
  const workspaces = useWorkspaces();
  const mine = workspaces.data?.find((w) => w.candidate_id === ideaId);
  return mine ? <ButtonLink href={`/workspaces/${mine.id}`} kind="secondary">Open workspace</ButtonLink> : null;
}

const MODES: Record<string, string> = { evaluate: "Evaluate my idea", discover: "Find me an idea" };

function lastRunPill(w: WorkspaceSummary) {
  if (!w.last_run) return <Pill>not run yet</Pill>;
  return w.last_run.status === "ok"
    ? <Pill tone="green">ran fine · {runTime(w.last_run.seconds ?? 0)}</Pill>
    : <Pill tone="red">error in {w.last_run.path}</Pill>;
}

/** The Library's Workspaces tab. */
export function WorkspaceList() {
  const workspaces = useWorkspaces();
  if (workspaces.isPending) return <p className="body-s text-ink-3">Loading…</p>;
  if (workspaces.error) return <ErrorNote error={workspaces.error} />;
  if (!workspaces.data.length) {
    return (
      <Card className="flex flex-col gap-1.5">
        <span className="heading-s">No workspaces yet</span>
        <span className="body-s text-ink-2">Open an idea&apos;s research package and press “Start the research →”: Eureka builds a starter project from the plan.</span>
      </Card>
    );
  }
  return (
    <div className="flex flex-col gap-3">
      {workspaces.data.map((w) => (
        <Link key={w.id} href={`/workspaces/${w.id}`} className="block rounded-lg focus-visible:outline-offset-4">
          <Card className="flex items-center gap-4 p-5 transition hover:border-ink-3">
            <div className="flex min-w-0 flex-1 flex-col gap-1.5">
              <MonoLabel>{MODES[w.mode] ?? w.mode}</MonoLabel>
              <h2 className="heading-m text-lg">{w.title}</h2>
              <div className="flex flex-wrap items-center gap-2.5">
                {lastRunPill(w)}
                <span className="body-s text-ink-3">{w.files} files · edited {new Date(w.updated_at).toLocaleDateString()}</span>
              </div>
            </div>
            <span className="body-s font-semibold text-ink-2">Open →</span>
          </Card>
        </Link>
      ))}
    </div>
  );
}
