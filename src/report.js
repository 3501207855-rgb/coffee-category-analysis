"use strict";
const $ = (id) => document.getElementById(id);
const text = (id, value) => { $(id).textContent = value; };
const el = (tag, value, css) => {
  const node = document.createElement(tag);
  if (value !== undefined) node.textContent = value;
  if (css) node.className = css;
  return node;
};
const f = (n, digits=2) => n === "" || n == null ? "—" : Number(n).toFixed(digits);
const price = (n) => n === "" ? "—" : Number(n).toLocaleString("zh-CN", {
  minimumFractionDigits:2, maximumFractionDigits:4, useGrouping:false
});
const signed = (n) => n === "" ? "—" : (n > 0 ? "+" : n < 0 ? "−" : "") + price(Math.abs(n));
const pct = (n, places=1) => n === "" ? "—" : f(n, places) + "%";
function track(fraction) {
  const node = el("span", undefined, "track");
  const fill = el("i");
  fill.style.width = Math.max(0, Math.min(1, fraction)) * 100 + "%";
  node.append(fill);
  node.setAttribute("aria-hidden", "true");
  return node;
}
function options(id, entries, selected) {
  const target = $(id);
  target.replaceChildren(...entries.map(([key, label]) => new Option(label, key)));
  if (selected !== undefined) target.value = selected;
}
const groups = new Map();
const groupOf = r => `${r.brand} · ${+r.spec_value} ml × ${+r.unit_count}`;
for (const r of DATA.items) {
  const group = groupOf(r);
  if (!groups.has(group)) groups.set(group, []);
  groups.get(group).push(r);
}
const example = DATA.items.find(r => r.item_id === DATA.caseIds[0]);
const exampleGroup = groupOf(example);
const baseline = DATA.threshold.find(r => r.口径 === "链接中位价");
const days = new Set(DATA.waves.map(w => w.采样日)).size;
const notes = new Map();
let active = example;
const fields = Array.from(document.querySelectorAll("[data-entry]"));

function intro() {
  text("heroPrice", price(example.min_price));
  text("tagPrice", "¥" + price(example.min_price));
  text("introText", `${example.links} 个瑞幸链接都标称 18 ml × 32，展示价从 ${price(example.min_price)} 到 ${price(example.max_price)} 元。先查默认选项、店铺重复和优惠门槛，再决定是否跟价。`);
  const stats = [
    ["淘宝标题命中",baseline.链接数,"个链接"],
    ["同标称规格",groups.size,"组"],
    ["待核价清单",DATA.items.length,"个链接"],
    ["同平台复检",DATA.pairs.length,"对"]
  ];
  for (const [name,n,unit] of stats) {
    const stat = el("div",undefined,"stat");
    const number = el("strong",n);
    number.append(el("b",unit));
    stat.append(el("small",name),number);
    $("overview").append(stat);
  }
  options("group", [...groups].map(([key, rows]) => [key, `${key}　/　${rows.length} 个链接`]), exampleGroup);
  selectGroup();
}

function selectGroup() {
  const items = groups.get($("group").value);
  const r = items[0];
  text("range", `¥${price(r.min_price)} – ${price(r.max_price)}`);
  $("range").append(el("span", `最高 / 最低　${f(r.spread_ratio)} 倍`));
  const duplicate = items.some((a,i) => a.shop_clean && items.slice(0,i).some(b =>
    a.shop_clean === b.shop_clean && a.title === b.title));
  text("duplicate", duplicate ? "有不同 ID 的链接同店同标题。先排查重复，再统计独立竞品。" :
       "同组仅代表标题解析结果接近。请先核口味、包装与购买条件。");
  $("list").replaceChildren();
  for (const item of items) {
    const btn = el("button", undefined, "candidate");
    btn.type = "button";
    btn.title = item.title;
    btn.dataset.id = item.item_id;
    const identity = el("span");
    identity.append(el("b",item.shop_clean || "店名未识别"), el("small",item.item_id.slice(-6)));
    const bar = el("span",undefined,"barprice");
    bar.append(track(item.price / r.max_price),el("span",price(item.price)));
    btn.append(identity,bar,el("span",item.observations));
    btn.setAttribute("aria-label", `${item.shop_clean || "店名未识别"}，商品 ID ${item.item_id}，展示价 ${price(item.price)} 元，观察 ${item.observations} 次`);
    btn.addEventListener("click", () => selectItem(item));
    $("list").append(btn);
  }
  $("list").scrollTop = 0;
  selectItem(r);
}

