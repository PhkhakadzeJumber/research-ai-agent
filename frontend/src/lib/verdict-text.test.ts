import { describe, expect, it } from "vitest";

import { weekLabel } from "@/components/package";
import { firstSentence, nextSteps, plainWords } from "@/lib/verdict-text";

const v = (dimension: string, category: string, limits: string[] = []) => ({
  dimension, category, label: category, rule: "R", rules_version: "v3", trace: [], limits, frozen: true,
});
const closest = {
  paper: { id: "p1", title: "Multilingual web agents", year: 2025, venue: null, url: null, doi: null, arxiv_id: null } as never,
  what_they_did: "Studies why web agents fail in low-resource languages.",
  how_the_idea_differs: "It tests tokenization as the cause.",
  minor_difference_only: false,
};
const idea = (verdicts: ReturnType<typeof v>[], extra: Partial<{ simplifications: string[]; status: string }> = {}) => ({
  verdicts, closest_works: [closest], status: extra.status ?? "finalist",
  feasibility: { data_checks: [], compute_needed: null, total_weeks: 8, available_weeks: 10, skill_gaps: [], risks: [], ethics: [],
    simplifications: extra.simplifications ?? [], beneficiaries: [] },
});

describe("plainWords", () => {
  it("says it looks new, names the closest work and the one adjustment", () => {
    const text = plainWords(idea([v("novelty", "potential_opportunity"), v("feasibility", "feasible_with_adjustments"),
      v("recommendation", "pursue")], { simplifications: ["Start with 3 languages"] }));
    expect(text).toBe("We found no paper that does the same thing, so the idea looks new. The closest work is \"Multilingual web agents\"; "
      + "your idea differs: it tests tokenization as the cause. It's worth doing, with one adjustment: start with 3 languages.");
  });
  it("is honest when the Skeptic stopped early or the idea was done before", () => {
    expect(plainWords(idea([v("novelty", "potential_opportunity", ["the Skeptic hasn't reached saturation"]), v("recommendation", "pursue")])))
      .toContain("The check isn't complete: the Skeptic was still finding new papers when it stopped.");
    expect(plainWords(idea([v("novelty", "previously_investigated"), v("recommendation", "reconsider")])))
      .toBe("This has been studied before: \"Multilingual web agents\" does the same thing. As it stands we'd reconsider it.");
  });
  it("says nothing before there is a novelty verdict", () => {
    expect(plainWords(idea([]))).toBeNull();
  });
});

describe("nextSteps", () => {
  it("reads the closest work first, then the adjustment, then the package", () => {
    const steps = nextSteps(idea([v("novelty", "potential_opportunity"), v("recommendation", "pursue")], { simplifications: ["start with 3 languages"] }));
    expect(steps.map((s) => s.title)).toEqual([
      "Read \"Multilingual web agents\" before you commit.", "Start with 3 languages.", "Write the research package for the full plan.",
    ]);
  });
  it("offers a new angle when the advice is to reconsider, and no package for an idea that isn't a finalist", () => {
    const steps = nextSteps(idea([v("novelty", "previously_investigated"), v("recommendation", "reconsider")], { status: "rejected" }));
    expect(steps.map((s) => s.title)).toEqual(["Read \"Multilingual web agents\" first.", "Try a different angle, or let Eureka find ideas in this field."]);
  });
});

describe("weekLabel", () => {
  it("names one week or a range", () => {
    expect(weekLabel({ first_week: 3, last_week: 3 })).toBe("Wk 3");
    expect(weekLabel({ first_week: 1, last_week: 2 })).toBe("Wk 1–2");
  });
});

describe("firstSentence", () => {
  it("keeps the first sentence and cuts long ones at a word", () => {
    expect(firstSentence("Drop facets 2 and 4. They are not needed.")).toBe("Drop facets 2 and 4");
    expect(firstSentence("a ".repeat(80), 20)).toBe("a a a a a a a a a a…");
    expect(firstSentence("Use the dataset of Laleh et al. (2022) and filter it. Then train.")).toBe("Use the dataset of Laleh et al. (2022) and filter it");
  });
});
