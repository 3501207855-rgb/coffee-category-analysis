// 只在当前页面保存记录。备份必须与同一版候选及字段定义对应。
const follow = new Map(DATA.follow.map(r => [r.item_id, r]));
const itemsById = new Map(DATA.items.map(r => [r.item_id, r]));
const doublePriceId = DATA.visits.find(r => r.中位价曾展示 === "否")?.item_id;
const entryKeys = fields.map(x => x.id);
const statuses = Array.from($("state").options, x => x.value);

// 只接收元、分或百分数的小数表示，不把空白读成 0，不用二进制浮点做分位进位。
function hundredths(value, bound=10000000) {
  if (typeof value !== "string" || !/^\d{1,8}(?:\.\d{1,2})?$/.test(value)) return null;
  const [whole, decimal=""] = value.split(".");
  const n = Number(whole)*100 + Number(decimal.padEnd(2,"0"));
  return n <= bound * 100 ? n : null;
}
function integer(value, max=1000000) {
  return typeof value === "string" && /^\d{1,7}$/.test(value) && Number(value) <= max ? +value : null;
}
function isEmptyEntry(r) {
  return r.state === "待核" && !entryKeys.some(key => key !== "state" && r[key]?.trim());
}
function evaluate(item, record={}) {
  const amount = hundredths(record.paid);
  const count = integer(record.count,100000);
  const volume = hundredths(record.capacity,100000);
  const unit = amount > 0 && count > 0 ? price(amount / count / 100) : "";
  let state = record.state || "待核";
  let hint = unit ? `按填写的到手价折算　${unit} 元 / 件` : "填写有效到手总价和实际件数后计算每件价。";
  if (state === "同规格同条件") {
    if (!unit) {
      state = "待补价格或件数";
    } else if (count !== +item.unit_count) {
      state = "件数不符";
      hint = `实际件数与标称 ${+item.unit_count} 件不符，请复核后再比较。`;
    } else if (volume !== null && volume !== Math.round(+item.spec_value*100)) {
      state = "容量不符";
      hint = `所选单件容量与标称 ${+item.spec_value} ml 不符，暂不纳入。`;
    } else {
      const names = {capacity:"容量",variant:"口味或款式",checkedAt:"核价时间",city:"城市",
                     terms:"优惠与运费条件",memo:"证据位置"};
      const missing = Object.keys(names).filter(k => !record[k]?.trim() || (k === "capacity" && !volume));
      if (missing.length) {
        state = "待补复核依据";
        hint = "还需填写" + missing.map(k => names[k]).join("、") + "。";
      } else {
        state = "人工标为可比";
      }
    }
  } else if (state === "待核" && !isEmptyEntry({...record,state})) {
    state = "待确认";
  }
  return {state,hint,unit,comparable:state === "人工标为可比"};
}

function validRecord(r) {
  if (!r || Array.isArray(r) || typeof r !== "object" || Object.keys(r).length !== fields.length ||
      !statuses.includes(r.state)) return false;
  return fields.every(field => {
    const v = r[field.id];
    if (typeof v !== "string" || v.length > (field.maxLength > 0 ? field.maxLength : 40)) return false;
    if (!v) return true;
    const copy = field.cloneNode(true);
    copy.value = v;
    if (copy.value !== v || !copy.checkValidity()) return false;
    if (field.id === "count") return integer(v,100000) > 0;
    if (field.id === "paid") return hundredths(v) > 0;
    if (field.id === "capacity") return hundredths(v,100000) > 0;
    return true;
  });
}
const backupType = "coffee-price-check/1";
function saveProgress() {
  if (!notes.size) return text("feedback","尚未填写核价记录。");
  const records = Array.from(notes, ([id,entry]) => ({id,entry}));
  const invalid = records.find(r => !validRecord(r.entry));
  if (invalid) {
    text("feedback",`商品 ${invalid.id} 的输入格式有误。请核对时间、金额、容量及件数后再保存。`);
    goToItem(invalid.id);
    return;
  }
  saveBlob("咖啡液_核价进度.json",JSON.stringify({type:backupType, snapshot:DATA.snapshot,records},null,2),
           "application/json;charset=utf-8");
  text("feedback",`已生成 ${records.length} 条核价记录的备份。请妥善保管本地文件。`);
}
function loadProgress(raw) {
  const payload = JSON.parse(raw);
  if (payload?.type !== backupType || payload.snapshot !== DATA.snapshot ||
      !Array.isArray(payload.records) || !payload.records.length ||
      payload.records.length > DATA.items.length) throw Error("incompatible");
  const seen = new Set();
  const staged = new Map();
  for (const {id,entry} of payload.records) {
    if (seen.has(id) || !itemsById.has(id) || !validRecord(entry) || isEmptyEntry(entry)) throw Error("invalid");
    seen.add(id);
    const before = notes.get(id);
    if (before && entryKeys.some(key => before[key] !== entry[key])) throw Error("conflict");
    if (!before) staged.set(id,entry);
  }
  for (const [id,entry] of staged) notes.set(id,entry);
  selectItem(active);
  return staged.size;
}
$("saveFile").onclick = saveProgress;
$("loadFile").onclick = () => $("importFile").click();
$("importFile").onchange = async event => {
  const file = event.target.files[0];
  if (!file) return;
  try {
    if (file.size > 1024*1024) throw Error("too large");
    const count = loadProgress(await file.text());
    text("feedback",`已恢复 ${count} 条新记录，原有内容保留。`);
  } catch (err) {
    const why = err.message === "conflict" ? "有商品与正在填写的记录冲突。请先分别备份，再选择取舍。" :
        "需要本版报告保存的核价 JSON，大小不超过 1 MB，且记录完整、ID 不重复。";
    text("feedback","未导入任何记录。" + why);
  } finally {
    event.target.value = "";
  }
};

