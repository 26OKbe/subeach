import assert from "node:assert/strict";
import { mkdir, writeFile } from "node:fs/promises";
import { chromium } from "playwright-core";
const baseURL = process.env.FAQ_TEST_URL ?? "http://127.0.0.1:5173";
const reportURL = new URL("../../experiments/checks/workbench.json", import.meta.url);
const checks = [];
const errors = [];
let failure;
const browser = await chromium.launch({channel: process.env.FAQ_BROWSER_CHANNEL ?? 'chrome', headless: true});
try {
  const page = await browser.newPage({viewport: {width: 1366, height: 860}});
  page.on('pageerror', error => errors.push(error.message));
  await page.goto(baseURL, {waitUntil:'networkidle'});
  await page.getByText('在线',{exact:true}).waitFor();
  const input = page.getByLabel('输入购物问题');
  await input.fill('下单后什么时候发货');
  await input.press('Enter');
  await page.getByRole('button',{name:'加入待办：下单后何时发货',exact:true}).click();
  await page.locator('.notification-badge').waitFor();
  assert.equal(await page.locator('.notification-badge').textContent(),'1');
  await page.getByRole('button',{name:'待办事项',exact:true}).click();
  await page.getByText('跟进：下单后何时发货',{exact:true}).waitFor();
  assert.equal(await page.locator('.notification-badge').count(),0);
  checks.push('answer-to-todo-and-read-clears-badge');

  const yesterday = await page.evaluate(() => {const d=new Date();d.setDate(d.getDate()-1);return `${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,'0')}-${String(d.getDate()).padStart(2,'0')}`;});
  await page.getByLabel('待办内容',{exact:true}).fill('核对退款到账进度');
  await page.getByLabel('优先级',{exact:true}).selectOption('urgent');
  await page.getByLabel('截止日期',{exact:true}).fill(yesterday);
  await page.getByRole('button',{name:'添加待办',exact:true}).click();
  await page.getByText('1 项待办已过期',{exact:true}).waitFor();
  assert.equal(await page.locator('.notification-badge').textContent(),'1');
  await page.reload({waitUntil:'networkidle'});
  await page.getByRole('button',{name:'待办事项',exact:true}).click();
  await page.getByText('核对退款到账进度',{exact:true}).waitFor();
  await page.getByRole('checkbox',{name:'完成待办：核对退款到账进度',exact:true}).click();
  assert.equal(await page.locator('.notification-badge').count(),0);
  await page.getByRole('button',{name:'已完成',exact:true}).click();
  await page.getByText('核对退款到账进度',{exact:true}).waitFor();
  assert.equal(await page.getByRole('checkbox',{name:'完成待办：核对退款到账进度',exact:true}).isChecked(),true);
  await page.getByRole('button',{name:'删除待办：核对退款到账进度',exact:true}).click();
  await page.getByRole('button',{name:'确认删除',exact:true}).click();
  assert.equal(await page.getByText('核对退款到账进度',{exact:true}).count(),0);
  checks.push('todo-persistence-overdue-completion-deletion');

  await page.getByRole('button',{name:'客服会话',exact:true}).click();
  // Delay delivery of a real backend response to observe leaving the chat mid-request.
  await page.route('**/api/v1/chat', async route => { const response = await route.fetch(); await new Promise(resolve=>setTimeout(resolve,600)); await route.fulfill({response}); }, {times:1});
  await input.fill('发票在哪里申请');
  await input.press('Enter');
  await page.getByRole('button',{name:'待办事项',exact:true}).click();
  const chatButton=page.getByRole('button',{name:'客服会话',exact:true});
  await chatButton.locator('.notification-dot').waitFor();
  await chatButton.click();
  assert.equal(await chatButton.locator('.notification-dot').count(),0);
  checks.push('real-response-unread-dot-and-read-clear');

  await page.getByRole('button',{name:'模型对照',exact:true}).click();
  const available = await (await page.request.get(`${baseURL}/api/v1/models`)).json();
  assert.equal(await page.locator('.model-options input:not(:disabled)').count(), available.items.filter(model=>model.status==='ready').length);
  checks.push('comparison-uses-actual-ready-models');
  const neural=available.items.find(model=>model.status==='ready' && model.id.startsWith('bge-'));
  if(neural){
    for(const checkbox of await page.locator('.model-options input').all()){
      const id=await checkbox.inputValue();
      if(id==='bm25'||id===neural.id)await checkbox.check();
      else if(await checkbox.isChecked())await checkbox.uncheck();
    }
    await page.getByLabel('对照问题',{exact:true}).fill('退货需要自己承担运费吗');
    const compared=page.waitForResponse(response=>response.url().endsWith('/api/v1/compare')&&response.request().method()==='POST');
    await page.getByRole('button',{name:'开始对照',exact:true}).click();
    const result=await (await compared).json();
    assert.equal(result.items.length,2);
    assert.equal(result.items.find(item=>item.modelId===neural.id)?.response?.modelVersion,neural.modelVersion);
    assert.equal(result.items.every(item=>item.status==='ok'),true);
    await page.locator('.comparison-card').nth(1).waitFor();
    await page.getByRole('button',{name:'客服会话',exact:true}).click();
    await page.getByLabel('回答模型',{exact:true}).selectOption(neural.id);
    await page.getByRole('heading',{name:'嗨，这里是 subeach'}).waitFor();
    await input.fill('下单后什么时候发货');
    const answered=page.waitForResponse(response=>response.url().endsWith('/api/v1/chat')&&response.request().method()==='POST');
    await input.press('Enter');
    assert.equal((await (await answered).json()).modelVersion,neural.modelVersion);
    checks.push('actual-neural-selection-and-comparison-versions');
  }
  await page.getByRole('button',{name:'实验中心',exact:true}).click();
  const latency=await (await page.request.get(`${baseURL}/api/v1/benchmarks/latency`)).json();
  if(latency.runs?.length){await page.locator('.latency-table tbody tr').nth(latency.runs.length-1).waitFor();checks.push('separate-real-online-latency-table');}
  await page.setViewportSize({width:390,height:844});
  await page.getByRole('button',{name:'待办事项',exact:true}).click();
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
  checks.push('mobile-todo-no-overflow');
  assert.deepEqual(errors,[]);
} catch(error) { failure=error; }
finally { await browser.close(); await mkdir(new URL('./',reportURL),{recursive:true}); const result={status:failure?'failed':'passed',checkedAt:new Date().toISOString(),checks,pageErrors:errors,scope:'engineering checks, not model metrics',...(failure?{error:String(failure)}:{})};await writeFile(reportURL,JSON.stringify(result,null,2));console.log(JSON.stringify(result)); }
if(failure) throw failure;
