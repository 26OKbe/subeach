import assert from 'node:assert/strict';
import { mkdir, writeFile } from 'node:fs/promises';
import { chromium } from 'playwright-core';

// These transport/storage fixtures test UI recovery only. They are not backend
// integration results, trained-model predictions, or benchmark measurements.
const baseUrl = process.env.FAQ_TEST_URL ?? 'http://127.0.0.1:5173';
const reportDirectory = new URL('../../work/frontend-feedback/', import.meta.url);
const reportUrl = new URL('feedback-tests.json', reportDirectory);
const modelFixtures = [
  { id: 'bm25', label: '测试夹具 · FAQ 模型甲', status: 'ready' },
  { id: 'fixture-faq-b', label: '测试夹具 · FAQ 模型乙', status: 'ready' },
];
const productModelFixtures = [
  { id: 'bm25-product', label: '测试夹具 · 商品模型甲', status: 'ready' },
  { id: 'fixture-product-b', label: '测试夹具 · 商品模型乙', status: 'ready' },
];
const knowledgeFixture = {
  version: 'ui-fixture-only',
  total: 1,
  items: [{
    id: 'fixture-refund', title: '测试夹具：退款说明', question: '测试退款问题',
    category: '售后', answer: '仅用于界面回归的说明，不代表真实商店政策。',
    sourceLabel: 'UI 测试夹具', sourceType: 'test', version: 'ui-fixture-only',
  }],
};
const answerFixture = {
  requestId: 'fixture-request', sessionId: 'fixture-session', action: 'answer',
  answer: '测试夹具回答：请求已成功恢复。', sources: [],
  modelVersion: 'ui-fixture-only', knowledgeVersion: 'ui-fixture-only',
  latencyMs: 0, options: [], stage: 'ui-fixture-only', clarificationId: null,
};
const experimentsFixture = {
  status: 'complete', stage: null, notice: '仅为界面测试夹具，不是实际模型指标。',
  dataset: { name: 'UI 测试夹具', split: 'fixture', queryCount: 0, corpusCount: 0 },
  runs: [{
    modelId: 'fixture-offline', label: '测试夹具 · 离线模型',
    recallAt1: null, recallAt5: null, mrrAt10: null, ndcgAt10: null,
    meanQueryLatencyMs: null, device: 'UI fixture',
  }],
};
const latencyFixture = {
  status: 'complete', notice: 'UI 测试夹具，未进行性能测量。',
  runs: [{
    modelId: 'fixture-latency', label: '测试夹具 · 延迟模型',
    measuredCount: 0, successfulCount: 0, errorCount: 0,
    meanMs: null, p50Ms: null, p95Ms: null,
  }],
};

function productFixture(query, index) {
  return {
    id: `fixture-${query || 'all'}-${index}`,
    title: `测试商品 ${query || 'all'} #${index}`,
    brand: 'UI fixture', description: '仅用于分页和错误恢复测试。',
    locale: 'en', sourceUrl: '', sourceDataset: 'UI transport fixture',
    datasetRevision: 'ui-fixture-only', snapshotNote: '并非真实商品快照。',
    attributes: {},
  };
}

function productsFixture(url) {
  const offset = Number(url.searchParams.get('offset') ?? 0);
  const query = url.searchParams.get('q') ?? '';
  return {
    status: 'ready', items: Array.from({ length: Math.min(12, 25 - offset) },
      (_, index) => productFixture(query, offset + index + 1)),
    total: 25, catalogTotal: 25, offset, limit: 12,
    searchMethod: 'UI fixture', modelId: url.searchParams.get('modelId'),
    modelVersion: 'ui-fixture-only', resultKind: 'matches',
    notice: '测试夹具，不代表真实数据或检索效果。',
  };
}

async function json(route, body, status = 200) {
  await route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(body) });
}

async function unavailable(route) {
  await route.fulfill({
    status: 503, contentType: 'text/html',
    body: '<html><body>SECRET_TEST_STACK: upstream unavailable</body></html>',
  });
}

function deferred() {
  let resolve;
  const promise = new Promise((complete) => { resolve = complete; });
  return { promise, resolve };
}

async function disabled(locator, expected) {
  await locator.waitFor({ state: 'visible' });
  await locator.page().waitForFunction(
    ({ element, expected }) => element.disabled === expected,
    { element: await locator.elementHandle(), expected },
  );
  assert.equal(await locator.isDisabled(), expected);
}

