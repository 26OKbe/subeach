import assert from "node:assert/strict";
import { mkdir, writeFile } from "node:fs/promises";
import { chromium } from "playwright-core";

// Run against the local frontend and backend; no browser or model metrics are mocked.
const baseURL = process.env.FAQ_TEST_URL ?? "http://127.0.0.1:5173";
const reportURL = new URL(
  "../../experiments/checks/browser.json",
  import.meta.url,
);
const checks = [];
const pageErrors = [];
let failure;
const browser = await chromium.launch({
  channel: process.env.FAQ_BROWSER_CHANNEL ?? "chrome",
  headless: true,
});
try {
  const page = await browser.newPage({
    viewport: { width: 1366, height: 860 },
  });
  page.setDefaultTimeout(15000);
  page.on("pageerror", (error) => pageErrors.push(error.message));
  await page.goto(baseURL, { waitUntil: "networkidle" });
  await page.getByText("在线", { exact: true }).waitFor();
  const input = page.getByLabel("输入购物问题");

  await input.fill("退款");
  await input.evaluate((element) =>
    element.dispatchEvent(
      new KeyboardEvent("keydown", {
        key: "Enter",
        code: "Enter",
        bubbles: true,
        isComposing: true,
      }),
    ),
  );
  assert.equal(await input.inputValue(), "退款");
  assert.equal(await page.locator(".chat-message").count(), 0);
  checks.push("ime-enter-not-submitted");

  await page.getByRole("button", { name: "选择表情" }).click();
  await page.getByRole("button", { name: "😊", exact: true }).click();
  assert.match(await input.inputValue(), /😊/u);
  checks.push("emoji-insertion");

  await input.fill("下单后什么时候发货");
  await page.getByRole("button", { name: "发送", exact: true }).click();
  const shippingSource = page.getByRole("button", { name: "下单后何时发货", exact: true });
  await shippingSource.waitFor();
  checks.push("shipping-evidence");
  await shippingSource.click();
  await page.getByRole("dialog", { name: "知识来源" }).waitFor();
  await page.keyboard.press("Escape");
  assert.equal(await page.getByRole("dialog").count(), 0);
  checks.push("source-dialog-keyboard");

  await page.getByRole("button", { name: "新建咨询", exact: true }).click();
  await page.getByRole("heading", { name: "嗨，这里是 subeach" }).waitFor();
  await input.fill("我的退款什么时候到账");
  await input.press("Enter");
  await page
    .getByRole("button", { name: "已提交退款申请", exact: true })
    .click();
  await page.getByRole("button", { name: "退款进度与到账", exact: true }).waitFor();
  checks.push("refund-clarification");

  await input.fill("解释量子纠缠的数学原理");
  await input.press("Enter");
  await page
    .getByText(
      "目前的演示知识库没有足够依据回答这个问题。你可以咨询订单、物流、退换货、支付或发票。",
      { exact: true },
    )
    .waitFor();
  checks.push("unsupported-question-refused");
  await page.getByRole("button", { name: "咨询资料", exact: true }).click();
  await page.getByRole("button", { name: "收起咨询资料" }).click();
  checks.push("details-toggle");
  await page.getByRole("button", { name: "实验中心", exact: true }).click();
  await page.locator('.benchmark-page').waitFor();
  const experiments = await (await page.request.get(`${baseURL}/api/v1/experiments`)).json();
  if (experiments.runs.length) {
    await page.locator('.benchmark-table tbody tr').filter({hasText: experiments.runs[0].label}).first().waitFor();
  } else {
    await page.getByText(experiments.message, {exact: true}).waitFor();
  }
  checks.push("honest-experiment-status");

  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(`${baseURL}/?preview=1`, { waitUntil: "networkidle" });
  assert.equal(
    await page.evaluate(
      () => document.documentElement.scrollWidth > innerWidth,
    ),
    false,
  );
  checks.push("mobile-no-overflow");
  assert.deepEqual(pageErrors, []);
} catch (error) {
  failure = error;
} finally {
  await browser.close();
  await mkdir(new URL("./", reportURL), { recursive: true });
  const report = {
    status: failure ? "failed" : "passed",
    checkedAt: new Date().toISOString(),
    checks,
    pageErrors,
    scope: "engineering checks, not model evaluation",
    ...(failure ? { error: String(failure) } : {}),
  };
  await writeFile(reportURL, `${JSON.stringify(report, null, 2)}\n`);
  console.log(JSON.stringify(report));
}
if (failure) throw failure;
