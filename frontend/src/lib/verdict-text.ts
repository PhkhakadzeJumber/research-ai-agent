/**
 * The verdict in plain words, and what to do next (step 7a, Figma page 3 "M1 · 8 Verdict · NEW").
 *
 * Written by code from the verdict data the API already sends (categories, their limits, the closest work, the
 * feasibility adjustments), never by a model: the sentences can only say what the evidence and the rules said. The
 * exact rules and limits stay on the page for anyone who wants to check.
 */
import type { CandidateDetail } from "@/lib/api/hooks";

type Idea = Pick<CandidateDetail, "verdicts" | "closest_works" | "feasibility" | "status">;

const verdict = (idea: Idea, dimension: string) => idea.verdicts.find((v) => v.dimension === dimension);

/** The first sentence of a text, at most `max` characters (cut at a word, with "…"), without its full stop. */
export function firstSentence(text: string, max = 110): string {
  let t = text.trim().split(/(?<!et al\.)(?<!e\.g\.)(?<!i\.e\.)(?<!vs\.)(?<=[.!?])\s+(?=[A-Z"(])/)[0].replace(/[.;:,\s]+$/, "");
  if (t.length > max) t = `${t.slice(0, max).replace(/[\s,;:(]+\S*$/, "")}…`;
  return t;
}

/** "Does X." → "does X" (for use inside a sentence): its first sentence, short. */
function clause(text: string, max = 110): string {
  const t = firstSentence(text, max);
  return t.charAt(0).toLowerCase() + t.slice(1);
}

const sentence = (text: string) => {
  const t = text.trim().replace(/[.\s]+$/, "");
  return `${t.charAt(0).toUpperCase()}${t.slice(1)}${t.endsWith("…") ? "" : "."}`;
};

export const PACKAGE_STATUSES = ["finalist", "selected", "proposal_ready"];

/** Two to four sentences: is it new, the closest work, is it worth doing (and with what change), and how sure. */
export function plainWords(idea: Idea): string | null {
  const novelty = verdict(idea, "novelty");
  const rec = verdict(idea, "recommendation");
  if (!novelty) return null;
  const closest = idea.closest_works[0];
  const out: string[] = [];

  switch (novelty.category) {
    case "previously_investigated":
      out.push(closest ? `This has been studied before: "${closest.paper.title}" does the same thing` : "This has been studied before");
      break;
    case "incremental_variation":
      out.push(closest ? `It's very close to existing work: "${closest.paper.title}" differs from it only in a small way` : "It's very close to existing work: the difference may be small");
      break;
    case "insufficient_evidence":
      out.push("We couldn't find enough papers to judge whether this is new");
      break;
    default: // potential / supported opportunity
      out.push(novelty.category === "supported_opportunity"
        ? "We searched thoroughly and found no paper that does the same thing, so the idea looks new"
        : "We found no paper that does the same thing, so the idea looks new");
      if (closest) out.push(`The closest work is "${firstSentence(closest.paper.title, 80)}"; your idea differs: it ${clause(closest.how_the_idea_differs, 100).replace(/^it /, "")}`);
  }

  const feasibility = verdict(idea, "feasibility");
  const adjustment = idea.feasibility?.simplifications[0];
  if (rec?.category === "pursue") {
    out.push(feasibility?.category === "feasible_with_adjustments" && adjustment
      ? `It's worth doing, with one adjustment: ${clause(adjustment, 90)}` : "It's worth doing as planned");
  } else if (rec?.category === "refine") {
    out.push("It's worth doing in a sharper form: one part falls short, and Eureka suggests a refined version");
  } else if (rec?.category === "reconsider") {
    out.push(feasibility?.category === "not_feasible"
      ? "As it stands it doesn't fit your limits, so we'd reconsider it" : "As it stands we'd reconsider it");
  }

  const limits = [...(novelty.limits ?? []), ...(rec?.limits ?? [])];
  if (limits.some((l) => l.includes("Skeptic") && (l.includes("saturation") || l.includes("budget")))) {
    out.push("The check isn't complete: the Skeptic was still finding new papers when it stopped");
  } else if (limits.includes("needs further investigation")) {
    out.push("A few points are still open: check them before you commit");
  }
  return out.map(sentence).join(" ");
}

export type NextStep = { title: string; why: string };

/** Up to four steps, most important first, each chosen from this verdict's open points. */
export function nextSteps(idea: Idea): NextStep[] {
  const novelty = verdict(idea, "novelty");
  const rec = verdict(idea, "recommendation");
  if (!novelty || !rec) return [];
  const steps: NextStep[] = [];
  const closest = idea.closest_works[0];

  if (closest && novelty.category !== "insufficient_evidence") {
    steps.push(novelty.category === "previously_investigated"
      ? { title: `Read "${closest.paper.title}" first.`, why: "It looks like the same idea: see what it leaves open before going further." }
      : { title: `Read "${closest.paper.title}" before you commit.`, why: "It's the closest work Eureka found; make sure your difference holds." });
  }
  if (novelty.category === "insufficient_evidence") {
    steps.push({ title: "Describe the idea with more detail or other terms, and evaluate it again.", why: "Too few papers matched to judge it; different words may find the related work." });
  }
  const adjustment = idea.feasibility?.simplifications[0];
  if (adjustment) steps.push({ title: sentence(firstSentence(adjustment, 140)), why: "The feasibility check suggests it so the plan fits your limits." });
  if (rec.category === "refine") {
    steps.push({ title: "Look at the sharper version Eureka suggested.", why: "It keeps your idea but fixes the part that fell short." });
  }
  if (rec.category === "reconsider") {
    steps.push({ title: "Try a different angle, or let Eureka find ideas in this field.", why: "\"Find me an idea\" searches the open problems of a field for you." });
  }
  if (rec.category === "pursue" && PACKAGE_STATUSES.includes(idea.status)) {
    steps.push({ title: "Write the research package for the full plan.", why: "Methods, datasets, experiments, risks and a week-by-week timeline." });
  }
  return steps.slice(0, 4);
}
