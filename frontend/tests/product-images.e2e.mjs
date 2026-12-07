import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { chromium } from "playwright-core";

// Fault-injection fixtures exercise image selection without a dependency on the CDN.
const ids = ["us:B003ELYQJI", "us:B094QH5MWN", "us:B079T2CM5V"];
const cdn = "https://m.media-amazon.com/images/I/";
const sourceUrl = "https://www.amazon.com/dp/B003ELYQJI";
const record = (url) => ({ url, sourceUrl, sourceLabel: "测试图源" });
const photos = {
  version: 1,
  items: {
    [ids[0]]: record(cdn + "fixture-ok.jpg"),
    [ids[1]]: record(cdn + "fixture-error.jpg"),
    [ids[2]]: record("https://untrusted.invalid/test.jpg"),
  },
};
const illustration = "/assets/test-illustration.png";
const drawings = {
  version: 1,
  items: {
    [ids[1]]: { url: illustration, label: "鼠标" },
    [ids[2]]: { url: "//untrusted.invalid/drawing.png", label: "瓶装饮料" },
  },
};
const bytes = await readFile(
  new URL("../public/assets/subeach-logo.png", import.meta.url),
);
const base = process.env.FAQ_TEST_URL ?? "http://127.0.0.1:5173";
const browser = await chromium.launch({
  channel: process.env.FAQ_BROWSER_CHANNEL ?? "chrome",
  headless: true,
});
try {
  const page = await browser.newPage({
    viewport: { width: 1360, height: 900 },
  });
  const errors = [];
  let photoRequests = 0,
    drawingRequests = 0,
    unsafeRequests = 0;
  page.on("pageerror", (error) => errors.push(error.message));
  await page.route("**/assets/product-images.json", async (route) => {
    photoRequests++;
    await route.fulfill({ json: photos });
  });
  await page.route("**/assets/product-illustrations.json", async (route) => {
    drawingRequests++;
    await route.fulfill({ json: drawings });
  });
  await page.route(cdn + "fixture-ok.jpg", (route) =>
    route.fulfill({ body: bytes, contentType: "image/png" }),
  );
  await page.route(cdn + "fixture-error.jpg", (route) => route.abort());
  await page.route("**" + illustration, (route) =>
    route.fulfill({ body: bytes, contentType: "image/png" }),
  );
  await page.route("**/untrusted.invalid/**", (route) => {
    unsafeRequests++;
    return route.abort();
  });
  await page.goto(base);
  const button = (name) => page.getByRole("button", { name, exact: true });
  await button("咨询入耳式耳机")
    .locator('[data-kind="photo"] img')
    .evaluate((el) => el.decode());
  await button("咨询无线鼠标")
    .locator('[data-kind="illustration"] img')
    .evaluate((el) => el.decode());
  await button("咨询无线鼠标")
    .getByText("品类示意图", { exact: true })
    .waitFor();
  await button("咨询瓶装饮料")
    .getByText("暂无实物图", { exact: true })
    .waitFor();
  await button("浏览商品库").click();
  await page.locator(".product-card").first().waitFor();
  await page.getByLabel("搜索真实商品").fill("Panasonic ErgoFit");
  await Promise.all([
    page.waitForResponse(
      (r) =>
        new URL(r.url()).searchParams.get("q") === "Panasonic ErgoFit" &&
        r.ok(),
    ),
    button("搜索商品").click(),
  ]);
  const card = page
    .locator(".product-card")
    .filter({ hasText: "RP-HJE120-R" })
    .first();
  await card.locator('[data-kind="photo"] img').evaluate((el) => el.decode());
  await card.click();
  const detail = page.getByRole("dialog");
  await detail.locator('[data-kind="photo"] img').evaluate((el) => el.decode());
  assert.equal(
    await detail
      .getByRole("link", { name: "图片来源：测试图源" })
      .getAttribute("href"),
    sourceUrl,
  );
  await page.setViewportSize({ width: 390, height: 844 });
  assert.equal(
    await page.evaluate(
      () => document.documentElement.scrollWidth > innerWidth,
    ),
    false,
  );
  const bounds = await detail.boundingBox();
  assert.ok(bounds.x >= 0 && bounds.x + bounds.width <= 390);
  assert.equal(photoRequests, 1);
  assert.equal(drawingRequests, 1);
  assert.equal(unsafeRequests, 0);
  await page.keyboard.press("Escape");
  const pixel = Buffer.from(
    "R0lGODlhAQABAIAAAAAAAP///ywAAAAAAQABAAACAUwAOw==",
    "base64",
  );
  photos.items[ids[0]] = record(cdn + "fixture-pixel.gif");
  photos.items[ids[1]] = record(cdn + "fixture-slow.jpg");
  await page.route(cdn + "fixture-pixel.gif", (route) =>
    route.fulfill({ body: pixel, contentType: "image/gif" }),
  );
  let delayed;
  await page.route(cdn + "fixture-slow.jpg", (route) => {
    delayed = route;
  });
  const tinyResponse = page.waitForResponse(cdn + "fixture-pixel.gif");
  await page.reload({ waitUntil: "domcontentloaded" });
  await tinyResponse;
  await button("咨询入耳式耳机")
    .getByText("暂无实物图", { exact: true })
    .waitFor();
  await button("咨询无线鼠标").locator('[data-kind="photo"]').waitFor();
  await button("咨询无线鼠标")
    .locator('[data-kind="illustration"] img')
    .evaluate((el) => el.decode());
  await delayed.abort();
  await page.unroute("**/assets/product-images.json");
  await page.route("**/assets/product-images.json", (route) =>
    route.fulfill({ status: 503 }),
  );
  await page.reload();
  await button("咨询无线鼠标")
    .locator('[data-kind="illustration"] img')
    .evaluate((el) => el.decode());
  await button("咨询入耳式耳机")
    .getByText("暂无实物图", { exact: true })
    .waitFor();
  await button("咨询无线鼠标").click();
  await page.getByRole("region", { name: "当前咨询商品" }).waitFor();
  assert.deepEqual(errors, []);
  console.log(
    "Passed exact-product images on shelf, list and dialog, linked source, missing/broken and untrusted image fallbacks, partial manifest outage and mobile layout.",
  );
} finally {
  await browser.close();
}