async function busy(locator) {
  await disabled(locator, true);
  assert.equal(await locator.getAttribute('aria-busy'), 'true', 'Pending action exposes aria-busy');
}

async function visible(locator) {
  await locator.waitFor({ state: 'visible' });
}

async function hidden(locator) {
  await locator.waitFor({ state: 'hidden' });
}

const scenarios = [];
function scenario(name, run) { scenarios.push({ name, run }); }

scenario('catalog picks: keep available cards and retry only the failed detail', async ({ page, override, boot, requests }) => {
  const path = '/products/us%3AB003ELYQJI';
  let first = true;
  override(async (entry) => {
    if (entry.path !== path || !first) return false;
    first = false;
    await unavailable(entry.route);
    return true;
  });
  await boot();
  const shelf = page.getByRole('region', {name:'挑选商品咨询'});
  await visible(shelf.getByRole('alert'));
  await visible(shelf.getByRole('button', {name:'咨询无线鼠标'}));
  await shelf.getByRole('button',{name:'重试',exact:true}).click();
  await visible(shelf.getByRole('button', {name:'咨询入耳式耳机'}));
  assert.equal(requests.filter(entry=>entry.path === path).length,2);
  assert.equal(requests.filter(entry=>entry.path === '/products/us%3AB094QH5MWN').length,1);
});

scenario('chat: pending feedback and synchronous duplicate-submit guard', async ({ page, override, gate, boot, requests }) => {
  const pending = gate();
  const started = gate();
  override(async ({ route, path }) => {
    if (path !== '/chat') return false;
    started.resolve();
    await pending.promise;
    await json(route, answerFixture);
    return true;
  });
  await boot();
  await page.getByLabel('输入购物问题').fill('测试问题：只应发送一次');
  await page.locator('form.message-input').evaluate((form) => {
    form.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }));
    form.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }));
  });
  await started.promise;
  await busy(page.getByRole('button', { name: '发送', exact: true }));
  await disabled(page.getByLabel('输入购物问题'), true);
  const progress = page.getByRole('progressbar', { name: '正在查找相关说明' });
  await visible(progress);
  assert.equal(await progress.getAttribute('aria-valuenow'), null, 'Unknown progress must not claim a percentage');
  assert.equal(requests.filter((entry) => entry.path === '/chat').length, 1);
  pending.resolve();
  await visible(page.locator('.chat-message.assistant').getByText(answerFixture.answer, { exact: true }));
  await hidden(progress);
  assert.equal(await page.locator('.chat-message.user').count(), 1);
  assert.equal(requests.filter((entry) => entry.path === '/chat').length, 1);
});

scenario('chat: HTML 503 is friendly; retry retains one user message', async ({ page, override, gate, boot, requests }) => {
  let calls = 0;
  const pendingRetry = gate();
  const retryStarted = gate();
  override(async ({ route, path }) => {
    if (path !== '/chat') return false;
    calls += 1;
    if (calls === 1) await unavailable(route);
    else {
      retryStarted.resolve();
      await pendingRetry.promise;
      await json(route, answerFixture);
    }
    return true;
  });
  await boot();
  const question = '测试问题：失败后保留这条输入';
  await page.getByLabel('输入购物问题').fill(question);
  await page.getByRole('button', { name: '发送', exact: true }).click();
  const dialog = page.getByRole('alertdialog');
  await visible(dialog);
  assert.match(await dialog.innerText(), /消息未能完成/);
  assert.match(await dialog.innerText(), /服务暂时不可用/);
  assert.doesNotMatch(await page.locator('body').innerText(), /SECRET_TEST_STACK|<html>/);
  assert.equal(await page.getByLabel('输入购物问题').inputValue(), question);
  assert.equal(await page.locator('.chat-message.user').count(), 1);
  await dialog.getByRole('button', { name: '重试', exact: true }).click();
  await retryStarted.promise;
  await busy(dialog.getByRole('button', { name: '正在重试', exact: true }));
  pendingRetry.resolve();
  await hidden(dialog);
  await visible(page.locator('.chat-message.assistant').getByText(answerFixture.answer, { exact: true }));
  assert.equal(await page.locator('.chat-message.user').count(), 1, 'Retry updates the failed message, not another copy');
  assert.equal(await page.getByLabel('输入购物问题').inputValue(), '');
  assert.deepEqual(requests.filter((entry) => entry.path === '/chat').map((entry) => entry.body.message), [question, question]);
});

