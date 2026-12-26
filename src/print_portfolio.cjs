// 先用 build_report.py 生成两页 HTML。只需本机 Chrome 和 playwright-core。
const { chromium } = require("playwright-core");
const fs = require("node:fs");
const path = require("node:path");
const {pathToFileURL} = require("node:url");
const root = path.resolve(__dirname,"..");
(async()=>{
  const browser = await chromium.launch({headless:true, executablePath:process.env.BROWSER_PATH});
  try {
    const page = await browser.newPage({locale:"zh-CN", viewport:{width:794, height:1123}});
    await page.emulateMedia({media:"print"});
    await page.goto(pathToFileURL(path.join(root,"docs/portfolio.html")).href);
    await page.evaluate(()=>document.fonts.ready);
    const gaps = await page.locator(".page").evaluateAll(pages=>pages.map(page => {
      const bottom=page.querySelector(".content").getBoundingClientRect().bottom;
      return Math.round(page.querySelector(".foot").getBoundingClientRect().top-bottom);
    }));
    console.log("页脚上方留白像素",gaps);
    if(gaps.length !== 2 || gaps.some(gap=>gap<8)) throw Error("需要调整版面后重新导出");
    const output = path.join(root,"output/pdf/coffee-brief.pdf");
    fs.mkdirSync(path.dirname(output),{recursive:true});
    await page.pdf({path:output,format:"A4",preferCSSPageSize:true,printBackground:true,tagged:true});
    console.log(output);
  } finally {
    await browser.close();
  }
})().catch(err=>{console.error(err);process.exitCode=1;});
