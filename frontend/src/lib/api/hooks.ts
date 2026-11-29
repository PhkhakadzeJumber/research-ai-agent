/**
 * React Query hooks for the API (step 10a): one place that knows each route, its response type and when its data
 * goes stale. Pages use these instead of calling fetch themselves.
 */
"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, type Schemas } from "./client";

export type Me = Schemas["Me"];
export type Profile = Schemas["ProfileOut"];
export type ResearchLimits = Schemas["ResearchLimits"];

export const keys = {
  me: ["me"] as const,
  profile: ["profile"] as const,
};

export function useMe() {
  return useQuery({ queryKey: keys.me, queryFn: () => api<Me>("/auth/me"), retry: false, staleTime: 15_000 });
}

export type Billing = Schemas["Billing"];
export type Plans = Schemas["Plans"];

/** The plan, credits and credit history (Profile → Plan & billing; step P4). */
export function useBilling() {
  return useQuery({ queryKey: ["billing"], queryFn: () => api<Billing>("/billing") });
}

export type Manage = Schemas["Manage"];

/** Buys Pro or a top-up (step C): sends only what a receipt shows, never the card number. */
export function useCheckout() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: Schemas["CheckoutRequest"]) => api<Schemas["PlanInfo"]>("/billing/checkout", { method: "POST", body }),
    onSuccess: () => {
      client.invalidateQueries({ queryKey: keys.me });
      client.invalidateQueries({ queryKey: ["billing"] });
    },
  });
}

/** The subscription, the card on file and the invoices (Manage billing). */
export function useManage() {
  return useQuery({ queryKey: ["billing", "manage"], queryFn: () => api<Manage>("/billing/manage") });
}

function usePlanChange(path: "/billing/cancel" | "/billing/renew") {
  const client = useQueryClient();
  return useMutation({
    mutationFn: () => api<Manage>(path, { method: "POST" }),
    onSuccess: (manage) => {
      client.setQueryData(["billing", "manage"], manage);
      client.invalidateQueries({ queryKey: keys.me });
    },
  });
}

export const useCancelPlan = () => usePlanChange("/billing/cancel");
export const useRenewPlan = () => usePlanChange("/billing/renew");

/** What the plans include and cost: public, for the Pricing page. */
export function usePlans() {
  return useQuery({ queryKey: ["plans"], queryFn: () => api<Plans>("/plans"), staleTime: 3_600_000 });
}

export function useLogin() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: Schemas["LoginRequest"]) => api<Me>("/auth/login", { method: "POST", body }),
    onSuccess: (me) => client.setQueryData(keys.me, me),
  });
}

export function useSignup() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: Schemas["SignupRequest"]) => api<Me>("/auth/signup", { method: "POST", body }),
    onSuccess: (me) => client.setQueryData(keys.me, me),
  });
}

export function useLogout() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: () => api<void>("/auth/logout", { method: "POST" }),
    onSettled: () => client.clear(),
  });
}

// --- emailed links (step B) ------------------------------------------------------------------------------------

export function useResendVerification() {
  return useMutation({ mutationFn: () => api<void>("/auth/verify-email/send", { method: "POST" }) });
}

export function useVerifyEmail() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (token: string) => api<void>("/auth/verify-email", { method: "POST", body: { token } }),
    onSuccess: () => client.invalidateQueries({ queryKey: keys.me }),
  });
}

export function useRequestReset() {
  return useMutation({ mutationFn: (email: string) => api<void>("/auth/password-reset/request", { method: "POST", body: { email } }) });
}

export function useResetPassword() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: Schemas["PasswordReset"]) => api<Me>("/auth/password-reset", { method: "POST", body }),
    onSuccess: (me) => client.setQueryData(keys.me, me),
  });
}

export function useProfile() {
  return useQuery({ queryKey: keys.profile, queryFn: () => api<Profile>("/profile") });
}

export function useSaveProfile() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: Schemas["ProfileUpdate"]) => api<Profile>("/profile", { method: "PUT", body }),
    onSuccess: (profile) => {
      client.setQueryData(keys.profile, profile);
      client.invalidateQueries({ queryKey: keys.me });
    },
  });
}

export function useChangePassword() {
  return useMutation({
    mutationFn: (body: Schemas["PasswordChange"]) => api<void>("/auth/password", { method: "POST", body }),
  });
}

// --- investigations: starting, clarifying, watching (step 10b) --------------------------------------------------

export type Investigation = Schemas["InvestigationDetail"];
export type InvestigationSummary = Schemas["InvestigationSummary"];
export type Clarification = Schemas["Clarification"];
export type Progress = Schemas["Progress"];
export type ProgressEvent = Schemas["ProgressEventOut"];
export type NewEvaluation = Schemas["EvaluateRequest"];
export type NewDiscovery = Schemas["DiscoverRequest"];