function goToItem(id, show=false) {
  const item = itemsById.get(id);
  $("group").value = groupOf(item);
  selectGroup();
  selectItem(item);
  const selected = $("list").querySelector('[aria-pressed="true"]');
  $("list").scrollTop = selected.offsetTop - $("list").firstElementChild.offsetTop;
  $("trace").open = show;
  const dest = show ? $("history") : $("itemTitle");
  dest.scrollIntoView({block:"start"});
  dest.focus({preventScroll:true});
}

function showHistory(item) {
  const info = follow.get(item.item_id);
  const visits = DATA.visits.filter(r => r.item_id === item.item_id);
  const records = DATA.records.filter(r => r.item_id === item.item_id);
  text("watch",`${item.watch}　·　先核默认规格，再看结算页。`);
  text("seen",info.观察状态);
  const missed = info.复采原词数 === "0";
  const note = missed ? "原来的搜索词都没有复采，不能据此判断商品下架。" :
    `复采过的原词有“${info.复采原词}”。其中 ${info.其中同词波次} 个波次由原词再次命中。`;
  text("historyNote",`基线命中“${info.基线搜索词}”。后续 ${visits.length} 个波次有 ${info.再次命中波次} 次看见该 ID，共 ${info.再次命中天数} 天。${note}`);
  $("historyRows").replaceChildren();
  const special = visits.find(r => r.中位价曾展示 === "否");
  for (const d of visits) {
    const hit = Number(d.展示次数) > 0;
    const cell = el("div",undefined,hit ? "visit hit" : "visit");
    const prices = hit && d.最低展示价 !== d.最高展示价 ?
      `${price(d.最低展示价)} – ${price(d.最高展示价)}` : hit ? price(d.展示价中位) : "—";
    cell.append(el("small",d.波次开始.slice(5,16)),el("b",prices),el("small",hit ?
      `${d.展示次数} 次展示 · ${+d.同词再次命中数 ? "含原词" : "仅其他词"}` : "未命中"));
    $("historyRows").append(cell);
  }
  if (special) {
    const range = `${price(special.最低展示价)} 和 ${price(special.最高展示价)} 元`;
    $("historyRows").append(el("p",`${special.波次开始.slice(5,10)} 的展示价分别为 ${range}。中位数 ${price(special.展示价中位)} 元未在本次记录中出现，不能当作报价。`,"note wide"));
  }
  text("traceLabel",`展开 ${records.length} 条基线及复检原始记录`);
  $("traceRows").replaceChildren();
  // 复检在前。优先并排呈现同一波次有两个展示价的原始记录。
  records.sort((a,b) => {
    const priority = x => x.source_file === special?.批次文件 ? 0 : x.阶段 === "复检" ? 1 : 2;
    return priority(a) - priority(b) || a.collected_at.localeCompare(b.collected_at);
  });
  for (const r of records) {
    const node = el("div",undefined,"receipt");
    const flag = r.is_ad === "1" ? "有广告标记" : "无广告标记";
    node.append(el("b",`${r.collected_at.slice(5)}　${r.keyword}　¥${price(r.price)}`),
      el("small",`${r.阶段} · ${flag} · ${r.sales || "无销量文案"}${r.标题同基线 === "否" ? " · 标题有变" : ""}`),
      el("small",`${r.shop || "店名未显示"}　·　${r.title}`),
      el("small",`${r.source_file}　记录 ${r.csv_record}　·　第 ${r.page} 页`));
    $("traceRows").append(node);
  }
  $("traceRows").scrollTop = 0;
}

