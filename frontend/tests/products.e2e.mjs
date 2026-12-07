import assert from 'node:assert/strict';
import {mkdir, writeFile} from 'node:fs/promises';
import {chromium} from 'playwright-core';
const baseURL = process.env.FAQ_TEST_URL ?? 'http://127.0.0.1:5173';
const reportURL = new URL('../../experiments/checks/products.json',import.meta.url);
const checks=[], errors=[];
let failure;
const browser=await chromium.launch({channel:process.env.FAQ_BROWSER_CHANNEL??'chrome',headless:true});
try {
  const page=await browser.newPage({viewport:{width:1440,height:960}});
  page.on('pageerror',error=>errors.push(error.message));
  await page.goto(baseURL,{waitUntil:'networkidle'});
  await page.getByRole('button',{name:'商品资料',exact:true}).click();
  await page.locator('.product-card').first().waitFor();
  const catalog=await (await page.request.get(`${baseURL}/api/v1/products`)).json();
  const categoryCatalog=await (await page.request.get(`${baseURL}/assets/product-categories.json`)).json();
  assert.equal(catalog.catalogTotal,Object.keys(categoryCatalog.items).length);
  assert.equal(catalog.items.every(item=>item.sourceDataset==='Amazon ESCI'&&item.datasetRevision.length===40),true);
  assert.equal(catalog.items.some(item=>'price' in item || 'inventory' in item),false);
  const first=await page.locator('.product-card strong').first().textContent();
  await page.getByRole('button',{name:'下一页',exact:true}).click();
  await page.waitForFunction(previous=>document.querySelector('.product-card strong')?.textContent!==previous,first);
  checks.push('full-product-catalog-provenance-pagination-no-invented-price');
  await page.getByLabel('搜索真实商品').fill('Panasonic ErgoFit Wired Earbuds');
  const searchResponse=page.waitForResponse(response=>response.url().includes('/api/v1/products?q=Panasonic'));
  await page.getByRole('button',{name:'搜索商品',exact:true}).click();
  const found=await (await searchResponse).json();
  assert.equal(found.items[0].id,'us:B003ELYQJI');
  await page.locator('.product-card').first().click();
  await page.locator('dialog[open]').waitFor();
  await page.getByText('Amazon ESCI',{exact:true}).waitFor();
  assert.match(await page.getByRole('link',{name:'查看来源链接'}).getAttribute('href'),/^https:\/\/github.com\/amazon-science\/esci-data\/tree\/[a-f0-9]{40}$/);
  await page.keyboard.press('Escape');
  await page.locator('dialog[open]').waitFor({state:'hidden'});
  checks.push('actual-product-search-detail-source-and-keyboard-close');

  const modelList=await (await page.request.get(`${baseURL}/api/v1/products/models`)).json();
  const comparedModels = modelList.items.filter(item => item.status === 'ready').slice(0,4);
  assert.ok(comparedModels.some(item => item.id === 'bm25-product'));
  if (process.env.FAQ_EXPECT_PRODUCT_MODELS) {
    assert.equal(comparedModels.length, Number(process.env.FAQ_EXPECT_PRODUCT_MODELS));
  }
  const model=comparedModels.find(item=>item.id.includes('finetune'));
  assert.ok(model);
  await page.getByLabel('商品检索模型',{exact:true}).selectOption(model.id);
  const neuralResponse=page.waitForResponse(response=>response.url().includes('/api/v1/products?q=')&&response.url().includes(model.id));
  await page.getByRole('button',{name:'搜索商品',exact:true}).click();
  const neural=await (await neuralResponse).json();
  assert.equal(neural.modelVersion,model.modelVersion);
  assert.equal(neural.resultKind,'ranked-candidates');
  assert.equal(neural.items.length,12);
  await page.getByRole('button',{name:'同题对比已就绪模型',exact:true}).click();
  await page.locator('.product-comparison-grid article').nth(comparedModels.length-1).waitFor();
  // Cards now appear immediately and complete independently; wait for real completion.
  await page.getByRole('button',{name:'同题对比已就绪模型',exact:true}).waitFor();
  assert.equal(await page.locator('.product-comparison-grid .danger').count(),0);
  const cards = page.locator('.product-comparison-grid article');
  assert.equal(await cards.count(),comparedModels.length);
  for (const [index, expected] of comparedModels.entries()) {
    assert.equal(await cards.nth(index).locator('h3').textContent(),expected.label);
    assert.equal(await cards.nth(index).locator('li').count(),3);
  }
  checks.push('compare-each-ready-product-model-on-the-same-query');

  await page.getByRole('button',{name:'实验中心',exact:true}).click();
  await page.getByLabel('实验数据集',{exact:true}).selectOption('webfaq-stage2');
  await page.waitForFunction(()=>document.querySelector('.benchmark-dataset')?.textContent.includes('12000'));
  assert.equal(await page.locator('.benchmark-table:not(.latency-table) tbody tr').count(),4);
  await page.getByLabel('实验数据集',{exact:true}).selectOption('esci-us-stage1');
  await page.waitForFunction(()=>document.querySelector('.benchmark-dataset')?.textContent.includes('93886'));
  const benchmark=await (await page.request.get(`${baseURL}/api/v1/experiments?collection=esci-us-stage1`)).json();
  assert.equal(await page.locator('.benchmark-table:not(.latency-table) tbody tr').count(),benchmark.runs.length);
  assert.equal(await page.locator('.benchmark-table:not(.latency-table) tbody tr').first().locator('td').first().textContent(),`${(benchmark.runs[0].exactHitAt1*100).toFixed(1)}%`);
  checks.push('different-tasks-use-separate-real-dataset-counts-and-exact-hit-metric');

  await page.setViewportSize({width:390,height:844});
  await page.getByRole('button',{name:'商品资料',exact:true}).click();
  await page.locator('.product-card').first().waitFor();
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
  await page.locator('.product-card').first().click();
  await page.locator('dialog[open]').waitFor();
  assert.equal(await page.evaluate(()=>{const r=document.querySelector('dialog[open]').getBoundingClientRect();return r.left>=0&&r.right<=innerWidth;}),true);
  checks.push('mobile-product-search-and-dialog-within-viewport');
  assert.deepEqual(errors,[]);
} catch(error){ failure=error; }
finally{await browser.close();await mkdir(new URL('./',reportURL),{recursive:true});const result={status:failure?'failed':'passed',checkedAt:new Date().toISOString(),checks,pageErrors:errors,scope:'live engineering integration, not model quality metrics',...(failure?{error:String(failure)}:{})};await writeFile(reportURL,JSON.stringify(result,null,2));console.log(JSON.stringify(result));}
if(failure)throw failure;