export const investigationKeys = {
  detail: (id: string) => ["investigation", id] as const,
  clarification: (id: string) => ["investigation", id, "clarification"] as const,
  progress: (id: string) => ["investigation", id, "progress"] as const,
  activity: (id: string) => ["investigation", id, "activity"] as const,
};

/** One investigation; refreshed every few seconds while a run works on it, so the page follows the stage. */
export function useInvestigation(id: string, enabled = true) {
  return useQuery({
    queryKey: investigationKeys.detail(id),
    queryFn: () => api<Investigation>(`/investigations/${id}`),
    enabled: enabled && Boolean(id),
    refetchInterval: (query) => (query.state.data && query.state.data.run !== "idle" ? 4_000 : false),
  });
}

export function useClarification(id: string, enabled = true) {
  return useQuery({
    queryKey: investigationKeys.clarification(id),
    queryFn: () => api<Clarification>(`/investigations/${id}/clarification`),
    enabled,
  });
}

export function useProgress(id: string, running: boolean) {
  return useQuery({
    queryKey: investigationKeys.progress(id),
    queryFn: () => api<Progress>(`/investigations/${id}/progress`),
    refetchInterval: running ? 10_000 : false,
  });
}

export function useActivity(id: string) {
  return useQuery({
    queryKey: investigationKeys.activity(id),
    queryFn: () => api<Schemas["Activity"]>(`/investigations/${id}/activity?limit=500`),
  });
}

function useRefreshInvestigation() {
  const client = useQueryClient();
  return (id: string, summary?: InvestigationSummary) => {
    if (summary) client.setQueryData(investigationKeys.detail(id), (old: Investigation | undefined) => (old ? { ...old, ...summary } : old));
    client.invalidateQueries({ queryKey: keys.me }); // credits were reserved or returned
    return client.invalidateQueries({ queryKey: ["investigation", id] });
  };
}

export function useCreateInvestigation() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: NewEvaluation | NewDiscovery) =>
      api<InvestigationSummary>("/investigations", { method: "POST", body: body as Record<string, unknown> }),
    onSuccess: () => {
      client.invalidateQueries({ queryKey: keys.me });
      return client.invalidateQueries({ queryKey: ["investigations"] });
    },
  });
}

export function useCreateFromDocument() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (form: FormData) => api<InvestigationSummary>("/investigations/document", { method: "POST", body: form }),
    onSuccess: () => {
      client.invalidateQueries({ queryKey: keys.me });
      return client.invalidateQueries({ queryKey: ["investigations"] });
    },
  });
}

export function useAnswerClarification(id: string) {
  const refresh = useRefreshInvestigation();
  return useMutation({
    mutationFn: (body: Schemas["ClarificationAnswer"]) =>
      api<InvestigationSummary>(`/investigations/${id}/clarification`, { method: "POST", body }),
    onSuccess: (summary) => refresh(id, summary),
  });
}

export function useStop(id: string) {
  const refresh = useRefreshInvestigation();
  return useMutation({
    mutationFn: () => api<InvestigationSummary>(`/investigations/${id}/stop`, { method: "POST" }),
    onSuccess: (summary) => refresh(id, summary),
  });
}

// --- results, ideas, research packages, the list (step 10c) ----------------------------------------------------

export type Results = Schemas["Results"];
export type RankedIdea = Schemas["RankedIdea"];
export type Landscape = Schemas["Landscape"];
export type CandidateDetail = Schemas["CandidateDetail"];
export type Matrix = Schemas["Matrix"];
export type ClaimOut = Schemas["ClaimOut"];
export type SkepticLog = Schemas["SkepticLog"];
export type ResearchPackage = Schemas["ResearchPackageOut"];

export function useResults(id: string, enabled = true) {
  return useQuery({ queryKey: ["investigation", id, "results"], queryFn: () => api<Results>(`/investigations/${id}/results`), enabled });
}

export function useLandscape(id: string, enabled: boolean) {
  return useQuery({ queryKey: ["investigation", id, "landscape"], queryFn: () => api<Landscape>(`/investigations/${id}/landscape`), enabled });
}

// --- the step pages (Figma pages 3 and 4) ------------------------------------------------------------------------

/** The stepper; refreshed every 3 s while a run works, so a step finishing shows (and auto-advance can follow). */
export function useSteps(id: string, live: boolean) {
  return useQuery({
    queryKey: ["investigation", id, "steps"],
    queryFn: () => api<Schemas["Steps"]>(`/investigations/${id}/steps`),
    refetchInterval: live ? 3_000 : false,
  });
}

/** Local only (EUREKA_DEV_REPLAY): whether a finished run can be replayed live, without AI calls. */
export function useReplayEnabled() {
  return useQuery({ queryKey: ["dev", "replay"], queryFn: () => api<Schemas["ReplayStatus"]>("/dev/replay"), staleTime: Infinity });
}

