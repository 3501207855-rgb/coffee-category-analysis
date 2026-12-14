/**
 * 分层采样采集程序（淘宝搜索结果页）
 *
 * 为什么要分层：实测"咖啡液"关键词下淘宝翻页返回高度重叠的结果集（任意两页重叠 47/48），
 * 单纯翻页扩不出样本。因此改用"价格区间分层 + 多排序"的方式覆盖不同价格带的供给。
 *
 * 分层维度：
 *   1. 价格区间：页面左侧价格筛选中的各档位，逐档采集
 *   2. 排序方式：综合 / 销量 / 价格，同一档位下不同排序命中的商品池不同
 *
 * 每个分层采 1–2 页，间隔等待，控制请求频率。
 */

const KEYWORD = '咖啡液';
const BASE = 'https://s.taobao.com/search?q=' + encodeURIComponent(KEYWORD) + '&tab=all';

async function extractCsv(page) {
  return page.evaluate(() => {
    const cards = Array.from(document.querySelectorAll('div[class*="doubleCard--"]'));
    const txt = (el) => (el ? el.textContent.replace(/\s+/g, ' ').trim() : '');
    const pick = (root, sel) => root.querySelector(sel);
    const clean = (s) => String(s).replace(/"/g, '').replace(/[\r\n]+/g, ' ');
    const lines = [];
    for (const c of cards) {
      const t = pick(c, '[class*="title--"]');
      const pi = pick(c, '[class*="priceInt--"]');
      const pf = pick(c, '[class*="priceFloat--"]');
      const sales = pick(c, '[class*="realSales--"]');
      const shop = pick(c, '[class*="shopName--"]');
      const a = c.closest('a');
      const href = a ? (a.getAttribute('href') || '') : '';
      const idm = (href.match(/id=(\d{6,})/) || [])[1] || '';
      const title = t ? ((t.getAttribute('title') || txt(t)).replace(/\s+/g, ' ').trim()) : '';
      const price = pi ? pi.textContent.trim() + (pf ? pf.textContent.trim() : '') : '';
      const isAd = href.includes('simba.taobao.com') ? 1 : 0;
      lines.push([clean(title.slice(0, 100)), price, clean(txt(sales)),
                 clean(txt(shop).slice(0, 24)), idm, isAd].join(','));
    }
    return lines.join('\n');
  });
}

/** 找出页面上所有价格区间筛选项（文本形如 "0-20" 或 "20-50"） */
async function findPriceFilters(page) {
  return page.evaluate(() => {
    const out = [];
    for (const e of document.querySelectorAll('a, li, span, button, label')) {
      const t = (e.textContent || '').replace(/\s+/g, ' ').trim();
      if (/^\d+(\.\d+)?\s*-\s*\d+(\.\d+)?$/.test(t)) {
        out.push({ text: t, tag: e.tagName, cls: (e.className || '').toString().replace(/\s+/g, ' ').slice(0, 80) });
      }
    }
    return out;
  });
}

/**
 * 执行一次分层采集
 * @param {object} page
 * @param {Array<{name: string, action: () => Promise<void>}>} strata 每个分层先执行 action 切到该分层，再采集
 * @param {number} waitMs
 */
async function collectStratified(page, strata, waitMs = 2500) {
  const results = [];
  for (const s of strata) {
    try {
      await s.action();
      await sleep(waitMs);
      await page.waitForSelector('[class*="doubleCard--"]', { timeout: 20000 }).catch(() => {});
      await sleep(1200);
      const csv = await extractCsv(page);
      results.push({ stratum: s.name, rows: csv ? csv.split('\n').length : 0, csv });
      await sleep(1500);
    } catch (e) {
      results.push({ stratum: s.name, error: String(e && e.message || e).slice(0, 160), rows: 0, csv: '' });
    }
  }
  return results;
}

module.exports = { collectStratified, extractCsv, findPriceFilters, BASE, KEYWORD };