const uncovered = new Set(DATA.follow.filter(r => +r.复采原词数 === 0).map(r => r.item_id));
const wordBook = new Map();
const selectedWords = new Set();
for (const r of DATA.records) {
  if (r.阶段 !== "基线" || r.page !== "1" || !uncovered.has(r.item_id)) continue;
  if (!wordBook.has(r.keyword)) wordBook.set(r.keyword,new Set());
  wordBook.get(r.keyword).add(r.item_id);
}
function plans() {
  return DATA.plans.filter(p => p.计数口径 === $("keyMode").value && p.可增补词数 === $("budget").value);
}
function keyOf(id) {
  const r = itemsById.get(id);
  return $("keyMode").value === "同店同标题合并" && r.shop_clean ? JSON.stringify([r.shop_clean,r.title]) : id;
}
function uniqueCount(ids) {
  return new Set(Array.from(ids,keyOf)).size;
}
function restoreWords() {
  selectedWords.clear();
  for (const word of plans()[0].词组.split("、")) selectedWords.add(word);
  drawWords();
}
function drawWords() {
  const budgets = plans();
  const top = budgets[0];
  const room = Number(top.可增补词数) - selectedWords.size;
  const ids = new Set(Array.from(selectedWords).flatMap(w => Array.from(wordBook.get(w))));
  const value = uniqueCount(ids);
  text("wordCount",`${value} / ${top.目标数}`);
  $("wordTrack").replaceChildren(track(value/top.目标数));
  text("selectNote", room ? `还可选 ${room} 个词。词后数字是单独覆盖的目标数。` :
       "已选满。点选深色词可取消，再选别的词比较。词后数字为单词覆盖数。");
  for (const btn of $("wordOptions").children) {
    const word = btn.dataset.word;
    const on = selectedWords.has(word);
    btn.disabled = !on && !room;
    btn.setAttribute("aria-pressed",String(on));
    btn.textContent = `${word}　${uniqueCount(wordBook.get(word))}`;
  }
  const cheap = DATA.caseIds.filter(id => +itemsById.get(id).price === +example.min_price);
  const total = Array.from(selectedWords).reduce((s,w) => s + uniqueCount(wordBook.get(w)),0);
  text("wordResult",`当前组合重复计数 ${total-value} 次，去重后覆盖 ${pct(100*value/top.目标数)}，剩余 ${top.目标数-value} 个。${cheap.length} 条最低价案例中包含 ${cheap.filter(id => ids.has(id)).length} 条。`);
  text("wordCompare",`按 ${top.可增补词数} 个词遍历 ${top.遍历组合数} 种组合，最高覆盖 ${top.基线覆盖} 个，涉及 ${budgets.map(r=>r.基线涉及批次数).join(" / ")} 个基线批次。${budgets.map(r=>r.词组).join(" 或 ")}。`);
  $("wordHits").replaceChildren();
  if (!ids.size) $("wordHits").append(el("p","请先选择一个搜索词。"));
  for (const id of ids) {
    const item = itemsById.get(id);
    const btn = el("button",`${groupOf(item)} · ${id.slice(-6)} ↗`);
    btn.type = "button";
    btn.onclick = () => goToItem(id);
    $("wordHits").append(btn);
  }
}
function startReplay() {
  options("replayPair",DATA.replay.map((p,i) => [String(i), `${p.name}（${p.waves[0].hits}）`]),"0");
  const render = () => {
    const choice = DATA.replay[+$("replayPair").value];
    const [initial,...later] = choice.waves;
    const scale = Math.max(1,...choice.waves.map(x=>x.all));
    $("replayRows").replaceChildren();
    choice.waves.forEach((r,i) => {
      const row = el("div",undefined,"replayLine");
      const track = el("span",undefined,"replayTrack");
      track.setAttribute("aria-hidden","true");
      const all = el("i"), selected = el("i");
      all.style.width = (100*r.all/scale)+"%";
      selected.style.width = (r.all ? 100*r.hits/r.all : 0)+"%";
      all.append(selected);
      track.append(all);
      row.append(el("span",r.date),track,el("b",r.hits),el("em",i ? r.repeat : "—"),el("span",r.all));
      row.setAttribute("aria-label",`${r.date}，两词命中 ${r.hits}，${i ? "再见 "+r.repeat : "选词基准"}，全部词命中 ${r.all}`);
      $("replayRows").append(row);
    });
    const top = DATA.replay.filter(p=>p.top).length;
    const intro = choice.top ? `首轮并列第一的 ${top} 组之一。` : "";
    const back = initial.hits ? `复检单轮最多再见其中 ${Math.max(...later.map(x=>x.repeat))} 个。` : "没有可追踪的首轮 ID。";
    text("replayRead",`${intro}首轮两词命中 ${initial.hits} 个，${back}另有 ${later.filter(x=>!x.hits && x.all).length} 轮只有其他词找到了候选。`);
  };
  $("replayPair").onchange=render;
  render();
}

