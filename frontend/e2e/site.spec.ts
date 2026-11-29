/**
 * The website in a real browser (step 10d), logged in as the test account (global-setup.ts). Free: no test starts a
 * run. Run with `npm run e2e` while the site is up.
 */
import { expect, test } from "@playwright/test";

import { E2E } from "./global-setup";

test.describe("not logged in", () => {
  test.use({ storageState: { cookies: [], origins: [] } });

  test("a visitor is sent to log in, then back where they were going", async ({ page }) => {
    await page.goto("/investigations");
    await expect(page).toHaveURL(/\/login\?next=%2Finvestigations/);
    await page.getByLabel("Email").fill(E2E.email);
    await page.getByLabel("Password").fill("not the password");
    await page.getByRole("button", { name: "Log in →" }).click();
    // (Next.js has its own invisible route announcer with role "alert": pick ours by its text)
    await expect(page.getByRole("alert").filter({ hasText: "The email or the password is wrong." })).toBeVisible();
    await page.getByLabel("Password").fill(E2E.password);
    await page.getByRole("button", { name: "Log in →" }).click();
    await expect(page).toHaveURL(/\/investigations$/);
    await expect(page.getByRole("heading", { name: /Your investigations/ })).toBeVisible();
  });

  test("a forgotten password: the link is asked for without saying whether the account exists", async ({ page }) => {
    await page.goto("/login");
    await page.getByRole("link", { name: "Forgot password?" }).click();
    await expect(page).toHaveURL(/\/forgot-password$/);
    await expect(page.getByRole("heading", { name: "Forgot your password?" })).toBeVisible(); // the log-in form is gone
    await page.getByRole("textbox", { name: "Email" }).fill("nobody-here@example.com");
    await page.getByRole("button", { name: "Send the link →" }).click();
    await expect(page.getByText("If nobody-here@example.com has an account, the link is on its way.")).toBeVisible();
  });

  test("signing up needs the terms accepted", async ({ page }) => {
    await page.goto("/signup");
    await page.getByLabel("Name").fill("Someone");
    await page.getByLabel("Email").fill("someone@example.com");
    await page.getByLabel("Password").fill("a long enough password");
    await expect(page.getByRole("button", { name: "Create account →" })).toBeDisabled();
    await page.getByRole("checkbox").check();
    await expect(page.getByRole("button", { name: "Create account →" })).toBeEnabled();
  });

  test("a verification link that isn't valid says so", async ({ page }) => {
    await page.goto("/verify-email?token=not-a-real-token-at-all-123");
    await expect(page.getByRole("heading", { name: "This link didn't work" })).toBeVisible();
  });

  test("the legal pages are public and linked from every page's footer", async ({ page }) => {
    await page.goto("/pricing");
    await page.getByRole("contentinfo").getByRole("link", { name: "Terms" }).click();
    await expect(page.getByRole("heading", { name: "Terms of Service" })).toBeVisible();
    await page.getByRole("navigation", { name: "Legal" }).getByRole("link", { name: "Privacy Policy" }).click();
    await expect(page.getByRole("heading", { name: "Privacy Policy" })).toBeVisible();
    await expect(page.getByText(/the full card number never reaches us/)).toBeVisible();
    await page.goto("/refunds");
    await expect(page.getByRole("heading", { name: "Refund Policy" })).toBeVisible();
  });

  test("the pricing page is public, with the server's prices", async ({ page }) => {
    await page.goto("/pricing");
    await expect(page.getByRole("heading", { name: /Good research shouldn.t cost a fortune/ })).toBeVisible();
    await expect(page.getByText("Evaluate ideas: 25 credits each")).toBeVisible();
    await expect(page.getByRole("link", { name: "Start free" })).toBeVisible();
    await page.getByRole("button", { name: "Monthly" }).click();
    await expect(page.getByText("$10", { exact: true })).toBeVisible();
  });
});

// the test account is on the free plan (step P4)
test("a free account sees its free evaluation, and discovery locked", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("link", { name: "Your plan and credits" })).toContainText("Free");
  await expect(page.getByText(/Free · \d left this month · 10–13 min|Free evaluation used · 10–13 min/)).toBeVisible();
  await expect(page.getByText("Pro · 60 credits · 20–30 min")).toBeVisible();
  await expect(page.getByLabel("Field")).toBeDisabled();
  await page.getByRole("link", { name: "Upgrade to Pro →" }).click();
  await expect(page).toHaveURL(/\/pricing$/);
  await expect(page.getByText("Your plan")).toBeVisible(); // on the free card
});

