import assert from "node:assert/strict";
import { chromium } from "playwright-core";

const base = process.env.FAQ_TEST_URL ?? "http://127.0.0.1:5173";
const browser = await chromium.launch({
  channel: process.env.FAQ_BROWSER_CHANNEL ?? "chrome",
  headless: true,
});
try {
  const page = await browser.newPage({
    viewport: { width: 1360, height: 920 },
  });
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.message));
  const manifest = await (
    await page.request.get(base + "/assets/product-categories.json")
  ).json();
  const total = Object.keys(manifest.items).length;
  const categorySize = (id) =>
    Object.values(manifest.items).filter((value) => value === id).length;
  assert.ok(manifest.categories.length >= 8);
  for (const category of manifest.categories) {
    assert.equal(manifest.items[category.featuredId], category.id);
  }
  const selected = manifest.categories.find(
    (category) => categorySize(category.id) > 12,
  );
  assert.ok(selected);
  const button = (name) => page.getByRole("button", { name, exact: true });
  async function result(action, category, offset = 0, query = "") {
    const wait = page.waitForResponse((res) => {
      const url = new URL(res.url());
      return (
        url.pathname === "/api/v1/products" &&
        (url.searchParams.get("category") || "") === category &&
        Number(url.searchParams.get("offset")) === offset &&
        url.searchParams.get("q") === query
      );
    });
    await action();
    const response = await wait;
    assert.equal(response.status(), 200);
    const data = await response.json();
    assert.equal(data.catalogTotal, total);
    if (category) {
      assert.equal(data.modelId, "bm25-product");
      assert.ok(data.items.every((row) => manifest.items[row.id] === category));
    }
    return data;
  }
  await page.goto(base);
  const menu = page.getByRole("group", { name: "按品类找商品" });
  const catButton = menu.getByRole("button", {
    name: selected.label,
    exact: true,
  });
  await menu.waitFor();
  await button("换一组推荐商品").click();
  const nextPick = manifest.categories.find(
    (c) =>
      !["us:B003ELYQJI", "us:B094QH5MWN", "us:B079T2CM5V"].includes(
        c.featuredId,
      ),
  );
  const nextRecord = await (
    await page.request.get(
      base + "/api/v1/products/" + encodeURIComponent(nextPick.featuredId),
    )
  ).json();
  await button("咨询" + nextPick.label)
    .getByText(nextRecord.title, { exact: true })
    .waitFor();
  const first = await result(async () => {
    if (await catButton.count()) await catButton.click();
    else await menu.getByLabel("浏览更多品类").selectOption(selected.id);
  }, selected.id);
  assert.equal(first.total, categorySize(selected.id));
  const select = page.getByLabel("商品品类", { exact: true });
  assert.equal(await select.inputValue(), selected.id);
  assert.equal(
    await page.getByLabel("商品检索模型", { exact: true }).isDisabled(),
    true,
  );
  const second = await result(() => button("下一页").click(), selected.id, 12);
  assert.equal(second.total, first.total);
  assert.ok(
    second.items.every((row) => !first.items.some((p) => p.id === row.id)),
  );
  await page.getByLabel("搜索真实商品").fill("unlistedterm724zx");
  const filtered = await result(
    () => button("搜索商品").click(),
    selected.id,
    0,
    "unlistedterm724zx",
  );
  assert.equal(filtered.total, 0);
  assert.equal(
    await page.getByText("没有找到匹配的商品", { exact: true }).isVisible(),
    true,
  );
  await page.setViewportSize({ width: 390, height: 844 });
  const other = manifest.categories.find((c) => c.id !== selected.id);
  await result(() => select.selectOption(other.id), other.id);
  await button("查看本类推荐").click();
  const dialog = page.getByRole("dialog");
  const expected = await (
    await page.request.get(
      base + "/api/v1/products/" + encodeURIComponent(other.featuredId),
    )
  ).json();
  await dialog
    .getByRole("heading", { name: expected.title, exact: true })
    .waitFor();
  const bounds = await dialog.boundingBox();
  assert.ok(bounds.x >= 0 && bounds.x + bounds.width <= 390);
  await button("咨询这件商品").click();
  await page
    .getByRole("region", { name: "当前咨询商品" })
    .getByText(expected.title, { exact: true })
    .waitFor();
  await button("商品资料").click();
  await page.locator(".product-card").first().waitFor();
  assert.equal(await select.inputValue(), "");
  assert.equal(
    await page.getByLabel("商品检索模型", { exact: true }).isEnabled(),
    true,
  );
  const model = page.getByLabel("商品检索模型", { exact: true });
  const neural = model
    .locator('option:enabled:not([value="bm25-product"])')
    .first();
  if (await neural.count()) {
    await model.selectOption(await neural.getAttribute("value"));
    await result(() => select.selectOption(selected.id), selected.id);
    assert.equal(await model.inputValue(), "bm25-product");
    assert.equal(await model.isDisabled(), true);
  }
  assert.deepEqual(errors, []);
  console.log(
    JSON.stringify({
      catalogTotal: total,
      categories: manifest.categories.length,
      selected: selected.label,
      categoryTotal: first.total,
      secondPage: second.items.length,
      recommended: expected.id,
      pageErrors: errors,
    }),
  );
} finally {
  await browser.close();
}