scenario('session: slow DELETE locks reset/model switch and keeps old conversation until commit', async ({ page, override, gate, boot, requests }) => {
  const pending = gate();
  const started = gate();
  override(async ({ route, path, method }) => {
    if (path !== '/session' || method !== 'DELETE') return false;
    started.resolve();
    await pending.promise;
    await json(route, { status: 'ok' });
    return true;
  });
  await boot();
  await page.getByLabel('输入购物问题').fill('测试问题：清空前保留');
  await page.getByRole('button', { name: '发送', exact: true }).click();
  await visible(page.locator('.chat-message.assistant'));
  const newSession = page.getByRole('button', { name: '新建咨询', exact: true });
  await disabled(newSession, false);
  await newSession.evaluate((button) => { button.click(); button.click(); });
  await started.promise;
  await busy(newSession);
  await disabled(page.getByLabel('回答模型', { exact: true }), true);
  await disabled(page.getByLabel('输入购物问题'), true);
  await visible(page.getByRole('progressbar', { name: '正在新建咨询' }));
  assert.equal(await page.locator('.chat-message').count(), 2, 'No optimistic deletion of the old conversation');
  assert.equal(requests.filter((entry) => entry.path === '/session').length, 1);
  pending.resolve();
  await visible(page.getByRole('heading', { name: '嗨，这里是 subeach' }));
  await disabled(newSession, false);
  await disabled(page.getByLabel('回答模型', { exact: true }), false);
  assert.equal(await page.locator('.chat-message').count(), 0);
  assert.equal(requests.filter((entry) => entry.path === '/session').length, 1);
});

scenario('chat: HTTP 200 with an empty object is rejected before message state is committed', async ({ page, override, boot, requests }) => {
  let malformed = true;
  override(async ({ route, path }) => {
    if (path !== '/chat' || !malformed) return false;
    await json(route, {});
    return true;
  });
  await boot();
  const question = '测试问题：无效 JSON 结构不能标记已回复';
  await page.getByLabel('输入购物问题').fill(question);
  await page.getByRole('button', { name: '发送', exact: true }).click();
  const dialog = page.getByRole('alertdialog');
  await visible(dialog);
  assert.match(await dialog.innerText(), /服务返回了无法识别的内容/);
  assert.equal(await page.locator('.chat-message.assistant').count(), 0);
  assert.equal(await page.locator('.chat-message.user').count(), 1);
  assert.equal(await page.getByLabel('输入购物问题').inputValue(), question);
  await visible(page.getByRole('button', { name: '重试这条消息', exact: true }));
  malformed = false;
  await dialog.getByRole('button', { name: '重试', exact: true }).click();
  await hidden(dialog);
  await visible(page.locator('.chat-message.assistant').getByText(answerFixture.answer, { exact: true }));
  assert.equal(await page.locator('.chat-message.user').count(), 1);
  assert.equal(await page.getByLabel('输入购物问题').inputValue(), '');
  assert.equal(requests.filter((entry) => entry.path === '/chat').length, 2);
});

scenario('collections: malformed HTTP 200 models/knowledge preserve cached UI and recover', async ({ page, override, boot }) => {
  let malformedPath;
  override(async ({ route, path }) => {
    if (path !== malformedPath) return false;
    await json(route, path === '/models' ? {} : { ...knowledgeFixture, items: [null] });
    return true;
  });
  await boot();
  const modelSelect = page.getByLabel('回答模型', { exact: true });
  malformedPath = '/models';
  await page.getByRole('button', { name: '刷新回答模型', exact: true }).click();
  const dialog = page.getByRole('alertdialog');
  await visible(dialog);
  assert.match(await dialog.innerText(), /服务返回了无法识别的内容/);
  assert.equal(await modelSelect.getByRole('option').count(), modelFixtures.length);
  assert.equal(await modelSelect.inputValue(), 'bm25');
  malformedPath = undefined;
  await dialog.getByRole('button', { name: '重试', exact: true }).click();
  await hidden(dialog);
  await disabled(modelSelect, false);
  await hidden(page.locator('.service-recovery[role="alert"]'));
  await page.getByRole('button', { name: '知识库', exact: true }).click();
  const knowledge = page.locator('.knowledge-page');
  await visible(knowledge.getByText('测试夹具：退款说明', { exact: true }));
  malformedPath = '/knowledge';
  await knowledge.getByRole('button', { name: '刷新知识库', exact: true }).click();
  await visible(dialog);
  assert.match(await dialog.innerText(), /服务返回了无法识别的内容/);
  await visible(knowledge.getByText('测试夹具：退款说明', { exact: true }));
  assert.match(await knowledge.getByRole('alert').innerText(), /保留上次加载/);
  malformedPath = undefined;
  await dialog.getByRole('button', { name: '重试', exact: true }).click();
  await hidden(dialog);
  await hidden(knowledge.getByRole('alert'));
  await visible(knowledge.getByText('测试夹具：退款说明', { exact: true }));
});

