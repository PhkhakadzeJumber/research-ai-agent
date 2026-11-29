# 12: Frontend and UX

## 1. Principles

- **A research workspace, not a chat.** Results are structured views: cards, matrices, evidence lists.
- **Transparency.** Every verdict can be opened to see its evidence, its rule trace and the coverage behind it. Rejected candidates stay visible, with their reasons.
- **Honest labels.** Evidence, interpretation, hypothesis and signal look visibly different. Abstract-only evidence and preprints carry badges.
- **Progress is visible.** Runs take minutes (shown before starting, on Start and Pricing: Mode 1 10–13 min, Mode 2 20–30 min, estimates for the launch model mix; doc 08 §7.1); the user always sees what's happening.
- **Clean and academic.** Clarity over decoration; no unnecessary animation.

## 2. Technology

**Built (step 10):** Next.js (App Router) + TypeScript, Tailwind CSS with the Figma variables as design tokens, TanStack Query for data fetching, the native EventSource API for the live progress stream, types generated from the API's OpenAPI description (`openapi-typescript`), Vitest + Testing Library for the frontend's logic. No component library: the design's components (buttons, pills, cards, the nav) are hand-written to match Figma. Fonts are self-hosted by `next/font`.

**Why Next.js, not plain React + Vite:** Next forwards `/api/*` to the backend, so the browser only ever talks to one site and the login cookie (doc 11 §7) stays first-party; a cookie from another domain would be blocked by browsers. It also deploys to Vercel as planned (doc 14). Pages render in the browser (the data needs a login), so server rendering itself isn't used much. Checked in step 10a: the SSE stream passes through Next's forwarding as it happens.

Earlier alternatives: Streamlit (fastest, but looks like a demo and handles a multi-view workspace poorly).

## 3. Screens

### 3.1 Home: two entry points

Two large cards side by side:

- **Evaluate My Research Idea:** "You have an idea. Eureka checks what's been done, how novel and feasible it is, and how to make it stronger."
- **Find Me a Research Idea:** "You have a field and interests. Eureka discovers grounded research opportunities and evaluates them for you."

Below the cards: recent investigations, and a link to edit the constraints profile.

### 3.2 New investigation forms

| Mode 1 form | Mode 2 form |
|---|---|
| Idea text (large field, with examples) | Field picker (chips + free text) |
| Field (optional) | Interests / subtopics |
| Known related papers (optional, DOI/arXiv/title) | Preferred technologies, application domain, exclusions |
| | Number of opportunities wanted |

**Shared panel (both forms):**

- **Complexity selector:** three cards (Beginner / Intermediate / Advanced), each with a short description from doc 02.
- **Constraints panel:** prefilled from the profile; editable for this run; hard constraints marked.
- A warning appears if complexity and constraints conflict, with the two resolution options.
- An estimated duration and cost range is shown before starting.

### 3.3 Clarification

Shows Eureka's structured reading:

- **Mode 1:** editable facets.
- **Mode 2:** an editable list of subtopics.

Below it, up to 3 questions. Buttons: "Continue", or "Skip and use these assumptions".

### 3.4 Progress view

- **Stage rail:** the workflow stages with done / running / pending states, and the current candidate.
- **Live counters:** papers screened/read, candidates proposed/rejected/advanced, Skeptic round, cost so far.
- **Activity feed:** human-readable events ("Skeptic found a closely related 2023 paper; re-checking novelty").
- **Mode 2 funnel chart:** papers → limitation clusters → candidates → light-evaluated → finalists.
- Partial results appear as they become available (candidate cards fill in).

### 3.5 Mode 2: candidate board

- **Candidate cards** (finalists first, then advanced, then rejected/screened-out in a collapsible section). Each card shows:
  - title and research question
  - origin strategy badge (limitation / contradiction / combination / …)
  - verdict chips: novelty category, significance level, feasibility level, recommendation
  - one-line motivation, with 1–2 inspiration evidence chips
  - complexity fit
  - status
  - for rejected cards: the rejection reason and the evidence ("Closely matches Smith 2024 on problem, method and dataset")
- **Card actions:** View details · Compare · Deep dive · Generate proposal · More like this · Simpler · Exclude.
- **Lineage:** refined candidates show "refined from v1 because …".

### 3.6 Candidate comparison

A side-by-side table for 2–4 candidates. Rows:

- research question
- each verdict, with its reason
- closest work
- datasets
- compute tier
- estimated time
- key risks
- evidence counts
- coverage level

### 3.7 Candidate / investigation workspace (both modes)

Tabs:

