/**
 * 咖啡液品类数据采集程序（淘宝搜索结果页）
 *
 * 运行方式：在已登录淘宝的浏览器会话中执行本程序。
 * 采集字段：商品标题 / 实付价 / 销量下界 / 店铺 / 商品 ID / 是否广告位
 *
 * 说明：
 * - 淘宝搜索为前端渲染，价格与销量不在初始 HTML 中，必须在真实浏览器里读取。
 * - 淘宝对同一关键词的翻页返回高度重叠的结果集（实测任意两页重叠 47/48），
 *   因此采样采用"价格区间分层 + 多排序"的方式扩大覆盖，而不是单纯翻页。
 * - 采集范围限于商品公开展示信息，不涉及任何用户个人信息；请求之间保留间隔。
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

/**
 * @param {Array<{url: string, label: string}>} targets 需要采集的页面（可混合不同价格带与排序）
 * @param {number} waitMs 页面加载后的等待时间
 */
async function collect(page, targets, waitMs = 2500) {
  const out = [];
  for (const t of targets) {
    await page.goto(t.url);
    await page.waitForSelector('[class*="doubleCard--"]', { timeout: 25000 }).catch(() => {});
    await sleep(waitMs);
    const csv = await extractCsv(page);
    out.push({ label: t.label, url: t.url, rows: csv ? csv.split('\n').length : 0, csv });
  }
  return out;
}

module.exports = { collect, extractCsv, BASE, KEYWORD };
