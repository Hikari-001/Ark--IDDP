import { mkdir } from "node:fs/promises";
import path from "node:path";
import { chromium } from "playwright-core";

const edgePath =
  "C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe";
const outputDir = path.resolve("docs", "images");
const baseUrl = process.env.ARK_DOCS_URL || "http://127.0.0.1:3000";

await mkdir(outputDir, { recursive: true });

const browser = await chromium.launch({
  executablePath: edgePath,
  headless: true,
});

async function waitForApp(page) {
  await page.getByRole("heading", { name: "方舟智药 ARK" }).waitFor();
  await page.waitForTimeout(1200);
}

async function screenshot(page, filename, options = {}) {
  await page.screenshot({
    path: path.join(outputDir, filename),
    animations: "disabled",
    ...options,
  });
}

try {
  const desktop = await browser.newPage({
    viewport: { width: 1440, height: 1000 },
    deviceScaleFactor: 1,
  });
  await desktop.goto(baseUrl, { waitUntil: "domcontentloaded" });
  await waitForApp(desktop);
  await screenshot(desktop, "01-platform-home.png");

  const historySection = desktop
    .locator("section")
    .filter({ hasText: "最近检索记录" });
  const krasButton = historySection
    .locator("button")
    .filter({ hasText: "9IAY" })
    .first();
  await krasButton.click();
  await desktop
    .getByText("GTPase KRas", { exact: false })
    .first()
    .waitFor({ timeout: 15000 });
  await desktop.waitForTimeout(2500);

  const targetHeading = desktop
    .getByRole("heading", { name: "KRAS", exact: true })
    .first();
  await targetHeading.scrollIntoViewIfNeeded();
  await screenshot(desktop, "02-kras-analysis-result.png");

  const validation = desktop
    .getByText("共晶配体重新对接", { exact: true })
    .first();
  await validation.scrollIntoViewIfNeeded();
  const validationCard = validation.locator(
    'xpath=ancestor::div[contains(@class,"rounded-xl")][1]',
  );
  await validationCard.screenshot({
    path: path.join(outputDir, "03-redocking-validation.png"),
    animations: "disabled",
  });

  const candidateHeading = desktop.getByText("候选化合物评估集", {
    exact: true,
  });
  await candidateHeading.scrollIntoViewIfNeeded();
  await screenshot(desktop, "04-candidate-evidence.png");

  await desktop.getByRole("button", { name: "数据库概览" }).click();
  await desktop.getByRole("dialog", { name: "数据库与数据源" }).waitFor();
  await desktop.waitForTimeout(500);
  await screenshot(desktop, "05-data-sources.png");

  const mobile = await browser.newPage({
    viewport: { width: 390, height: 844 },
    deviceScaleFactor: 1,
  });
  await mobile.goto(baseUrl, { waitUntil: "domcontentloaded" });
  await waitForApp(mobile);
  await screenshot(mobile, "06-mobile-home.png");
} finally {
  await browser.close();
}
