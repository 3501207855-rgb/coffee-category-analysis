/**
 * 双平台采集程序（淘宝 + 京东），在浏览器会话中执行。
 *
 * 设计要点
 * 1. 每条记录带 collected_at 时间戳 —— 支持多时段/多日采集与时段稳定性分析。
 * 2. 淘宝翻页实测低效（任意两页重叠 44/48，每偏移仅新增约 4 条），
 *    因此主要靠"换搜索词"扩样；京东翻页有效（30 条/页，跨页新增约 9 条），
 *    用 page 参数逐页取。
 * 3. 每次请求后检测人机验证 / 登录墙，命中立即停止并交还人工，不做绕过。
 * 4. 请求间隔默认 3.5 秒以上，避免给平台造成压力。
 * 5. 输出为 RFC4180 CSV：每个字段一律加双引号、内部双引号转义，
 *    避免标题里出现英文逗号时把一行拆坏（早期版本 join(",") 有此风险）。
 *
 * 字段（两平台统一命名，便于后续合并分析）：
 *   platform, keyword, page, collected_at, title, price, sales, shop, item_id, is_ad
 *
 * 选择器说明：京东前端 class 名带哈希后缀（如 _goods_title_container_1k2fi_1），
 * 因此一律用 class 关键词做子串匹配，不依赖完整类名。
 *
 * 本文件同时被两处使用：
 *   - 仓库内作为"采集方法的可复现说明"（Node 可 require）；
 *   - 采集执行时由浏览器程序注入本文件内容后再追加一小段驱动代码，
 *     因此文件本身不写顶层 await，末尾用 typeof module 守卫导出。
 */

const TAOBAO_KEYWORDS = [
  "咖啡液", "咖啡液 1kg", "冷萃咖啡液", "咖啡液胶囊", "咖啡液商用", "意式咖啡液",
  "咖啡液 家用", "咖啡液 瓶装", "浓缩咖啡液", "加浓美式", "速溶咖啡液", "浓缩液",
  "咖啡液 25ml", "咖啡液 30ml", "咖啡液 15ml", "咖啡液 20ml", "咖啡液 18ml",
  "咖啡液 1L瓶装", "咖啡液 200ml", "咖啡液 250ml", "咖啡液 500ml", "咖啡液 900ml",
  "咖啡液 1kg桶装", "咖啡液 胶囊 18ml", "咖啡液 浓缩 100ml", "咖啡液 条装",
  "咖啡液 杯装", "咖啡液 鲜萃", "咖啡液 冷萃 家用", "咖啡液 摩卡", "咖啡液 生椰拿铁",
  "咖啡液 0糖0脂", "咖啡液 无糖", "咖啡液 阿拉比卡", "咖啡液 进口", "咖啡液 瑞幸",
  "咖啡液 星巴克", "咖啡液 雀巢", "咖啡液 隅田川", "咖啡液 永璞", "咖啡液 700ml",
  "咖啡液 2L", "咖啡液 500g", "咖啡液 1kg 家用", "浓缩咖啡液 商用", "咖啡液 咖啡店"
];

const JD_KEYWORDS = [
  "咖啡液", "咖啡液 1kg", "冷萃咖啡液", "咖啡液胶囊", "咖啡液商用", "意式咖啡液",
  "咖啡液 家用", "咖啡液 瓶装", "浓缩咖啡液", "咖啡液 25ml", "咖啡液 30ml",
  "咖啡液 15ml", "咖啡液 18ml", "咖啡液 1L", "咖啡液 200ml", "咖啡液 250ml",
  "咖啡液 750ml", "咖啡液 1kg桶装", "咖啡液 鲜萃", "咖啡液 0糖0脂", "咖啡液 瑞幸",
  "咖啡液 星巴克", "咖啡液 雀巢", "咖啡液 隅田川", "咖啡液 永璞", "咖啡液 条装",
  "咖啡液 冷萃", "速溶咖啡液", "咖啡液 摩卡", "咖啡液 生椰", "咖啡液 进口",
  "咖啡液 阿拉比卡", "咖啡液 无糖", "咖啡液 杯装", "咖啡液 500g", "咖啡液 咖啡店"
];

const CSV_HEADER = "platform,keyword,page,collected_at,title,price,sales,shop,item_id,is_ad";