export function useStartReplay(id: string) {
  return useMutation({ mutationFn: () => api<Schemas["ReplayStarted"]>(`/dev/replay/${id}`, { method: "POST" }) });
}

/** One step's page (a Mode 2 finalist's own steps: `candidate`); refreshed while it runs. */
export function useStepPage(id: string, key: string, candidate: string | null, live: boolean) {
  return useQuery({
    queryKey: ["investigation", id, "step", key, candidate],
    queryFn: () => api<Schemas["StepPage"]>(`/investigations/${id}/steps/${key}${candidate ? `?candidate=${candidate}` : ""}`),
    refetchInterval: live ? 3_000 : false,
  });
}

export function useInvestigations(status: string | null) {
  return useQuery({
    queryKey: ["investigations", status],
    queryFn: () => api<Schemas["Page_InvestigationSummary_"]>(`/investigations?limit=100${status ? `&status=${status}` : ""}`),
    refetchInterval: (query) => (query.state.data?.items.some((i) => i.run !== "idle") ? 8_000 : false),
  });
}

export const ideaKeys = {
  detail: (id: string) => ["idea", id] as const,
  part: (id: string, part: string) => ["idea", id, part] as const,
};

/** `live`: a run is working on this idea, so its preliminary verdicts can change: checked again every 5 s. */
export function useIdea(id: string, live = false) {
  return useQuery({ queryKey: ideaKeys.detail(id), queryFn: () => api<CandidateDetail>(`/candidates/${id}`), enabled: Boolean(id),
    refetchInterval: live ? 5_000 : false });
}

export function useIdeaPart<T>(id: string, part: "matrix" | "claims" | "challenges", enabled: boolean) {
  return useQuery({ queryKey: ideaKeys.part(id, part), queryFn: () => api<T>(`/candidates/${id}/${part}`), enabled });
}

/** Whether to check for the package again: while it's being written, until it arrives (fixed after hand testing: polling
 * stopped when the run ended, so a package saved after the last check never showed and the page said "Writing" forever). */
export const packagePoll = (waiting: boolean, pkg: unknown) => (waiting && !pkg ? 5_000 : false);

/** The latest research package, or null if none was written yet (a 404 here is an answer, not an error). */
export function usePackage(id: string, waiting: boolean) {
  return useQuery({
    queryKey: ideaKeys.part(id, "proposal"),
    queryFn: async () => {
      try {
        return await api<ResearchPackage>(`/candidates/${id}/proposal`);
      } catch (error) {
        if (error instanceof Error && "status" in error && (error as { status: number }).status === 404) return null;
        throw error;
      }
    },
    refetchInterval: (query) => packagePoll(waiting, query.state.data),
  });
}

export function useWritePackage(ideaId: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: () => api<InvestigationSummary>(`/candidates/${ideaId}/proposal`, { method: "POST" }),
    onSuccess: (summary) => {
      client.invalidateQueries({ queryKey: keys.me });
      client.invalidateQueries({ queryKey: ["investigation", summary.id] });
      client.invalidateQueries({ queryKey: ideaKeys.part(ideaId, "proposal") });
    },
  });
}

// --- the library (step 10d) -----------------------------------------------------------------------------------------

export type LibraryPaper = Schemas["LibraryPaper"];
export type PaperDetail = Schemas["PaperDetail"];
export type LibraryFilters = { q: string; read: boolean | null; used: boolean | null; yearFrom: number | null };

export function libraryQuery(f: LibraryFilters, offset: number, limit = 20) {
  const params = new URLSearchParams({ limit: String(limit), offset: String(offset) });
  if (f.q.trim()) params.set("q", f.q.trim());
  if (f.read !== null) params.set("read", String(f.read));
  if (f.used !== null) params.set("used", String(f.used));
  if (f.yearFrom) params.set("year_from", String(f.yearFrom));
  return `/papers?${params}`;
}

export function useLibrary(filters: LibraryFilters, pages: number) {
  return useQuery({
    queryKey: ["library", filters, pages],
    queryFn: () => api<Schemas["Page_LibraryPaper_"]>(libraryQuery(filters, 0, 20 * pages)),
    placeholderData: (previous) => previous, // keep the list on screen while a new search loads
  });
}

export function usePaper(id: string) {
  return useQuery({ queryKey: ["paper", id], queryFn: () => api<PaperDetail>(`/papers/${id}`) });
}

export function useResume(id: string) {
  const refresh = useRefreshInvestigation();
  return useMutation({
    mutationFn: (budget_usd?: number) =>
      api<InvestigationSummary>(`/investigations/${id}/resume`, { method: "POST", body: budget_usd ? { budget_usd } : {} }),
    onSuccess: (summary) => refresh(id, summary),
  });
}