scenario('models: failed refresh preserves usable choices and inline retry recovers', async ({ page, override, boot }) => {
  let failing = false;
  override(async ({ route, path }) => {
    if (path !== '/models' || !failing) return false;
    await unavailable(route);
    return true;
  });
  await boot();
  await page.getByRole('button', { name: '模型对照', exact: true }).click();
  const panel = page.locator('.compare-page');
  const refresh = panel.getByRole('button', { name: '刷新模型', exact: true });
  await disabled(refresh, false);
  failing = true;
  await refresh.click();
  await visible(page.getByRole('alertdialog'));
  assert.equal(await panel.getByRole('checkbox').count(), 2);
  await page.getByRole('button', { name: '稍后再试', exact: true }).click();
  await visible(panel.getByRole('alert'));
  failing = false;
  await panel.getByRole('button', { name: '重试加载模型', exact: true }).click();
  await hidden(panel.getByRole('alert'));
  await disabled(refresh, false);
  for (const checkbox of await panel.getByRole('checkbox').all()) await disabled(checkbox, false);
  await hidden(page.getByRole('alertdialog'));
});

scenario('knowledge: failed refresh retains cached content and retry replaces it', async ({ page, override, boot }) => {
  let mode = 'normal';
  override(async ({ route, path }) => {
    if (path !== '/knowledge' || mode === 'normal') return false;
    if (mode === 'failed') await unavailable(route);
    else await json(route, {
      ...knowledgeFixture,
      items: [{ ...knowledgeFixture.items[0], title: '测试夹具：已恢复的新说明' }],
    });
    return true;
  });
  await boot();
  await page.getByRole('button', { name: '知识库', exact: true }).click();
  const panel = page.locator('.knowledge-page');
  await visible(panel.getByText('测试夹具：退款说明', { exact: true }));
  mode = 'failed';
  await panel.getByRole('button', { name: '刷新知识库', exact: true }).click();
  await visible(page.getByRole('alertdialog'));
  await visible(panel.getByText('测试夹具：退款说明', { exact: true }));
  assert.match(await panel.getByRole('alert').innerText(), /保留上次加载/);
  mode = 'recovered';
  await page.getByRole('alertdialog').getByRole('button', { name: '重试', exact: true }).click();
  await hidden(page.getByRole('alertdialog'));
  await visible(panel.getByText('测试夹具：已恢复的新说明', { exact: true }));
  await hidden(panel.getByRole('alert'));
});

scenario('experiments: offline and online latency failures are independent and recoverable', async ({ page, override, boot }) => {
  let mode = 'latency-fails';
  override(async ({ route, path }) => {
    if ((path === '/benchmarks/latency' && mode === 'latency-fails') ||
        (path === '/experiments' && mode === 'offline-fails')) {
      await unavailable(route);
      return true;
    }
    return false;
  });
  await boot();
  await page.getByRole('button', { name: '实验中心', exact: true }).click();
  const panel = page.locator('.benchmark-page');
  const online = panel.locator('.online-benchmark');
  const offlineTable = panel.locator('.benchmark-table').filter({ hasText: '测试夹具 · 离线模型' });
  await visible(offlineTable);
  await visible(online.getByRole('alert'));
  assert.equal(await panel.locator(':scope > [role="alert"]').count(), 0, 'Latency failure must not replace offline results');
  assert.equal(await page.getByRole('alertdialog').count(), 0, 'Partial latency failure remains inline');
  mode = 'offline-fails';
  await panel.getByRole('button', { name: '刷新结果', exact: true }).click();
  await visible(page.getByRole('alertdialog'));
  await visible(online.getByRole('table'));
  assert.match(await online.innerText(), /测试夹具 · 延迟模型/);
  await hidden(online.getByRole('alert'));
  await hidden(panel.getByText('还没有可展示的实验结果', { exact: true }));
  await page.getByRole('button', { name: '稍后再试', exact: true }).click();
  mode = 'healthy';
  await panel.getByRole('button', { name: '重新读取实验结果', exact: true }).click();
  await visible(offlineTable);
  await hidden(panel.getByRole('alert'));
  await visible(online.getByRole('table'));
});