function startPlan() {
  for (const row of DATA.funnel) {
    const box = el("div");
    box.append(el("small",row.筛选步骤),el("strong",row.保留链接数));
    $("funnel").append(box);
  }
  const total = DATA.items.length;
  const same = DATA.follow.filter(r => +r.其中同词波次).length;
  const any = DATA.follow.filter(r => +r.再次命中波次).length;
  text("planNote",`${total} 条候选中，${total - uncovered.size} 条的原搜索词至少有一个纳入后续固定词表。复检时 ${any} 条再次出现，其中 ${same} 条在原词下再次出现。下方专看另外 ${uncovered.size} 条原词未复采的链接，从它们曾命中的 ${wordBook.size} 个搜索词里补选。`);
  for (const [word] of [...wordBook].sort((a,b) => b[1].size - a[1].size)) {
    const btn = el("button");
    btn.type = "button";
    btn.dataset.word = word;
    btn.onclick = () => {
      if (selectedWords.has(word)) selectedWords.delete(word);
      else if (selectedWords.size < +$("budget").value) selectedWords.add(word);
      drawWords();
    };
    $("wordOptions").append(btn);
  }
  $("budget").onchange = $("keyMode").onchange = $("bestWords").onclick = restoreWords;
  $("history").tabIndex = $("itemTitle").tabIndex = -1;
  $("showDouble").onclick = () => goToItem(doublePriceId,true);
  restoreWords();
}

// 对正整数分和万分率运算。10000 对应 100%，扣费向上取整到分。
function contribution(input) {
  const [net,goods,delivery,extra,fee,goal] = ["net","goods","delivery","extra","fee","goal"]
    .map(k => hundredths(input[k],k === "fee" ? 99.99 : 10000000));
  const stock = integer(input.stock), orders = integer(input.orders);
  if ([net,goods,delivery,extra,fee,goal].includes(null) || !net) return null;
  const variable = goods + delivery + extra;
  const taken = Math.ceil(net * fee / 10000);
  const min = Math.max(1, Math.ceil((variable + goal) * 10000 / (10000 - fee)));
  const earned = net - taken - variable;
  const left = stock !== null && orders > 0 ? stock - orders : null;
  return {variable,taken,min,earned,gap:earned-goal,left};
}
const calcFields = Array.from(document.querySelectorAll("#mathInputs input"));
const exampleValues = {net:"49.90",goods:"34.00",delivery:"5.00",extra:"3.00",fee:"5.00",
                       goal:"5.00",stock:"90",orders:"100"};
function setCalc(record) {
  calcFields.forEach(field => {field.value = record[field.id] || "";});
  showCalc();
}
function showCalc() {
  const values = Object.fromEntries(calcFields.map(x => [x.id,x.value]));
  const example = calcFields.every(x => x.value === exampleValues[x.id]);
  const result = contribution(values);
  text("scenarioTag",example ? "虚构示例 · 非实绩" : calcFields.some(x=>x.value) ? "情景假设 · 非实绩" : "等待输入");
  text("minNet", result ? "¥" + price(result.min/100) : "—");
  $("calculated").replaceChildren();
  $("decision").classList.remove("ready");
  if (!result) {
    text("decision","请填完整金额和费率，最多两位小数。实付价须大于 0，费率低于 100%。");
    return;
  }
  const {taken,variable,earned,gap,left} = result;
  for (const [label,answer] of [["按费率扣费",price(taken/100) + " 元"],["其他变动成本合计",price(variable/100) + " 元"],
      ["单笔贡献",price(earned/100) + " 元"],["与目标相差",signed(gap/100) + " 元"],
      ["库存余量",left === null ? "待核数量" : left < 0 ? `缺 ${Math.abs(left)} 组` : `余 ${left} 组`]]) {
    $("calculated").append(el("dt",label),el("dd",answer));
  }
  const messages = [];
  if (gap < 0) messages.push("贡献未达标，先调整实付价或成本");
  if (left === null) messages.push("请补充可售组数和正整数计划单数");
  else if (left < 0) messages.push(`库存不足，需补 ${Math.abs(left)} 组或缩减活动量`);
  $("decision").classList.toggle("ready",!messages.length);
  text("decision",messages.length ? messages.join("。") + "。" : "两项条件满足，可继续核对活动规则和实际费用。");
}
$("demo").onclick = () => setCalc(exampleValues);
$("clearScenario").onclick = () => setCalc({});
$("mathInputs").addEventListener("input",showCalc);

intro();
distribution();
waveControls();
audit();
startPlan();
startReplay();
showCalc();