function selectItem(item) {
  active = item;
  for (const btn of $("list").children) btn.setAttribute("aria-pressed", String(btn.dataset.id === item.item_id));
  text("itemTitle", item.title);
  text("detail", `ID ${item.item_id}　·　展示价 ${price(item.price)} 元　·　标称 ${+item.total_ml} ml　·　按标题换算 ${price(item.price_per_100ml)} 元 / 100 ml`);
  text("source", `${item.source_file}　${item.collected_at}　关键词“${item.keyword}”　首次展示 ${price(item.first_price)} 元`);
  const entry = notes.get(item.item_id);
  for (const field of fields) field.value = entry?.[field.id] ?? (field.id === "state" ? "待核" : "");
  showEntry();
}

function evaluate(item, record={}) {
  const paid = Number(record.paid);
  const count = Number(record.count);
  const validPrice = Number.isFinite(paid) && paid > 0 && paid <= 10000000 &&
      Math.abs(paid * 100 - Math.round(paid * 100)) < 1e-6;
  const validCount = Number.isInteger(count) && count > 0 && count <= 100000;
  const unit = validPrice && validCount ? price(paid / count) : "";
  let state = record.state || "待核";
  let hint = unit ? `按填写的到手价折算　${unit} 元 / 件` : "填写有效到手总价和实际件数后计算每件价。";
  if (state === "同规格同条件") {
    if (!unit) {
      state = "待补价格或件数";
    } else if (count !== Number(item.unit_count)) {
      state = "件数不符";
      hint = `实际件数与标称 ${+item.unit_count} 件不符，请复核后再比较。`;
    } else if (!record.memo?.trim()) {
      state = "待补复核依据";
      hint += "，请补充时间、地区和证据。";
    } else {
      state = "人工标为可比";
    }
  } else if (state === "待核" && (record.paid || record.count || record.memo)) {
    state = "待确认";
  }
  return {state,hint,unit,comparable:state === "人工标为可比"};
}

function showEntry() {
  const result = evaluate(active,notes.get(active.item_id));
  text("status", result.state);
  $("status").classList.toggle("ready", result.comparable);
  text("unit", result.hint);
  for (const btn of $("list").children) {
    btn.querySelector("small").textContent = btn.dataset.id.slice(-6) + (notes.has(btn.dataset.id) ? " · 已填" : "");
  }
  text("saved",`本页已填写 ${notes.size} / ${DATA.items.length} 条　·　导出前请复核记录`);
}
for (const field of fields) field.addEventListener("input", () => {
  const record = Object.fromEntries(fields.map(x => [x.id, x.value]));
  if (record.state === "待核" && !record.paid && !record.count && !record.memo) notes.delete(active.item_id);
  else notes.set(active.item_id, record);
  showEntry();
});
$("group").addEventListener("change",selectGroup);
$("example").onclick = () => { $("group").value = exampleGroup; selectGroup(); };
$("print").onclick = () => window.print();

function csvCell(value) {
  let raw = String(value ?? "");
  if (/^[\s\u0000-\u001f]*[=+\-@＝＋－＠]/.test(raw)) raw = "'" + raw;
  return '"' + raw.replace(/"/g,'""') + '"';
}
function exportCsv() {
  const rows = [["标称规格","商品ID","店名线索","列表标题","展示价中位_元","展示次数","首次文件","首次时间",
    "手填判断","手填到手总价_元","手填实际件数","按填写值折算每件_元","时间地区优惠及依据","核对状态","可比每件价_元"]];
  for (const item of DATA.items) {
    const entry = notes.get(item.item_id) || {};
    const status = evaluate(item,entry);
    rows.push([groupOf(item), item.item_id, item.shop_clean, item.title, price(item.price), item.observations,
      item.source_file, item.collected_at, entry.state || "待核", entry.paid, entry.count, status.unit,
      entry.memo, status.state, status.comparable ? status.unit : ""]);
  }
  const csv = "\ufeff" + rows.map(row => row.map(csvCell).join(",")).join("\r\n");
  const blob = new Blob([csv], {type:"text/csv;charset=utf-8"});
  const link = document.createElement("a");
  link.href = URL.createObjectURL(blob);
  link.download = "咖啡液_竞品核价记录.csv";
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(link.href), 2000);
}
$("download").addEventListener("click",exportCsv);