// --- the research workspace (Figma page 9) -------------------------------------------------------------------------

export type Workspace = Schemas["WorkspaceOut"];
export type WorkspaceSummary = Schemas["WorkspaceSummary"];
export type WorkspaceEntry = Schemas["WorkspaceFileOut"];

const workspaceKeys = { list: ["workspaces"] as const, one: (id: string) => ["workspace", id] as const };

export function useWorkspaces() {
  return useQuery({ queryKey: workspaceKeys.list, queryFn: () => api<WorkspaceSummary[]>("/workspaces") });
}

export function useWorkspace(id: string) {
  return useQuery({ queryKey: workspaceKeys.one(id), queryFn: () => api<Workspace>(`/workspaces/${id}`), enabled: Boolean(id) });
}

/** Start the research: creates the idea's workspace from its research package, or opens the existing one. */
export function useStartWorkspace(ideaId: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: () => api<Workspace>(`/candidates/${ideaId}/workspace`, { method: "POST" }),
    onSuccess: (ws) => {
      client.setQueryData(workspaceKeys.one(ws.id), ws);
      client.invalidateQueries({ queryKey: workspaceKeys.list });
    },
  });
}

/** Saves one file; the cached workspace gets the new content without a refetch (autosave runs often). A refetch still
 * loading (after a new folder, say) is cancelled first: it was asked before this save and would overwrite it with the
 * old list (found in the browser test: a file made right after its folder vanished until a reload). */
export function useSaveWorkspaceFile(id: string) {
  const client = useQueryClient();
  return useMutation({
    onMutate: () => client.cancelQueries({ queryKey: workspaceKeys.one(id) }),
    mutationFn: (file: { path: string; content: string }) => api<WorkspaceEntry>(`/workspaces/${id}/files`, { method: "POST", body: file }),
    onSuccess: (entry) => client.setQueryData<Workspace>(workspaceKeys.one(id), (ws) => ws && {
      ...ws, entries: [...ws.entries.filter((e) => e.path !== entry.path), entry].sort((a, b) => a.path.localeCompare(b.path)),
    }),
  });
}

/** New folder, move/rename, delete: each is sent, then the workspace is read again. */
export function useWorkspaceChange(id: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ action, body }: { action: "folders" | "move" | "delete"; body: Record<string, string> }) =>
      api<unknown>(`/workspaces/${id}/${action}`, { method: "POST", body }),
    onSuccess: () => {
      client.invalidateQueries({ queryKey: workspaceKeys.one(id) });
      client.invalidateQueries({ queryKey: workspaceKeys.list });
    },
  });
}

export function useRecordRun(id: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (run: { path: string; status: "ok" | "error"; seconds: number }) =>
      api<WorkspaceSummary>(`/workspaces/${id}/run`, { method: "POST", body: run }),
    onSuccess: () => client.invalidateQueries({ queryKey: workspaceKeys.list }),
  });
}

// --- the coding agent (Figma page 9, W5) -------------------------------------------------------------------------

export type AgentConversation = Schemas["AgentConversation"];
export type AgentMessage = Schemas["AgentMessageOut"];

const agentKey = (id: string) => ["workspace-agent", id] as const;

/** The conversation; checked again every 1.5 s while the agent is answering in the background. */
export function useAgent(id: string) {
  return useQuery({
    queryKey: agentKey(id),
    queryFn: () => api<AgentConversation>(`/workspaces/${id}/agent`),
    refetchInterval: (query) => (query.state.data?.messages.some((m) => m.status === "thinking") ? 1_500 : false),
  });
}

export function useAgentSend(id: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (message: { text: string; open_path: string | null }) =>
      api<AgentConversation>(`/workspaces/${id}/agent/messages`, { method: "POST", body: message }),
    onSuccess: (convo) => client.setQueryData(agentKey(id), convo),
  });
}

/** The output of a file the agent suggested and the user ran: it goes back to the agent. */
export function useAgentRun(id: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (run: { message_id: string; path: string; ok: boolean; output: string }) =>
      api<AgentConversation>(`/workspaces/${id}/agent/run`, { method: "POST", body: run }),
    onSuccess: (convo) => client.setQueryData(agentKey(id), convo),
  });
}

/** Accept (writes the file), Reject (with an optional reason) or Undo one proposed change. */
export function useAgentDecide(id: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (decision: { message_id: string; index: number; action: "accept" | "reject" | "undo"; reason?: string }) =>
      api<AgentMessage>(`/workspaces/${id}/agent/decide`, { method: "POST", body: decision }),
    onSuccess: (message) => {
      client.setQueryData<AgentConversation>(agentKey(id), (c) => c && {
        ...c, messages: c.messages.map((m) => (m.id === message.id ? message : m)),
      });
      client.invalidateQueries({ queryKey: workspaceKeys.one(id) });
    },
  });
}
