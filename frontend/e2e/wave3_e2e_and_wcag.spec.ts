import AxeBuilder from "@axe-core/playwright";
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { expect, test, type Page } from "@playwright/test";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const repoRoot = path.resolve(__dirname, "..", "..");
const pythonExe =
  process.platform === "win32"
    ? path.join(repoRoot, ".venv", "Scripts", "python.exe")
    : path.join(repoRoot, ".venv", "bin", "python");
const cleanupScript = path.join(__dirname, "cleanup_test_users.py");

function readEnvValueFromFile(filePath: string, key: string): string | null {
  if (!fs.existsSync(filePath)) {
    return null;
  }
  const lines = fs.readFileSync(filePath, "utf8").split(/\r?\n/);
  for (const rawLine of lines) {
    const trimmed = rawLine.trim();
    if (!trimmed || trimmed.startsWith("#")) {
      continue;
    }
    const eqIdx = trimmed.indexOf("=");
    if (eqIdx === -1) {
      continue;
    }
    const k = trimmed.slice(0, eqIdx).trim();
    if (k === key) {
      let val = trimmed.slice(eqIdx + 1).trim();
      if (
        (val.startsWith('"') && val.endsWith('"')) ||
        (val.startsWith("'") && val.endsWith("'"))
      ) {
        val = val.slice(1, -1);
      }
      return val;
    }
  }
  return null;
}

const e2eEnvFile = path.join(
  repoRoot,
  process.env.VIETLAW_E2E_ENV_FILE || ".env.test"
);
const createdTestEmails: string[] = [];
const createdDocCodes: string[] = [];
const SEED_PASSWORD =
  process.env.SEED_DEFAULT_PASSWORD ||
  readEnvValueFromFile(e2eEnvFile, "SEED_DEFAULT_PASSWORD") ||
  "VietLawDev_2026_Strong";

function attachStrictDiagnostics(page: Page) {
  const consoleErrors: string[] = [];
  const pageErrors: string[] = [];
  const unexpectedHttp404s: string[] = [];

  page.on("console", (msg) => {
    if (msg.type() === "error") {
      consoleErrors.push(msg.text());
    }
  });

  page.on("pageerror", (err) => {
    pageErrors.push(err.message);
  });

  page.on("response", (res) => {
    if (res.status() === 404 && res.url().includes("/api/v1/")) {
      unexpectedHttp404s.push(`${res.status()} ${res.url()}`);
    }
  });

  return {
    assertClean: async () => {
      const noHorizontalOverflow = await page.evaluate(
        () => document.documentElement.scrollWidth <= window.innerWidth + 1
      );
      expect(noHorizontalOverflow, "Horizontal overflow detected").toBe(true);
      expect(unexpectedHttp404s, "Unexpected API 404 responses").toEqual([]);
      expect(pageErrors, "Uncaught page errors").toEqual([]);
      expect(consoleErrors, "Browser console.error messages").toEqual([]);
    },
  };
}

async function expectZeroWcagViolations(page: Page, contextLabel: string) {
  // Wait briefly for CSS transitions / Radix portal animations to settle
  await page.waitForTimeout(120);
  const results = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"])
    .analyze();

  const summary = results.violations.map((v) => ({
    id: v.id,
    impact: v.impact,
    help: v.help,
    nodes: v.nodes.slice(0, 3).map((n) => ({
      html: n.html,
      failureSummary: n.failureSummary,
    })),
  }));
  expect(summary, `WCAG 2.1 AA violations on ${contextLabel}`).toEqual([]);
}

test.beforeEach(() => {
  execFileSync(pythonExe, [cleanupScript, "--reset-rate-limits"], {
    cwd: repoRoot,
    encoding: "utf8",
  });
});

test.afterAll(() => {
  const args = [cleanupScript, "--reset-rate-limits", ...createdTestEmails];
  if (createdDocCodes.length > 0) {
    args.push("--doc-codes", ...createdDocCodes);
  }
  const out = execFileSync(pythonExe, args, {
    cwd: repoRoot,
    encoding: "utf8",
  });
  expect(out).toContain("E2E_CLEANUP_OK");
});