function showThreshold() {
  const r = DATA.threshold.find(row => row.口径 === $("scenario").value);
  text("scenarioName",r.口径);
  text("share", pct(r["低于20元占比%"],2));
  const fill = el("i");
  fill.style.width = pct(r["低于20元占比%"],2);
  $("scaleBar").replaceChildren(fill);
  text("thresholdNote", `${r.链接数} 个链接中有 ${r.低于20元} 个低于 20 元，中位展示价为 ${price(r.中位价)} 元。`);
  text("bandHint", `淘宝　·　${r.链接数} 个链接　·　含左端点，不含右端点`);
  $("bandRows").replaceChildren();
  const maximum = Math.max(...DATA.bands.map(d => Number(r[d.价格带])));
  for (const band of DATA.bands) {
    const row = el("div",undefined,"band");
    const count = Number(r[band.价格带]);
    row.append(el("span",band.价格带),track(count / maximum),el("b",count),el("span",pct(100*count/r.链接数)));
    $("bandRows").append(row);
  }
}
function table(id, heads, rows) {
  const target = $(id);
  target.replaceChildren();
  const head = target.createTHead().insertRow();
  for (const label of heads) head.append(el("th",label));
  const body = target.createTBody();
  for (const values of rows) {
    const row = body.insertRow();
    for (const value of values) row.insertCell().textContent = value;
  }
}
function showForms() {
  const rows = DATA.forms.filter(d => d.情景 === $("formFilter").value);
  const first = el("div",undefined,"formsRow");
  for (const label of ["形态","可换算 / 全组","每 100 ml","整件毫升中位"]) first.append(el("span",label));
  $("forms").replaceChildren(first);
  for (const name of ["浓缩小包装","即饮瓶罐装","商用大包装","未判定"]) {
    const d = rows.find(r => r.淘宝形态 === name);
    if (!d) continue;
    const row = el("div",undefined,"formsRow");
    const size = el("span");
    size.append(track(d.有效链接数/d.形态总链接数),el("small",`${d.有效链接数} / ${d.形态总链接数}　${pct(d["覆盖率%"])}`));
    row.append(el("b",name),size,el("b",price(d["每100ml中位"])),el("span",f(d.标称整件毫升中位,0)));
    $("forms").append(row);
  }
}

function distribution() {
  options("scenario",DATA.threshold.map(row => [row.口径, row.口径]),baseline.口径);
  $("scenario").onchange = showThreshold;
  $("formFilter").onchange = showForms;
  showThreshold();
  showForms();
  const n = (key) => DATA.weights.find(row => row.口径 === key).商品数;
  text("weightNote",`${n("有付款文案")} 个链接显示付款文案，${n("按 N 加权")} 个为正。下表对正权重链接给出同样本等权对照。区间仅描述样本内重采样波动。`);
  table("weightTable",["口径","链接数","中位价（元）","链接重采样 95%","首次批次重采样 95%"],
    DATA.weights.map(r => [r.口径,r.商品数,price(r["点估计(元)"]),
      `${price(r.商品层CI95下)} – ${price(r.商品层CI95上)}`,`${price(r.分层批次CI95下)} – ${price(r.分层批次CI95上)}`]));
}