test("plan & billing shows the plan and the credit history", async ({ page }) => {
  await page.goto("/profile");
  await page.getByRole("link", { name: "Plan & billing" }).click();
  await expect(page).toHaveURL(/\/profile\/billing$/);
  await expect(page.getByRole("heading", { name: /Your plan and credits/ })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Credit history" })).toBeVisible();
  await expect(page.getByRole("link", { name: "See Pro →" })).toBeVisible();
});


test("the start page offers both ways in", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Evaluate my idea" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Find me an idea" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Evaluate idea →" })).toBeDisabled(); // nothing typed yet
  await page.getByLabel("Your idea").fill("RAG for Georgian QA with small language models");
  await expect(page.getByRole("button", { name: "Evaluate idea →" })).toBeEnabled();
  await page.getByRole("button", { name: /Know related papers/ }).click();
  await expect(page.getByLabel("Papers you already know (optional)")).toBeVisible();
});

test("the profile's limits are saved", async ({ page }) => {
  await page.goto("/profile");
  const weeks = String(8 + (Date.now() % 20)); // a value that differs from run to run
  await page.getByLabel("Weeks available").fill(weeks);
  // clicking the selected option clears it (by design), so choose another first: works whatever was saved before
  await page.getByRole("radio", { name: "Cluster" }).click();
  await page.getByRole("radio", { name: "Free notebook GPU" }).click();
  await page.getByRole("button", { name: "Save limits" }).click();
  await expect(page.getByRole("status")).toContainText("Saved.");
  await page.reload();
  await expect(page.getByLabel("Weeks available")).toHaveValue(weeks);
  await expect(page.getByRole("radio", { name: "Free notebook GPU" })).toHaveAttribute("aria-checked", "true");
});

test("another account's investigations never show", async ({ page }) => {
  await page.goto("/investigations");
  await expect(page.getByText("Nothing here yet")).toBeVisible(); // the test account has run nothing
  await page.goto("/library");
  const first = page.locator('a[href^="/library/"]').first();
  if (await first.count()) {
    await first.click();
    await expect(page.getByText("Not in any of your investigations.")).toBeVisible();
  }
});

test("the library searches titles and abstracts", async ({ page }) => {
  await page.goto("/library");
  await expect(page.getByRole("heading", { name: /The library/ })).toBeVisible();
  await page.getByRole("button", { name: "Read closely" }).click(); // off: every paper found
  await page.getByLabel("Search the library").fill("zzzz-no-paper-has-this-zzzz");
  await expect(page.getByText("No papers match")).toBeVisible();
});

test("an unknown investigation says so @phone", async ({ page }) => {
  await page.goto("/investigations/00000000-0000-0000-0000-000000000000");
  await expect(page.getByRole("alert").filter({ hasText: "Investigation not found." })).toBeVisible();
});

test("the phone menu opens and navigates @phone", async ({ page, isMobile }) => {
  test.skip(!isMobile, "phones only");
  await page.goto("/");
  await page.getByRole("button", { name: "Menu" }).click();
  await page.locator("#phone-menu").getByRole("link", { name: "Library" }).click();
  await expect(page).toHaveURL(/\/library$/);
  await expect(page.locator("#phone-menu")).toHaveCount(0); // closed after choosing
});

// the test account isn't one of EUREKA_DEMO_ACCOUNTS: checkout is closed for it (step C)
test("checkout says payments aren't open for other accounts", async ({ page }) => {
  await page.goto("/checkout?product=pro_yearly");
  await expect(page.getByRole("heading", { name: "Payments aren't open yet" })).toBeVisible();
  await page.goto("/profile/billing/manage");
  await expect(page.getByRole("heading", { name: "Invoices" })).toBeVisible();
  await expect(page.getByText("No invoices yet.")).toBeVisible();
});

