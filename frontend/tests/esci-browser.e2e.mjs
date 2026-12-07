// Exercise the built browser with deterministic test fixtures, including missing ranks and failed fetches.
import assert from "node:assert/strict";
import { createServer } from "node:http";
import { readFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";
import path from "node:path";
import { chromium } from "playwright-core";

const dist = fileURLToPath(new URL("../dist/", import.meta.url));
const server = createServer(async (req, res) => {
  const key = new URL(req.url, "http://localhost").pathname;
  const file = path.join(dist, key.endsWith("/") ? key + "index.html" : key);
  try {
    const body = await readFile(file);
    const mime = {
      ".html": "text/html",
      ".js": "application/javascript",
      ".css": "text/css",
      ".png": "image/png",
    };
    res.writeHead(200, {
      "Content-Type": mime[path.extname(file)] ?? "application/octet-stream",
    });
    res.end(body);
  } catch {
    res.writeHead(404);
    res.end();
  }
});
await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
const browser = await chromium.launch({ channel: "chrome", headless: true });
const ids = Array.from(
  { length: 24 },
  (_, i) => "B" + String(i + 1).padStart(9, "0"),
);
const rows = ids.map((id, i) => [
  id,
  "Sample " + i,
  "Test brand",
  null,
  i % 2 === 0 ? 1 : 0,
  i % 2 === 0 ? 1001 : null,
]);
const data = {};
for (const market of ["us", "es", "jp"]) {
  data["data/" + market + "/queries.json"] = Array.from(
    { length: 14 },
    (_, i) => [1000 + i, market + " phrase " + i, 2, 0],
  );
  data["data/" + market + "/0.json"] = Object.fromEntries(
    Array.from({ length: 14 }, (_, i) => [
      1000 + i,
      [
        [
          400 + i,
          ids[0],
          market + " first",
          "One",
          "Blue",
          "S",
          1,
          market === "jp" ? null : 2,
          market === "jp" ? null : 1,
        ],
        [
          500 + i,
          ids[1],
          market + " second",
          null,
          null,
          "E",
          0,
          market === "jp" ? null : 1,
          market === "jp" ? null : 2,
        ],
      ],
    ]),
  );
  data["catalog/" + market + "/index.json"] = {
    total: 24,
    pages: [
      [ids[0], ids[16], 17],
      [ids[17], ids[23], 7],
    ],
  };
  data["catalog/" + market + "/0.json"] = rows.slice(0, 17);
  data["catalog/" + market + "/1.json"] = rows.slice(17);
}
data["data/manifest.json"] = {
  markets: Object.fromEntries(
    ["us", "es", "jp"].map((m) => [m, { queries: 14, products: 2, pairs: 28 }]),
  ),
};
data["data/benchmark.json"] = Object.fromEntries(
  ["us", "es", "jp"].map((m) => [
    m,
    { full: { neural: { ndcg_at_10: 0.78 }, bm25: { ndcg_at_10: 0.75 } } },
  ]),
);
try {
  const page = await browser.newPage({
    viewport: { width: 1280, height: 870 },
  });
  page.setDefaultTimeout(8000);
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  let failManifest = true,
    failChunk = true;
  await page.route("**/esci-tests/{data,catalog}/**", async (route) => {
    const key = new URL(route.request().url()).pathname.replace(
      "/esci-tests/",
      "",
    );
    if (key === "data/manifest.json" && failManifest) {
      failManifest = false;
      return route.fulfill({ status: 503 });
    }
    if (key === "catalog/us/1.json" && failChunk) {
      failChunk = false;
      return route.fulfill({ status: 503 });
    }
    return route.fulfill({
      status: key in data ? 200 : 404,
      json: data[key] ?? {},
    });
  });
  await page.goto("http://127.0.0.1:" + server.address().port + "/esci-tests/");
  await page
    .getByRole("alertdialog")
    .getByRole("button", { name: /重试/ })
    .click();
  const candidates = page.locator(".candidates li h3");
  await page.getByText("BGE 0.7800").waitFor();
  await page.waitForFunction(
    () =>
      document.querySelector(".candidates li h3")?.textContent === "us second",
  );
  await page.getByLabel("商品排序方式").selectOption("bm25");
  assert.equal(await candidates.first().innerText(), "us first");
  await page.getByRole("button", { name: "下一页", exact: true }).click();
  await page.getByRole("heading", { name: "us phrase 12" }).waitFor();
  await page.getByLabel("搜索查询或编号").fill("phrase 9");
  await page.getByRole("heading", { name: "us phrase 9" }).waitFor();
  await page.getByRole("button", { name: "日本", exact: true }).click();
  await page.locator(".candidates li h3", { hasText: "jp first" }).waitFor();
  assert.deepEqual(
    await page.getByLabel("商品排序方式").locator("option").allTextContents(),
    ["原始记录顺序"],
  );
  await page.getByRole("button", { name: "美国", exact: true }).click();
  await page.getByRole("button", { name: "全部商品", exact: true }).click();
  await page
    .getByText("商品列表加载失败", { exact: false })
    .getByRole("button", { name: "重试" })
    .click();
  const catalog = page.locator(".catalog li");
  await catalog.nth(19).waitFor();
  assert.equal(await catalog.count(), 20);
  await page.getByRole("button", { name: "下一页商品" }).click();
  await page.getByRole("heading", { name: "Sample 20", exact: true }).waitFor();
  assert.equal(await catalog.count(), 4);
  await page.getByLabel("精确 ASIN").fill(ids[2].toLowerCase());
  await page.getByRole("button", { name: "查找 ASIN" }).click();
  await page
    .locator(".catalog li.target")
    .getByRole("heading", { name: "Sample 2", exact: true })
    .waitFor();
  await page
    .locator(".catalog li.target")
    .getByRole("button", { name: /看样例查询/ })
    .click();
  await page
    .getByRole("heading", { name: "us phrase 1", exact: true })
    .waitFor();
  await page.setViewportSize({ width: 390, height: 760 });
  assert.ok(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= window.innerWidth,
    ),
  );
  assert.deepEqual(errors, []);
  console.log(
    "ESCI browser passed: server failure recovery, ranks, missing ranks, search, pagination, metrics, market switching, cross-block product paging, ASIN lookup, sample drill-down and mobile width.",
  );
} finally {
  await browser.close();
  await new Promise((resolve) => server.close(resolve));
}