scenario('products: page navigation uses submitted query rather than unsent draft', async ({ page, boot, requests }) => {
  await boot();
  await page.getByRole('button', { name: '商品资料', exact: true }).click();
  const panel = page.locator('.product-page');
  await visible(panel.getByText('测试商品 all #1', { exact: true }));
  const input = page.getByLabel('搜索真实商品');
  await input.fill('query-A');
  await panel.getByRole('button', { name: '搜索商品', exact: true }).click();
  await visible(panel.getByText('测试商品 query-A #1', { exact: true }));
  await input.fill('query-B');
  await panel.getByRole('button', { name: '下一页', exact: true }).click();
  await visible(panel.getByText('测试商品 query-A #13', { exact: true }));
  assert.equal(await input.inputValue(), 'query-B');
  const productRequests = requests.filter((entry) => entry.path === '/products');
  assert.equal(productRequests.at(-1).query.q, 'query-A');
  assert.equal(productRequests.at(-1).query.offset, '12');
  assert.equal(productRequests.some((entry) => entry.query.q === 'query-B'), false);
});

scenario('products: partial model failure preserves successful results and retries only failures', async ({ page, override, boot, requests }) => {
  let recovered = false;
  override(async ({ route, path, url }) => {
    if (path !== '/products' || url.searchParams.get('q') !== 'partial-ui' ||
        url.searchParams.get('modelId') !== 'fixture-product-b' || recovered) return false;
    await unavailable(route);
    return true;
  });
  await boot();
  await page.getByRole('button', { name: '商品资料', exact: true }).click();
  await visible(page.getByText('测试商品 all #1', { exact: true }));
  await page.getByLabel('搜索真实商品').fill('partial-ui');
  await page.getByRole('button', { name: '同题对比已就绪模型', exact: true }).click();
  const comparison = page.getByRole('region', { name: '商品模型对比' });
  const success = comparison.locator('article').filter({ hasText: '测试夹具 · 商品模型甲' });
  const failure = comparison.locator('article').filter({ hasText: '测试夹具 · 商品模型乙' });
  await visible(success.getByText('测试商品 partial-ui #1', { exact: true }));
  await visible(failure.getByRole('alert'));
  await disabled(failure.getByRole('button', { name: '重试此模型', exact: true }), false);
  assert.equal(await page.getByRole('alertdialog').count(), 0, 'Partial model failure remains inline while successful results are usable');
  assert.match(await comparison.innerText(), /成功结果已保留/);
  recovered = true;
  await failure.getByRole('button', { name: '重试此模型', exact: true }).click();
  await visible(failure.getByText('测试商品 partial-ui #1', { exact: true }));
  await hidden(comparison.getByRole('alert'));
  assert.equal(await success.getByText('测试商品 partial-ui #1', { exact: true }).count(), 1);
  const compared = requests.filter((entry) => entry.path === '/products' && entry.query.q === 'partial-ui');
  assert.equal(compared.filter((entry) => entry.query.modelId === 'bm25-product').length, 1);
  assert.equal(compared.filter((entry) => entry.query.modelId === 'fixture-product-b').length, 2);
});