| Tab | Content |
|---|---|
| **Overview** | Verdict cards (category + reason + top evidence + uncertainties), recommendation with rule trace, coverage summary |
| **Prior work** | Facet × paper matrix with colored cells; hover shows the quote; click opens the paper |
| **Papers** | Library: filters (relevance, year, tier, full text/abstract, found by analyst/Skeptic/Scout); each row expands to the analysis and the quotes used |
| **Evidence** | Claims grouped by kind; each claim shows its supporting/contradicting quotes, status and statement type |
| **Skeptic log** | Rounds, queries, challenges, resolutions, saturation curve |
| **Feasibility** | Requirements vs the user's constraints (check marks / blockers), datasets with availability, timeline estimate, simplifications |
| **Graph** | Evidence graph (optional, week 4) |
| **Proposal** | The research package (17 sections) with evidence-status tags and references; regenerate a section; export |

### 3.8 Mode 2 landscape view (optional)

Subtopic map with trend sparklines, recurring limitation clusters, contradiction pairs, combination hints. Useful for teaching and transparency.

### 3.9 Ask panel (optional)

A side panel in the workspace for questions about the investigation. Answers carry citation chips. Suggested questions include "Why was candidate 3 rejected?" and "What would make this feasible on a laptop?".

### 3.10 Exports

- **Investigation report:** Markdown / PDF.
- **Research package:** Markdown / PDF; Word later. The package page starts with **"0 · At a glance"** (7b, Figma page 5 "06 · Research package · NEW"): the plan on one page from the API's `glance`, the verdicts as badges, and a timeline bar (each phase as wide as its weeks) with the phases listed under it.

Exports include the coverage report and the "not a guarantee of originality" note.

### 3.4b A run, one step per page ✅ (Figma pages 3–4; replaces the one-page progress view of §3.4)

`/investigations/{id}` opens the step working or waiting for the user, else the last finished one (Verdict in Mode 1, Ranking in Mode 2). Each step is `/investigations/{id}/step/{key}` (`components/steps.tsx`, data from §3.5b of doc 11):

