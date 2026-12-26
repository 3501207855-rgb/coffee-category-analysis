// 直接打开发布文件。无需平台账号，无页面外部请求，表单内容只用虚构的测试值。
"use strict";
const assert = require("node:assert/strict");
const path = require("node:path");
const fs = require("node:fs");
const {pathToFileURL} = require("node:url");
const {chromium} = require("playwright-core");

async function check(browser) {
  const page = await browser.newPage({viewport:{width:1440,height:920}, locale:"zh-CN",
    reducedMotion:"reduce", acceptDownloads:true});
  page.setDefaultTimeout(6500);
  const errors = [];
  page.on("pageerror", err => errors.push(err.message));
  page.on("console", msg => {if (msg.type() === "error") errors.push(msg.text());});
  await page.route(/^https?:/, route => {errors.push(route.request().url()); return route.abort();});
  const locator = id => page.locator("#" + id);
  const text = id => locator(id).textContent();
  const choose = (id,v) => locator(id).selectOption(v);
  const values = id => locator(id).locator("option").evaluateAll(o => o.map(x => x.value));
  await page.goto(pathToFileURL(path.resolve(__dirname, "../docs/visual_report.html")).href);
  assert.deepEqual(errors, []);
  assert.equal(await text("heroPrice"), "7.48");
  assert.equal(await locator("pair").inputValue(), "TB-08");
  assert.match(await text("matched"), /103 个链接/);
  assert.match(await text("components"), /−1.59.*\+3.10/);
  assert.equal(await text("share"), "50.17%");

  // 所有规格组都能切换，56 个 ID 均可被选中。
  const ids = new Set();
  const groups = await values("group");
  assert.equal(groups.length, 15);
  for (const group of groups) {
    await choose("group",group);
    const buttons = page.locator(".candidate");
    for (let i = 0; i < await buttons.count(); i++) {
      const btn = buttons.nth(i);
      const id = await btn.getAttribute("data-id");
      await btn.click();
      assert.ok((await text("detail")).includes(id));
      ids.add(id);
    }
  }
  assert.equal(ids.size, 56);
  await locator("example").click();
  const first = page.locator(".candidate").first();
  const id = await first.getAttribute("data-id");
  assert.equal(await locator("paid").inputValue(), "");
  await choose("state","同规格同条件");
  assert.equal(await text("status"), "待补价格或件数");
  await locator("paid").fill("64");
  await locator("count").fill("3");
  assert.equal(await text("status"), "件数不符");
  await locator("count").fill("32");
  assert.equal(await text("status"), "待补复核依据");
  await locator("memo").fill('=1+1,测试"引号"\n测试换行');
  assert.equal(await text("status"), "人工标为可比");
  assert.match(await text("unit"), /2\.00 元/);
  await choose("group",groups.find(x => !x.includes("瑞幸")));
  assert.equal(await text("status"), "待核");
  await locator("example").click();
  assert.equal(await locator("paid").inputValue(), "64");
  assert.equal(await text("status"), "人工标为可比");
  await page.locator(".candidate").nth(1).click();
  await choose("state","同规格同条件");
  await locator("count").fill("20");
  await locator("paid").fill("40");
  assert.equal(await text("status"), "件数不符");
  const downloadPromise = page.waitForEvent("download");
  await locator("download").click();
  const file = await downloadPromise;
  assert.ok(file.suggestedFilename().endsWith(".csv"));
  const csv = fs.readFileSync(await file.path(), "utf8");
  assert.ok(csv.startsWith("\ufeff"));
  assert.ok(csv.includes('"' + id + '"'));
  assert.ok(csv.includes('"\u0027=1+1,测试""引号""\n测试换行"'));
  assert.equal(csv.split('"人工标为可比","2.00"').length, 2);
  assert.ok(csv.includes('"件数不符",""'));
  for (const key of ids) assert.equal(csv.split('"' + key + '"').length, 2);
  await page.reload();
  assert.equal(await locator("paid").inputValue(), "");
  assert.equal(await text("status"), "待核");

  for (const option of await values("scenario")) {
    await choose("scenario", option);
    assert.equal(await page.locator(".band").count(), 6);
    assert.equal(await text("scenarioName"), option);
    const counts = await page.locator(".band b").allTextContents();
    const n = counts.reduce((sum,x) => sum + Number(x), 0);
    assert.ok((await text("thresholdNote")).startsWith(n + " 个链接"));
    assert.equal(await text("share"), (100*(Number(counts[0])+Number(counts[1]))/n).toFixed(2) + "%");
  }
  for (const value of await values("formFilter")) {
    await choose("formFilter",value);
    assert.equal(await page.locator(".formsRow").count(), 5);
    assert.doesNotMatch(await text("forms"), /NaN|undefined|null|Infinity/);
  }
  let n = 0;
  for (const platform of await values("platform")) {
    await choose("platform",platform);
    for (const pair of await values("pair")) {
      await choose("pair",pair);
      for (const scope of await values("scope")) {
        await choose("scope",scope);
        const values = await page.locator(".step b").allTextContents();
        assert.equal(values.length, 4);
        assert.ok(values.every(v => Number.isFinite(+v)));
        assert.ok((await text("pairLabel")).includes(scope));
        assert.ok((await text("pairLabel")).includes(platform));
        assert.equal(await page.locator("#waveLabels .highlight").count(), 2);
        assert.doesNotMatch(await text("time"), /NaN|undefined|null|Infinity/);
        n++;
      }
    }
  }
  assert.equal(n,72);
  await locator("waveView").locator("summary").click();
  for (const btn of await page.locator("[data-metric]").all()) {
    await btn.click();
    assert.equal(await btn.getAttribute("aria-pressed"),"true");
    assert.equal(await page.locator("#bars .bar").count(),6);
  }
  const before = await locator("scene").evaluate(el => getComputedStyle(el).transform);
  await locator("stage").press("ArrowRight");
  const after = await locator("scene").evaluate(el => getComputedStyle(el).transform);
  assert.notEqual(before, after);
  for (const width of [320,375,390,620,768,901,1024,1440]) {
    await page.setViewportSize({width,height:860});
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
    assert.ok(overflow <= 1, width + "px 页面溢出 " + overflow + "px");
  }
  assert.deepEqual(errors, []);
  console.log("核价交互通过：56 个链接、CSV、5 种价格口径、4 种换算条件、72 个范围对照、8 种窗口宽度。");
}

(async () => {
  const browser = await chromium.launch({executablePath:process.env.BROWSER_PATH,headless:true});
  try {
    await check(browser);
  } finally {
    await browser.close();
  }
})().catch(err => {console.error(err); process.exitCode = 1;});