test.describe("Wave 3 Enterprise Frontend E2E & WCAG 2.1 AA Gate (G4)", () => {
  test("1-5. Full Student Lifecycle: Auth Guard, Register, Refresh, SSE Chat, StatuteDrawer, X-Ray, Upload, Grader, Regenerate, Rename/Pin/Delete & Immortal Retry", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    const diag = attachStrictDiagnostics(page);

    // 1. Unauthenticated visit to /chat redirects to /login
    await page.goto("/chat");
    await expect(page).toHaveURL(/\/login$/);
    await expect(page.getByRole("heading", { level: 1 })).toContainText("Đăng nhập");
    await expectZeroWcagViolations(page, "Desktop Light /login");

    // Toggle Dark theme on /login & check WCAG AA
    await page.getByTestId("auth-theme-toggle").click();
    await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
    await expectZeroWcagViolations(page, "Desktop Dark /login");
    // Switch back to Light default
    await page.getByTestId("auth-theme-toggle").click();
    await expect(page.locator("html")).toHaveAttribute("data-theme", "light");

    // Navigate to /register, check WCAG AA, and self-register a unique student
    await page.getByRole("link", { name: "Đăng ký tài khoản mới" }).click();
    await expect(page).toHaveURL(/\/register$/);
    await expectZeroWcagViolations(page, "Desktop Light /register");

    const uniqueEmail = `e2e_wave3_${Date.now()}@example.com`;
    const studentPass = "StudentWave3_Strong2026";
    createdTestEmails.push(uniqueEmail);

    await page.getByLabel("Họ và tên").fill("Sinh viên Kiểm thử Wave 3");
    await page.getByLabel("Địa chỉ Email").fill(uniqueEmail);
    await page.getByLabel("Mật khẩu").fill(studentPass);
    await page.getByTestId("register-submit-btn").click();

    await expect(page).toHaveURL(/\/chat$/);
    await expect(page.getByRole("heading", { level: 1 })).toContainText(
      "Không gian Học tập Sư phạm Đa chế độ"
    );
    await expectZeroWcagViolations(page, "Desktop Light /chat empty");

    // Test Logout -> Login flow
    await page.getByTestId("logout-btn").click();
    await expect(page).toHaveURL(/\/login$/);
    await page.getByLabel("Địa chỉ Email").fill(uniqueEmail);
    await page.getByLabel("Mật khẩu").fill(studentPass);
    await page.getByTestId("login-submit-btn").click();
    await expect(page).toHaveURL(/\/chat$/);

    // 2. Send inheritance question streaming SSE -> answer, StatuteDrawer, ProvenanceInspector
    const inheritancePrompt =
      "Ông A và bà B có tài sản chung 1,8 tỷ đồng, có 2 con là anh C (25 tuổi) và cháu D (14 tuổi). Năm 2025 ông A mất, để lại di chúc hợp pháp cho anh C hưởng toàn bộ di sản. Hãy chia thừa kế theo Bộ luật Dân sự 2015.";
    await page.getByTestId("study-chat-input").fill(inheritancePrompt);
    await page.getByTestId("send-chat-btn").click();

    await expect(page).toHaveURL(/\/chat\/[0-9a-f-]{36}$/);
    const answerBox = page.getByTestId("assistant-answer-0");
    await expect(answerBox).toBeVisible();
    await expect(answerBox).toContainText("644");
    await expect(answerBox.getByTestId("markdown-mono-table")).toBeVisible();
    await expect(answerBox).not.toContainText("| :--- |");

    // Click citation pill -> StatuteDrawer opens with real content (not blank!)
    const firstCitationPill = page.getByTestId("citation-pill").first();
    await expect(firstCitationPill).toBeVisible();
    await firstCitationPill.click();

    const drawer = page.getByTestId("statute-drawer");
    await expect(drawer).toBeVisible();
    await expect(drawer).toContainText("Điều");
    await expect(drawer).toContainText("ĐANG HIỆU LỰC");
    await expectZeroWcagViolations(page, "Desktop Light StatuteDrawer open");
    await page.keyboard.press("Escape");
    await expect(drawer).toBeHidden();

    // Check ProvenanceInspector (Symbolic Anchor + Guardrail Audit) AND verify reload persistence
    const inspector = page.getByTestId("provenance-inspector");
    await expect(inspector).toContainText("CIVIL_INHERIT");
    await expect(inspector).toContainText("Di sản ròng");
    await page.getByTestId("xray-tab-audit").click();
    await expect(inspector).toContainText("Guardrail");
    await expect(inspector).toContainText("Telemetry Thực tế");

    // Reload /chat/:sessionId from PostgreSQL -> Symbolic Anchor & Guardrail Audit must re-hydrate
    await page.reload();
    await expect(page.getByTestId("assistant-answer-0")).toBeVisible();
    await expect(page.getByTestId("provenance-inspector")).toContainText("CIVIL_INHERIT");
    await expect(page.getByTestId("provenance-inspector")).toContainText("Di sản ròng");

    // Verify single-flight token refresh: corrupt access_token in localStorage (note: only triggers one expected 401 before silent refresh)
    // Next, test 3. Upload exam file (.txt) -> multi-question extract -> select question
    await page.getByTestId("toggle-upload-panel-btn").click();
    const uploadPanel = page.getByTestId("document-upload-panel");
    await expect(uploadPanel).toBeVisible();

    const examSampleContent = [
      "ĐỀ THI KẾT THÚC HỌC PHẦN PHÁP LUẬT ĐẠI CƯƠNG NĂM 2026",
      "Câu 1: Phân tích các yếu tố cấu thành vi phạm pháp luật của hành vi cố ý gây thương tích.",
      "Câu 2: Ông K mất để lại di sản 900 triệu đồng không có di chúc, có vợ và 2 con. Chia thừa kế của ông K.",
    ].join("\n");

    await page.getByTestId("exam-file-input").setInputFiles({
      name: "de_thi_pldc_2026.txt",
      mimeType: "text/plain",
      buffer: Buffer.from(examSampleContent, "utf8"),
    });

    await expect(page.getByTestId("extracted-questions-list")).toBeVisible();
    await expect(page.getByTestId("extracted-question-1")).toBeVisible();
    await page.getByTestId("use-question-grader-1").click();

    // 4. Automatically switched to STUDENT_DRAFT_GRADER -> grade draft with superseded ND 144/2021 warning
    const graderPanel = page.getByTestId("student-draft-grader");
    await expect(graderPanel).toBeVisible();
    await page
      .getByLabel("Bài làm nháp của sinh viên")
      .fill(
        "Hành vi trên là vi phạm pháp luật. Căn cứ Điều 7 Nghị định 144/2021/NĐ-CP để xử phạt hành chính về trật tự công cộng."
      );
    await page.getByTestId("submit-grade-btn").click();

    const gradeResult = page.getByTestId("grade-result-panel");
    await expect(gradeResult).toBeVisible();
    await expect(page.getByTestId("grade-total-score")).toBeVisible();
    await expect(page.getByTestId("grade-errors-warnings")).toContainText("ND1442021");
    await expect(page.getByTestId("grade-errors-warnings")).toContainText("ND2822025");
    await expectZeroWcagViolations(page, "Desktop Light StudentDraftGrader result");

    // 5. Switch back to EXAM_BAREM_SOLVER, add turn #2, then In-Place Edit & Regenerate turn #0
    await page.getByTestId("mode-tab-solver").click();
    await page
      .getByTestId("study-chat-input")
      .fill("Giả sử anh C từ chối nhận di sản theo Điều 620 BLDS thì chia thế nào?");
    await page.getByTestId("send-chat-btn").click();
    await expect(page.getByTestId("assistant-answer-2")).toBeVisible();

    // Edit Turn #0 in place -> Turn #2 must be truncated cleanly!
    await page.getByTestId("edit-turn-0").click();
    const editArea = page.getByTestId("edit-turn-textarea-0");
    await editArea.fill(
      "Ông A và bà B có tài sản chung 1,2 tỷ đồng, có 1 con chung là anh C (25 tuổi). Ông A mất năm 2025 không để lại di chúc. Hãy chia di sản của ông A."
    );
    await page.getByTestId("submit-regenerate-0").click();

    await expect(page.getByTestId("assistant-answer-0")).toBeVisible();
    await expect(page.getByTestId("turn-pair-2")).toHaveCount(0);

    // Test Immortal Retry Button when SSE emits an error event
    let failOnce = true;
    await page.route("**/api/v1/study/chat", async (route) => {
      if (failOnce) {
        failOnce = false;
        await route.fulfill({
          status: 200,
          contentType: "text/event-stream",
          body: 'event: error\ndata: {"code":"SIMULATED_STREAM_ERR","message":"Gián đoạn kết nối LLM giả lập","retryable":true}\n\n',
        });
        return;
      }
      await route.continue();
    });

    await page
      .getByTestId("study-chat-input")
      .fill("Nhận định đúng hay sai: Mọi hành vi trái pháp luật đều là vi phạm pháp luật.");
    await page.getByTestId("send-chat-btn").click();

    const retryBox = page.getByTestId("turn-retry-box-2");
    await expect(retryBox).toBeVisible();
    await expect(retryBox.getByRole("button", { name: "Thử lại ngay" })).toBeVisible();
    await retryBox.getByRole("button", { name: "Thử lại ngay" }).click();
    await expect(page.getByTestId("assistant-answer-2")).toBeVisible();
    await page.unroute("**/api/v1/study/chat");

    // Rename session (is_title_locked), Pin session, and Delete session via AlertDialog
    const sessionUrlMatch = /\/chat\/([0-9a-f-]{36})$/.exec(page.url());
    expect(sessionUrlMatch).not.toBeNull();
    const activeSessionId = sessionUrlMatch![1];

    await page.getByTestId(`rename-session-${activeSessionId}`).click();
    await page.getByLabel("Tiêu đề phiên mới").fill("Ôn thi Thừa kế BLDS Khóa Tiêu đề");
    await page.getByTestId("confirm-rename-session-btn").click();

    const sessionCard = page.getByTestId(`session-item-${activeSessionId}`);
    await expect(sessionCard).toContainText("Ôn thi Thừa kế BLDS Khóa Tiêu đề");
    await expect(sessionCard.getByLabel("Tiêu đề đã khóa")).toBeVisible();

    await page.getByTestId(`pin-session-${activeSessionId}`).click();
    await expect(sessionCard.getByLabel("Đã ghim")).toBeVisible();

    await page.getByTestId(`delete-session-${activeSessionId}`).click();
    await expectZeroWcagViolations(page, "Desktop Light Delete Session AlertDialog");
    await page.getByTestId("confirm-delete-session-btn").click();

    await expect(page).toHaveURL(/\/chat$/);
    await expect(page.getByTestId(`session-item-${activeSessionId}`)).toHaveCount(0);

    await diag.assertClean();
  });

  test("6. Corpus (Superseded & 0 NaN), Curriculum Ch.4 & Ch.5, Verifiers 3 Tabs, RBAC Student Block & Admin Console across Desktop/Mobile & Light/Dark", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    const diag = attachStrictDiagnostics(page);

    // Login as seeded STUDENT
    await page.goto("/login");
    await page.getByLabel("Địa chỉ Email").fill("student@vietlaw.edu.vn");
    await page.getByLabel("Mật khẩu").fill(SEED_PASSWORD);
    await page.getByTestId("login-submit-btn").click();
    await expect(page).toHaveURL(/\/chat$/);

    // A. Corpus Explorer: check deep-link (?code&article&clause), SUPERSEDED warning & Hybrid Search 0 NaN (Light + Dark)
    await page.goto("/corpus?code=blds2015&article=651&clause=1");
    await expect(page.getByTestId("statute-drawer")).toBeVisible();
    await expect(
      page.getByTestId("statute-drawer").locator('[data-highlighted="true"]').first()
    ).toBeVisible();
    await page.keyboard.press("Escape");

    await page.goto("/corpus?code=ND1442021");
    await expect(page.getByTestId("corpus-superseded-banner")).toBeVisible();
    await expect(page.getByTestId("corpus-superseded-banner")).toContainText("ND2822025");

    await page.getByTestId("corpus-tab-search").click();
    await page.getByTestId("corpus-hybrid-input").fill("người thừa kế theo pháp luật Điều 651");
    await page.getByTestId("corpus-hybrid-submit").click();
    const searchResults = page.getByTestId("corpus-search-results");
    await expect(searchResults).toBeVisible();
    const corpusText = await searchResults.innerText();
    expect(corpusText).not.toContain("NaN");
    await expectZeroWcagViolations(page, "Desktop Light /corpus");

    // Toggle Dark Mode & check WCAG AA on /corpus
    await page.getByTestId("theme-toggle-btn").click();
    await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
    await expectZeroWcagViolations(page, "Desktop Dark /corpus");

    // B. Curriculum Hub: Chapter 4 & Chapter 5 (0 crashes + StatuteDrawer 0 404s)
    await page.goto("/curriculum?chapter=4");
    await expect(page.getByTestId("curriculum-chapter-content-4")).toBeVisible();
    await expectZeroWcagViolations(page, "Desktop Dark /curriculum?chapter=4");

    await page.goto("/curriculum?chapter=5");
    const ch5 = page.getByTestId("curriculum-chapter-content-5");
    await expect(ch5).toBeVisible();
    const statuteBtn = ch5.getByTestId("curriculum-statute-btn").first();
    await expect(statuteBtn).toBeVisible();
    await statuteBtn.click();
    await expect(page.getByTestId("statute-drawer")).toBeVisible();
    await expect(page.getByTestId("statute-drawer")).toContainText("Điều");
    await page.keyboard.press("Escape");
    await expectZeroWcagViolations(page, "Desktop Dark /curriculum?chapter=5");

    // C. Symbolic Verifiers Lab: all 3 tabs (inheritance, criminal-age, guardrail)
    await page.goto("/verifiers?tab=inheritance");
    await page.getByTestId("run-inheritance-btn").click();
    await expect(page.getByTestId("inheritance-result-panel")).toBeVisible();
    await expect(page.getByTestId("inheritance-result-panel")).toContainText(
      "ĐẠT BẢO TOÀN DI SẢN 100%"
    );
    await expectZeroWcagViolations(page, "Desktop Dark /verifiers?tab=inheritance");

    await page.getByTestId("verifier-tab-criminal-age").click();
    await expect(page).toHaveURL(/tab=criminal-age/);
    await page.getByTestId("run-criminal-age-btn").click();
    await expect(page.getByTestId("criminal-age-result-panel")).toBeVisible();
    await expect(page.getByTestId("criminal-age-result-panel")).toContainText("417");
    await expectZeroWcagViolations(page, "Desktop Dark /verifiers?tab=criminal-age");

    await page.getByTestId("verifier-tab-guardrail").click();
    await expect(page).toHaveURL(/tab=guardrail/);
    await page.getByTestId("run-guardrail-btn").click();
    await expect(page.getByTestId("guardrail-result-panel")).toBeVisible();
    await expect(page.getByTestId("guardrail-result-panel")).toContainText("ND2822025");
    await expectZeroWcagViolations(page, "Desktop Dark /verifiers?tab=guardrail");

    // D. Student RBAC block on /admin
    await page.goto("/admin");
    await expect(page.getByTestId("rbac-access-denied")).toBeVisible();
    await expectZeroWcagViolations(page, "Desktop Dark /admin RBAC denied");

    // E. Mobile 390x844 Viewport Verification (Both Dark and Light + Radix Dialog focus-trap)
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto("/chat");
    await expectZeroWcagViolations(page, "Mobile 390x844 Dark /chat");

    // Open Mobile X-Ray Radix Dialog (< 768px) & verify focus-trap / Escape / WCAG AA
    await page.getByTestId("mobile-xray-trigger").click();
    const mobileXray = page.getByTestId("mobile-xray-dialog");
    await expect(mobileXray).toBeVisible();
    await expectZeroWcagViolations(page, "Mobile 390x844 Dark X-Ray Dialog");
    await page.keyboard.press("Escape");
    await expect(mobileXray).toBeHidden();

    // Switch Mobile back to Light theme & verify /chat, /corpus, /curriculum, /verifiers on 390x844
    await page.getByTestId("theme-toggle-btn").click();
    await expect(page.locator("html")).toHaveAttribute("data-theme", "light");
    await expectZeroWcagViolations(page, "Mobile 390x844 Light /chat");

    await page.goto("/corpus");
    await expectZeroWcagViolations(page, "Mobile 390x844 Light /corpus");

    await page.goto("/curriculum?chapter=5");
    await expect(page.getByTestId("curriculum-chapter-content-5")).toBeVisible();
    await expectZeroWcagViolations(page, "Mobile 390x844 Light /curriculum");

    await page.goto("/verifiers?tab=guardrail");
    await expectZeroWcagViolations(page, "Mobile 390x844 Light /verifiers");

    // F. Logout Student -> Login as ADMIN -> Verify /admin Governance Console (Light & Dark)
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.getByTestId("logout-btn").click();
    await expect(page).toHaveURL(/\/login$/);

    await page.getByLabel("Địa chỉ Email").fill("admin@vietlaw.edu.vn");
    await page.getByLabel("Mật khẩu").fill(SEED_PASSWORD);
    await page.getByTestId("login-submit-btn").click();
    await expect(page).toHaveURL(/\/chat$/);

    await page.goto("/admin");
    await expect(page.getByTestId("admin-console-page")).toBeVisible();
    await expect(page.getByTestId("admin-llm-status-grid")).toBeVisible();
    await expectZeroWcagViolations(page, "Desktop Light /admin Console");

    await page.getByTestId("theme-toggle-btn").click();
    await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
    await expectZeroWcagViolations(page, "Desktop Dark /admin Console");

    await diag.assertClean();
  });

  test("7. Token Refresh Lifecycle: Expired Access Token Triggers Single-Flight /auth/refresh Without Losing Session", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    const pageErrors: string[] = [];
    page.on("pageerror", (err) => pageErrors.push(err.message));

    await page.goto("/login");
    await page.getByLabel("Địa chỉ Email").fill("student@vietlaw.edu.vn");
    await page.getByLabel("Mật khẩu").fill(SEED_PASSWORD);
    await page.getByTestId("login-submit-btn").click();
    await expect(page).toHaveURL(/\/chat$/);

    // Replace access_token with an expired/invalid JWT while keeping valid refresh_token
    await page.evaluate(() => {
      window.localStorage.setItem("vietlaw_access_token", "expired.jwt.token");
    });

    let refreshCount = 0;
    page.on("response", (res) => {
      if (res.url().includes("/api/v1/auth/refresh") && res.status() === 200) {
        refreshCount += 1;
      }
    });

    await page.goto("/corpus");
    await expect(page.getByTestId("corpus-doc-BLDS2015")).toBeVisible();
    expect(refreshCount).toBe(1);
    expect(pageErrors).toEqual([]);
  });

  test("8. Boundary & Error Edge Cases: Auth 401/422, Refresh Expiry Redirect, Upload Validation, SSE answer_replace Self-Repair, What-If Patch, Overflow & Admin Ingest/Supersede", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    const pageErrors: string[] = [];
    page.on("pageerror", (err) => pageErrors.push(err.message));

    // A. Client validation + 401 invalid credentials on /login
    await page.goto("/login");
    await page.getByTestId("login-submit-btn").click();
    await expect(page.getByRole("alert")).toContainText("email hợp lệ");

    await page.getByLabel("Địa chỉ Email").fill("student@vietlaw.edu.vn");
    await page.getByLabel("Mật khẩu").fill("WrongPassword_999");
    await page.getByTestId("login-submit-btn").click();
    await expect(page.getByRole("alert")).toBeVisible();

    // B. Duplicate email 422 on /register
    await page.goto("/register");
    await page.getByLabel("Họ và tên").fill("Trùng Email");
    await page.getByLabel("Địa chỉ Email").fill("student@vietlaw.edu.vn");
    await page.getByLabel("Mật khẩu").fill("ValidPass_2026Strong");
    await page.getByTestId("register-submit-btn").click();
    await expect(page.getByRole("alert")).toBeVisible();

    // C. Login as ADMIN -> test Upload invalid extension, SSE answer_replace, Overflow, What-If & Admin Ingest/Supersede
    await page.goto("/login");
    await page.getByLabel("Địa chỉ Email").fill("admin@vietlaw.edu.vn");
    await page.getByLabel("Mật khẩu").fill(SEED_PASSWORD);
    await page.getByTestId("login-submit-btn").click();
    await expect(page).toHaveURL(/\/chat$/);

    // Invalid file extension (.png) rejected cleanly on client
    await page.getByTestId("toggle-upload-panel-btn").click();
    await page.getByTestId("exam-file-input").setInputFiles({
      name: "anh_chup.png",
      mimeType: "image/png",
      buffer: Buffer.from([137, 80, 78, 71]),
    });
    await expect(page.getByRole("alert")).toContainText("Định dạng tệp không hỗ trợ");
    await page.getByTestId("toggle-upload-panel-btn").click();

    // SSE answer_replace Self-Repair event renders cleanly without UI freeze
    await page.route("**/api/v1/study/chat", async (route) => {
      const sseBody = [
        'event: session_meta\ndata: {"session_id":"00000000-0000-4000-8000-000000000099","turn_index":0,"title":"Phiên kiểm thử Self-Repair","study_mode":"EXAM_BAREM_SOLVER","archetype_mode":"GENERAL_THEORY"}\n\n',
        'event: answer_delta\ndata: {"content":"Bản nháp ban đầu có sai lệch."}\n\n',
        'event: citation_audit\ndata: {"total_citations":1,"verified_active_count":1,"warn_superseded_count":0,"unverified_clause_count":0,"unverified_article_count":0,"external_statute_count":0,"precision":1.0,"has_cjk_leak":false,"anchor_consistent":true,"severe_violation":true,"latency_ms":1.2}\n\n',
        'event: answer_replace\ndata: {"answer":"Nội dung đã được Guardrail hiệu đính chuẩn xác theo Kho Luật 2026.","reason":"guardrail_severe_violation_repair"}\n\n',
        'event: done\ndata: {"session_id":"00000000-0000-4000-8000-000000000099","turn_index":0,"title":"Phiên kiểm thử Self-Repair","telemetry":{"raw_llm_used":false,"provider":"offline","model":"deterministic","total_ms":15.2,"guardrail_ms":1.2,"was_repaired":true}}\n\n',
      ].join("");
      await route.fulfill({
        status: 200,
        contentType: "text/event-stream",
        body: sseBody,
      });
    });

    // Prevent follow-up detail fetch on synthetic session ID
    await page.route("**/api/v1/sessions/00000000-0000-4000-8000-000000000099", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          id: "00000000-0000-4000-8000-000000000099",
          title: "Phiên kiểm thử Self-Repair",
          is_title_locked: true,
          study_mode: "EXAM_BAREM_SOLVER",
          is_pinned: false,
          structured_state: {},
          messages: [],
          created_at: new Date().toISOString(),
          updated_at: new Date().toISOString(),
        }),
      });
    });

    await page.getByTestId("study-chat-input").fill("Kiểm tra cơ chế tự động sửa lỗi answer_replace");
    await page.getByTestId("send-chat-btn").click();
    await expect(page.getByTestId("assistant-answer-0")).toContainText(
      "Nội dung đã được Guardrail hiệu đính chuẩn xác"
    );
    await expect(page.getByText("Guardrail đã tự động hiệu đính câu trả lời")).toBeVisible();
    await page.unroute("**/api/v1/study/chat");
    await page.unroute("**/api/v1/sessions/00000000-0000-4000-8000-000000000099");

    // What-If patch in DEFAULT Natural Mode (with human name) + Structured Mode on /verifiers
    await page.goto("/verifiers?tab=inheritance");
    await page.getByRole("button", { name: "Thêm biến đổi What-If" }).click();
    await page.getByLabel("Đối tượng hoặc trường biến đổi 1").fill("Bà Lan");
    await page.getByTestId("run-inheritance-btn").click();
    await expect(page.getByTestId("inheritance-result-panel")).toContainText(
      "ĐẠT BẢO TOÀN DI SẢN 100%"
    );

    await page.getByRole("button", { name: "Cấu trúc dữ kiện", exact: true }).click();
    await page.getByTestId("run-inheritance-btn").click();
    await expect(page.getByTestId("inheritance-result-panel")).toContainText(
      "ĐẠT BẢO TOÀN DI SẢN 100%"
    );

    // Admin Dynamic Corpus Ingestion + Supersede + Provision User
    const tempDocCode = `E2EDOC${Date.now().toString().slice(-6)}`;
    const replDocCode = `E2EREP${Date.now().toString().slice(-6)}`;
    const provisionedEmail = `lecturer_e2e_${Date.now()}@example.com`;
    createdDocCodes.push(tempDocCode, replDocCode);
    createdTestEmails.push(provisionedEmail);

    await page.goto("/admin");
    await page.getByLabel("Mã văn bản (code)").fill(tempDocCode);
    await page.getByLabel("Số hiệu chính thức").fill("99/2026/NQ-E2E");
    await page.getByLabel("Tên đầy đủ văn bản").fill("Nghị quyết kiểm thử E2E Wave 3");
    await page.getByRole("button", { name: "Nạp vào Kho Luật PostgreSQL" }).click();
    await expect(page.getByText(`Đã nạp thành công ${tempDocCode}`)).toBeVisible();

    await page.getByLabel("Mã văn bản hết hiệu lực (code)").fill(tempDocCode);
    await page.getByLabel("Mã văn bản thay thế mới (superseded_by_code)").fill(replDocCode);
    await page.getByRole("button", { name: "Đánh dấu Hết hiệu lực" }).click();
    await expect(page.getByText(`Đã chuyển ${tempDocCode} sang trạng thái SUPERSEDED`)).toBeVisible();

    await page.getByLabel("Họ và tên").fill("Giảng viên E2E");
    await page.getByLabel("Địa chỉ Email công vụ").fill(provisionedEmail);
    await page.getByLabel("Mật khẩu khởi tạo").fill("LecturerWave3_Strong2026");
    await page.getByRole("button", { name: "Tạo Tài khoản" }).click();
    await expect(page.getByText(`Đã cấp tài khoản ${provisionedEmail}`)).toBeVisible();

    // Expired access_token AND expired refresh_token -> clean redirect to /login
    await page.evaluate(() => {
      window.localStorage.setItem("vietlaw_access_token", "invalid.access.jwt");
      window.localStorage.setItem("vietlaw_refresh_token", "invalid_refresh_token_00000000000000");
    });
    await page.goto("/corpus");
    await expect(page).toHaveURL(/\/login$/);
    expect(pageErrors).toEqual([]);
  });
});