let metric = "价格中位";
function selectPlatform() {
  const pairs = DATA.pairs.filter(r => r.平台 === $("platform").value);
  const initial = pairs.find(r => r.对照号 === "TB-08") || pairs[0];
  options("pair", pairs.map(r => [r.对照号, `${r.对照号}　${r.前侧} → ${r.后侧}`]), initial.对照号);
  selectPair();
}
function selectPair() {
  const pair = DATA.pairs.find(r => r.对照号 === $("pair").value);
  const r = DATA.comparisons.find(c => c.对照号 === pair.对照号 && c.范围 === $("scope").value);
  text("pairLabel", `${pair.平台}　/　${pair.词数} 个搜索词　/　${pair.前侧} → ${pair.后侧}　/　${r.范围}　·　单位为元`);
  $("bridge").replaceChildren();
  const steps = [
    ["前次全部",r.全前中位,r.前侧ID数],
    ["前次共同",r.共同前中位,r.共同ID数],
    ["后次共同",r.共同后中位,r.共同ID数],
    ["后次全部",r.全后中位,r.后侧ID数]
  ];
  steps.forEach(([label,median,n],i) => {
    const card = el("div",undefined,i === 1 || i === 2 ? "step shared" : "step");
    card.append(el("span",label),el("b",price(median)),el("small",`${n} 个链接`));
    $("bridge").append(card);
  });
  const retained = n => Number(n) ? pct(100*r.共同ID数/n) : "—";
  const comparison = `有 ${r.共同ID数} 个链接两次都出现，占前次的 ${retained(r.前侧ID数)}、后次的 ${retained(r.后侧ID数)}。仅在前次出现 ${r.仅前侧ID数} 个，仅在后次出现 ${r.仅后侧ID数} 个。`;
  text("matched", comparison + (Number(r.共同ID数)
    ? `共同链接中，${r.展示价上升ID数} 个展示价上升，${r.展示价下降ID数} 个下降。逐个链接计算差额，中位数为 ${signed(r.共同ID逐项差中位)} 元。`
    : "没有共同链接，无法作匹配比较。"));
  text("components", Number(r.共同ID数)
    ? `从左到右，三次中位价变化依次为 ${signed(r.全前到共同前)}、${signed(r.共同前到共同后)}、${signed(r.共同后到全后)} 元。两次全部链接的中位价相差 ${signed(r.总中位差)} 元。`
    : `两次全部链接的中位价相差 ${signed(r.总中位差)} 元。`);
  const d = DATA.diagnostics.find(row => row.对照号 === pair.对照号);
  const adjusted = d.按前侧广告占比重加权下中位 === ""
    ? "缺少可匹配的广告分层，无法重加权。"
    : `后次按展示行等权的下中位价为 ${price(d.后侧行等权下中位)} 元，按前次广告比例重加权后为 ${price(d.按前侧广告占比重加权下中位)} 元。`;
  text("diagnostic", `带广告标记的展示行占比从 ${pct(d["前侧广告行%"],2)} 变为 ${pct(d["后侧广告行%"],2)}。${adjusted}共同链接中 ${d.标称规格一致ID数} 个标称规格一致，其中 ${d.其中件数明确ID数} 个件数明确，后者有 ${d.其中件数明确且展示价变化ID数} 个展示价变化。`);
  const deep = pair.平台 === "京东"
    ? `京东全部定时波次中，第二页 ${DATA.page.total} 个词内去重 ID 中有 ${DATA.page.repeat} 个在同词第一页出现过。`
    : "淘宝面板每词只采第一页。";
  text("pageNote", `逐词中位价绝对变动率的中位数为 ${pct(d["逐词绝对漂移中位%"],2)}，在各词内按 ID 去重后为 ${pct(d["词内ID去重后绝对漂移中位%"],2)}，仅保留第一页为 ${pct(d["仅第一页绝对漂移中位%"],2)}。${deep}`);
  renderWaves(pair);
}
function fitScene() {
  const stage = $("stage");
  stage.style.setProperty("--sc", Math.min(1, Math.max(.1, (stage.clientWidth - 16) / 580)));
}
function renderWaves(pair) {
  const waves = DATA.waves.filter(r => r.平台 === pair.平台);
  const maximum = Math.max(...waves.map(r => Number(r[metric])), 1);
  const bars = $("bars");
  const labels = $("waveLabels");
  bars.replaceChildren();
  labels.replaceChildren();
  labels.style.setProperty("--n",waves.length);
  for (const button of document.querySelectorAll("[data-metric]")) {
    button.setAttribute("aria-pressed",String(button.dataset.metric === metric));
  }
  waves.forEach((r,i) => {
    const chosen = r.标签 === pair.前侧 || r.标签 === pair.后侧;
    const colors = chosen ? ["#bf632f","#8b3e22","#9c4d25","#e9a269"] :
        ["#29806a","#164b40","#1f5f50","#81b8a2"];
    const height = 210 * Number(r[metric]) / maximum;
    const bar = el("div",undefined,"bar");
    bar.style.setProperty("--w","52px");
    bar.style.setProperty("--h",height + "px");
    bar.style.setProperty("--d","34px");
    colors.forEach((color,i) => bar.style.setProperty("--c" + (i+1),color));
    bar.style.transform = `translate3d(${(i-(waves.length-1)/2)*81-26}px,${110-height}px,0)`;
    for (const side of ["front","back","left","right","top"]) bar.append(el("div",undefined,"face " + side));
    bar.setAttribute("aria-hidden","true");
    bars.append(bar);
    const formatted = metric === "价格中位" ? price(r[metric]) + " 元" :
        metric === "广告位占比%" ? pct(r[metric]) : r[metric] + " 个";
    const label = el("div",undefined,chosen ? "highlight" : "");
    label.append(el("b",formatted),el("br"),el("span",r.标签));
    labels.append(label);
  });
  fitScene();
}
function waveControls() {
  $("platform").onchange = selectPlatform;
  $("pair").onchange = $("scope").onchange = selectPair;
  $("waveView").addEventListener("toggle", fitScene);
  window.addEventListener("resize", fitScene);
  for (const button of document.querySelectorAll("[data-metric]")) {
    button.onclick = () => {metric = button.dataset.metric; selectPair();};
  }
  const stage = $("stage");
  let angle = -27;
  let start = 0;
  function orient(degrees) {
    angle = Math.min(50, Math.max(-50, degrees));
    $("scene").style.setProperty("--ry", angle + "deg");
  }
  stage.onpointerdown = event => {
    stage.setPointerCapture(event.pointerId);
    start = angle - event.clientX * .4;
  };
  stage.onpointermove = event => {
    if (stage.hasPointerCapture(event.pointerId)) orient(start + event.clientX * .4);
  };
  stage.onkeydown = event => {
    if (event.key === "ArrowLeft" || event.key === "ArrowRight") {
      event.preventDefault();
      orient(angle + (event.key === "ArrowLeft" ? -5 : 5));
    }
  };
  selectPlatform();
}