- **Header:** title, status, credits, Stop / Resume. **Stepper:** every step of the mode; finished and current steps open; the one on screen is underlined.
- **Main:** "What this step does" (fixed), "What Eureka did" (a paragraph written by code from the run's numbers), and the step's output (`components/step-outputs.tsx`): the searches (one row per phrasing, found / new per source), screening scores with kept and dropped papers and reasons, papers read with verified quotes, open problems, idea lists; the novelty table, Skeptic log, feasibility and verdicts are the idea page's own components. **Side:** the step's numbers (state, time, credits) and its own log. **Bottom:** Previous / Next.
- **Live:** while a run works the page refreshes every 3 s; when the step on screen finishes and the run moves on, a notice ("✓ Search done · moving to Screening in 5 s · Stay here") opens the next step unless the user stays (`lib/steps.ts` `advanceTarget`). A page reached by such a move (`?follow=1`) keeps following the run, even past a step quicker than the 3 s refresh; "Stay here" ends the following.
- **Replay (local only):** on a finished run, when the API has replay on (doc 11 §3.5b), a Replay button starts a copy of the run playing live without AI calls, to see the stepper, logs and notices move.
- **Early reading (2b):** on the Novelty, Skeptic and Value pages, once the Novelty step has compared the idea and until the Verdict step decides, a card shows the novelty verdict so far (the API's preliminary verdicts, checked again every 5 s while the run works) in plain words, with "this can change" (`lib/steps.ts` `earlyReading`). The answer shows about 5 minutes into a Mode 1 run instead of at the end, and when the final verdict differs, the Skeptic's effect is visible.
- **Plain words + what to do next (7a):** on the Verdict step and the idea page, once the verdicts are final: "In plain words" (is it new, the closest work, is it worth doing and with what change, how sure) above the verdict cards, and "What to do next" (up to four steps chosen from the verdict's open points: read the closest work, the feasibility adjustment, the refined version or a new angle, the research package) below. Written by code from the verdict data (`lib/verdict-text.ts`), first sentences only; the exact rules and limits stay on the page. Figma page 3 "M1 · 8 Verdict · NEW".
- **Mode 2 step 7:** each finalist's own steps at `?candidate=<id>` (Search … Verdict), with their own small stepper.
- The clarification is step 1 (Your idea / Your field), shown inside the step page while it waits.

### 3.10c Legal pages and footer ✅ step D

Figma 20: `/terms`, `/privacy`, `/refunds` (public, one layout with a side menu; the text in `components/legal.tsx` states what the site actually does: private uploads sent to the AI provider only with consent, only the card's brand, last four and expiry kept, the credit and refund rules of doc 18). A footer on every page links Pricing and the three.

### 3.10b Account emails ✅ step B

Figma 14–16: `/forgot-password`, `/reset-password?token=`, `/verify-email?token=` share the log-in layout (`AuthLayout`). Log in has "Forgot password?"; Sign up requires accepting the Terms and the Privacy Policy. Until the email is verified, a banner under the top nav offers "Resend the link", and a free evaluation explains it waits for the verification.

### 3.12 Research workspace ✅ (Figma page 9; `components/workspace.tsx`)

Start the research from the plan: a small project, edited and run in the browser, next to the evidence it came from.

- **Ways in** (`components/workspace-links.tsx`): **"Start the research →"** on the research package (creates the workspace from the package, or opens it; Pro), **"Open workspace"** on the idea page once there is one, and a **Workspaces** tab in the Library (each with where it came from, files, last run: ran fine / error in a file / not run yet).
- **`/workspaces/[id]`**: files on the left (folders open and close; **new file, new folder, rename or move, delete**; `research/` is read-only, the run's evidence), the editor in the middle (**CodeMirror**, `components/code-editor.tsx`, Python and Markdown, **autosaved** 0.8 s after typing stops: Saving… / Saved / Not saved · retry), the output below it, and the plan on the right (the question and the timeline from the package, what `research/` holds; the agent tab comes later, Figma W5). Top: save state, Download .zip / Notebook, **▶ Run** the open `.py` file (■ Stop while it runs).
- **Running** (`public/pyodide-worker.js`, `lib/runner.ts`): Python 3.13 via **Pyodide 0.29.5** from its CDN (pinned), in a Web Worker so the page never freezes; the code never reaches the server. Each run copies the workspace's files in (edits included), loads the libraries the code imports (numpy, pandas, scikit-learn, matplotlib, scipy …), prints stream in, **matplotlib plots appear as images**, an error shows only the user's own files with short paths and **"Go to line N in file →"**, Stop and a 60 s limit end the worker (the next run starts a new one). The first run downloads Python (about 15–20 s, then kept by the browser); later runs take about 2 s. The result is recorded for the Library list (`POST /workspaces/{id}/run`).
- **Agent tab** (`components/agent-panel.tsx`, Figma W5): next to Plan on the right (wider when open). The conversation; chips for what the agent read or searched; its reply with papers as `[P3]` chips (title from the database, linking to the library); each proposed change as a card: *Change 1 of 2 · path · +a −b*, **What** and **Why**, the papers it follows, a line-by-line diff (unchanged runs folded, `lib/diff.ts`), **Accept** / **Reject** (with an optional reason) and **Undo** after accepting; **Accept all / Reject all** for a batch. When the agent suggests a file, **▶ Run …** runs it in the browser (the same runner and output panel) and sends the output back. "Eureka agent is thinking…" while it works (checked every 1.5 s); "N of 30 answers today".
- **Phone:** the files to read and the downloads; editing and running are for a computer.

### 3.11 Plans and billing (doc 18 §6) ✅ step P4

**Checkout (step C; Figma 17–19):** Pricing → `/checkout?product=` (card form + order summary) → `/checkout/success` → Plan & billing → `/profile/billing/manage` (cancel / renew, card on file, invoices with receipts). The card number is checked in the browser (`lib/card.ts`: Luhn, expiry) and never sent; only brand, last four and expiry are. Checkout is open only for `EUREKA_DEMO_ACCOUNTS`; others see "Payments aren't open yet".

Built from Figma screens 12, 13 and 01b. What a plan allows is explained before the click (`lib/plan.ts`: `canStart`, `priceText`, `chipText`); the server still decides. Until payments (step P5), Go Pro, Manage billing and Buy credits say "Payments open soon".

- **Pricing** (`/pricing`, public): Free vs Pro, the credit price of each action, FAQ.
- **Profile → Plan & billing**: plan and renewal, credits left (monthly / top-up), credit history, Manage billing, top-up.
- **Start**: a 🔒 Pro badge on Mode 2 for free users; credit prices on the start buttons; "1 free evaluation left".
- **Nav chip**: credits left, or "Free · 1 evaluation left".
- No dollar amounts or model names on user pages (the upload consent still names the AI provider).

## 4. Visual language

| Element | Convention |
|---|---|
| Verdicts (as built, step 10c, `frontend/src/lib/format.ts`) | Green = good, amber = has problems, red = blocks it, grey = unclear: Pursue / Refine / Reconsider; Feasible / with adjustments / not feasible; Strong / Moderate / Weak |
| Novelty categories | Never a "green = original" signal: supported opportunity (indigo), potential opportunity (amber), incremental variation (grey), previously investigated (red), insufficient evidence (grey) |
| Statement types (research package) | Evidence (green), interpretation (indigo), hypothesis (violet), to verify (amber), each with its source chips |
| Statement types | Evidence (plain + citation chip), interpretation (italic label), hypothesis (dashed border), signal (labelled "community signal, not evidence") |
| Badges | "Abstract only", "Preprint", "Full text" |
| Rejected candidates | Muted, but readable, with the reason visible |

## 5. MVP vs later

| MVP (week 4 in the solo roadmap) | If time allows after the MVP | Later |
|---|---|---|
| Home with two entry points; both forms; complexity + constraints | Comparison view | Ask panel |
| Clarification | Proposal view + Markdown export | Landscape view |
| Progress view (stage rail, counters, feed) | Evidence graph | PDF/Word export polish |
| Candidate board with cards + rejection reasons | Funnel chart | Collaboration, sharing links |
| Workspace tabs: Overview, Prior work, Papers, Evidence, Skeptic log, Feasibility | | Saved profiles for teams |