function csvCell(v) {
  return '"' + String(v === null || v === undefined ? "" : v).replace(/"/g, '""') + '"';
}

function csvRow(fields) {
  return fields.map(csvCell).join(",");
}

function nowStamp() {
  const d = new Date();
  const p = (n) => String(n).padStart(2, "0");
  return d.getFullYear() + "-" + p(d.getMonth() + 1) + "-" + p(d.getDate()) + " " +
         p(d.getHours()) + ":" + p(d.getMinutes()) + ":" + p(d.getSeconds());
}

async function extractTaobao(page) {
  return await page.evaluate(() => {
    const cards = Array.from(document.querySelectorAll('div[class*="doubleCard--"]'));
    const txt = (el) => (el ? el.textContent.replace(/\s+/g, " ").trim() : "");
    const pick = (root, sel) => root.querySelector(sel);
    const clean = (s) => String(s).replace(/"/g, "").replace(/[\r\n]+/g, " ").trim();
    const rows = [];
    for (const c of cards) {
      const t = pick(c, '[class*="title--"]');
      const pi = pick(c, '[class*="priceInt--"]');
      const pf = pick(c, '[class*="priceFloat--"]');
      const sa = pick(c, '[class*="realSales--"]');
      const sh = pick(c, '[class*="shopName--"]');
      const a = c.closest("a");
      const href = a ? (a.getAttribute("href") || "") : "";
      const idm = (href.match(/id=(\d{6,})/) || [])[1] || "";
      const title = t ? ((t.getAttribute("title") || txt(t)).replace(/\s+/g, " ").trim()) : "";
      const price = pi ? pi.textContent.trim() + (pf ? pf.textContent.trim() : "") : "";
      rows.push([
        clean(title.slice(0, 100)), clean(price), clean(txt(sa)),
        clean(txt(sh).slice(0, 24)), idm, href.includes("simba.taobao.com") ? 1 : 0
      ]);
    }
    return rows;
  });
}

async function extractJD(page) {
  return await page.evaluate(() => {
    const cards = Array.from(document.querySelectorAll("[data-sku]"));
    const txt = (el) => (el ? el.textContent.replace(/\s+/g, " ").trim() : "");
    const pick = (root, sels) => {
      for (const s of sels) {
        const els = root.querySelectorAll(s);
        for (const el of els) { if (el.textContent && el.textContent.trim()) return el; }
      }
      return null;
    };
    const clean = (s) => String(s).replace(/"/g, "").replace(/[\r\n]+/g, " ").trim();
    const rows = [];
    for (const c of cards) {
      const sku = c.getAttribute("data-sku") || "";
      if (!sku) continue;
      const whole = txt(c);
      const title = txt(pick(c, ["[class*='goods_title_container'] span", "[class*='goods_title_container']",
                                  "[class*='p-name'] em", "[class*='p-name']"]));
      const pm = whole.match(/¥\s*([0-9]+(?:\.[0-9]+)?)/);
      const price = pm ? pm[1] : "";
      const shop = txt(pick(c, ["[class*='_name_']", "[class*='shop-name']", "[class*='shop']"]));
      const sm = whole.match(/已售\s*([0-9]+(?:万)?\+?)/);
      const sales = sm ? sm[1] : "";
      const am = whole.match(/广告/);
      rows.push([clean(title.slice(0, 100)), clean(price), clean(sales),
                 clean(shop.slice(0, 30)), sku, am ? 1 : 0]);
    }
    return rows;
  });
}

/**
 * 采集一个关键词的一页。
 * 返回 { rows, blocked, needLogin, n } —— rows 为已抽取的原始字段数组。
 */
async function scrapeOnce(page, platform, kw, pageNo) {
  const url = platform === "jd"
    ? "https://search.jd.com/Search?keyword=" + encodeURIComponent(kw) +
      "&enc=utf-8&page=" + pageNo + "&s=" + ((pageNo - 1) * 30)
    : "https://s.taobao.com/search?tab=all&q=" + encodeURIComponent(kw);

  await page.goto(url, { waitUntil: "domcontentloaded", timeout: 40000 });
  await page.waitForTimeout(platform === "jd" ? 3200 : 2800);

  const probe = await page.evaluate((plat) => {
    const s2 = (document.body ? document.body.innerText : "").slice(0, 2500);
    const sel = plat === "jd" ? "[data-sku]" : 'div[class*="doubleCard--"]';
    return {
      n: document.querySelectorAll(sel).length,
      bodyLen: (document.body ? document.body.innerText : "").length,
      blocked: /安全验证|人机验证|点击验证|滑动|请完成验证|captcha|punish/i.test(s2),
      needLogin: plat === "jd" ? /请登录|登录后查看/.test(s2) : /亲，请登录|请登录/.test(s2)
    };
  }, platform);

  if (probe.blocked || probe.needLogin) {
    return { rows: [], blocked: probe.blocked, needLogin: probe.needLogin, n: 0 };
  }
  const rows = platform === "jd" ? await extractJD(page) : await extractTaobao(page);
  return { rows, blocked: false, needLogin: false, n: rows.length };
}

async function collectBatch(platform, keywords, opts) {
  const opts2 = opts || {};
  const pages = platform === "jd" ? (opts2.pages || 3) : (opts2.pages || 1);
  const interval = opts2.intervalMs || 3600;
  const lines = [];
  const log = [];
  const stamp0 = nowStamp();

  for (const kw of keywords) {
    let added = 0;
    for (let pg = 1; pg <= pages; pg++) {
      let res;
      try {
        res = await scrapeOnce(page, platform, kw, pg);
      } catch (e) {
        log.push({ keyword: kw, page: pg, status: "error", msg: String((e && e.message) || e).slice(0, 150) });
        return { platform, lines, log, stopped: true, reason: "error", keyword: kw };
      }
      if (res.blocked || res.needLogin) {
        log.push({ keyword: kw, page: pg, status: res.blocked ? "verify" : "login" });
        return { platform, lines, log, stopped: true, reason: res.blocked ? "verify" : "login", keyword: kw };
      }
      const stamp = nowStamp();
      for (const r of res.rows) {
        if (!r[4]) continue;                     // 无 item_id 的行丢弃
        lines.push([platform, kw, String(pg), stamp, r[0], r[1], r[2], r[3], r[4], r[5]]);
        added += 1;
      }
      log.push({ keyword: kw, page: pg, n: res.n, added });
      if (res.n === 0) break;   // 该关键词在这一页已无结果，不再翻页
      if (pg < pages) await sleep(interval);
    }
    await sleep(interval);
  }
  return { platform, lines, log, stopped: false, stamp0 };
}

if (typeof module !== "undefined" && module.exports) {
  module.exports = {
    TAOBAO_KEYWORDS, JD_KEYWORDS, CSV_HEADER,
    csvCell, csvRow, nowStamp,
    extractTaobao, extractJD, scrapeOnce, collectBatch
  };
}