scenario('products: complete model failure opens a blocking retry dialog', async ({ page, override, boot, requests }) => {
  let recovered = false;
  override(async ({ route, path, url }) => {
    if (path !== '/products' || url.searchParams.get('q') !== 'all-fail-ui' || recovered) return false;
    await unavailable(route);
    return true;
  });
  await boot();
  await page.getByRole('button', { name: '商品资料', exact: true }).click();
  await visible(page.getByText('测试商品 all #1', { exact: true }));
  await page.getByLabel('搜索真实商品').fill('all-fail-ui');
  await page.getByRole('button', { name: '同题对比已就绪模型', exact: true }).click();
  const comparison = page.getByRole('region', { name: '商品模型对比' });
  const dialog = page.getByRole('alertdialog');
  await visible(dialog);
  assert.match(await dialog.innerText(), /服务暂时不可用/);
  assert.equal(await comparison.locator('article [role="alert"]').count(), 2);
  assert.equal(await comparison.locator('article ol li').count(), 0);
  assert.doesNotMatch(await dialog.innerText(), /SECRET_TEST_STACK/);
  recovered = true;
  await dialog.getByRole('button', { name: '重试', exact: true }).click();
  await hidden(dialog);
  for (const card of await comparison.locator('article').all())
    await visible(card.getByText('测试商品 all-fail-ui #1', { exact: true }));
  await hidden(comparison.getByRole('alert'));
  const compared = requests.filter((entry) => entry.path === '/products' && entry.query.q === 'all-fail-ui');
  assert.equal(compared.filter((entry) => entry.query.modelId === 'bm25-product').length, 2);
  assert.equal(compared.filter((entry) => entry.query.modelId === 'fixture-product-b').length, 2);
});

scenario('todos: storage failure preserves draft and retry saves once before clearing it', async ({ page, context, boot }) => {
  await context.addInitScript(() => {
    const originalSetItem = Storage.prototype.setItem;
    window.__faqTestStorageFailure = true;
    Storage.prototype.setItem = function (key, value) {
      if (key === 'faq.todos.v1' && window.__faqTestStorageFailure)
        throw new DOMException('Synthetic UI storage fixture', 'QuotaExceededError');
      return originalSetItem.call(this, key, value);
    };
  });
  await boot();
  await page.getByRole('button', { name: '待办事项', exact: true }).click();
  const input = page.getByLabel('待办内容');
  const title = '测试待办：保存失败后不能丢失';
  await input.fill(title);
  await page.getByRole('button', { name: '添加待办', exact: true }).click();
  await visible(page.getByRole('alertdialog'));
  assert.equal(await input.inputValue(), title);
  assert.equal(await page.locator('.task-item').count(), 0);
  assert.equal(await page.evaluate(() => localStorage.getItem('faq.todos.v1')), null);
  await page.evaluate(() => { window.__faqTestStorageFailure = false; });
  await page.getByRole('alertdialog').getByRole('button', { name: '重试', exact: true }).click();
  await hidden(page.getByRole('alertdialog'));
  await visible(page.getByRole('checkbox', { name: `完成待办：${title}`, exact: true }));
  assert.equal(await input.inputValue(), '');
  const stored = await page.evaluate(() => JSON.parse(localStorage.getItem('faq.todos.v1')));
  assert.equal(stored.length, 1);
  assert.equal(stored[0].title, title);
  await hidden(page.locator('.task-storage-error'));
});

scenario('todos: 200-item limit is visible and does not discard the draft or stored items', async ({ page, context, boot }) => {
  await context.addInitScript(() => {
    localStorage.setItem('faq.todos.v1', JSON.stringify(Array.from({ length: 200 }, (_, index) => ({
      id: `fixture-todo-${index}`, title: `测试待办 ${index}`, priority: 'normal',
      dueDate: '', done: false, seen: true, createdAt: '2026-01-01T00:00:00.000Z',
    }))));
  });
  await boot();
  await page.getByRole('button', { name: '待办事项', exact: true }).click();
  assert.equal(await page.locator('.task-item').count(), 200);
  const input = page.getByLabel('待办内容');
  await input.fill('测试第 201 条：请保留草稿');
  await page.getByRole('button', { name: '添加待办', exact: true }).click();
  await visible(page.locator('.task-storage-error'));
  assert.match(await page.locator('.task-storage-error').innerText(), /200 条上限/);
  assert.equal(await input.inputValue(), '测试第 201 条：请保留草稿');
  assert.equal(await page.locator('.task-item').count(), 200);
  assert.equal(await page.getByRole('alertdialog').count(), 0, 'Capacity validation is an inline error');
  const stored = await page.evaluate(() => JSON.parse(localStorage.getItem('faq.todos.v1')));
  assert.equal(stored.length, 200);
  assert.equal(new Set(stored.map((item) => item.id)).size, 200);
});