test("'How it works' brings its section into view, also from other pages", async ({ page }) => {
  for (const start of ["/", "/library"]) {
    await page.goto(start);
    await page.getByRole("banner").getByRole("link", { name: "How it works" }).click();
    await expect(page).toHaveURL(/#how-it-works$/);
    await expect(page.locator("#how-it-works")).toBeInViewport();
  }
});

test("the ambition choice stays inside its outline, whichever is chosen", async ({ page }) => {
  await page.goto("/");
  const group = page.getByRole("radiogroup", { name: "Ambition" });
  const outline = (await group.boundingBox())!;
  for (const choice of ["Beginner", "Intermediate", "Advanced"]) {
    const option = group.getByRole("radio", { name: choice });
    if ((await option.getAttribute("aria-checked")) !== "true") await option.click();
    const pill = (await option.boundingBox())!;
    expect(pill.x).toBeGreaterThanOrEqual(outline.x);
    expect(pill.x + pill.width).toBeLessThanOrEqual(outline.x + outline.width + 0.5);
    expect(pill.y + pill.height).toBeLessThanOrEqual(outline.y + outline.height + 0.5); // one row
  }
});

// a run shown one step per page (Figma pages 3 and 4), on the account that holds finished runs (global-setup.ts)
test.describe("step pages", () => {
  test.use({ storageState: "e2e/.auth-runs.json" });

  test("a run opens on its last step, and every finished step opens its own page", async ({ page }) => {
  await page.goto("/investigations");
  const rows = page.locator('a[href^="/investigations/"]');
  await expect(rows.or(page.getByText("Nothing here yet")).first()).toBeVisible(); // the list has loaded
  const first = rows.filter({ hasText: /Results ready/ }).first();
  test.skip((await first.count()) === 0, "e2e-runs@eureka.test has no finished run: copy one with scripts.clone_run");
  await first.click();
  await expect(page).toHaveURL(/\/step\/(verdict|ranking)$/);
  const steps = page.getByRole("navigation", { name: "Run steps" });
  await expect(steps).toBeVisible();
  await steps.getByRole("link").nth(1).click(); // step 2: Search or Landscape
  await expect(page).toHaveURL(/\/step\/(search|landscape)$/);
  await expect(page.getByText(/what this step does/i)).toBeVisible();
  await expect(page.getByRole("heading", { name: "What Eureka did" })).toBeVisible();
  await page.getByRole("navigation", { name: "Steps" }).getByRole("link").last().click(); // Next
  await expect(page).toHaveURL(/\/step\/(screening|problems)$/);
});
});

test.describe("research workspace", () => {
  test.use({ storageState: "e2e/.auth-runs.json" });

  test("make a folder and a file, write code, run it in the browser, and it stays saved", async ({ page, baseURL }) => {
    test.setTimeout(180_000); // the first run downloads Python into the browser
    const list = await page.request.get("/api/v1/workspaces");
    const workspaces = list.ok() ? await list.json() : [];
    test.skip(!workspaces.length, "e2e-runs@eureka.test has no workspace: open a finished run's research package (Pro) and press Start the research");
    const id = workspaces[0].id;
    const tidy = () => page.request.post(`/api/v1/workspaces/${id}/delete`, { data: { path: "e2e-tmp" }, headers: { origin: baseURL! } });
    await tidy(); // a leftover from an earlier run, if any

    await page.goto(`/workspaces/${id}`);
    await page.locator(".cm-editor").waitFor();
    await page.waitForLoadState("networkidle");
    const files = page.getByText("Files", { exact: true }).locator("xpath=..");
    const name = page.getByLabel("Name", { exact: true });
    await page.getByRole("button", { name: "+ New folder" }).click();
    await name.fill("e2e-tmp");
    await name.press("Enter");
    await expect(files.locator("button", { hasText: "e2e-tmp/" })).toBeVisible();
    await page.getByRole("button", { name: "+ New file" }).click();
    await name.fill("e2e-tmp/check.py");
    await name.press("Enter");
    await expect(files.locator("button", { hasText: "check.py" })).toBeVisible();

    await page.locator(".cm-content").click();
    await page.keyboard.type("print('e2e ok', 6 * 7)\n");
    await expect(page.getByText("Saved", { exact: true })).toBeVisible({ timeout: 15_000 });
    await page.getByRole("button", { name: /Run check\.py/ }).click();
    await expect(page.locator("pre", { hasText: "e2e ok 42" })).toBeVisible({ timeout: 150_000 });

    await page.reload(); // saved on the server, not just in the page
    await page.locator(".cm-editor").waitFor();
    await files.locator("button", { hasText: "check.py" }).click();
    await expect(page.locator(".cm-content")).toContainText("print('e2e ok', 6 * 7)");
    await expect(files.locator("button", { hasText: "research/" })).toBeVisible(); // the run's evidence, read-only
    await expect(page.getByRole("button", { name: /Rename research/ })).toHaveCount(0);
    await tidy();
  });
});

test.describe("coding agent", () => {
  test.use({ storageState: "e2e/.auth-runs.json" });

  test("the Agent tab opens next to the plan, with its conversation and the box to ask (no message is sent)", async ({ page }) => {
    const list = await page.request.get("/api/v1/workspaces");
    const workspaces = list.ok() ? await list.json() : [];
    test.skip(!workspaces.length, "e2e-runs@eureka.test has no workspace: start one from a research package (Pro)");
    await page.goto(`/workspaces/${workspaces[0].id}`);
    await page.locator(".cm-editor").waitFor();
    await page.getByRole("tab", { name: "Agent" }).click();
    await expect(page.getByLabel("Ask the agent")).toBeVisible();
    await expect(page.getByText(/answers today/)).toBeVisible();
    await expect(page.getByRole("button", { name: "Send", exact: true })).toBeDisabled(); // nothing typed
    await page.getByRole("tab", { name: "Plan" }).click();
    await expect(page.getByText("Your plan", { exact: true })).toBeVisible();
  });
});