function audit() {
  for (const r of DATA.audit) {
    const row = el("div",undefined,"auditRow");
    const ratio = r.正确数/r.样本数;
    row.append(el("span",r.分类器 === "店铺类型" ? "品牌分层" : r.分类器), track(ratio),
      el("b",`${r.正确数}/${r.样本数}`),el("span",pct(100*ratio)));
    $("auditRows").append(row);
  }
  const all = DATA.h7.find(r => r.折类型 === "全样本");
  const folds = DATA.h7.filter(r => r.折类型 === "留一");
  const changed = folds.filter(r => r.是否有效折 === "是");
  const failed = changed.filter(r => r.H7_判定 === "未通过FDR");
  text("calendar",`${days} 个采样日，${DATA.waves.length} 个波次，组合出 ${DATA.pairs.length} 对。同一波次被重复使用，对照之间不独立。`);
  text("robust",`入口词组价格差异属探索性结果。全样本 q = ${f(all.H7_FDR_q值,4)}，效应量 r 的批次重采样区间为 ${f(all.H7_效应量r_CI95下,4)} 至 ${f(all.H7_效应量r_CI95上,4)}。留一批次的 ${folds.length} 次复算中，${changed.length} 次改变了检验输入，其中 ${failed.length} 次未通过多重比较校正。`);
}
intro();
distribution();
waveControls();
audit();
const links = Array.from(document.querySelectorAll("nav a"));
function markSection() {
  const current = links.filter(link => $(link.hash.slice(1)).getBoundingClientRect().top < 165).pop();
  links.forEach(link => link.classList.toggle("active",link === current));
}
window.addEventListener("scroll",markSection,{passive:true});
markSection();
