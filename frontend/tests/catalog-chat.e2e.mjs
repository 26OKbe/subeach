import assert from "node:assert/strict";
import { chromium } from "playwright-core";

const base = process.env.FAQ_TEST_URL ?? "http://127.0.0.1:5173";
const browser = await chromium.launch({
  channel: process.env.FAQ_BROWSER_CHANNEL ?? "chrome",
  headless: true,
});
const page = await browser.newPage({ viewport: { width: 1360, height: 900 } });
const errors = [];
page.on("pageerror", (e) => errors.push(e.message));
const button = (name) => page.getByRole("button", { name, exact: true });
async function nextReply(action) {
  const answer = page.waitForResponse(
    (r) =>
      new URL(r.url()).pathname === "/api/v1/chat" &&
      r.request().method() === "POST",
  );
  await action();
  const res = await answer;
  assert.equal(res.status(), 200);
  const body = await res.json();
  await page
    .locator(".chat-message.assistant")
    .last()
    .getByText(body.answer, { exact: true })
    .waitFor();
  return { request: res.request().postDataJSON(), body };
}
try {
  await page.goto(base);
  const input = page.getByLabel("输入购物问题");
  const earbud = await (
    await page.request.get(base + "/api/v1/products/us%3AB003ELYQJI")
  ).json();
  const context = page.getByRole("region", { name: "当前咨询商品" });
  await button("咨询入耳式耳机").click();
  assert.match(await context.innerText(), /Panasonic/);
  const reply = await nextReply(() => button("这件商品是什么颜色？").click());
  assert.equal(reply.request.productId, earbud.id);
  assert.equal(reply.body.modelVersion, "catalog-fields-v1");
  assert.equal(reply.body.sources[0].faqId, earbud.id);
  assert.match(reply.body.answer, /red|红/i);
  await page.locator(".source-link").last().click();
  const dialog = page.getByRole("dialog", { name: earbud.title });
  await dialog.getByText(earbud.attributes.color, { exact: true }).waitFor();
  assert.equal(
    await dialog
      .getByRole("link", { name: /查看来源链接/ })
      .getAttribute("href"),
    earbud.sourceUrl,
  );
  await page.keyboard.press("Escape");
  await input.fill("这款现在多少钱，有现货吗？");
  const price = await nextReply(() => input.press("Enter"));
  assert.match(price.body.answer, /实时|未记录|未收录|价格/);
  await button("取消商品选择").click();
  assert.equal(await context.count(), 0);
  await input.fill("RP-HJE120-R 是什么颜色？");
  const named = await nextReply(() => input.press("Enter"));
  assert.equal(named.request.productId, undefined);
  assert.equal(named.body.sources[0].faqId, earbud.id);
  await context.getByText(earbud.title, { exact: true }).waitFor();
  await button("新建咨询").click();
  await button("咨询无线鼠标").waitFor();
  assert.equal(await context.count(), 0);
  await button("浏览商品库").click();
  await page.locator(".product-card").first().click();
  const fromCatalog = await page.locator("dialog h2").textContent();
  await button("咨询这件商品").click();
  await context.getByText(fromCatalog, { exact: true }).waitFor();
  await input.fill("发票在哪儿申请？");
  const policy = await nextReply(() => input.press("Enter"));
  assert.ok(policy.body.sources.some((s) => s.sourceType !== "product"));
  await button("新建咨询").click();
  await page.setViewportSize({ width: 390, height: 844 });
  await button("咨询瓶装饮料").click();
  assert.match(await context.innerText(), /Pepsi/);
  assert.equal(
    await page.evaluate(
      () => document.documentElement.scrollWidth > innerWidth,
    ),
    false,
  );
  await button("这件商品是什么品牌？").click();
  await page.locator(".source-link").last().waitFor();
  assert.match(
    await page.locator(".chat-message.assistant").last().innerText(),
    /Pepsi/,
  );
  assert.deepEqual(errors, []);
  console.log(
    "Passed desktop and mobile catalog chat, verified original fields and source, price boundary, typed SKU and follow-up selection, context reset, and catalog-to-policy routing.",
  );
} finally {
  await browser.close();
}