const results = [];
let browser;
let launchError;
try {
  browser = await chromium.launch({ channel: process.env.FAQ_BROWSER_CHANNEL ?? 'chrome', headless: true });
  for (const { name, run } of scenarios) {
    const startedAt = Date.now();
    const context = await browser.newContext({
      viewport: { width: 1440, height: 1000 }, reducedMotion: 'reduce', serviceWorkers: 'block',
    });
    const page = await context.newPage();
    page.setDefaultTimeout(10000);
    page.setDefaultNavigationTimeout(20000);
    const pageErrors = [];
    const routeErrors = [];
    const requests = [];
    const gates = [];
    let customRoute = async () => false;
    page.on('pageerror', (error) => pageErrors.push(error.message));
    await page.route('**/api/v1/**', async (route) => {
      try {
        const request = route.request();
        const url = new URL(request.url());
        const path = url.pathname.replace(/^\/api\/v1/, '');
        const body = request.postData() ? request.postDataJSON() : undefined;
        const entry = { path, method: request.method(), body, query: Object.fromEntries(url.searchParams) };
        requests.push(entry);
        if (await customRoute({ route, url, ...entry })) return;
        if (/^\/products\/us%3A[A-Z0-9]+$/i.test(path)) {
          await json(route, { ...productFixture('details', 1), id: decodeURIComponent(path.split('/').pop()) });
          return;
        }
        switch (path) {
          case '/models': await json(route, { items: modelFixtures }); break;
          case '/knowledge': await json(route, knowledgeFixture); break;
          case '/chat': await json(route, answerFixture); break;
          case '/session': await json(route, { status: 'ok' }); break;
          case '/products/models': await json(route, { items: productModelFixtures }); break;
          case '/products': await json(route, productsFixture(url)); break;
          case '/experiments/catalog': await json(route, {
            items: [{ id: 'webfaq-probe', label: 'UI 测试夹具', stage: 'ui-fixture-only' }],
            defaultId: 'webfaq-probe',
          }); break;
          case '/experiments': await json(route, experimentsFixture); break;
          case '/benchmarks/latency': await json(route, latencyFixture); break;
          default:
            routeErrors.push(`Unexpected API request: ${request.method()} ${path}`);
            await json(route, { message: 'Unmapped UI fixture' }, 501);
        }
      } catch (error) {
        routeErrors.push(String(error));
        await route.abort().catch(() => {});
      }
    });
    let error;
    let deadline;
    try {
      const testRun = run({
        page, context, requests,
        override(handler) { customRoute = handler; },
        gate() { const hold = deferred(); gates.push(hold); return hold; },
        async boot() {
          await page.goto(baseUrl);
          await disabled(page.getByLabel('回答模型', { exact: true }), false);
          await visible(page.locator('.chat-title small').filter({ hasText: /^在线$/ }));
        },
      });
      // Bound even a missing request: a deferred route must never hang the suite.
      await Promise.race([
        testRun,
        new Promise((_, reject) => {
          deadline = setTimeout(() => reject(new Error('Scenario exceeded 30 seconds')), 30000);
        }),
      ]);
      assert.deepEqual(pageErrors, [], 'No uncaught browser errors');
      assert.deepEqual(routeErrors, [], 'All API traffic was handled by explicit UI fixtures');
    } catch (cause) {
      error = cause;
    } finally {
      clearTimeout(deadline);
      for (const hold of gates) hold.resolve();
      await context.close();
    }
    const result = {
      name, status: error ? 'failed' : 'passed', durationMs: Date.now() - startedAt,
      requestCount: requests.length, pageErrors, routeErrors,
      ...(error ? { error: error.stack ?? String(error) } : {}),
    };
    results.push(result);
    console.log(`${result.status.toUpperCase()}: ${name}`);
  }
} catch (error) {
  launchError = error.stack ?? String(error);
} finally {
  await browser?.close();
  const report = {
    generatedAt: new Date().toISOString(), baseUrl,
    scope: 'Synthetic UI transport/storage regression only; not real backend, model-quality, or performance evidence.',
    browser: process.env.FAQ_BROWSER_CHANNEL ?? 'chrome',
    total: scenarios.length, passed: results.filter((result) => result.status === 'passed').length,
    failed: results.filter((result) => result.status === 'failed').length,
    ...(launchError ? { infrastructureError: launchError } : {}), results,
  };
  await mkdir(reportDirectory, { recursive: true });
  await writeFile(reportUrl, `${JSON.stringify(report, null, 2)}\n`, 'utf8');
  console.log(`Feedback regression report: ${reportUrl.pathname}`);
  if (launchError || report.failed || results.length !== scenarios.length) process.exitCode = 1;
}
