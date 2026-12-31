/* ================= 状态与模拟数据 ================= */
const state = {
  view: 'overview',
  camera: 2,
  night: false,
  scenario: 'mixed',
  forecast: null,
  activeProject: 'default',
  projects: [],
  auto: false,
  autoTimer: null,
  twinTour: false,
  twinTourTimer: null,
  apiEnabled: false,
  remoteRisk: null,
  activeDomain: 'deep_pit',
  alertSearch: '',
  alertStatus: '',
  alertDomain: '',
  sensorFocus: '',
  sensorSeriesApi: {},
  sensorApiItems: null,
  domains: [
    { id:'deep_pit', name:'深基坑工程' }, { id:'slope', name:'边坡工程' },
    { id:'high_formwork', name:'高支模/模板支架' }, { id:'scaffold', name:'脚手架工程' },
    { id:'lifting', name:'塔吊/施工升降机' }, { id:'tunnel', name:'隧道/地铁工程' },
    { id:'bridge', name:'桥梁/高架工程' }, { id:'general_site', name:'通用工地安全' }
  ],
  clockTick: 0,
  sensors: {
    axial: { label:'支撑轴力 ZL-03', value:3420, unit:'kN', delta:'+8.2% / 1h', limit:3800, status:'关注', tone:'warn' },
    water: { label:'地下水位 SW-02', value:-5.42, unit:'m', delta:'+0.12 m / 1h', limit:-4.50, status:'正常', tone:'ok' },
    settle: { label:'地表沉降 DB-04', value:18.6, unit:'mm', delta:'+1.4 mm / 24h', limit:25, status:'关注', tone:'warn' },
    anchor: { label:'锚索拉力 MS-01', value:512, unit:'kN', delta:'+2.1% / 24h', limit:600, status:'正常', tone:'ok' }
  },
  alerts: [
    { id:'A-01', sim:'intrusion', time:'14:32:08', level:'high', cam:'CAM-03 · 西侧作业面', title:'人员进入挖掘机旋转半径', status:'待确认',
      detail:'作业人员距挖掘机回转中心 4.1 m，进入 6.5 m 动态警戒半径；视频连续 4 帧确认，置信度 0.92。',
      suggestion:'立即通过对讲机提醒挖掘机司机停止回转，安全员到现场复核并引导人员撤至警戒线外；保留 10 秒证据片段。' },
    { id:'A-02', sim:'cross', time:'14:29:41', level:'high', cam:'CAM-01 · 南侧基坑', title:'机械交叉作业间距不足', status:'已确认',
      detail:'挖掘机尾部与渣土车最近距离 3.2 m，低于 5 m 安全间距；视频连续 3 帧确认，置信度 0.94。',
      suggestion:'暂停渣土车倒车，挖机收臂并调整作业方向，待安全员确认后恢复作业。' },
    { id:'A-03', sim:'ramp', time:'14:21:17', level:'medium', cam:'CAM-02 · 东侧坡道', title:'坡道行驶状态异常', status:'处置中',
      detail:'坡道坡比 1:1.25，车辆下行速度 18 km/h 且横向偏移 0.42 m，触发坡道倾覆风险规则。',
      suggestion:'通知坡道口安全员进行交通管制，车辆降速并保持直线行驶；复核坡道防滑与排水情况。' },
    { id:'A-04', sim:'sensor', time:'14:18:02', level:'medium', cam:'监测点 ZL-03', title:'支撑轴力变化速率异常', status:'已销项',
      detail:'ZL-03 支撑轴力 1 小时变化 +8.2%，超过日变化速率预警阈值 5%，与现场土方开挖工况关联。',
      suggestion:'核查支撑轴力计与现场开挖台账，已由监测组复核确认无异常，关闭告警。' }
  ]
};

const camNames = ['CAM-01 · 南侧基坑','CAM-02 · 东侧坡道','CAM-03 · 西侧作业面'];
const levelText = { high:'高', medium:'中', low:'低' };
const statusText = { '待确认':'danger', '已确认':'warn', '处置中':'blue', '已销项':'ok' };
const riskMap = {
  mixed:{score:64,label:'中风险',headline:'机械交叉 + 人员侵入',narrative:'视频事件与监测数据共同进入规则引擎，输出可解释的分级预警。'},
  cross:{score:78,label:'高风险',headline:'机械交叉间距不足',narrative:'挖掘机与渣土车接近，视频轨迹预测连续 3 帧确认，距离低于 5 m 安全阈值。'},
  intrusion:{score:91,label:'高风险',headline:'人员进入旋转半径',narrative:'人员检测框进入挖掘机动态回转半径，属于最高优先级红色预警。'},
  ramp:{score:76,label:'高风险',headline:'坡道车辆状态异常',narrative:'坡比、速度与车身偏移组合满足坡道倾覆风险规则。'},
  sensor:{score:82,label:'高风险',headline:'监测数据与现场违章关联',narrative:'支撑轴力变化速率超阈值，同时现场存在机械交叉作业，风险等级升级。'},
  edge:{score:89,label:'高风险',headline:'人员临边作业 + 防护缺失',narrative:'坑边护栏缺失/临边敞开，人员距危险点 1.4 m（＜3 m），按 R5 规则升级为红色预警。'},
  ppe:{score:84,label:'高风险',headline:'个人防护违章叠加机械作业',narrative:'人员未佩戴安全帽、未穿反光背心，且距挖掘机回转中心 4.2 m（＜6.5 m），按 R6 规则升级。'},
  surcharge:{score:86,label:'高风险',headline:'坑边堆载超限 + 地表沉降异常',narrative:'坑边堆载 28 kPa、距边 1.2 m，叠加 DB-04 沉降 24.0 mm / +2.6 mm·h⁻¹，按 R7 融合规则升级。'},
  rain:{score:87,label:'高风险',headline:'暴雨工况地下水位骤升',narrative:'暴雨工况下 SW-02 水位 1h 变化 +0.62 m（≥0.45 m/h），按 R8 规则触发防汛红色预警。'}
};
function currentRiskInfo(){
  const base = riskMap[state.scenario] || riskMap.mixed;
  if(state.apiEnabled){
    if(state.remoteRisk){
      return { ...base, score: state.remoteRisk.score, label: state.remoteRisk.label, headline: state.remoteRisk.headline || base.headline };
    }
    // 真实后端模式：当前项目没有最新帧/告警时，不能拿内置演示场景的 76 分冒充现场风险。
    return { score: 0, label: '暂无实时数据', headline: '当前项目暂无最新识别帧',
      narrative: '该项目尚未接入视频帧或触发检测；请启动真实摄像头、提交 /api/frames 或先触发一次演示场景。' };
  }
  return base;
}

/* ================= DOM 快捷 ================= */
const $ = (s, root=document) => root.querySelector(s);
const $$ = (s, root=document) => Array.from(root.querySelectorAll(s));
const esc = s => String(s).replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));

/* ================= 导航与通用 ================= */
function switchView(view){
  state.view = view;
  $$('.view').forEach(s => s.classList.toggle('active', s.id === 'view-' + view));
  $$('.nav [data-view-btn]').forEach(b => {
    const on = b.dataset.viewBtn === view;
    b.classList.toggle('active', on);
    if(on) b.setAttribute('aria-current', 'page'); else b.removeAttribute('aria-current');
  });
  window.scrollTo({top:0, behavior:'smooth'});
  renderAll();
  window.dispatchEvent(new CustomEvent('pit-view', {detail: view}));
  if(view === 'sensors' && state.apiEnabled && typeof SensorsUI !== 'undefined') SensorsUI.load(true);
  if(view === 'system' && typeof SystemUI !== 'undefined' && SystemUI.setTab) SystemUI.setTab(state.sysTab || 'overview');
  if(view === 'twin' && state.apiEnabled && typeof BIMUI !== 'undefined') BIMUI.load(true);
  if(view === 'twin' && state.apiEnabled && typeof WOUI !== 'undefined') WOUI.load(true);
  if(view === 'twin' && state.apiEnabled && typeof PROJECTUI !== 'undefined') PROJECTUI.load(true);
}
document.addEventListener('click', e => {
  const nav = e.target.closest('[data-view-btn]');
  if(nav) switchView(nav.dataset.viewBtn);
  const camBtn = e.target.closest('[data-cam-btn]');
  if(camBtn){ state.camera = Number(camBtn.dataset.camBtn); renderCameraUI(); }
  const sc = e.target.closest('button[data-scenario]');
  if(sc) triggerScenario(sc.dataset.scenario);
  const act = e.target.closest('[data-alert-action]');
  if(act) advanceAlert(act.dataset.alertId, act.dataset.alertAction);
});

function toast(msg){
  const el = $('#toast'); el.textContent = msg; el.classList.add('show');
  clearTimeout(window.__toastT); window.__toastT = setTimeout(()=>el.classList.remove('show'), 2200);
}

/* ================= 渲染 ================= */
function activeAlerts(){ return state.alerts.filter(a => a.status !== '已销项'); }
function sortedAlerts(){
  const statusOrder = { '待确认':0, '已确认':1, '处置中':2, '已销项':3 };
  const levelOrder = { high:0, medium:1, low:2 };
  return [...state.alerts].sort((a,b) => (statusOrder[a.status] ?? 9) - (statusOrder[b.status] ?? 9) || (levelOrder[a.level] ?? 9) - (levelOrder[b.level] ?? 9));
}

function renderStats(){
  const info = currentRiskInfo();
  $('#statRisk').innerHTML = info.score + '<em>/100</em>';
  $('#statRiskSub').textContent = (state.apiEnabled && !state.remoteRisk) ? info.label : (info.label + ' · 需现场确认');
  $('#statAlerts').innerHTML = activeAlerts().length + '<em>条</em>';
  $('#statRisk').style.color = info.score >= 75 ? 'var(--red)' : (info.score >= 55 ? 'var(--orange)' : 'var(--green)');
}

function renderCameraUI(){
  $$('#camTabs .cam-tab').forEach(b => b.classList.toggle('active', Number(b.dataset.camBtn) === state.camera));
  const names = camNames;
  $('#activeCamName').textContent = names[state.camera];
  $('#camHud').textContent = names[state.camera];
  const nightMode = state.night || state.camera === 2;
  $('#videoModeTag').textContent = nightMode ? '夜间低照度 · 增强 ON' : '日间工况 · 实时识别';
  $('#videoModeTag').className = 'tag ' + (nightMode ? 'blue' : 'orange');
}

function renderRisk(){
  const info = currentRiskInfo();
  $('#riskBig').textContent = info.score;
  $('#riskLevel').textContent = info.label;
  $('#riskHeadline').textContent = info.headline;
  $('#riskNarrative').textContent = info.narrative;
  const c = 2 * Math.PI * 42;
  const ring = $('#riskRing');
  ring.style.strokeDasharray = c;
  ring.style.strokeDashoffset = c * (1 - info.score / 100);
  ring.style.stroke = info.score >= 75 ? 'var(--red)' : (info.score >= 55 ? 'var(--orange)' : 'var(--green)');
  const top = sortedAlerts().find(a => a.status !== '已销项');
  if(top){
    $('#topRiskTitle').textContent = top.title;
    $('#topRiskMeta').textContent = top.cam + ' · 置信度 ' + (typeof top.confidence === 'number' ? top.confidence.toFixed(2) : (top.level === 'high' ? '0.92' : top.level === 'medium' ? '0.90' : '0.86'));
    $('#suggestionText').textContent = top.suggestion;
    const btn = $('#ackTopBtn');
    const actionMap = { '待确认':['confirm','确认当前告警'], '已确认':['start','开始处置'], '处置中':['close','确认销项'] };
    const a = actionMap[top.status] || ['',''];
    btn.dataset.alertId = top.id; btn.dataset.alertAction = a[0]; btn.textContent = a[1];
    btn.style.display = a[0] ? '' : 'none';
  } else {
    $('#topRiskTitle').textContent = '当前无未闭环告警';
    $('#topRiskMeta').textContent = '巡检运行中';
    $('#suggestionText').textContent = '保持视频与监测数据自动巡检，按周复盘误报漏报并迭代阈值。';
    $('#ackTopBtn').style.display = 'none';
  }
  const fc = state.forecast, fcEl = $('#riskForecast');
  if(fcEl){
    if(state.apiEnabled && fc && typeof fc.probability === 'number'){
      const pct = Math.round(fc.probability * 100);
      const cls = fc.level === '高' ? 'lv-high' : (fc.level === '中' ? 'lv-mid' : '');
      fcEl.hidden = false;
      fcEl.innerHTML = `<span>未来 ${esc(String(fc.horizon_hours || 1))}h 风险预测</span><b class="${cls}">${pct}% · ${esc(fc.level || '低')}风险</b><em>${esc((fc.drivers || []).slice(0,2).join(' · ') || '按当前态势计算')}</em>`;
      fcEl.title = `${fc.method || ''}｜${fc.action || ''}`;
    } else { fcEl.hidden = true; }
  }
}

function alertCardHtml(a, compact=false){
  const stCls = statusText[a.status] || '';
  const actions = a.status === '待确认' ? '<button class="btn primary sm" data-alert-action="confirm" data-alert-id="'+a.id+'">确认告警</button>'
    : a.status === '已确认' ? '<button class="btn sm" data-alert-action="start" data-alert-id="'+a.id+'">开始处置</button>'
    : a.status === '处置中' ? '<button class="btn sm" data-alert-action="close" data-alert-id="'+a.id+'">确认销项</button>' : '';
  return `<div class="alert-card ${a.level} ${a.status==='已销项'?'closed':''}">
    <div class="alert-top"><span class="level ${a.level}">${levelText[a.level]}</span><strong>${esc(a.title)}</strong><span class="alert-time">${a.time}</span></div>
    <div class="alert-meta">${esc(a.domainName || '深基坑工程')} · ${esc(a.cam)} · ${a.id}</div>
    ${compact ? '' : `<p class="alert-detail">${esc(a.detail)}</p><p class="alert-detail suggestion-line">处置建议：${esc(a.suggestion)}</p>`}
    <div class="alert-actions"><span class="status ${stCls}">${a.status}</span><div class="alert-act-right">${actions}<button type="button" class="alert-copy" data-alert-evidence="${a.id}">证据回放</button><button type="button" class="alert-copy" data-alert-copy="${a.id}">复制摘要</button></div></div>
  </div>`;
}

function filteredAlerts(){
  const q = (state.alertSearch || '').trim().toLowerCase();
  return sortedAlerts().filter(a => {
    if(state.alertStatus && a.status !== state.alertStatus) return false;
    if(state.alertDomain && a.domain !== state.alertDomain) return false;
    if(q){
      const hay = [a.id, a.title, a.detail, a.rule, a.domainName, a.cam, a.assignee || ''].join(' ').toLowerCase();
      if(!hay.includes(q)) return false;
    }
    return true;
  });
}
function renderAlerts(){
  const ov = $('#overviewAlerts'), all = $('#allAlerts');
  const sorted = sortedAlerts();
  const filtered = filteredAlerts();
  ov.innerHTML = sorted.slice(0,3).map(a => alertCardHtml(a, true)).join('') || '<div class="empty">当前没有告警</div>';
  all.innerHTML = filtered.map(a => alertCardHtml(a, false)).join('') || '<div class="empty">没有匹配当前筛选条件的告警，试试重置筛选</div>';
  const countEl = $('#alertCountText');
  if(countEl) countEl.textContent = `共 ${state.alerts.length} 条 · 当前筛选 ${filtered.length} 条 · 未闭环 ${activeAlerts().length} 条`;
}

const SENSOR_META = {
  axial: { id:'ZL-03', label:'支撑轴力 ZL-03', short:'轴力', limit:'3800 kN', cond:'土方开挖' },
  water: { id:'SW-02', label:'地下水位 SW-02', short:'水位', limit:'-4.50 m', cond:'基坑降水' },
  settle: { id:'DB-04', label:'地表沉降 DB-04', short:'沉降', limit:'30 mm', cond:'周边道路' },
  anchor: { id:'MS-01', label:'锚索拉力 MS-01', short:'锚索', limit:'600 kN', cond:'支护结构' }
};
const SENSOR_KEYS = ['axial','water','settle','anchor'];
function sensorToneClass(tone){ return tone === 'danger' ? 'danger' : tone === 'warn' ? 'warn' : 'ok'; }
function sensorDisplayRows(){
  const items = (state.apiEnabled && Array.isArray(state.sensorApiItems) && state.sensorApiItems.length) ? state.sensorApiItems : null;
  if(state.apiEnabled){
    // 真实后端模式：没有监测读数就是没有，不能回退到内置演示数值冒充现场数据。
    return (items || []).map(it => {
      const key = SENSOR_KEYS.find(k => SENSOR_META[k].id === it.sensor_id) || '';
      const meta = key ? SENSOR_META[key] : { label: (it.kind || '监测点') + ' ' + it.sensor_id, limit: '—', cond: it.domain || '监测' };
      const raw = Number(it.value);
      const txt = Number.isFinite(raw) ? (key === 'water' ? raw.toFixed(2) : (Math.abs(raw) >= 100 ? raw.toFixed(0) : raw.toFixed(1))) : '—';
      const delta = typeof SensorsUI !== 'undefined' ? SensorsUI.fmtDelta(it, key) : (it.rate_1h_pct != null ? `${it.rate_1h_pct}% / 1h` : '—');
      const limit = it.threshold != null ? `${it.threshold} ${it.unit || ''}` : meta.limit;
      return { key, sensor_id: it.sensor_id, label: meta.label, valueTxt: `${txt} ${it.unit || ''}`, delta, limit, cond: meta.cond, status: it.status || '正常', tone: it.tone || 'ok' };
    });
  }
  return SENSOR_KEYS.map(k => {
    const m = SENSOR_META[k], x = state.sensors[k];
    return { key: k, sensor_id: m.id, label: m.label, valueTxt: `${x.value} ${x.unit || ''}`, delta: x.delta || '—', limit: m.limit, cond: m.cond, status: x.status, tone: x.tone };
  });
}
function renderSensors(){
  const s = state.sensors;
  // overview cards (top strip)：三张迷你卡全部与当前场景/后端时序同步
  ['axial','water','settle'].forEach(k => {
    const x = s[k];
    const v = $('#sparkVal-' + k); if(v) v.innerHTML = `${esc(String(x.value))} <small>${esc(x.unit || '')}</small>`;
    const b = $('#sparkBadge-' + k); if(b){ b.textContent = x.status; b.className = 'badge ' + sensorToneClass(x.tone); }
    const d = $('#sparkDelta-' + k); if(d) d.textContent = x.delta || '—';
  });
  const displayRows = sensorDisplayRows();
  // sensor view cards（按当前项目返回的测点动态生成）
  const cards = $('#sensorCards');
  if(cards) cards.innerHTML = displayRows.map(r => `<div class="sensor-card" data-sensor-card="${esc(r.key || r.sensor_id)}"><div class="s-label">${esc(r.label)}</div><div class="s-value">${esc(r.valueTxt)}</div><div class="s-meta"><span>${esc(r.delta || '—')}</span><span class="badge ${sensorToneClass(r.tone)}">${esc(r.status)}</span></div>${r.key ? `<div class="spark-chart" data-sensor="${esc(r.key)}"></div>` : ''}</div>`).join('');
  // table
  const rows = displayRows.map(r => [r.label, r.valueTxt, r.delta || '—', r.limit, r.cond, r.status, r.tone]);
  const focus = String(state.sensorFocus || '').trim().toUpperCase();
  let shown = rows;
  let matched = false;
  if(focus){
    const hits = rows.filter(r => String(r[0]).toUpperCase().includes(focus));
    if(hits.length){ shown = hits; matched = true; }
  }
  const fb = $('#sensorFocusBanner');
  if(fb){
    if(state.sensorFocus){
      fb.hidden = false;
      fb.innerHTML = `<span>来自安全图谱联动：聚焦测点 <b>${esc(state.sensorFocus)}</b>${matched ? '，已筛选对应监测点。' : '（当前演示列表未包含该测点，已保留全部监测点）。'}</span><button type="button" class="btn ghost sm" data-sensor-focus-clear>清除聚焦</button>`;
    } else { fb.hidden = true; fb.innerHTML = ''; }
  }
  const el = $('#sensorRows');
  if(el) el.innerHTML = shown.map(r => `<tr${focus && String(r[0]).toUpperCase().includes(focus) ? ' style="background:rgba(232,89,12,.08)"' : ''}><td><b>${r[0]}</b></td><td class="num">${r[1]}</td><td class="mono">${r[2]}</td><td class="mono">${r[3]}</td><td>${r[4]}</td><td><span class="badge ${r[5]==='超限'||r[6]==='danger'?'danger':(r[6]==='warn'?'warn':'ok')}">${r[5]}</span></td></tr>`).join('');
  renderSparkCharts();
}

function renderAll(){
  renderStats(); renderCameraUI(); renderRisk(); renderAlerts(); renderSensors();
  $$('.trigger').forEach(b => b.classList.toggle('active', b.dataset.scenario === state.scenario));
  document.documentElement.dataset.scenario = state.scenario;
  document.documentElement.dataset.night = state.night ? '1' : '0';
  const info = currentRiskInfo();
  window.dispatchEvent(new CustomEvent('pit-state', {detail:{
    scenario: state.scenario, night: state.night, risk: info.score, label: info.label,
    alerts: activeAlerts().length, headline: info.headline
  }}));
}

/* ================= 交互：场景与告警 ================= */
function currentTimeStr(){
  const d = new Date();
  return d.toLocaleTimeString('zh-CN', {hour12:false});
}
function advanceAlert(id, action){
  if(state.apiEnabled){
    const msgs = { confirm:'已确认告警 · 已写入 SQLite 台账', start:'已进入处置 · 已写入 SQLite 台账', close:'已销项 · 闭环记录已归档' };
    toast('正在提交后端告警流转…');
    API.transition(id, action).then(d => { applyRemoteDashboard(d); toast(msgs[action] || '告警状态已更新'); })
      .catch(err => { console.warn('alert transition failed', err); toast('后端操作失败：' + (err.message || '请重试')); });
    return;
  }
  const a = state.alerts.find(x => x.id === id); if(!a) return;
  if(action === 'confirm' && a.status === '待确认'){ a.status = '已确认'; toast('已确认告警 · 等待现场处置'); }
  if(action === 'start' && a.status === '已确认'){ a.status = '处置中'; toast('已进入处置 · 记录现场反馈'); }
  if(action === 'close' && a.status === '处置中'){ a.status = '已销项'; toast('已销项 · 闭环记录已归档'); }
  renderAll();
}
const scenarioToastLabels = {
  cross:'已触发：机械交叉作业间距不足', intrusion:'已触发：人员进入机械旋转半径',
  ramp:'已触发：坡道车辆状态异常', sensor:'已触发：支撑轴力异常 + 现场违章',
  edge:'已触发：临边防护缺失 + 人员临边作业', ppe:'已触发：个人防护违章 + 机械作业区',
  surcharge:'已触发：坑边堆载超限 + 地表沉降异常', rain:'已触发：暴雨工况地下水位骤升'
};
const localScenarioAlerts = {
  edge: { id:'A-05', sim:'edge', level:'high', cam:'CAM-01 · 南侧基坑', title:'人员临边作业风险',
    detail:'基坑临边护栏缺失，作业人员距临边危险点 1.4 m，小于 3 m 安全距离，存在高处坠落风险。',
    suggestion:'立即设置临时硬隔离与警戒线，人员撤离至安全区域，安全员复核护栏固定后再恢复作业。' },
  ppe: { id:'A-06', sim:'ppe', level:'high', cam:'CAM-03 · 西侧作业面', title:'未佩戴安全帽 / 未穿反光背心',
    detail:'人员未佩戴安全帽且未穿反光背心，距挖掘机回转中心 4.2 m，进入 6.5 m 回转半径，夜间工况风险升级。',
    suggestion:'立即制止作业并补戴安全帽、穿反光背心；机械先停机，人员撤至警戒线外后复工。' },
  surcharge: { id:'A-07', sim:'surcharge', level:'high', cam:'CAM-01 · 南侧基坑', title:'坑边堆载超限 + 地表沉降异常',
    detail:'坑边堆载 28 kPa、距坑边 1.2 m，同时 DB-04 地表沉降 24.0 mm、速率 +2.6 mm/h 异常，触发融合高风险预警。',
    suggestion:'立即停止坑边堆载并转运材料，加密沉降/位移/轴力监测，必要时卸载或支护加固。' },
  rain: { id:'A-08', sim:'rain', level:'high', cam:'CAM-01 · 南侧基坑', title:'暴雨工况地下水位骤升',
    detail:'暴雨工况下 SW-02 地下水位 1 小时变化 +0.62 m，达到 0.45 m/h 防汛预警线，易诱发渗漏与流砂风险。',
    suggestion:'启动防汛应急预案，撤离坑底人员，检查排水沟、集水井与备用水泵，加密渗漏与水位巡查。' }
};
function prepareScenarioBase(sc){
  state.scenario = sc;
  if(sc === 'cross' || sc === 'edge' || sc === 'surcharge' || sc === 'rain') state.camera = 0;
  if(sc === 'ramp') state.camera = 1;
  if(sc === 'intrusion' || sc === 'sensor' || sc === 'ppe') state.camera = 2;
  // 先把四个测点恢复基线，再按场景写入对应异常
  const ss = state.sensors;
  ss.axial.value = 3420; ss.axial.delta = '+8.2% / 1h'; ss.axial.status = '关注'; ss.axial.tone = 'warn';
  ss.water.value = -5.42; ss.water.delta = '+0.12 m / 1h'; ss.water.status = '正常'; ss.water.tone = 'ok';
  ss.settle.value = 18.6; ss.settle.delta = '+1.4 mm / 24h'; ss.settle.limit = 25; ss.settle.status = '关注'; ss.settle.tone = 'warn';
  ss.anchor.value = 512; ss.anchor.delta = '+2.1% / 24h'; ss.anchor.status = '正常'; ss.anchor.tone = 'ok';
  if(sc === 'sensor'){
    ss.axial.value = 3920; ss.axial.delta = '+11.8% / 1h'; ss.axial.status = '超限'; ss.axial.tone = 'danger';
  }
  if(sc === 'surcharge'){
    ss.settle.value = 24.0; ss.settle.delta = '+2.6 mm / 1h'; ss.settle.limit = 20; ss.settle.status = '超限'; ss.settle.tone = 'danger';
  }
  if(sc === 'rain'){
    ss.water.value = -4.82; ss.water.delta = '+0.62 m / 1h'; ss.water.status = '超限'; ss.water.tone = 'danger';
    ss.settle.value = 21.5; ss.settle.delta = '+2.2 mm / 1h'; ss.settle.limit = 20; ss.settle.status = '超限'; ss.settle.tone = 'danger';
  }
  if(localScenarioAlerts[sc] && !state.alerts.some(x => x.sim === sc)){
    state.alerts.unshift({ ...localScenarioAlerts[sc], time: currentTimeStr(), status:'待确认' });
  }
  state.remoteRisk = null;
}
function triggerScenarioLocal(sc){
  const prevScene = state.scenario;
  if(prevScene === 'sensor' && sc !== 'sensor'){
    const sensorAlert = state.alerts.find(x => x.sim === 'sensor');
    if(sensorAlert && sensorAlert.status !== '已销项') sensorAlert.status = '已销项';
  }
  prepareScenarioBase(sc);
  const a = state.alerts.find(x => x.sim === sc);
  if(a){ a.status = '待确认'; a.time = currentTimeStr(); }
  renderAll();
  toast(scenarioToastLabels[sc] || '场景已更新');
}
function triggerScenario(sc){
  if(!state.apiEnabled){ triggerScenarioLocal(sc); return; }
  prepareScenarioBase(sc);
  renderAll();
  toast('正在提交后端规则引擎…');
  API.runScenario(sc).then(d => {
    applyRemoteDashboard(d);
    toast(scenarioToastLabels[sc] || '场景已更新');
  }).catch(err => {
    console.warn('API scenario failed', err);
    setApiBadge(false, '后端未响应 · 静态演示');
    triggerScenarioLocal(sc);
    toast('后端未响应，已切回本地演示');
  });
}
function resetAll(){
  state.night = false; state.auto = false;
  clearInterval(state.autoTimer); state.autoTimer = null; $('#autoBtn').textContent = '▶ 自动演示'; $('#autoBtn').classList.remove('primary');
  stopTwinTour();
  $('#nightBtn').classList.remove('primary'); $('#nightBtn').setAttribute('aria-pressed', 'false');
  if(state.apiEnabled){
    toast('正在重置后端演示台账…');
    API.reset().then(d => { applyRemoteDashboard(d); toast('已恢复初始演示态势 · 后端台账已重置'); })
      .catch(err => { console.warn('reset failed', err); toast('后端重置失败：' + (err.message || '请重试')); });
    return;
  }
  state.scenario = 'mixed'; state.camera = 2;
  state.alerts.forEach((a,i) => { a.status = i === 0 ? '待确认' : i === 1 ? '已确认' : i === 2 ? '处置中' : '已销项'; });
  state.sensors.axial.value = 3420; state.sensors.axial.delta = '+8.2% / 1h'; state.sensors.axial.status = '关注'; state.sensors.axial.tone = 'warn';
  state.sensors.settle.value = 18.6; state.sensors.settle.delta = '+1.4 mm / 24h'; state.sensors.settle.status = '关注'; state.sensors.settle.tone = 'warn';
  renderAll(); toast('已恢复初始演示态势');
}

/* ================= 监测数据：后端真实时序 ================= */
const SensorsUI = {
  loading: false,
  fmtDelta(item, key = ''){
    const absFirst = key === 'water' || key === 'settle';
    const absText = () => {
      if(item.rate_1h_abs == null || !Number.isFinite(Number(item.rate_1h_abs))) return '';
      const v = Number(item.rate_1h_abs);
      return `${v >= 0 ? '+' : ''}${Math.abs(v) >= 100 ? v.toFixed(0) : v.toFixed(2)} ${item.unit || ''} / 1h`;
    };
    const pctText = () => {
      if(item.rate_1h_pct == null || !Number.isFinite(Number(item.rate_1h_pct))) return '';
      const v = Number(item.rate_1h_pct);
      return `${v >= 0 ? '+' : ''}${v.toFixed(1)}% / 1h`;
    };
    return (absFirst ? (absText() || pctText()) : (pctText() || absText())) || '—';
  },
  fmtValue(value, key){
    const n = Number(value);
    if(!Number.isFinite(n)) return '—';
    return key === 'water' ? n.toFixed(2) : (Math.abs(n) >= 100 ? n.toFixed(0) : n.toFixed(1));
  },
  async load(silent = false){
    if(!state.apiEnabled || this.loading) return;
    this.loading = true;
    try {
      const d = await API.request(API.withProject('/api/sensors/overview?hours=24'));
      const items = Array.isArray(d.items) ? d.items : [];
      if(items.length){
        state.sensorApiItems = items;
        const byId = {};
        items.forEach(it => { byId[it.sensor_id] = it; });
        SENSOR_KEYS.forEach(k => {
          const meta = SENSOR_META[k], it = byId[meta.id];
          const x = state.sensors[k];
          if(!it){
            x.value = '—'; x.delta = '—'; x.status = '未接入'; x.tone = 'ok';
            state.sensorSeriesApi[k] = [];
            return;
          }
          x.value = this.fmtValue(it.value, k);
          x.unit = it.unit || x.unit;
          x.delta = this.fmtDelta(it, k);
          x.status = it.status || '正常';
          x.tone = it.tone || 'ok';
          if(it.threshold != null) x.limit = it.threshold;
          state.sensorSeriesApi[k] = (it.series || []).map(p => Number(p.value));
        });
        const tag = $('#sensorSourceTag');
        if(tag) tag.textContent = `后端 API · ${d.count || items.length} 测点 · 24h`;
      } else {
        state.sensorApiItems = [];
        SENSOR_KEYS.forEach(k => {
          const x = state.sensors[k];
          x.value = '—'; x.delta = '—'; x.status = '未接入'; x.tone = 'ok'; state.sensorSeriesApi[k] = [];
        });
        const tag = $('#sensorSourceTag'); if(tag) tag.textContent = '后端暂无监测读数 · 未接入实时测点';
      }
      renderSensors();
    } catch(e){
      const tag = $('#sensorSourceTag'); if(tag) tag.textContent = '监测时序加载失败 · 本地演示';
      if(!silent) console.warn('sensor overview load failed', e);
    } finally { this.loading = false; }
  }
};


/* ================= 真实摄像头接入面板 ================= */
const LiveCamerasUI = {
  items: [],
  selected: '',
  streamId: '',
  poll: null,
  loading: false,
  ws: null,
  wsCameraId: '',
  init(){
    const on = (id, fn) => { const el = $(id); if(el) el.addEventListener('click', fn); };
    on('#liveCamRefreshBtn', () => this.load());
    on('#liveCamStartBtn', () => this.start());
    on('#liveCamStopBtn', () => this.stop());
    const list = $('#liveCamList');
    if(list) list.addEventListener('click', e => {
      const row = e.target.closest('[data-live-cam]');
      if(row){ this.selected = row.dataset.liveCam; this.render(); }
    });
    const img = $('#liveCamImg');
    if(img) img.addEventListener('error', () => {
      if(!this.streamId) return;
      this.streamId = '';
      img.hidden = true;
      const emp = $('#liveCamEmpty');
      if(emp){ emp.hidden = false; emp.textContent = '实时流连接中断，稍后刷新状态或重新选择摄像头重试。'; }
    });
    window.addEventListener('pit-view', e => {
      if(e.detail === 'cameras'){ this.load(true); this.startPolling(); }
      else { this.stopPolling(); this.closeWS(); }
    });
    window.addEventListener('beforeunload', () => { this.closeWS(); this.stopPolling(); });
    this.render();
  },
  startPolling(){
    this.stopPolling();
    if(!state.apiEnabled) return;
    this.poll = setInterval(() => { if(state.view === 'cameras') this.load(true); }, 3000);
  },
  stopPolling(){ if(this.poll){ clearInterval(this.poll); this.poll = null; } },
  async load(silent){
    if(!state.apiEnabled){ this.items = []; this.render(); return; }
    if(this.loading) return;
    this.loading = true;
    try {
      const d = await API.request('/api/cameras');
      this.items = Array.isArray(d.items) ? d.items : [];
      if(!this.selected){
        const running = this.items.find(c => c.running);
        if(running) this.selected = running.camera_id;
      }
      if(this.selected && !this.items.some(c => c.camera_id === this.selected)) this.selected = '';
      this.render();
      const tag = $('#liveCamTag');
      if(tag) tag.textContent = `后端已连接 · ${this.items.length} 路已登记 · ${d.running || 0} 路运行中`;
    } catch(e){
      if(!silent) toast('摄像头状态加载失败：' + e.message);
      const tag = $('#liveCamTag'); if(tag) tag.textContent = '摄像头状态加载失败';
    } finally { this.loading = false; }
  },
  render(){
    const tag = $('#liveCamTag');
    if(!state.apiEnabled && tag) tag.textContent = '静态演示模式 · 启动完整程序后端后可接入真实摄像头';
    const interactive = !!state.apiEnabled;
    ['#liveCamId','#liveCamName','#liveCamType','#liveCamUri','#liveCamEvery','#liveCamStartBtn','#liveCamStopBtn'].forEach(sel => {
      const el = $(sel); if(el) el.disabled = !interactive;
    });
    const list = $('#liveCamList');
    if(list){
      if(!this.items.length){
        list.innerHTML = `<div class="live-cam-empty">${interactive ? '暂无已登记摄像头，填写上方参数后点击“启动摄像头”。' : '静态演示模式未连接后端；完整程序中可登记并管理 RTSP / 文件 / 本地摄像头。'}</div>`;
      } else {
        list.innerHTML = this.items.map(c => {
          const counts = c.latest_counts || {};
          const running = !!c.running;
          return `<div class="live-cam-item ${c.camera_id === this.selected ? 'on' : ''}" data-live-cam="${esc(c.camera_id)}">
            <div class="live-cam-item-head"><b>${esc(c.name || c.camera_id)}</b><span class="live-cam-dot ${running ? 'on' : ''}">${running ? '运行中' : '已停止'}</span></div>
            <div class="live-cam-meta">${esc(c.camera_id)} · ${esc(c.source_type || '')} · ${esc(String(c.source_uri || '').slice(0, 46))}</div>
            <div class="live-cam-meta">帧数 ${c.frames || 0} · 人员 ${counts.persons || 0} · 机械 ${counts.machinery || 0} · 事件 ${counts.events || 0}${c.last_error ? ' · 错误：' + esc(c.last_error) : ''}</div>
          </div>`;
        }).join('');
      }
    }
    const cur = this.items.find(c => c.camera_id === this.selected);
    const img = $('#liveCamImg'), empty = $('#liveCamEmpty');
    if(img && empty){
      if(cur && cur.running && Number(cur.frames || 0) > 0){
        const token = cur.camera_id + ':' + (cur.started_at || '');
        if(this.streamId !== token){
          this.streamId = token;
          img.src = '/api/cameras/' + encodeURIComponent(cur.camera_id) + '/stream?ts=' + Date.now();
          img.hidden = false;
          empty.hidden = true;
        }
      } else {
        this.streamId = '';
        img.hidden = true;
        img.src = 'data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7';
        empty.hidden = false;
        empty.textContent = cur
          ? (cur.running ? '摄像头已启动，正在加载模型并等待首帧推理结果…' : '该摄像头已停止，点击“启动摄像头”开始推理。')
          : (interactive ? '选择右侧运行中的摄像头查看实时画面，或先启动一路摄像头。' : '静态演示模式需启动完整程序后端并下载 ONNX 模型。');
      }
    }
    this.syncWS(cur);
    this.loadClips(cur ? cur.camera_id : '');
    this.renderCounters(cur);
  },
  renderCounters(cur){
    const counters = $('#liveCamCounters');
    if(!counters) return;
    const counts = cur && cur.latest_counts ? cur.latest_counts : null;
    counters.innerHTML = counts ? [
      ['检测框', counts.detections || 0], ['人员', counts.persons || 0], ['机械', counts.machinery || 0],
      ['车辆', counts.vehicles || 0], ['安全帽', counts.hardhats || 0], ['反光衣', counts.vests || 0],
      ['未戴帽', counts.no_helmet || 0], ['未穿背心', counts.no_vest || 0],
      ['事件', counts.events || 0], ['风险分', counts.risk_score || 0],
    ].map(([k, v]) => `<span>${k} <b>${esc(String(v))}</b></span>`).join('') : '';
  },
  closeWS(){
    if(this.ws){ try { this.ws.close(); } catch(e){} this.ws = null; }
    this.wsCameraId = '';
  },
  syncWS(cur){
    const id = (state.apiEnabled && cur && cur.running) ? cur.camera_id : '';
    if(this.wsCameraId === id) return;
    this.closeWS();
    if(!id || typeof WebSocket === 'undefined') return;
    try {
      const proto = location.protocol === 'https:' ? 'wss:' : 'ws:';
      const ws = new WebSocket(`${proto}//${location.host}/api/cameras/${encodeURIComponent(id)}/counts/ws`);
      this.ws = ws; this.wsCameraId = id;
      ws.onmessage = ev => {
        try {
          const msg = JSON.parse(ev.data);
          if(!msg || !msg.counts || this.selected !== id) return;
          const it = this.items.find(c => c.camera_id === id);
          if(it){ it.latest_counts = msg.counts; this.renderCounters(it); }
        } catch(e){}
      };
      ws.onclose = () => { if(this.ws === ws){ this.ws = null; this.wsCameraId = ''; } };
      ws.onerror = () => {};
    } catch(e){ /* 浏览器不支持 WS 时保留 3 秒轮询 */ }
  },
  async loadClips(cameraId){
    const box = $('#liveCamClips');
    if(!box) return;
    if(!state.apiEnabled || !cameraId){ box.innerHTML = ''; return; }
    try {
      const d = await API.request('/api/cameras/' + encodeURIComponent(cameraId) + '/clips');
      const items = Array.isArray(d.items) ? d.items : [];
      if(this.selected !== cameraId) return;
      box.innerHTML = items.length ? ('最近证据片段：' + items.slice(0, 5).map(it => {
        const url = '/api/cameras/' + encodeURIComponent(cameraId) + '/clips/' + encodeURIComponent(it.clip);
        return `<a href="${url}" target="_blank" rel="noopener">${esc(String(it.event_key || '片段')).slice(0,16)} · ${it.frames || 0}帧</a>`;
      }).join('')) : '';
    } catch(e){ box.innerHTML = ''; }
  },
  async start(){
    if(!state.apiEnabled){ toast('静态演示模式无法启动摄像头，请运行完整程序后端'); return; }
    const cameraId = ($('#liveCamId')?.value || '').trim();
    const name = ($('#liveCamName')?.value || '').trim();
    const sourceType = $('#liveCamType')?.value || 'rtsp';
    const sourceUri = ($('#liveCamUri')?.value || '').trim();
    const sampleEvery = Math.max(1, Math.min(30, Number($('#liveCamEvery')?.value || 1)));
    if(!cameraId || !sourceUri){ toast('请填写 camera_id 与视频源地址'); return; }
    const btn = $('#liveCamStartBtn'); if(btn) btn.disabled = true;
    try {
      const d = await API.request('/api/cameras/start', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({ camera_id: cameraId, name: name || cameraId, source_type: sourceType, source_uri: sourceUri, sample_every: sampleEvery })
      });
      this.selected = cameraId;
      toast(`摄像头 ${cameraId} 已启动`);
      await this.load(true);
      if(d && d.camera && !d.camera.running) await this.load(true);
    } catch(e){
      toast('启动失败：' + e.message);
    } finally { if(btn) btn.disabled = !state.apiEnabled; }
  },
  async stop(){
    if(!this.selected){ toast('请先在右侧列表选择要停止的摄像头'); return; }
    try {
      await API.request('/api/cameras/' + encodeURIComponent(this.selected) + '/stop', { method: 'POST' });
      toast(`摄像头 ${this.selected} 已停止`);
      await this.load(true);
    } catch(e){ toast('停止失败：' + e.message); }
  }
};

/* ================= 完整程序：FastAPI 后端接入层 ================= */
const API = {
  pid(){ return state.activeProject || 'default'; },
  withProject(url, pid){
    const p = pid === undefined ? this.pid() : (pid || 'default');
    if(!p || p === 'default') return url;
    return url + (url.includes('?') ? '&' : '?') + 'project_id=' + encodeURIComponent(p);
  },
  token(){ try { return localStorage.getItem('ps_api_token') || ''; } catch(e){ return ''; } },
  headers(extra){
    const h = { ...(extra || {}) };
    const t = this.token();
    if(t) h['X-API-Key'] = t;
    return h;
  },
  async request(url, opts = {}){
    opts = { ...opts, headers: this.headers(opts.headers) };
    const r = await fetch(url, { cache: 'no-store', ...opts });
    if(!r.ok){
      let detail = '';
      try { const j = await r.json(); detail = typeof j.detail === 'string' ? j.detail : ''; } catch(e){}
      throw new Error('HTTP ' + r.status + (detail ? ' · ' + detail : ''));
    }
    const ct = r.headers.get('content-type') || '';
    if(!ct.includes('application/json')) throw new Error('非 JSON 响应');
    return r.json();
  },
  async init(){
    const hinted = document.querySelector('meta[name="pitsentinel-backend"]')?.content === '1' || new URLSearchParams(location.search).get('api') === '1';
    if(!hinted){ setApiBadge(false); return; }
    try {
      const h = await this.request('/api/health');
      if(!h || h.status !== 'ok' || h.service !== 'pitsentinel') throw new Error('不是基坑哨兵后端');
      try {
        const dm = await this.request('/api/domains');
        if(dm && Array.isArray(dm.items) && dm.items.length) state.domains = dm.items;
      } catch(e){ /* 旧后端无 domains 接口时保留内置列表 */ }
      renderDomainBar();
      let d = await this.request(this.withProject('/api/dashboard'));
      if((!d.alerts || !d.alerts.length) && !d.latest){
        try { d = await this.request('/api/demo/seed', { method:'POST' }); } catch(e){ /* 保留空台账 */ }
      }
      setApiBadge(true);
      applyRemoteDashboard(d);
      SensorsUI.load(true);
      if(typeof BIMUI !== 'undefined') BIMUI.load(true);
      if(typeof WOUI !== 'undefined') WOUI.load(true);
      if(typeof PROJECTUI !== 'undefined') PROJECTUI.load(true);
      if(typeof LiveCamerasUI !== 'undefined') LiveCamerasUI.load(true);
      this.connectEvents();
    } catch(e){
      setApiBadge(false);
    }
  },
  connectEvents(){
    if (typeof EventSource === 'undefined') return;
    if (this._es) { try { this._es.close(); } catch(e){} this._es = null; }
    try {
      let esUrl = this.withProject('/api/events');
      const tk = this.token();
      if(tk) esUrl += (esUrl.includes('?') ? '&' : '?') + 'api_key=' + encodeURIComponent(tk);
      const es = new EventSource(esUrl);
      this._es = es;
      es.addEventListener('dashboard', ev => {
        try {
          const d = JSON.parse(ev.data);
          if (d && d.connected) applyRemoteDashboard(d);
        } catch (err) { console.warn('SSE parse failed', err); }
      });
    } catch (e) { console.warn('SSE unavailable, keep manual refresh', e); }
  },
  async runScenario(sc){
    await this.request(this.withProject('/api/demo/run/' + encodeURIComponent(sc)), { method:'POST' });
    return this.request(this.withProject('/api/dashboard'));
  },
  async transition(id, action){
    await this.request('/api/alerts/' + encodeURIComponent(id) + '/transition', {
      method:'POST', headers:{ 'Content-Type':'application/json' }, body: JSON.stringify({ action })
    });
    return this.request(this.withProject('/api/dashboard'));
  },
  async reset(){
    return this.request(this.withProject('/api/demo/reset'), { method:'POST' });
  },
  async domainDemo(id){
    return this.request('/api/domains/' + encodeURIComponent(id) + '/demo', { method:'POST' });
  }
};
const ProjectSelect = {
  render(projects, active){
    const sel = $('#projectSelect'); if(!sel) return;
    const list = Array.isArray(projects) ? projects : [];
    if(!list.length){ sel.hidden = true; return; }
    sel.hidden = !state.apiEnabled;
    const cur = active || state.activeProject || 'default';
    sel.innerHTML = list.map(p => `<option value="${esc(p.id)}">${esc(p.name || p.id)}</option>`).join('');
    sel.value = list.some(p => p.id === cur) ? cur : 'default';
    sel.title = '切换当前项目：监测/告警/工单/报表按项目过滤';
  },
  async switchTo(pid){
    if(!state.apiEnabled || !pid) return;
    state.activeProject = pid;
    const sel = $('#projectSelect'); if(sel) sel.value = pid;
    try {
      const d = await API.request(API.withProject('/api/dashboard', pid));
      applyRemoteDashboard(d);
      SensorsUI.load(true);
      if(typeof BIMUI !== 'undefined') BIMUI.load(true);
      if(typeof WOUI !== 'undefined') WOUI.load(true);
      if(typeof SystemUI !== 'undefined' && state.view === 'system') SystemUI.load();
      API.connectEvents();
      const p = (state.projects || []).find(x => x.id === pid);
      toast('已切换项目：' + (p ? p.name : pid));
    } catch(e){ toast('项目切换失败：' + (e.message || '请重试')); }
  }
};
function setApiBadge(on, label){
  state.apiEnabled = !!on;
  const el = $('#apiStatus');
  if(el){
    el.textContent = on ? '后端已连接 · SQLite' : (label || '静态演示模式');
    el.className = 'tag ' + (on ? 'green' : '');
    el.title = on ? 'FastAPI 后端已连接：规则引擎实时计算，告警写入 SQLite 台账' : '未检测到后端服务，当前使用前端模拟数据';
  }
  const note = $('#sideNoteText');
  if(note) note.textContent = on
    ? '已连接 FastAPI 后端：规则引擎实时计算，告警写入 SQLite 台账；三维现场、监测与告警闭环同步联动。'
    : '交互原型，使用模拟视频场景与合成监测数据，用于赛题 06 方案演示。所有数值均为演示数据。';
  if(typeof AgentUI !== 'undefined') AgentUI.refreshStatus();
}
function mapBackendAlert(a){
  const ruleToSim = { intrusion:'intrusion', cross:'cross', ramp:'ramp', sensor:'sensor', edge:'edge', ppe:'ppe', surcharge:'surcharge', rain:'rain' };
  const camMap = { 'CAM-01':'CAM-01 · 南侧基坑', 'CAM-02':'CAM-02 · 东侧坡道', 'CAM-03':'CAM-03 · 西侧作业面' };
  const statusMap = { pending:'待确认', confirmed:'已确认', in_progress:'处置中', closed:'已销项' };
  const ts = Number(a.created_at || a.updated_at || 0);
  let time = '--:--:--';
  if(ts){ const d = new Date(ts * 1000); time = d.toLocaleTimeString('zh-CN', { hour12:false }); }
  const domain = a.domain || 'deep_pit';
  const domainName = (state.domains.find(d => d.id === domain) || {}).name || (domain === 'deep_pit' ? '深基坑工程' : domain);
  return {
    id: a.id, sim: ruleToSim[a.rule] || 'cross', time, domain, domainName,
    level: a.severity || 'medium', cam: camMap[a.camera_id] || a.camera_id || '现场',
    title: a.title, status: a.status_label || statusMap[a.status] || '待确认',
    rule: a.rule, cameraId: a.camera_id, evidence: a.evidence || {}, createdAt: a.created_at,
    detail: a.detail, suggestion: a.suggestion, confidence: typeof a.confidence === 'number' ? a.confidence : undefined
  };
}
function deriveScenarioFromLatest(latest){
  if(latest && latest.scenario && riskMap[latest.scenario]) return latest.scenario;
  const rules = new Set(((latest && latest.events) || []).map(e => e.rule));
  if(rules.has('edge')) return 'edge';
  if(rules.has('ppe')) return 'ppe';
  if(rules.has('surcharge')) return 'surcharge';
  if(rules.has('rain')) return 'rain';
  if(rules.has('sensor')) return 'sensor';
  if(rules.has('intrusion')) return 'intrusion';
  if(rules.has('ramp')) return 'ramp';
  if(rules.has('cross')) return 'cross';
  return null;
}
function applyRemoteDashboard(d){
  if(!d || !d.connected) return;
  if(Array.isArray(d.projects)) state.projects = d.projects;
  if(d.active_project) state.activeProject = d.active_project;
  if(typeof ProjectSelect !== 'undefined') ProjectSelect.render(state.projects, state.activeProject);
  state.forecast = d.forecast || null;
  if(Array.isArray(d.alerts)) state.alerts = d.alerts.map(mapBackendAlert);
  const latest = d.latest || null;
  if(latest){
    const sc = deriveScenarioFromLatest(latest);
    if(sc){
      state.scenario = sc;
      state.camera = (sc === 'cross' || sc === 'edge' || sc === 'surcharge' || sc === 'rain') ? 0
        : sc === 'ramp' ? 1 : (sc === 'intrusion' || sc === 'sensor' || sc === 'ppe') ? 2 : state.camera;
    }
    const latestEvents = latest.events || [];
    const topEvent = latestEvents.find(e => e.rule === sc) || latestEvents[0];
    state.remoteRisk = {
      score: Number(latest.risk_score ?? 0),
      label: latest.risk_level || '低风险',
      headline: topEvent && topEvent.title ? topEvent.title : undefined
    };
  } else {
    state.remoteRisk = null;
    if(state.apiEnabled && !state.alerts.some(a => a.status !== '已销项')) state.scenario = 'mixed';
    const active = state.alerts.find(a => a.status !== '已销项');
    if(active && active.sim) state.scenario = active.sim;
  }
  renderAll();
  if(state.apiEnabled && typeof SensorsUI !== 'undefined') SensorsUI.load(true);
}

$('#projectSelect')?.addEventListener('change', e => ProjectSelect.switchTo(e.target.value));
$('#nightBtn').addEventListener('click', () => { state.night = !state.night; $('#nightBtn').classList.toggle('primary', state.night); $('#nightBtn').setAttribute('aria-pressed', String(state.night)); renderAll(); toast(state.night ? '已切换：夜间工况与夜间 HDRI 环境' : '已恢复：日间工况'); });
$('#resetBtn').addEventListener('click', resetAll);
$('#exportAlertsBtn').addEventListener('click', async () => {
  const d = new Date();
  const p = n => String(n).padStart(2, '0');
  const stamp = `${d.getFullYear()}${p(d.getMonth()+1)}${p(d.getDate())}_${p(d.getHours())}${p(d.getMinutes())}`;
  if(state.apiEnabled){
    try {
      const qs = new URLSearchParams();
      const stMap = { '待确认':'pending', '已确认':'confirmed', '处置中':'in_progress', '已销项':'closed' };
      if(state.alertStatus && stMap[state.alertStatus]) qs.set('status', stMap[state.alertStatus]);
      if(state.alertDomain) qs.set('domain', state.alertDomain);
      if(state.activeProject && state.activeProject !== 'default') qs.set('project_id', state.activeProject);
      const url = '/api/alerts/export.csv' + (qs.toString() ? '?' + qs.toString() : '');
      const r = await fetch(url, { headers: API.headers() });
      if(!r.ok) throw new Error('HTTP ' + r.status);
      const blob = await r.blob();
      const a = document.createElement('a');
      a.href = URL.createObjectURL(blob);
      a.download = `基坑哨兵_告警台账_${stamp}.csv`;
      document.body.appendChild(a); a.click(); a.remove();
      setTimeout(() => URL.revokeObjectURL(a.href), 1000);
      toast('后端告警台账 CSV 已导出');
    } catch(e){ toast('告警导出失败：' + (e.message || '请重试')); }
    return;
  }
  const payload = {
    project: '基坑哨兵——深基坑施工现场安全智能检测系统',
    scenario: state.scenario,
    riskScore: currentRiskInfo().score,
    riskLevel: currentRiskInfo().label,
    exportedAt: d.toISOString(),
    alerts: state.alerts
  };
  const blob = new Blob([JSON.stringify(payload, null, 2)], {type: 'application/json'});
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = `基坑哨兵_告警台账_${stamp}.json`;
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  toast('当前告警台账已导出');
});
$('#reportBtn')?.addEventListener('click', async () => {
  if(!state.apiEnabled){ toast('连接 FastAPI 后端后可导出真实监测周报'); return; }
  try {
    const r = await fetch(API.withProject('/api/reports/periodic?days=7&format=markdown'), { headers: API.headers() });
    if(!r.ok) throw new Error('HTTP ' + r.status);
    const txt = await r.text();
    const d = new Date(); const p = n => String(n).padStart(2, '0');
    const stamp = `${d.getFullYear()}${p(d.getMonth()+1)}${p(d.getDate())}`;
    const blob = new Blob([txt], {type: 'text/markdown;charset=utf-8'});
    const a = document.createElement('a'); a.href = URL.createObjectURL(blob); a.download = `基坑哨兵_监测周报_${stamp}.md`;
    document.body.appendChild(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(a.href), 1000);
    toast('监测周报已导出（Markdown）');
  } catch(e){ toast('周报导出失败：' + (e.message || '请重试')); }
});
$('#sensorTriggerBtn').addEventListener('click', () => triggerScenario('sensor'));
$('#autoBtn').addEventListener('click', () => {
  state.auto = !state.auto;
  const btn = $('#autoBtn');
  if(state.auto){
    stopTwinTour();
    btn.textContent = '■ 停止自动演示'; btn.classList.add('primary');
    const seq = ['cross','intrusion','ramp','sensor','edge','ppe','surcharge','rain']; let idx = 0;
    triggerScenario(seq[idx]);
    state.autoTimer = setInterval(() => { idx = (idx + 1) % seq.length; triggerScenario(seq[idx]); }, 5600);
  } else {
    btn.textContent = '▶ 自动演示'; btn.classList.remove('primary');
    clearInterval(state.autoTimer); state.autoTimer = null;
  }
});

/* ===== 三维现场自动巡检 ===== */
const twinTourSeq = [
  { scenario: 'cross', preset: 'overview', pick: 'truck', step: '机械交叉' },
  { scenario: 'intrusion', preset: 'excavator', pick: 'worker', step: '人员进入半径' },
  { scenario: 'ramp', preset: 'ramp', pick: 'truck', step: '坡道异常' },
  { scenario: 'sensor', preset: 'wall', pick: 'sensor', step: '监测异常' },
  { scenario: 'edge', preset: 'overview', pick: 'worker', step: '临边防护' },
  { scenario: 'ppe', preset: 'excavator', pick: 'worker', step: '个人防护' },
  { scenario: 'surcharge', preset: 'overview', pick: 'truck', step: '坑边堆载' },
  { scenario: 'rain', preset: 'wall', pick: 'sensor', step: '暴雨水位' }
];
let twinTourIdx = 0;
function stopTwinTour(){
  if(state.twinTourTimer){ clearInterval(state.twinTourTimer); state.twinTourTimer = null; }
  state.twinTour = false;
  const btn = $('#twinTourBtn');
  if(btn){ btn.textContent = '▶ 自动巡检'; btn.classList.remove('primary'); btn.setAttribute('aria-pressed', 'false'); }
}
function twinTourStep(){
  const step = twinTourSeq[twinTourIdx % twinTourSeq.length];
  triggerScenario(step.scenario);
  const preset = document.querySelector(`.twin-preset[data-twin-view="${step.preset}"]`);
  if(preset) preset.click();
  window.dispatchEvent(new CustomEvent('pit-twin-select', { detail: { key: step.pick } }));
  const btn = $('#twinTourBtn');
  if(btn) btn.textContent = `■ 停止巡检 · ${twinTourIdx % twinTourSeq.length + 1}/${twinTourSeq.length}`;
  twinTourIdx = (twinTourIdx + 1) % twinTourSeq.length;
}
$('#twinTourBtn').addEventListener('click', () => {
  if(state.twinTour){ stopTwinTour(); return; }
  if(state.auto){
    state.auto = false; clearInterval(state.autoTimer); state.autoTimer = null;
    $('#autoBtn').textContent = '▶ 自动演示'; $('#autoBtn').classList.remove('primary');
  }
  state.twinTour = true; twinTourIdx = 0;
  const btn = $('#twinTourBtn'); btn.classList.add('primary'); btn.setAttribute('aria-pressed', 'true');
  twinTourStep();
  state.twinTourTimer = setInterval(twinTourStep, 5200);
});
window.addEventListener('pit-view', e => { if(e.detail !== 'twin' && state.twinTour) stopTwinTour(); });
$$('#view-twin .trigger').forEach(b => b.addEventListener('click', () => { if(state.twinTour) stopTwinTour(); }));

/* ================= 时钟 ================= */
function tickClock(){
  const d = new Date();
  const p = n => String(n).padStart(2,'0');
  const s = `${d.getFullYear()}-${p(d.getMonth()+1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`;
  $('#clock').textContent = s;
  const hud = $('#timeHud'); if(hud) hud.textContent = `${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`;
}
setInterval(tickClock, 1000); tickClock();

/* ================= Canvas 通用绘图 ================= */
function rr(ctx,x,y,w,h,r){
  const rad = Math.min(r, w/2, h/2);
  ctx.beginPath(); ctx.moveTo(x+rad,y); ctx.arcTo(x+w,y,x+w,y+h,rad); ctx.arcTo(x+w,y+h,x,y+h,rad); ctx.arcTo(x,y+h,x,y,rad); ctx.arcTo(x,y,x+w,y,rad); ctx.closePath();
}
function drawLabel(ctx,text,x,y,bg='#142126',fg='#fff',size=15){
  ctx.save(); ctx.font = `600 ${size}px "IBM Plex Mono", monospace`;
  const w = ctx.measureText(text).width + 16;
  ctx.fillStyle = bg; rr(ctx,x,y- size - 6,w,size+10,6); ctx.fill();
  ctx.fillStyle = fg; ctx.fillText(text,x+8,y-5); ctx.restore();
}
function drawDetection(ctx,x,y,w,h,label,conf,color='#ff922b'){
  ctx.save();
  ctx.strokeStyle = color; ctx.lineWidth = 2.5; ctx.setLineDash([10,7]); ctx.strokeRect(x,y,w,h);
  ctx.setLineDash([]);
  // corner accents
  const len=18; ctx.lineWidth=4; ctx.strokeStyle=color;
  [[x,y,1,1],[x+w,y,-1,1],[x,y+h,1,-1],[x+w,y+h,-1,-1]].forEach(([px,py,sx,sy])=>{ ctx.beginPath(); ctx.moveTo(px+sx*len,py); ctx.lineTo(px,py); ctx.lineTo(px,py+sy*len); ctx.stroke(); });
  const text = `${label}  ${conf.toFixed(2)}`;
  ctx.font = '600 15px "IBM Plex Mono", monospace';
  const tw = ctx.measureText(text).width + 16;
  ctx.fillStyle = color; rr(ctx,x,y-30,tw,26,5); ctx.fill();
  ctx.fillStyle = '#071012'; ctx.fillText(text,x+8,y-11);
  ctx.restore();
}
function drawSky(ctx,cam,night){
  if(night){
    const g = ctx.createLinearGradient(0,0,0,330); g.addColorStop(0,'#0a161e'); g.addColorStop(1,'#1b2d31');
    ctx.fillStyle=g; ctx.fillRect(0,0,960,540);
  } else {
    const g = ctx.createLinearGradient(0,0,0,330); g.addColorStop(0,'#cfe0df'); g.addColorStop(.62,'#f2eee2'); g.addColorStop(1,'#e3d4bd');
    ctx.fillStyle=g; ctx.fillRect(0,0,960,540);
  }
}
function drawSkyline(ctx,night,baseY){
  ctx.save(); ctx.fillStyle = night ? 'rgba(8,20,25,.85)' : 'rgba(131,154,150,.32)';
  const boxes = [[40,60,70],[120,38,90],[230,55,62],[410,34,110],[545,52,60],[630,44,84],[730,25,72],[830,58,86]];
  boxes.forEach(([x,h,w])=>{ ctx.fillRect(x, baseY-h, w, h); });
  ctx.restore();
}
function drawFence(ctx,y,x1=0,x2=960){
  ctx.save();
  ctx.strokeStyle='#697b7a'; ctx.lineWidth=3; ctx.beginPath(); ctx.moveTo(x1,y); ctx.lineTo(x2,y); ctx.stroke();
  for(let x=x1; x<x2; x+=44){ ctx.fillStyle = (Math.floor(x/44)%2===0) ? '#d9480f' : '#f8f4ec'; ctx.fillRect(x,y-15,20,15); ctx.fillStyle = '#5c6d6b'; ctx.fillRect(x+20,y-15,20,15); }
  ctx.restore();
}
function drawExcavator(ctx,x,y,s=1,boom=0,palette='#e8a317'){
  ctx.save(); ctx.translate(x,y); ctx.scale(s,s);
  // shadow
  ctx.fillStyle='rgba(0,0,0,.18)'; ctx.beginPath(); ctx.ellipse(0,17,95,16,0,0,Math.PI*2); ctx.fill();
  // tracks
  ctx.fillStyle='#25353a'; rr(ctx,-76,-15,152,31,15); ctx.fill();
  ctx.fillStyle='#587174'; for(let i=-58;i<=58;i+=29){ ctx.beginPath(); ctx.arc(i,1,7,0,Math.PI*2); ctx.fill(); }
  // body
  ctx.fillStyle=palette; rr(ctx,-52,-73,104,60,11); ctx.fill();
  ctx.fillStyle='rgba(255,255,255,.16)'; rr(ctx,-44,-66,88,10,5); ctx.fill();
  // cab
  ctx.fillStyle='#1d343b'; rr(ctx,-23,-67,57,38,7); ctx.fill();
  ctx.fillStyle='#68a7b3'; rr(ctx,-16,-60,41,23,4); ctx.fill();
  // boom
  ctx.save(); ctx.translate(24,-59); ctx.rotate(boom);
  ctx.strokeStyle='#d8950c'; ctx.lineWidth=16; ctx.lineCap='round'; ctx.beginPath(); ctx.moveTo(0,0); ctx.lineTo(74,-58); ctx.stroke();
  ctx.strokeStyle='#ebb338'; ctx.lineWidth=7; ctx.beginPath(); ctx.moveTo(4,-2); ctx.lineTo(70,-55); ctx.stroke();
  // arm
  ctx.strokeStyle='#d8950c'; ctx.lineWidth=12; ctx.beginPath(); ctx.moveTo(74,-58); ctx.lineTo(112,-6); ctx.stroke();
  ctx.strokeStyle='#2d4146'; ctx.lineWidth=10; ctx.beginPath(); ctx.moveTo(112,-6); ctx.lineTo(130,12); ctx.stroke();
  ctx.fillStyle='#2d4146'; ctx.beginPath(); ctx.moveTo(124,8); ctx.lineTo(146,12); ctx.lineTo(138,27); ctx.lineTo(119,18); ctx.closePath(); ctx.fill();
  ctx.restore();
  ctx.restore();
}
function drawTruck(ctx,x,y,s=1,tilt=0,night=false){
  ctx.save(); ctx.translate(x,y); ctx.rotate(tilt); ctx.scale(s,s);
  ctx.fillStyle='rgba(0,0,0,.2)'; ctx.beginPath(); ctx.ellipse(0,20,112,16,0,0,Math.PI*2); ctx.fill();
  // wheels
  ctx.fillStyle='#202f34'; [-68,-22,56,88].forEach(wx=>{ ctx.beginPath(); ctx.arc(wx,10,15,0,Math.PI*2); ctx.fill(); ctx.fillStyle='#6d8588'; ctx.beginPath(); ctx.arc(wx,10,6,0,Math.PI*2); ctx.fill(); ctx.fillStyle='#202f34'; });
  // cargo bed
  ctx.fillStyle= night ? '#40585d' : '#3f6b7d'; rr(ctx,-92,-58,137,58,5); ctx.fill();
  ctx.fillStyle= night ? 'rgba(227,205,164,.7)' : '#c9ad84'; ctx.beginPath(); ctx.moveTo(-86,-58); ctx.lineTo(-35,-82); ctx.lineTo(38,-70); ctx.lineTo(45,-58); ctx.closePath(); ctx.fill();
  // cab
  ctx.fillStyle= night ? '#7c9a9e' : '#e0a526'; rr(ctx,49,-72,56,72,10); ctx.fill();
  ctx.fillStyle='#1a3037'; rr(ctx,62,-61,32,30,5); ctx.fill();
  ctx.fillStyle='#d7e4e5'; rr(ctx,58,10,48,8,4); ctx.fill();
  // warning light
  ctx.fillStyle='#ffd43b'; ctx.beginPath(); ctx.arc(76,-76,5,0,Math.PI*2); ctx.fill();
  ctx.restore();
}
function drawWorker(ctx,x,y,s=1,night=false){
  ctx.save(); ctx.translate(x,y); ctx.scale(s,s);
  ctx.fillStyle='rgba(0,0,0,.18)'; ctx.beginPath(); ctx.ellipse(0,22,14,5,0,0,Math.PI*2); ctx.fill();
  ctx.strokeStyle='#273b40'; ctx.lineWidth=5; ctx.beginPath(); ctx.moveTo(-4,7); ctx.lineTo(-8,22); ctx.moveTo(4,7); ctx.lineTo(9,22); ctx.stroke();
  ctx.fillStyle=night?'#9fb7b6':'#f0a020'; rr(ctx,-10,-22,20,32,6); ctx.fill();
  ctx.fillStyle='#f4efe2'; ctx.beginPath(); ctx.arc(0,-30,9,0,Math.PI*2); ctx.fill();
  ctx.fillStyle='#d9480f'; ctx.beginPath(); ctx.arc(0,-34,10,Math.PI,Math.PI*2); ctx.fill(); ctx.fillRect(-10,-35,20,4);
  ctx.strokeStyle='#283e43'; ctx.lineWidth=4; ctx.lineCap='round'; ctx.beginPath(); ctx.moveTo(-8,-15); ctx.lineTo(-16,-5); ctx.moveTo(8,-15); ctx.lineTo(16,-7); ctx.stroke();
  ctx.restore();
}
function drawNightOverlay(ctx){
  ctx.save(); ctx.fillStyle='rgba(5,14,19,.25)'; ctx.fillRect(0,0,960,540);
  // subtle vignette
  const g=ctx.createRadialGradient(480,290,80,480,290,580); g.addColorStop(0,'rgba(0,0,0,0)'); g.addColorStop(1,'rgba(0,0,0,.35)'); ctx.fillStyle=g; ctx.fillRect(0,0,960,540);
  ctx.restore();
}

/* ================= 三路场景 ================= */
function drawCam0(ctx,t,night){
  drawSky(ctx,0,night); drawSkyline(ctx,night,300);
  // ground
  ctx.fillStyle=night?'#1d2a2c':'#d8c8ad'; ctx.fillRect(0,300,960,240);
  // pit
  ctx.beginPath(); ctx.moveTo(120,318); ctx.lineTo(840,318); ctx.lineTo(760,540); ctx.lineTo(185,540); ctx.closePath(); ctx.fillStyle=night?'#101b1e':'#2c3c40'; ctx.fill();
  ctx.strokeStyle=night?'#36595c':'#6f8987'; ctx.lineWidth=3; ctx.stroke();
  // excavation strata
  ctx.strokeStyle=night?'rgba(106,139,134,.25)':'rgba(102,85,62,.22)'; ctx.lineWidth=2; for(let i=0;i<4;i++){ ctx.beginPath(); ctx.moveTo(180+i*25,360+i*42); ctx.lineTo(780-i*18,360+i*42); ctx.stroke(); }
  drawFence(ctx,302,60,900);
  // equipment positions
  const cross = state.scenario === 'cross';
  const exX = cross ? 405 + Math.sin(t*.5)*8 : 340 + Math.sin(t*.35)*16;
  const trX = cross ? 610 - Math.sin(t*.45)*10 : 670 + Math.sin(t*.28)*24;
  // risk circle
  ctx.save(); ctx.strokeStyle= cross ? 'rgba(201,42,42,.7)' : 'rgba(255,146,43,.42)'; ctx.lineWidth=2; ctx.setLineDash([12,10]); ctx.beginPath(); ctx.ellipse(exX, 370, 185, 96, 0, 0, Math.PI*2); ctx.stroke(); ctx.restore();
  drawExcavator(ctx,exX,377,0.92,Math.sin(t*2.0)*0.09, night?'#a48a37':'#e8a317');
  drawTruck(ctx,trX,398,0.86,0,night);
  // distance line
  ctx.save(); ctx.strokeStyle= cross ? '#ff6b6b' : '#74c0fc'; ctx.lineWidth=2; ctx.setLineDash([6,6]); ctx.beginPath(); ctx.moveTo(exX+72,388); ctx.lineTo(trX-88,388); ctx.stroke(); ctx.restore();
  drawDetection(ctx,exX-104,250,244,176,'挖掘机',0.96,'#ff922b');
  drawDetection(ctx,trX-100,286,214,144,'渣土车',0.94,'#4dabf7');
  drawLabel(ctx, cross ? '间距 3.2m · 低于 5m' : '间距 7.8m', 490, 452, cross?'#c92a2a':'#1c7ed6', '#fff', 17);
  if(cross) drawLabel(ctx,'! 机械交叉碰撞风险', 300, 90, '#c92a2a', '#fff', 19);
  if(night) drawNightOverlay(ctx);
}
function drawCam1(ctx,t,night){
  drawSky(ctx,1,night); drawSkyline(ctx,night,290);
  ctx.fillStyle=night?'#1a282b':'#d6c6aa'; ctx.fillRect(0,290,960,250);
  // ramp
  ctx.beginPath(); ctx.moveTo(70,470); ctx.lineTo(640,260); ctx.lineTo(835,260); ctx.lineTo(240,500); ctx.closePath(); ctx.fillStyle=night?'#26383d':'#586d70'; ctx.fill();
  ctx.strokeStyle='#e8b04a'; ctx.lineWidth=4; ctx.setLineDash([28,24]); ctx.beginPath(); ctx.moveTo(154,465); ctx.lineTo(735,288); ctx.stroke(); ctx.setLineDash([]);
  // guardrails
  ctx.strokeStyle='#d4a43e'; ctx.lineWidth=4; ctx.beginPath(); ctx.moveTo(70,470); ctx.lineTo(640,260); ctx.stroke();
  // incline text
  drawLabel(ctx,'坡比 1:1.25  ·  坡度 38.7°', 560, 122, night?'#3f5f64':'#fff4df', night?'#eaf6f4':'#523b27', 17);
  // truck along ramp
  const p = (Math.sin(t*.55)+1)/2; // 0..1
  const ramp = state.scenario === 'ramp';
  const tx = ramp ? 380 + Math.sin(t*1.4)*24 : 245 + p*420;
  const ty = ramp ? 375 + Math.cos(t*1.4)*5 : 453 - p*168;
  const tilt = ramp ? 0.05 + Math.sin(t*2)*0.035 : 0;
  drawTruck(ctx, tx, ty, 0.72, tilt, night);
  drawDetection(ctx, tx-90, ty-118, 214, 150, '坡道车辆', 0.93, ramp ? '#c92a2a' : '#4dabf7');
  // labels
  drawLabel(ctx, ramp ? '速度 18 km/h · 横向偏移 0.42m' : '速度 12 km/h · 状态稳定', 520, 455, ramp?'#c92a2a':'#1c7ed6', '#fff', 17);
  // slope angle marker
  ctx.save(); ctx.strokeStyle='rgba(255,255,255,.55)'; ctx.lineWidth=2; ctx.beginPath(); ctx.arc(100,470,55,-0.55,0,false); ctx.stroke(); ctx.restore();
  if(ramp) drawLabel(ctx,'! 车辆倾覆风险', 330, 90, '#c92a2a','#fff',19);
  if(night) drawNightOverlay(ctx);
}
function drawCam2(ctx,t,night){
  drawSky(ctx,2,true);
  // night light pools
  ctx.fillStyle='#122126'; ctx.fillRect(0,300,960,240);
  const g=ctx.createRadialGradient(190,130,10,190,130,330); g.addColorStop(0,'rgba(255,238,190,.27)'); g.addColorStop(1,'rgba(255,238,190,0)'); ctx.fillStyle=g; ctx.fillRect(0,0,960,420);
  const g2=ctx.createRadialGradient(780,80,10,780,80,310); g2.addColorStop(0,'rgba(255,238,190,.18)'); g2.addColorStop(1,'rgba(255,238,190,0)'); ctx.fillStyle=g2; ctx.fillRect(0,0,960,420);
  drawSkyline(ctx,true,310);
  // pit edge and ground
  ctx.fillStyle='#192a2e'; ctx.fillRect(0,310,960,230);
  ctx.beginPath(); ctx.moveTo(60,330); ctx.lineTo(920,330); ctx.lineTo(830,540); ctx.lineTo(130,540); ctx.closePath(); ctx.fillStyle='#0d181c'; ctx.fill();
  ctx.strokeStyle='#426267'; ctx.lineWidth=3; ctx.stroke();
  // fence
  ctx.save(); ctx.globalAlpha=.7; drawFence(ctx,314,0,960); ctx.restore();
  // excavator + swing circle
  const exX = 540, exY = 390;
  ctx.save(); ctx.strokeStyle = state.scenario==='intrusion' ? 'rgba(255,107,107,.85)' : 'rgba(255,193,7,.55)'; ctx.lineWidth=3; ctx.setLineDash([14,11]); ctx.beginPath(); ctx.ellipse(exX, exY-12, 180, 98, 0, 0, Math.PI*2); ctx.stroke(); ctx.restore();
  drawExcavator(ctx, exX, exY, 1.0, Math.sin(t*1.6)*0.2, '#b59334');
  // worker path: if intrusion, worker is near ex; otherwise walking far
  const intrude = state.scenario === 'intrusion';
  const wx = intrude ? 445 + Math.sin(t*1.1)*8 : 250 + Math.sin(t*.32)*54;
  const wy = intrude ? 418 : 405 + Math.cos(t*.4)*4;
  drawWorker(ctx, wx, wy, 1.2, true);
  drawDetection(ctx, exX-112, 245, 280, 200, '挖掘机', 0.95, '#ffb04a');
  drawDetection(ctx, wx-34, wy-75, 74, 102, '人员', 0.92, intrude ? '#ff6b6b' : '#4dabf7');
  drawLabel(ctx, '回转警戒半径 6.5m', 635, 470, '#b45309', '#fff', 17);
  if(intrude) drawLabel(ctx,'! 人员进入机械旋转半径', 300, 92, '#c92a2a', '#fff', 20);
  // low-light chips
  drawLabel(ctx,'低照度增强 ON', 720, 72, 'rgba(43,138,62,.92)', '#fff', 14);
  // grain
  ctx.save(); for(let i=0;i<320;i++){ const x=(i*173+((t*37)%960))%960, y=(i*97+((t*13)%540))%540; ctx.fillStyle='rgba(255,255,255,'+(0.015+(i%5)*0.006)+')'; ctx.fillRect(x,y,1.2,1.2); } ctx.restore();
  drawNightOverlay(ctx);
}
function drawImageCover(ctx, img, x, y, w, h){
  if(!img || !img.complete || !img.naturalWidth || !img.naturalHeight) return false;
  const iw = img.naturalWidth, ih = img.naturalHeight;
  const scale = Math.max(w / iw, h / ih);
  const dw = iw * scale, dh = ih * scale;
  ctx.drawImage(img, x + (w - dw) / 2, y + (h - dh) / 2, dw, dh);
  return true;
}
function drawRainOverlay(ctx, t, heavy = true){
  ctx.save();
  const g = ctx.createLinearGradient(0, 0, 0, 540);
  g.addColorStop(0, 'rgba(16,38,50,.34)'); g.addColorStop(.55, 'rgba(26,52,64,.16)'); g.addColorStop(1, 'rgba(14,30,40,.40)');
  ctx.fillStyle = g; ctx.fillRect(0, 0, 960, 540);
  ctx.strokeStyle = 'rgba(190,224,240,.48)'; ctx.lineWidth = 1.4; ctx.lineCap = 'round';
  const n = heavy ? 120 : 60;
  for(let i = 0; i < n; i++){
    const seed = i * 12.9898;
    const x = ((i * 83.7 + t * 150) % 1040) - 40;
    const y = ((i * 47.3 + t * 640) % 620) - 30;
    const len = 14 + (i % 5) * 4;
    ctx.globalAlpha = 0.28 + (i % 4) * 0.12;
    ctx.beginPath(); ctx.moveTo(x, y); ctx.lineTo(x - len * 0.34, y + len); ctx.stroke();
  }
  ctx.globalAlpha = 1;
  // 地面径流高光
  ctx.strokeStyle = 'rgba(170,215,235,.35)'; ctx.lineWidth = 2;
  for(let i = 0; i < 9; i++){
    const y = 430 + i * 11; const off = Math.sin(t * 2.2 + i) * 22;
    ctx.beginPath(); ctx.moveTo(40 + off, y); ctx.lineTo(210 + off, y); ctx.stroke();
    ctx.beginPath(); ctx.moveTo(660 - off, y - 6); ctx.lineTo(910 - off, y - 6); ctx.stroke();
  }
  ctx.restore();
}
function drawCamPhoto(ctx, cam, t, night){
  const ids = ['asset-cam01','asset-cam02','asset-cam03'];
  const img = document.getElementById(ids[cam]);
  if(!drawImageCover(ctx, img, 0, 0, 960, 540)) return false;
  const dark = night || cam === 2;
  // 轻微推近，模拟固定监控的帧间呼吸感
  ctx.save(); ctx.translate(480, 270); const z = 1.018 + Math.sin(t * 0.22 + cam) * 0.004; ctx.scale(z, z); ctx.translate(-480, -270);
  drawImageCover(ctx, img, 0, 0, 960, 540);
  const g = ctx.createLinearGradient(0, 0, 0, 540);
  g.addColorStop(0, 'rgba(4,12,16,.30)'); g.addColorStop(.42, 'rgba(4,12,16,.02)'); g.addColorStop(1, 'rgba(4,12,16,.38)');
  ctx.fillStyle = g; ctx.fillRect(0, 0, 960, 540);
  ctx.restore();
  if(cam === 0){
    const sc0 = state.scenario;
    if(sc0 === 'edge'){
      ctx.save(); ctx.strokeStyle = 'rgba(255,90,90,.9)'; ctx.lineWidth = 2.6; ctx.setLineDash([12, 8]);
      ctx.beginPath(); ctx.moveTo(300, 330); ctx.lineTo(640, 330); ctx.stroke();
      ctx.beginPath(); ctx.moveTo(690, 382); ctx.lineTo(640, 338); ctx.stroke(); ctx.restore();
      drawDetection(ctx, 300, 250, 340, 80, '临边防护缺失 EDGE-01', 0.93, '#ff6b6b');
      drawDetection(ctx, 690, 330, 70, 140, '人员 P-11', 0.91, '#ff6b6b');
      drawLabel(ctx, '临边缺口 · 人员距危险点 1.4m（＜3m）', 352, 248, '#c92a2a', '#fff', 15);
      drawLabel(ctx, '! 人员临边作业风险', 42, 92, '#c92a2a', '#fff', 19);
    } else if(sc0 === 'surcharge'){
      ctx.save(); ctx.strokeStyle = 'rgba(255,90,90,.9)'; ctx.lineWidth = 2.4; ctx.setLineDash([10, 7]);
      ctx.fillStyle = 'rgba(201,42,42,.16)'; ctx.fillRect(40, 372, 264, 118); ctx.strokeRect(40, 372, 264, 118); ctx.restore();
      drawDetection(ctx, 186, 312, 180, 166, '渣土车 TR-06', 0.92, '#ff922b');
      drawLabel(ctx, '坑边堆载 28kPa · 距坑边 1.2m', 48, 396, '#c92a2a', '#fff', 15);
      drawLabel(ctx, 'DB-04 沉降 24.0mm · +2.6mm/h 超限', 48, 430, '#9a3412', '#fff', 13);
      drawLabel(ctx, '! 堆载超限 + 地表沉降融合预警', 42, 92, '#c92a2a', '#fff', 19);
    } else if(sc0 === 'rain'){
      ctx.save(); ctx.strokeStyle = 'rgba(120,190,220,.8)'; ctx.lineWidth = 2; ctx.setLineDash([8, 8]);
      ctx.beginPath(); ctx.moveTo(60, 370); ctx.lineTo(900, 356); ctx.stroke(); ctx.restore();
      drawLabel(ctx, '暴雨工况 · 坑底积水上涨', 360, 348, 'rgba(18,72,99,.92)', '#fff', 16);
      drawLabel(ctx, 'SW-02 水位 +0.62m/h（≥0.45）', 60, 396, '#0b4f6c', '#fff', 15);
      drawLabel(ctx, 'DB-04 沉降 21.5mm · +2.2mm/h', 60, 430, '#9a3412', '#fff', 14);
      drawLabel(ctx, '! 暴雨地下水位骤升 · 防汛红色预警', 42, 92, '#c92a2a', '#fff', 19);
    } else {
      const cross = sc0 === 'cross';
      ctx.save(); ctx.strokeStyle = cross ? 'rgba(255,90,90,.85)' : 'rgba(255,180,70,.55)'; ctx.lineWidth = 2.4; ctx.setLineDash([11, 9]); ctx.beginPath(); ctx.ellipse(520, 420, 150, 72, 0, 0, Math.PI * 2); ctx.stroke(); ctx.restore();
      drawDetection(ctx, 398, 190, 255, 195, '挖掘机 EX-01', 0.96, '#ff922b');
      drawDetection(ctx, 186, 312, 180, 166, '渣土车 TR-03', 0.94, cross ? '#ff6b6b' : '#4dabf7');
      if(cross){
        ctx.save(); ctx.strokeStyle = '#ff6b6b'; ctx.lineWidth = 2.2; ctx.setLineDash([6, 5]); ctx.beginPath(); ctx.moveTo(405, 372); ctx.lineTo(365, 392); ctx.stroke(); ctx.restore();
        drawLabel(ctx, '间距 3.2m · 低于 5m 安全阈值', 425, 268, '#c92a2a', '#fff', 15);
        drawLabel(ctx, '! 机械交叉碰撞风险', 42, 92, '#c92a2a', '#fff', 18);
      } else {
        drawLabel(ctx, '机械间距 7.8m · 作业正常', 405, 262, 'rgba(20,33,38,.88)', '#fff', 14);
      }
    }
  } else if(cam === 1){
    const ramp = state.scenario === 'ramp';
    drawDetection(ctx, 408, 198, 224, 192, '渣土车 TR-05', 0.93, ramp ? '#ff6b6b' : '#4dabf7');
    ctx.save(); ctx.strokeStyle = ramp ? 'rgba(255,90,90,.85)' : 'rgba(109,190,255,.75)'; ctx.lineWidth = 2; ctx.setLineDash([9, 7]); ctx.beginPath(); ctx.moveTo(118, 486); ctx.lineTo(742, 232); ctx.stroke(); ctx.restore();
    drawLabel(ctx, ramp ? '速度 18 km/h · 横向偏移 0.42m' : '速度 12 km/h · 状态稳定', 440, 440, ramp ? '#c92a2a' : 'rgba(20,33,38,.86)', '#fff', 15);
    if(ramp) drawLabel(ctx, '! 坡道车辆倾覆风险', 64, 82, '#c92a2a', '#fff', 18);
  } else {
    const intrude = state.scenario === 'intrusion';
    const ppe = state.scenario === 'ppe';
    ctx.save(); ctx.strokeStyle = (intrude || ppe) ? 'rgba(255,90,90,.9)' : 'rgba(255,196,77,.6)'; ctx.lineWidth = 2.6; ctx.setLineDash([13, 9]); ctx.beginPath(); ctx.ellipse(340, 430, 190, 68, 0, 0, Math.PI * 2); ctx.stroke(); ctx.restore();
    drawDetection(ctx, 142, 222, 300, 235, '挖掘机 EX-01', 0.95, '#ffb04a');
    if(ppe){
      drawDetection(ctx, 455, 305, 105, 185, '人员 P-12 未戴安全帽', 0.94, '#ff6b6b');
      drawLabel(ctx, '未穿反光背心 0.93', 566, 332, '#c92a2a', '#fff', 13);
      drawLabel(ctx, '距回转中心 4.2m · ＜6.5m 半径', 520, 442, 'rgba(180,83,9,.92)', '#fff', 14);
      drawLabel(ctx, '! 个人防护违章 + 机械作业区', 120, 86, '#c92a2a', '#fff', 19);
    } else {
      drawDetection(ctx, 455, 305, 105, 185, '人员 P-07', 0.92, intrude ? '#ff6b6b' : '#4dabf7');
      drawLabel(ctx, '回转警戒半径 6.5m', 520, 442, 'rgba(180,83,9,.9)', '#fff', 15);
      if(intrude) drawLabel(ctx, '! 人员进入机械旋转半径', 120, 86, '#c92a2a', '#fff', 19);
    }
    drawLabel(ctx, '低照度增强 ON', 746, 62, 'rgba(43,138,62,.92)', '#fff', 12);
  }
  if(state.scenario === 'rain' && cam === 0) drawRainOverlay(ctx, t, true);
  // 监控 HUD：角标、时间码、扫描线
  ctx.save();
  const ts = new Date().toLocaleTimeString('zh-CN', {hour12:false});
  ctx.font = '600 12px "IBM Plex Mono", monospace';
  ctx.fillStyle = 'rgba(255,255,255,.84)'; ctx.textAlign = 'left';
  ctx.fillText(`CAM-0${cam + 1}  ${ts}`, 18, 28);
  ctx.textAlign = 'right'; ctx.fillStyle = 'rgba(255,255,255,.58)';
  ctx.fillText('AI 生成演示底图 · 检测框为规则演示', 944, 524);
  ctx.fillStyle = (Math.floor(t * 1.1) % 2) ? '#ff5b5b' : 'rgba(255,91,91,.3)';
  ctx.beginPath(); ctx.arc(918, 24, 4.5, 0, Math.PI * 2); ctx.fill();
  ctx.fillStyle = 'rgba(255,255,255,.82)'; ctx.textAlign = 'right'; ctx.font = '600 10px "IBM Plex Mono", monospace'; ctx.fillText('REC', 906, 28);
  if(dark){ ctx.fillStyle = 'rgba(6,18,24,.14)'; ctx.fillRect(0, 0, 960, 540); }
  ctx.fillStyle = 'rgba(255,255,255,.025)';
  for(let y = (t * 18) % 6; y < 540; y += 6) ctx.fillRect(0, y, 960, 1);
  ctx.restore();
  return true;
}
function drawScene(canvas, cam, t){
  const ctx = canvas.getContext('2d');
  const W = canvas.width, H = canvas.height;
  ctx.setTransform(1,0,0,1,0,0);
  ctx.clearRect(0,0,W,H);
  ctx.save(); ctx.scale(W/960, H/540);
  const night = state.night;
  if(!drawCamPhoto(ctx, cam, t, night)){
    if(cam===0) drawCam0(ctx,t,night); else if(cam===1) drawCam1(ctx,t,night); else drawCam2(ctx,t,night);
    ctx.save(); ctx.font='600 13px "IBM Plex Mono", monospace'; ctx.fillStyle='rgba(255,255,255,.7)'; ctx.textAlign='right'; ctx.fillText('DEMO · 演示画面', 946, 530); ctx.restore();
  }
  ctx.restore();
}

/* ================= 传感器曲线 ================= */
function sensorSeries(id){
  const live = state.sensorSeriesApi && state.sensorSeriesApi[id];
  if(Array.isArray(live) && live.length > 1) return live;
  const N = 30; const arr=[]; const seed = { axial:1, water:2, settle:3, anchor:4 }[id] || 1;
  for(let i=0;i<N;i++){
    let v = Math.sin(i*.45 + seed)*0.18 + Math.sin(i*.17 + seed*1.8)*0.12 + (i/N)*0.15;
    if(id==='axial' && state.scenario==='sensor' && i>N-7) v += (i-(N-7))*0.22;
    arr.push(v);
  }
  return arr;
}
let sparkResizeBound = false;
function renderSparkCharts(){
  if(!window.echarts) return;
  if(!sparkResizeBound){
    sparkResizeBound = true;
    window.addEventListener('resize', () => $$('.spark-chart').forEach(el => { const c = echarts.getInstanceByDom(el); if(c) c.resize(); }));
  }
  $$('.spark-chart').forEach(el => {
    if(!el.clientWidth || !el.clientHeight) return;
    const id = el.dataset.sensor;
    const data = sensorSeries(id);
    const meta = state.sensors[id] || {};
    const danger = meta.status === '超限' || meta.tone === 'danger' || (id === 'axial' && state.scenario === 'sensor' && !state.sensorSeriesApi?.axial);
    const color = danger ? '#c92a2a' : ((id === 'axial' || id === 'settle') ? '#e8590c' : '#1c7ed6');
    const unit = meta.unit || ((id === 'axial' || id === 'anchor') ? 'kN' : id === 'water' ? 'm' : 'mm');
    const chart = echarts.getInstanceByDom(el) || echarts.init(el, null, { renderer: 'canvas' });
    chart.setOption({
      animationDuration: 420,
      grid: { left: 2, right: 2, top: 8, bottom: 2 },
      xAxis: { type: 'category', show: false, boundaryGap: false, data: data.map((_, i) => i) },
      yAxis: { type: 'value', show: false, min: 'dataMin', max: 'dataMax' },
      tooltip: {
        trigger: 'axis', confine: true, backgroundColor: 'rgba(23,33,38,.92)', borderWidth: 0,
        textStyle: { color: '#fff', fontSize: 10 },
        formatter: params => `${meta.label || id}<br/>${Number(params[0].value).toFixed(id === 'water' ? 2 : 1)} ${unit}`
      },
      series: [{
        type: 'line', smooth: true, symbol: 'none', data,
        lineStyle: { width: 2.2, color },
        areaStyle: {
          color: { type: 'linear', x: 0, y: 0, x2: 0, y2: 1, colorStops: [
            { offset: 0, color: danger ? 'rgba(201,42,42,.2)' : (color === '#1c7ed6' ? 'rgba(28,126,214,.14)' : 'rgba(232,89,12,.16)') },
            { offset: 1, color: 'rgba(255,255,255,0)' }
          ] }
        }
      }]
    });
  });
  requestAnimationFrame(() => $$('.spark-chart').forEach(el => { const c = echarts.getInstanceByDom(el); if(c) c.resize(); }));
}
window.addEventListener('echarts-ready', () => renderSparkCharts());

/* ================= 主循环 ================= */
let startTs = performance.now();
function loop(now){
  const t = (now - startTs)/1000;
  const main = $('#mainCanvas');
  if(main && main.offsetParent !== null) drawScene(main, state.camera, t);
  $$('.cam-canvas').forEach(c => { if(c.offsetParent !== null) drawScene(c, Number(c.dataset.cam), t); });
  requestAnimationFrame(loop);
}
requestAnimationFrame(loop);


/* ================= 多工程场景域 ================= */
function renderDomainBar(){
  const host = $('#domainChips'); if(!host) return;
  const list = Array.isArray(state.domains) ? state.domains : [];
  host.innerHTML = list.map(d => `<button type="button" class="domain-chip ${d.id===state.activeDomain?'active':''}" data-domain-id="${esc(d.id)}"><span class="d-dot"></span>${esc(d.name)}</button>`).join('');
  if(typeof fillDomainSelects === 'function') fillDomainSelects();
}
function fillDomainSelects(){
  const opts = ['<option value="">全部工程域</option>'].concat((state.domains || []).map(d => `<option value="${esc(d.id)}">${esc(d.name)}</option>`)).join('');
  const a = $('#alertDomainFilter'), g = $('#graphDomainSelect');
  if(a){ const cur = a.value || state.alertDomain || ''; a.innerHTML = opts; a.value = cur; }
  if(g){ const cur = g.value || (typeof GraphUI !== 'undefined' ? GraphUI.domain : '') || ''; g.innerHTML = opts; g.value = cur; }
}
async function triggerDomainDemo(id){
  const d = state.domains.find(x => x.id === id) || { name: id };
  state.activeDomain = id;
  renderDomainBar();
  if(!state.apiEnabled){
    toast(`静态演示模式：已选择「${d.name}」工程域，连接后端后可触发该域实时规则`);
    return;
  }
  try {
    const result = await API.domainDemo(id);
    const dash = await API.request('/api/dashboard');
    applyRemoteDashboard(dash);
    const ev = (result.events || [])[0];
    toast(`已触发「${d.name}」工程域：${ev ? ev.title + ' · ' + result.risk_level : '未触发告警'}`);
    if(ev && window.switchView) switchView('alerts');
  } catch(e){
    toast('工程域演示失败：' + (e.message || '请重试'));
  }
}
document.addEventListener('click', e => {
  const chip = e.target.closest('[data-domain-id]');
  if(chip) triggerDomainDemo(chip.dataset.domainId);
});


/* ================= 主题与界面设置 ================= */
const ThemeUI = {
  themeKey: 'pitsentinel_theme', densityKey: 'pitsentinel_density',
  mode: 'auto', density: 'simple',
  effective(){ return this.mode === 'auto' ? (window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light') : this.mode; },
  apply(){
    document.documentElement.dataset.theme = this.effective();
    document.documentElement.dataset.density = this.density;
    const themeBtn = $('#themeBtn');
    if(themeBtn) themeBtn.textContent = (this.effective() === 'dark' ? '☀' : '☾') + ' 主题';
    const densityBtn = $('#densityBtn');
    if(densityBtn) { densityBtn.textContent = this.density === 'simple' ? '简洁视图' : '完整视图'; densityBtn.setAttribute('aria-pressed', String(this.density === 'simple')); }
    $$('#themeOptions [data-theme-mode]').forEach(b => b.classList.toggle('active', b.dataset.themeMode === this.mode));
    $$('#densityOptions [data-density-mode]').forEach(b => b.classList.toggle('active', b.dataset.densityMode === this.density));
    if(typeof renderSparkCharts === 'function') setTimeout(() => { try { renderSparkCharts(); } catch(e){} }, 30);
    if(typeof GraphUI !== 'undefined' && GraphUI.chart && GraphUI.data) setTimeout(() => GraphUI.render(), 30);
  },
  setTheme(mode){ this.mode = ['auto','light','dark'].includes(mode) ? mode : 'auto'; try { localStorage.setItem(this.themeKey, this.mode); } catch(e){} this.apply(); },
  setDensity(d){ this.density = ['simple','comfortable','compact'].includes(d) ? d : 'simple'; try { localStorage.setItem(this.densityKey, this.density); } catch(e){} this.apply(); },
  init(){
    try { this.mode = localStorage.getItem(this.themeKey) || 'auto'; this.density = localStorage.getItem(this.densityKey) || 'simple'; } catch(e){}
    this.apply();
    const panel = $('#themePanel'), btn = $('#themeBtn');
    $('#densityBtn')?.addEventListener('click', () => this.setDensity(this.density === 'simple' ? 'comfortable' : 'simple'));
    btn?.addEventListener('click', e => { e.stopPropagation(); const open = panel.classList.toggle('open'); panel.setAttribute('aria-hidden', open ? 'false' : 'true'); });
    $('#themeClose')?.addEventListener('click', () => { panel.classList.remove('open'); panel.setAttribute('aria-hidden','true'); });
    panel?.addEventListener('click', e => e.stopPropagation());
    $('#themeOptions')?.addEventListener('click', e => { const b = e.target.closest('[data-theme-mode]'); if(b) this.setTheme(b.dataset.themeMode); });
    $('#densityOptions')?.addEventListener('click', e => { const b = e.target.closest('[data-density-mode]'); if(b) this.setDensity(b.dataset.densityMode); });
    document.addEventListener('click', () => { if(panel?.classList.contains('open')){ panel.classList.remove('open'); panel.setAttribute('aria-hidden','true'); } });
    if(window.matchMedia){
      const mq = window.matchMedia('(prefers-color-scheme: dark)');
      if(mq.addEventListener) mq.addEventListener('change', () => { if(this.mode === 'auto') this.apply(); });
    }
  }
};

const BIMUI = {
  loaded: false, data: null,
  async load(force=false){
    const host = $('#bimList'), tag = $('#bimSummaryTag'); if(!host) return;
    if(!state.apiEnabled){
      if(tag) tag.textContent = '静态演示模式';
      host.innerHTML = '<div class="empty" style="grid-column:1/-1">连接 FastAPI 后端后显示 BIM 构件与监测点/摄像头/告警的映射台账</div>';
      return;
    }
    if(this.loaded && !force && this.data) { this.render(); return; }
    try {
      this.data = await API.request(API.withProject('/api/bim/components'));
      this.loaded = true; this.render();
    } catch(e){
      if(tag) tag.textContent = '加载失败';
      host.innerHTML = '<div class="empty" style="grid-column:1/-1">BIM 映射台账加载失败</div>';
    }
  },
  render(){
    const d = this.data, host = $('#bimList'), tag = $('#bimSummaryTag'); if(!d || !host) return;
    const s = d.summary || {};
    if(tag){ tag.className = 'tag ' + (s.high ? 'red' : (s.warn ? 'orange' : 'green')); tag.textContent = `共 ${s.total || 0} 个构件 · 高风险 ${s.high || 0} · 关注 ${s.warn || 0}`; }
    const items = d.items || [];
    host.innerHTML = items.length ? items.map(it => {
      const tone = it.risk_tone || 'ok';
      const sensorTxt = (it.sensors || []).map(x => `${x.sensor_id} ${x.value ?? ''}${x.unit || ''} · ${x.status}`).join('；') || '未绑定监测点';
      const camTxt = (it.cameras || []).map(c => c.camera_id).join('、') || '未绑定摄像头';
      const badge = tone === 'danger' ? 'red' : (tone === 'warn' ? 'orange' : 'green');
      return `<div class="bim-card ${tone}" data-bim-id="${esc(it.component_id)}"><div class="bim-top"><b>${esc(it.name)}</b><span class="tag ${badge}">${esc(it.risk_level)}</span></div><div class="bim-meta">${esc(it.component_id)} · ${esc(it.category)} · ${esc(it.ifc_class || '')}</div><div class="bim-line">监测：${esc(sensorTxt)}</div><div class="bim-line">视频：${esc(camTxt)} · 关联未闭环告警 ${it.alert_count || 0} 条</div>${(it.reasons || []).length ? `<div class="bim-reason">${esc(it.reasons.join(' · '))}</div>` : ''}</div>`;
    }).join('') : '<div class="empty" style="grid-column:1/-1">暂无 BIM 构件映射</div>';
  }
};
const PROJECTUI = {
  loaded: false, data: null, channels: [],
  async load(force=false){
    const host = $('#projList'), tag = $('#projSummaryTag'); if(!host) return;
    if(!state.apiEnabled){ if(tag) tag.textContent = '静态演示模式'; host.innerHTML = '<div class="empty" style="grid-column:1/-1">连接 FastAPI 后端后显示项目台账与国标通道</div>'; return; }
    if(this.loaded && !force && this.data){ this.render(); return; }
    try {
      const [pj, ch] = await Promise.all([API.request('/api/projects'), API.request('/api/gb28181/channels')]);
      this.data = pj; this.channels = ch.items || []; this.loaded = true; this.render();
    } catch(e){ if(tag) tag.textContent = '加载失败'; host.innerHTML = '<div class="empty" style="grid-column:1/-1">项目台账加载失败</div>'; }
  },
  render(){
    const host = $('#projList'), tag = $('#projSummaryTag'); if(!host) return;
    const projects = (this.data && this.data.items) || [], sums = (this.data && this.data.summaries) || {};
    if(tag) tag.textContent = `项目 ${projects.length} 个 · 国标通道 ${this.channels.length} 路`;
    const cards = projects.map(p => {
      const s = sums[p.id] || {}, a = s.alerts || {}, w = s.work_orders || {};
      const tone = p.status === 'active' ? 'ok' : 'warn', badge = p.status === 'active' ? 'green' : 'orange';
      return `<div class="bim-card ${tone}"><div class="bim-top"><b>${esc(p.name)}</b><span class="tag ${badge}">${esc(p.status)}</span></div><div class="bim-meta">${esc(p.id)} · ${esc(p.code || '无编号')} · ${esc(p.location || '未设置地点')} · 负责人 ${esc(p.owner || '未指派')}</div><div class="bim-line">告警：活跃 ${a.active || 0} / 已销项 ${a.closed || 0} · 工单：进行中 ${w.active || 0} / 已关闭 ${w.closed || 0}</div></div>`;
    });
    const chCards = this.channels.map(c => `<div class="bim-card ok"><div class="bim-top"><b>${esc(c.name || c.channel_id)}</b><span class="tag ${c.last_heartbeat ? 'green' : 'orange'}">${c.last_heartbeat ? '有心跳' : '未上报'}</span></div><div class="bim-meta">通道 ${esc(c.channel_id)} · 设备 ${esc(c.device_id)}</div><div class="bim-line">项目 ${esc(c.project_id)} · 网关 ${esc(c.gateway_host || '未配置')}:${c.gateway_port || 5060} · ${esc(c.transport)}</div></div>`);
    host.innerHTML = (cards.length || chCards.length) ? [...cards, ...chCards].join('') : '<div class="empty" style="grid-column:1/-1">暂无项目台账</div>';
  }
};
const WOUI = {
  loaded: false, data: null,
  async load(force=false){
    const host = $('#woList'), tag = $('#woSummaryTag'); if(!host) return;
    if(!state.apiEnabled){ if(tag) tag.textContent = '静态演示模式'; host.innerHTML = '<div class="empty" style="grid-column:1/-1">连接 FastAPI 后端后显示隐患工单闭环</div>'; return; }
    if(this.loaded && !force && this.data){ this.render(); return; }
    try { this.data = await API.request(API.withProject('/api/work-orders')); this.loaded = true; this.render(); }
    catch(e){ if(tag) tag.textContent = '加载失败'; host.innerHTML = '<div class="empty" style="grid-column:1/-1">工单加载失败</div>'; }
  },
  render(){
    const d = this.data || {}, host = $('#woList'), tag = $('#woSummaryTag'); if(!host) return;
    const s = d.stats || {};
    if(tag){ tag.className = 'tag ' + (s.overdue ? 'red' : (s.active ? 'orange' : 'green')); tag.textContent = `进行中 ${s.active || 0} · 已完成 ${s.closed || 0} · 逾期 ${s.overdue || 0}`; }
    const items = d.items || [];
    const stLabel = { open: '待处置', in_progress: '处置中', closed: '已销项' };
    host.innerHTML = items.length ? items.map(w => {
      const tone = w.status === 'closed' ? 'ok' : 'warn';
      const badge = w.status === 'closed' ? 'green' : (w.status === 'in_progress' ? 'orange' : 'red');
      const overdue = w.status !== 'closed' && w.due_at && w.due_at * 1000 < Date.now();
      const next = w.status === 'open' ? `<button class="btn ghost sm" data-wo-action="${w.id}" data-wo-status="in_progress">开始处置</button>` : (w.status === 'in_progress' ? `<button class="btn ghost sm" data-wo-action="${w.id}" data-wo-status="closed">标记销项</button>` : '');
      return `<div class="bim-card ${tone}"><div class="bim-top"><b>${esc(w.title)}</b><span class="tag ${badge}">${stLabel[w.status] || w.status}</span></div><div class="bim-meta">#${w.id} · ${esc(w.priority)} · 责任人 ${esc(w.assignee || '未指派')}${overdue ? ' · <b style="color:var(--red)">已逾期</b>' : ''}</div><div class="bim-line">${w.alert_id ? '关联告警 ' + esc(w.alert_id) : '无关联告警'} · ${esc(w.notes || '')}</div>${next ? `<div style="margin-top:6px">${next}</div>` : ''}</div>`;
    }).join('') : '<div class="empty" style="grid-column:1/-1">暂无工单：可在告警处置时从告警生成工单（POST /api/work-orders/from-alert/{id}）</div>';
  },
  async act(id, status){
    try { await API.request('/api/work-orders/' + encodeURIComponent(id), { method:'PATCH', headers:{'Content-Type':'application/json'}, body: JSON.stringify({status}) }); toast('工单状态已更新'); await this.load(true); }
    catch(e){ toast('更新失败：' + e.message); }
  }
};
(function bindIfcAndWorkOrders(){
  const input = $('#ifcFileInput');
  input?.addEventListener('change', async () => {
    const file = input.files && input.files[0]; if(!file) return;
    if(file.size > 5 * 1024 * 1024){ toast('IFC 文件超过 5MB 限制'); input.value=''; return; }
    try {
      const text = await file.text();
      const res = await API.request('/api/bim/ifc/import', { method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({filename:file.name, content:text, project_id: state.activeProject || 'default'}) });
      toast(`已导入 ${res.component_count || 0} 个 IFC 构件`); BIMUI.load(true);
    } catch(e){ toast('IFC 导入失败：' + e.message); }
    input.value = '';
  });
  document.addEventListener('click', e => {
    const btn = e.target.closest('[data-wo-action]'); if(!btn) return;
    WOUI.act(btn.dataset.woAction, btn.dataset.woStatus);
  });
})();
/* ================= 告警筛选、复制、更多菜单 ================= */
function initFiltersMenus(){
  fillDomainSelects();
  const search = $('#alertSearch'), status = $('#alertStatusFilter'), domain = $('#alertDomainFilter');
  search?.addEventListener('input', () => { state.alertSearch = search.value; renderAlerts(); });
  status?.addEventListener('change', () => { state.alertStatus = status.value; renderAlerts(); });
  domain?.addEventListener('change', () => { state.alertDomain = domain.value; renderAlerts(); });
  $('#alertFilterReset')?.addEventListener('click', () => {
    state.alertSearch = ''; state.alertStatus = ''; state.alertDomain = '';
    if(search) search.value = ''; if(status) status.value = ''; if(domain) domain.value = '';
    renderAlerts();
  });
  const moreBtn = $('#moreActionsBtn'), moreMenu = $('#moreActionsMenu');
  moreBtn?.addEventListener('click', e => {
    e.stopPropagation();
    const open = moreMenu.classList.toggle('open');
    moreBtn.setAttribute('aria-expanded', String(open));
  });
  moreMenu?.addEventListener('click', e => { if(e.target.closest('button')){ moreMenu.classList.remove('open'); moreBtn?.setAttribute('aria-expanded','false'); } });
  document.addEventListener('click', e => {
    if(!e.target.closest('.menu-wrap') && moreMenu?.classList.contains('open')){ moreMenu.classList.remove('open'); moreBtn?.setAttribute('aria-expanded','false'); }
  });
  document.addEventListener('click', e => {
    const cp = e.target.closest('[data-alert-copy]'); if(!cp) return;
    const a = state.alerts.find(x => x.id === cp.dataset.alertCopy); if(!a) return;
    const text = `【基坑哨兵告警摘要】\n编号：${a.id}\n工程域：${a.domainName || '深基坑工程'}\n标题：${a.title}\n等级：${levelText[a.level] || a.level}\n状态：${a.status}\n位置：${a.cam}\n详情：${a.detail}\n建议：${a.suggestion}`;
    const done = () => toast('告警摘要已复制到剪贴板');
    if(navigator.clipboard && navigator.clipboard.writeText){ navigator.clipboard.writeText(text).then(done).catch(() => fallbackCopy(text, done)); }
    else fallbackCopy(text, done);
  });
}
function fallbackCopy(text, done){
  try {
    const ta = document.createElement('textarea'); ta.value = text; ta.style.position = 'fixed'; ta.style.opacity = '0';
    document.body.appendChild(ta); ta.select(); document.execCommand('copy'); ta.remove(); done();
  } catch(e){ toast('复制失败，请手动选择文本'); }
}

/* ================= 安全图谱（networkx + ECharts） ================= */
const GraphUI = {
  chart: null, data: null, domain: '',
  async load(){
    const host = $('#graphCanvas'); if(!host) return;
    if(!state.apiEnabled){
      host.innerHTML = '<div class="empty" style="padding:40px 16px">静态演示模式：连接 FastAPI 后端后加载工程安全知识图谱</div>';
      const sum = $('#graphSummary'); if(sum) sum.innerHTML = '<div class="empty">后端连接后显示图谱摘要</div>';
      return;
    }
    const tag = $('#graphStatsTag'); if(tag) tag.textContent = '加载中…';
    try {
      const url = '/api/graph' + (this.domain ? '?domain=' + encodeURIComponent(this.domain) : '');
      const d = await API.request(url);
      this.data = d;
      this.render();
      this.renderSide(d);
    } catch(e){
      host.innerHTML = '<div class="empty" style="padding:40px 16px">图谱加载失败：' + esc(e.message || '请重试') + '</div>';
      if(tag) tag.textContent = '加载失败';
    }
  },
  render(){
    const host = $('#graphCanvas'); if(!host || !this.data || !window.echarts) return;
    if(!this.chart) this.chart = echarts.init(host);
    const isDark = document.documentElement.dataset.theme === 'dark';
    const cats = this.data.categories || [];
    const sizeOf = n => n.kind === 'domain' ? 30 : n.kind === 'alert' ? 21 : n.kind === 'sensor' ? 17 : n.kind === 'task' ? 17 : 8;
    const nodes = (this.data.nodes || []).map(n => ({ ...n, symbolSize: sizeOf(n), itemStyle: { color: (cats[n.category] || {}).itemStyle?.color || '#1c7ed6', borderColor: isDark ? '#0b171b' : '#fff', borderWidth: 1.5 } }));
    const links = (this.data.links || []).map(l => ({ ...l, lineStyle: { color: 'source', opacity: isDark ? .42 : .32, curveness: .12 } }));
    const textColor = isDark ? '#b7cfcc' : '#5f6e70';
    const narrow = host.clientWidth < 520;
    const option = {
      backgroundColor: 'transparent',
      tooltip: {
        confine: true,
        formatter: p => {
          if(p.dataType !== 'node') return '';
          const n = p.data;
          const kind = ({domain:'工程场景域', rule:'风险规则', alert:'告警事件', sensor:'监测点位', task:'派单任务'})[n.kind] || n.kind;
          let extra = n.kind === 'alert' ? `<br>状态：${esc(n.status || '')}` : (n.kind === 'domain' ? `<br>点击切换该工程域图谱` : '');
          return `<b>${esc(n.name)}</b><br>类型：${kind}${extra}<br>中心性：${n.centrality ?? 0}`;
        }
      },
      legend: { data: cats.map(c => c.name), bottom: 6, textStyle: { color: textColor, fontSize: 10 }, itemWidth: 10, itemHeight: 8 },
      series: [{
        type: 'graph', layout: 'force', roam: true, draggable: true, categories: cats.map(c => ({ name: c.name, itemStyle: { color: c.itemStyle.color } })),
        data: nodes, links: links,
        zoom: narrow ? 0.46 : 0.74,
        force: { repulsion: 150, edgeLength: [38, 96], gravity: 0.12, friction: 0.2 },
        label: { show: true, position: 'right', formatter: p => (p.data.kind === 'domain' ? String(p.data.name).slice(0, 12) : ''), color: textColor, fontSize: 10, fontWeight: 600 },
        labelLayout: { hideOverlap: true },
        lineStyle: { color: 'source', opacity: isDark ? .42 : .32, curveness: .12 },
        edgeSymbol: ['none', 'arrow'], edgeSymbolSize: 5,
        emphasis: { focus: 'adjacency', lineStyle: { width: 2 }, label: { show: true, formatter: p => String(p.data.name).slice(0, 18), fontSize: 11 } }
      }]
    };
    this.chart.setOption(option, true);
    this.chart.off('click');
    this.chart.off('click');
    this.chart.on('click', params => {
      if(params.dataType !== 'node') return;
      const n = params.data; this.renderSelection(n);
      if(n.kind === 'alert' && n.alert_id){
        state.alertSearch = n.alert_id; state.alertStatus = ''; state.alertDomain = '';
        const se = $('#alertSearch'); if(se) se.value = n.alert_id;
        const st = $('#alertStatusFilter'); if(st) st.value = '';
        const de = $('#alertDomainFilter'); if(de) de.value = '';
        switchView('alerts'); toast('已定位到告警 ' + n.alert_id);
        setTimeout(() => EvidenceUI.open(n.alert_id), 180);
      } else if(n.kind === 'sensor'){
        state.sensorFocus = n.sensor_id || n.name || '';
        switchView('sensors'); toast('已联动监测数据：' + state.sensorFocus);
      } else if(n.kind === 'task' && n.alert_id){
        state.alertSearch = n.alert_id; state.alertStatus = ''; state.alertDomain = '';
        const se = $('#alertSearch'); if(se) se.value = n.alert_id;
        switchView('alerts'); toast('已定位到派单关联告警 ' + n.alert_id);
      } else if(n.kind === 'domain'){
        const id = String(n.id).replace('domain:', '');
        this.domain = id;
        const sel = $('#graphDomainSelect'); if(sel) sel.value = id;
        this.load();
      }
    });
    setTimeout(() => this.chart && this.chart.resize(), 60);
  },
  renderSelection(n){
    const host = $('#graphSelection'); if(!host) return;
    if(!n){ host.innerHTML = '<div class="empty">点击图中节点查看联动动作</div>'; return; }
    const kind = ({domain:'工程场景域', rule:'风险规则', alert:'告警事件', sensor:'监测点位', task:'派单任务'})[n.kind] || n.kind;
    let actions = '';
    if(n.kind === 'alert' && n.alert_id) actions = `<button type="button" class="btn primary sm" data-graph-action="evidence" data-id="${esc(n.alert_id)}">打开证据回放</button>`;
    else if(n.kind === 'sensor') actions = `<button type="button" class="btn primary sm" data-graph-action="sensor" data-id="${esc(n.sensor_id || n.name || '')}">查看监测曲线</button>`;
    else if(n.kind === 'task' && n.alert_id) actions = `<button type="button" class="btn primary sm" data-graph-action="alert" data-id="${esc(n.alert_id)}">定位关联告警</button>`;
    else if(n.kind === 'domain') actions = `<button type="button" class="btn ghost sm" data-view-btn="twin">进入三维现场</button>`;
    host.innerHTML = `<div><b>${esc(n.name || n.id)}</b> · ${esc(kind)}</div><div>度中心性 ${n.centrality ?? '-'} · 关联告警 ${n.alert_id ? esc(n.alert_id) : '—'}${n.sensor_id ? ' · 测点 ' + esc(n.sensor_id) : ''}</div><div class="gs-actions">${actions}</div>`;
  },
  renderSide(d){
    const sum = d.summary || {};
    const counts = sum.counts || {};
    const tag = $('#graphStatsTag'); if(tag) tag.textContent = `约 ${sum.nodes || 0} 个节点 · ${sum.edges || 0} 条关系`;
    const host = $('#graphSummary');
    if(host){
      host.innerHTML = `
        <div class="gs-card"><strong>${sum.nodes || 0}</strong><span>图谱节点</span></div>
        <div class="gs-card"><strong>${sum.edges || 0}</strong><span>关系连线</span></div>
        <div class="gs-card"><strong>${sum.active_alerts || 0}</strong><span>未闭环告警</span></div>
        <div class="gs-card"><strong>${sum.high_risk_alerts || 0}</strong><span>高风险告警</span></div>
        ${Object.entries(counts).map(([k,v]) => `<div class="gs-card" style="grid-column:span 1"><strong>${v}</strong><span>${esc(k)}</span></div>`).join('')}
      `;
    }
    const top = $('#graphTopNodes');
    if(top){
      top.innerHTML = (sum.top_nodes || []).map((n, i) => `<div class="gt-row"><span class="gt-rank">#${i+1}</span><span>${esc(n.name)}</span><span class="gt-kind">${esc(n.kind)} · ${n.centrality}</span></div>`).join('') || '<div class="empty">暂无节点</div>';
    }
  }
};
window.addEventListener('resize', () => { if(GraphUI.chart) GraphUI.chart.resize(); });

/* ================= 系统中心 ================= */
const SystemUI = {
  loaded: false, config: null, tab: 'overview',
  setTab(tab){
    this.tab = tab || 'overview';
    state.sysTab = this.tab;
    const view = $('#view-system'); if(view) view.classList.add('sys-tabbed');
    $$('#sysTabs .sys-tab').forEach(b => {
      const on = b.dataset.sysTab === this.tab;
      b.classList.toggle('active', on);
      b.setAttribute('aria-selected', String(on));
    });
    $$('#view-system [data-sys-section]').forEach(el => el.classList.toggle('sys-on', el.dataset.sysSection === this.tab));
  },
  fieldMeta: [
    {key:'machine_distance_m', label:'机械安全间距', unit:'m'},
    {key:'swing_radius_m', label:'回转警戒半径', unit:'m'},
    {key:'ramp_max_slope_ratio', label:'坡道最大坡比', unit:''},
    {key:'ramp_speed_kmh', label:'坡道限速', unit:'km/h'},
    {key:'ramp_offset_m', label:'坡道横向偏移', unit:'m'},
    {key:'axial_rate_1h_pct', label:'轴力 1h 速率', unit:'%'},
    {key:'anchor_rate_1h_pct', label:'锚索 1h 速率', unit:'%'},
    {key:'settlement_warn_mm', label:'地表沉降预警', unit:'mm'},
    {key:'groundwater_rate_1h_m', label:'水位变化速率', unit:'m/h'},
    {key:'surcharge_kpa', label:'坑边堆载限值', unit:'kPa'},
    {key:'surcharge_min_distance_m', label:'堆载最小安全距离', unit:'m'},
    {key:'edge_person_distance_m', label:'临边人员安全距离', unit:'m'}
  ],
  init(){
    const host = $('#thresholdFields');
    if(host) host.innerHTML = this.fieldMeta.map(f => `<div class="tf-field"><label for="tf-${f.key}">${f.label}${f.unit ? ` <b>(${f.unit})</b>` : ''}</label><input id="tf-${f.key}" data-threshold-key="${f.key}" type="number" step="any" min="0" inputmode="decimal"></div>`).join('');
    $('#thresholdEditBtn')?.addEventListener('click', () => {
      const form = $('#thresholdForm'); if(!form) return;
      if(form.hidden){ this.fillForm(this.config); form.hidden = false; }
      else form.hidden = true;
    });
    $('#thresholdCancelBtn')?.addEventListener('click', () => { const f = $('#thresholdForm'); if(f) f.hidden = true; });
    $('#thresholdSaveBtn')?.addEventListener('click', () => this.saveThresholds());
    $$('#sysTabs .sys-tab').forEach(b => b.addEventListener('click', () => this.setTab(b.dataset.sysTab)));
    this.setTab(state.sysTab || 'overview');
  },
  fillForm(cfg){
    if(!cfg) return;
    $$('#thresholdFields [data-threshold-key]').forEach(inp => { inp.value = cfg[inp.dataset.thresholdKey] ?? ''; });
  },
  renderThresholds(cfg){
    this.config = cfg?.config || null;
    const summary = $('#thresholdSummary'), host = $('#thresholdValues'), edit = $('#thresholdEditBtn');
    if(!this.config){
      if(summary) summary.textContent = '静态演示模式';
      if(host) host.innerHTML = '<div class="empty">连接 FastAPI 后端后可查看与编辑阈值</div>';
      if(edit) edit.disabled = true;
      return;
    }
    if(edit) edit.disabled = false;
    if(summary) summary.textContent = `当前生效 · ${this.fieldMeta.length} 项阈值 · 版本历史 ${cfg?.versions?.length ?? 0} 条`;
    if(host) host.innerHTML = this.fieldMeta.map(f => `<div class="threshold-chip"><span>${f.label}</span><b>${this.config[f.key] ?? '-'} ${f.unit}</b></div>`).join('');
  },
  async saveThresholds(){
    const values = {}; let error = '';
    for(const f of this.fieldMeta){
      const inp = document.querySelector(`#thresholdFields [data-threshold-key="${f.key}"]`);
      const val = Number(inp?.value);
      if(!Number.isFinite(val) || val <= 0){ error = `${f.label} 必须为大于 0 的数字`; break; }
      values[f.key] = val;
    }
    if(error){ toast(error); return; }
    try {
      await API.request('/api/config/thresholds', {method:'PUT', headers:{'Content-Type':'application/json'}, body: JSON.stringify(values)});
      const form = $('#thresholdForm'); if(form) form.hidden = true;
      toast('阈值已保存并生成新版本');
      this.load();
    } catch(e){ toast('阈值保存失败：' + (e.message || '请重试')); }
  },
  async rollbackThreshold(id){
    if(!window.confirm(`确认回滚到阈值配置版本 v${id}？将生成新的版本记录并写入审计日志。`)) return;
    try {
      await API.request('/api/config/thresholds/rollback/' + encodeURIComponent(id), {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({actor:'web-operator'})});
      toast('已回滚到阈值版本 v' + id);
      this.load();
    } catch(e){ toast('回滚失败：' + (e.message || '请重试')); }
  },
  renderInfra(ready, metrics, ctx, evalSummary, archives){
    const host = $('#infraGrid'); if(!host) return;
    const pg = ready?.checks?.postgres || metrics?.postgres || {};
    const os = ready?.checks?.object_store || metrics?.object_store || {};
    const authInfo = ctx || ready?.checks?.auth || {};
    const obs = metrics?.observability || ready?.checks?.metrics || {};
    const ev = evalSummary || metrics?.evaluation || {};
    const em = ev.metrics || {};
    const pct = v => (v === null || v === undefined) ? '—' : (Number(v) * 100).toFixed(1) + '%';
    const cards = [
      { label:'当前身份 / 权限', value: authInfo.authenticated ? `${authInfo.role || 'viewer'} · ${authInfo.subject || ''}` : `未认证 · ${authInfo.role || 'viewer'}`,
        sub: `认证模式 ${authInfo.mode || 'open'} · 权限 ${(authInfo.permissions || []).length} 项`, cls: authInfo.authenticated ? 'ok' : 'warn' },
      { label:'PostgreSQL / PostGIS', value: pg.configured ? (pg.connected ? '镜像已连接' : '连接异常') : '未启用 · 使用 SQLite 主库',
        sub: pg.configured ? `已镜像 ${pg.mirrored_ops ?? 0} 次${pg.last_error ? ' · ' + pg.last_error.slice(0,48) : ''}` : '设置 PITSENTINEL_PG_DSN 后启用 PostGIS 镜像', cls: pg.configured ? (pg.connected ? 'ok' : 'bad') : 'warn' },
      { label:'证据对象存储', value: os.backend === 's3' ? ('S3 · ' + (os.bucket || '')) : '本地对象目录',
        sub: `${os.ok ? '可用' : '不可用'} · 已归档 ${archives?.total ?? 0} 份证据${os.error ? ' · ' + String(os.error).slice(0,36) : ''}`, cls: os.ok ? 'ok' : 'bad' },
      { label:'可观测性', value: obs.otel?.active ? 'OTLP 追踪已启用' : 'Prometheus /metrics',
        sub: `OTel ${obs.otel?.configured ? (obs.otel?.active ? 'active' : '未激活') : '未配置'} · Prometheus 指标可用`, cls: 'ok' },
      { label:'误报漏报评估', value: `${ev.total ?? 0} 条标注样本`,
        sub: `精确率 ${pct(em.precision)} · 召回率 ${pct(em.recall)} · F1 ${em.f1 ?? '—'} · 误报率 ${pct(em.false_alarm_rate)}`, cls: (ev.total || 0) > 0 ? 'ok' : 'warn' }
    ];
    host.innerHTML = cards.map(c => `<div class="sys-card ${c.cls}"><div class="sc-label">${esc(c.label)}</div><div class="sc-value">${esc(String(c.value))}</div><div class="sc-sub">${esc(c.sub)}</div></div>`).join('');
  },
  renderDiagnostics(diag){
    const host = $('#diagList'), tag = $('#diagSummaryTag'); if(!host) return;
    if(!diag || !Array.isArray(diag.items)){
      if(tag) tag.textContent = '不可用';
      host.innerHTML = '<div class="empty" style="grid-column:1/-1">诊断接口不可用</div>';
      return;
    }
    if(tag){
      const cls = diag.status === 'error' ? 'red' : (diag.status === 'warn' ? 'orange' : 'green');
      tag.className = 'tag ' + cls;
      tag.textContent = (diag.status === 'error' ? '存在异常' : diag.status === 'warn' ? '需关注' : '全部正常') + ` · OK ${diag.summary?.ok || 0} / 关注 ${diag.summary?.warn || 0} / 异常 ${diag.summary?.error || 0}`;
    }
    const label = { ok:'正常', warn:'关注', error:'异常', idle:'未启用' };
    host.innerHTML = diag.items.map(it => `<div class="diag-item ${esc(it.status)}"><div class="diag-top"><b>${esc(it.name)}</b><span class="diag-status">${label[it.status] || it.status}</span></div><p class="diag-detail">${esc(it.detail)}</p>${it.action ? `<p class="diag-action">建议：${esc(it.action)}</p>` : ''}</div>`).join('');
  },
  async load(){
    if(!state.apiEnabled){
      const ov = $('#sysOverview');
      if(ov) ov.innerHTML = '<div class="sys-card"><div class="sc-label">当前状态</div><div class="sc-value" style="font-size:14px">静态演示模式</div><div class="sc-sub">连接 FastAPI 后端后显示健康、审计、配置与运行指标</div></div>';
      const a = $('#auditList'); if(a) a.innerHTML = '<div class="empty">静态演示模式无审计数据</div>';
      const c = $('#configVersions'); if(c) c.innerHTML = '<div class="empty">静态演示模式无配置版本</div>';
      const ig = $('#infraGrid'); if(ig) ig.innerHTML = '<div class="empty" style="grid-column:1/-1">静态演示模式：连接 FastAPI 后端后显示 PostgreSQL/对象存储/认证/评估治理面板</div>';
      const dg = $('#diagList'); if(dg) dg.innerHTML = '<div class="empty" style="grid-column:1/-1">静态演示模式：连接 FastAPI 后端后显示设备与通信健康诊断</div>';
      this.renderThresholds(null);
      return;
    }
    try {
      const [readyR, metricsR, auditR, cfgR, ctxR, evR, archR, diagR] = await Promise.allSettled([
        API.request('/api/ready'), API.request('/api/metrics'), API.request('/api/audit?limit=20'),
        API.request('/api/config/thresholds'), API.request('/api/auth/context'),
        API.request('/api/evaluation/summary'), API.request('/api/evidence/archives?limit=1'),
        API.request(API.withProject('/api/diagnostics'))
      ]);
      const ready = readyR.status === 'fulfilled' ? readyR.value : null;
      const metrics = metricsR.status === 'fulfilled' ? metricsR.value : null;
      const audit = auditR.status === 'fulfilled' ? auditR.value : null;
      const cfg = cfgR.status === 'fulfilled' ? cfgR.value : null;
      const ctx = ctxR.status === 'fulfilled' ? ctxR.value : null;
      const evalSummary = evR.status === 'fulfilled' ? evR.value : null;
      const archives = archR.status === 'fulfilled' ? archR.value : null;
      const diag = diagR.status === 'fulfilled' ? diagR.value : null;
      this.renderDiagnostics(diag);
      this.renderThresholds(cfg);
      this.renderInfra(ready, metrics, ctx, evalSummary, archives);
      const ov = $('#sysOverview');
      if(ov){
        const dbOk = ready?.checks?.database?.ok; const agentOk = ready?.checks?.agent?.ok;
        const cards = [
          { label:'服务健康 / 就绪', value: ready ? (ready.status === 'ok' ? '正常' : '降级') : '不可用', sub: `版本 ${ready?.version || '-'} · 数据库 ${dbOk ? 'OK' : '异常'} · Agent ${agentOk ? 'OK' : '异常'}`, cls: ready?.status === 'ok' ? 'ok' : 'warn' },
          { label:'运行指标', value: metrics ? `${metrics.alerts ? metrics.alerts.active : 0} 条未闭环` : '—', sub: `工程域 ${metrics?.domains ?? '-'} · 传感器采样 ${metrics?.sensor_samples ?? 0} · 审计 ${metrics?.audit_records ?? 0}`, cls: 'ok' },
          { label:'Agent 任务', value: metrics?.agent ? `${metrics.agent.tasks_total ?? 0} 个` : '—', sub: `工具调用 ${metrics?.agent?.tool_calls ?? 0} · 降级 ${metrics?.agent?.degraded_tasks ?? 0} · 注入防护 ${metrics?.agent?.tainted_tasks ?? 0}`, cls: (metrics?.agent?.tainted_tasks ? 'warn' : 'ok') },
          { label:'运行时长', value: metrics ? `${Math.round(metrics.uptime_s || 0)}s` : '—', sub: `阈值配置版本 ${cfg?.versions?.length ?? 0} 个 · 知识库 ${metrics?.agent?.knowledge_chunks ?? '-'} 段`, cls: 'ok' }
        ];
        ov.innerHTML = cards.map(c => `<div class="sys-card ${c.cls}"><div class="sc-label">${c.label}</div><div class="sc-value">${esc(String(c.value))}</div><div class="sc-sub">${esc(c.sub)}</div></div>`).join('');
      }
      const al = $('#auditList');
      if(al){
        const items = audit?.items || [];
        const tag = $('#auditCountTag'); if(tag) tag.textContent = `${items.length} 条`;
        al.innerHTML = items.length ? items.map(a => {
          const t = a.ts ? new Date(a.ts * 1000).toLocaleString('zh-CN', {hour12:false}) : '';
          const detail = typeof a.detail === 'string' ? a.detail : JSON.stringify(a.detail || {});
          return `<div class="audit-row"><div class="ar-top"><span class="ar-action">${esc(a.action)}</span><span>${esc(a.resource_type || '')}${a.resource_id ? ' · ' + esc(a.resource_id) : ''}</span><span class="ar-actor">${esc(a.actor || 'system')}</span></div><div class="ar-time">${esc(t)}</div><div class="ar-detail">${esc(detail.slice(0,180))}</div></div>`;
        }).join('') : '<div class="empty">暂无审计记录</div>';
      }
      const cv = $('#configVersions');
      if(cv){
        const versions = cfg?.versions || [];
        cv.innerHTML = versions.length ? versions.map(v => {
          const t = v.ts ? new Date(v.ts * 1000).toLocaleString('zh-CN', {hour12:false}) : '';
          const p = v.payload || {};
          return `<div class="audit-row"><div class="ar-top"><span class="ar-action">v${v.id}</span><span>${esc(v.actor || 'admin')}</span><span class="ar-actor">${esc(t)}</span><button type="button" class="alert-copy" data-config-rollback="${v.id}" style="margin-left:6px">回滚</button></div><div class="ar-detail">轴力速率 ${p.axial_rate_1h_pct ?? '-'}% · 回转半径 ${p.swing_radius_m ?? '-'} m · 机械安全间距 ${p.machine_distance_m ?? '-'} m · 坡道限速 ${p.ramp_speed_kmh ?? '-'} km/h</div></div>`;
        }).join('') : '<div class="empty">暂无阈值变更记录（当前为默认配置）</div>';
      }
    } catch(e){ toast('系统状态加载失败：' + (e.message || '请重试')); }
  }
};

/* ================= 命令面板 Ctrl/⌘+K ================= */
const CommandUI = {
  items: [], activeIdx: 0,
  build(){
    const pages = [
      ['态势总览','页面',()=>switchView('overview')], ['三维现场','页面',()=>switchView('twin')],
      ['视频巡检','页面',()=>switchView('cameras')], ['告警闭环','页面',()=>switchView('alerts')],
      ['监测数据','页面',()=>switchView('sensors')], ['安全图谱','页面',()=>switchView('graph')],
      ['系统中心','页面',()=>switchView('system')], ['设备台账','页面',()=>switchView('assets')],
      ['原型说明','页面',()=>switchView('about')]
    ];
    const actions = [
      ['打开安全助手','快捷',()=>{ AgentUI.toggle(true); }],
      ['自动演示开关','快捷',()=>{ switchView('overview'); $('#autoBtn')?.click(); }],
      ['导出当前告警台账','快捷',()=>{ switchView('alerts'); $('#exportAlertsBtn')?.click(); }],
      ['刷新安全图谱','快捷',()=>{ switchView('graph'); GraphUI.load(); }],
      ['刷新系统状态','快捷',()=>{ switchView('system'); SystemUI.load(); }],
      ['刷新设备心跳','快捷',()=>{ switchView('assets'); AssetsUI.load(); }],
      ['切换主题（昼间/夜间）','快捷',()=>{ ThemeUI.setTheme(ThemeUI.effective() === 'dark' ? 'light' : 'dark'); }]
    ];
    const domains = (state.domains || []).map(d => [`触发工程域：${d.name}`,'工程域',()=>{ switchView('overview'); triggerDomainDemo(d.id); }]);
    this.items = [...pages, ...actions, ...domains].map(([label, kind, run]) => ({label, kind, run}));
  },
  open(){ const el = $('#cmdk'); if(!el) return; this.build(); el.classList.add('open'); el.setAttribute('aria-hidden','false'); const i = $('#cmdkInput'); if(i){ i.value=''; i.focus(); } this.render(''); },
  close(){ const el = $('#cmdk'); if(!el) return; el.classList.remove('open'); el.setAttribute('aria-hidden','true'); },
  filter(q){ q = (q || '').trim().toLowerCase(); return this.items.filter(x => x.label.toLowerCase().includes(q)); },
  render(q){
    const list = this.filter(q); this.filtered = list; if(this.activeIdx >= list.length) this.activeIdx = 0;
    const host = $('#cmdkList'); if(!host) return;
    host.innerHTML = list.length ? list.map((x,i) => `<div class="cmdk-item ${i===this.activeIdx?'active':''}" data-cmdk-idx="${i}"><span>${esc(x.label)}</span><span class="ci-kind">${esc(x.kind)}</span></div>`).join('') : '<div class="empty">没有匹配的命令</div>';
  },
  run(idx){ const item = (this.filtered || [])[idx]; if(!item) return; this.close(); item.run(); },
  init(){
    const el = $('#cmdk'), input = $('#cmdkInput');
    input?.addEventListener('input', () => { this.activeIdx = 0; this.render(input.value); });
    input?.addEventListener('keydown', e => {
      if(e.key === 'ArrowDown'){ e.preventDefault(); this.activeIdx = Math.min((this.filtered || []).length - 1, this.activeIdx + 1); this.render(input.value); }
      else if(e.key === 'ArrowUp'){ e.preventDefault(); this.activeIdx = Math.max(0, this.activeIdx - 1); this.render(input.value); }
      else if(e.key === 'Enter'){ e.preventDefault(); this.run(this.activeIdx); }
    });
    $('#cmdkList')?.addEventListener('click', e => { const it = e.target.closest('[data-cmdk-idx]'); if(it) this.run(Number(it.dataset.cmdkIdx)); });
    el?.addEventListener('click', e => { if(e.target === el) this.close(); });
    document.addEventListener('keydown', e => {
      if((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k'){ e.preventDefault(); el?.classList.contains('open') ? this.close() : this.open(); }
      else if(e.key === 'Escape'){ this.close(); }
    });
  }
};

document.addEventListener('DOMContentLoaded', () => {});

/* ================= 安全助手：Badseed 风格任务/SSE/审批 ================= */
const AgentUI = {
  taskId: null,
  es: null,
  status: null,
  init(){
    const fab = $('#agentFab'), drawer = $('#agentDrawer'), close = $('#agentClose');
    if(!fab || !drawer) return;
    fab.addEventListener('click', () => this.toggle(true));
    close?.addEventListener('click', () => this.toggle(false));
    drawer.addEventListener('keydown', e => { if(e.key === 'Escape') this.toggle(false); });
    $('#agentSend')?.addEventListener('click', () => this.send());
    $('#agentInput')?.addEventListener('keydown', e => {
      if((e.ctrlKey || e.metaKey) && e.key === 'Enter'){ e.preventDefault(); this.send(); }
    });
    $('#agentModeSelect')?.addEventListener('change', () => this.renderBadges());
    $('#agentQuick')?.addEventListener('click', e => {
      const b = e.target.closest('[data-agent-prompt]'); if(!b) return;
      let p = b.dataset.agentPrompt;
      if(p === '解释最近一条未闭环告警'){
        const a = state.alerts.find(x => x.status !== '已销项');
        p = a ? `解释告警 ${a.id}` : '解释当前告警';
      }
      const input = $('#agentInput'); if(input) input.value = p;
      this.send();
    });
    $('#agentTask')?.addEventListener('click', e => {
      const b = e.target.closest('[data-agent-approval]'); if(!b) return;
      this.approve(Number(b.dataset.agentApproval), b.dataset.agentDecision);
    });
    this.refreshStatus();
  },
  toggle(open){
    const drawer = $('#agentDrawer'), fab = $('#agentFab');
    if(!drawer) return;
    drawer.classList.toggle('open', open);
    drawer.setAttribute('aria-hidden', open ? 'false' : 'true');
    if(fab) fab.setAttribute('aria-expanded', open ? 'true' : 'false');
    if(open && $('#agentInput') && state.apiEnabled) setTimeout(() => $('#agentInput').focus(), 180);
  },
  async refreshStatus(){
    if(!state.apiEnabled){
      this.status = null; this.renderBadges(); return;
    }
    try {
      this.status = await API.request('/api/agent/status');
    } catch(e) { this.status = null; }
    this.renderBadges();
  },
  renderBadges(){
    const m = $('#agentModelBadge'), api = $('#agentApiBadge'), mode = $('#agentModeBadge');
    if(!m || !api) return;
    if(!state.apiEnabled){
      m.textContent = '本地规则模式'; m.className = 'agent-badge';
      api.textContent = '静态演示模式'; api.className = 'agent-badge orange';
    } else if(this.status?.model_configured){
      m.textContent = '模型已配置 · ' + (this.status.model || ''); m.className = 'agent-badge green';
      api.textContent = 'Agent 在线'; api.className = 'agent-badge green';
    } else {
      m.textContent = '本地规则模式 · 未配置模型'; m.className = 'agent-badge orange';
      api.textContent = 'Agent 在线（降级）'; api.className = 'agent-badge green';
    }
    if(mode){
      const v = $('#agentModeSelect')?.value || 'confirm';
      mode.textContent = v === 'plan' ? '只读模式' : v === 'auto' ? '自动模式' : '确认模式';
      mode.className = 'agent-badge' + (v === 'plan' ? '' : v === 'auto' ? ' orange' : '');
    }
  },
  connect(taskId){
    if(this.es){ this.es.close(); this.es = null; }
    if(typeof EventSource === 'undefined') return;
    const es = new EventSource('/api/agent/tasks/' + encodeURIComponent(taskId) + '/stream');
    this.es = es;
    es.addEventListener('task', ev => {
      try {
        const data = JSON.parse(ev.data);
        if(data && data.task){ this.render(data.task); if(['done','error','cancelled'].includes(data.task.status)) this.closeStream(); }
      } catch(e){ console.warn('agent SSE parse failed', e); }
    });
    es.onerror = () => { /* EventSource 自动重连；终态时服务端关闭 */ };
  },
  closeStream(){ if(this.es){ this.es.close(); this.es = null; } },
  async send(){
    const input = $('#agentInput');
    const prompt = (input?.value || '').trim();
    if(!prompt) return;
    if(!state.apiEnabled){
      toast('当前为静态演示模式，连接 FastAPI 后端后可使用安全助手');
      return;
    }
    const btn = $('#agentSend'); if(btn) btn.disabled = true;
    try {
      const task = await API.request('/api/agent/tasks', {
        method:'POST', headers:{ 'Content-Type':'application/json' },
        body: JSON.stringify({ prompt, mode: $('#agentModeSelect')?.value || 'confirm' })
      });
      this.taskId = task.task.id;
      this.toggle(true);
      this.render(task.task);
      this.connect(this.taskId);
      if(input) input.value = '';
    } catch(e){
      toast('创建任务失败：' + (e.message || '请重试'));
    } finally { if(btn) btn.disabled = false; }
  },
  async approve(eventId, decision){
    if(!this.taskId) return;
    try {
      await API.request(`/api/agent/tasks/${encodeURIComponent(this.taskId)}/events/${eventId}/approval`, {
        method:'POST', headers:{ 'Content-Type':'application/json' }, body: JSON.stringify({ decision })
      });
      toast(decision === 'allow' ? '已允许该操作' : '已拒绝该操作');
    } catch(e){ toast('审批失败：' + (e.message || '请重试')); }
  },
  statusLabel(s){
    return ({ queued:'排队中', running:'执行中', waiting:'等待审批', done:'已完成', error:'失败', cancelled:'已取消',
      pending:'等待中', approved:'已允许', denied:'已拒绝' })[s] || s;
  },
  evTitle(type){
    return ({ tool_call:'工具调用', approval:'人工审批', 'security/prompt_guard':'提示注入防护', degraded:'降级',
      compact:'上下文压缩', text:'回答', usage:'用量', error:'错误', cancelled:'取消' })[type] || type;
  },
  render(task){
    const host = $('#agentTask'); if(!host || !task) return;
    const evs = task.events || [];
    const toolEvs = evs.filter(e => ['tool_call','approval','security/prompt_guard','degraded','compact','error'].includes(e.type));
    const bits = [];
    bits.push('<div class="agent-task-card">');
    bits.push(`<div class="agent-task-head"><b>${esc(task.id)}</b><span>${esc(this.statusLabel(task.status))}</span><span>${esc(task.role || 'safety')}</span>${task.degraded ? '<span class="agent-badge orange" style="margin-left:auto">本地规则模式</span>' : ''}${task.tainted ? '<span class="agent-badge red">注入防护已触发</span>' : ''}</div>`);
    if(task.status === 'waiting'){
      bits.push('<div style="padding:8px 10px 0"><div class="agent-live">工具写操作等待人工审批，请在下方审批卡中选择允许或拒绝。</div></div>');
    }
    if(toolEvs.length){
      bits.push('<div class="agent-events">');
      for(const e of toolEvs){
        const out = e.output ? (typeof e.output === 'string' ? e.output : JSON.stringify(e.output)) : '';
        const inp = e.input ? (typeof e.input === 'string' ? e.input : JSON.stringify(e.input)) : '';
        bits.push(`<div class="agent-event"><div class="agent-ev-top"><span class="agent-ev-type">${esc(this.evTitle(e.type))}${e.name ? ' · ' + esc(e.name) : ''}</span><span class="agent-ev-status ${esc(e.status || '')}">${esc(this.statusLabel(e.status || ''))}</span></div><div>${esc(e.summary || '')}</div>`);
        if(inp){ bits.push(`<details><summary style="cursor:pointer;font-size:10px;color:#6a7875">参数</summary><pre>${esc(inp)}</pre></details>`); }
        if(out){ bits.push(`<details><summary style="cursor:pointer;font-size:10px;color:#6a7875">结果</summary><pre>${esc(out)}</pre></details>`); }
        if(e.type === 'approval' && e.status === 'waiting'){
          bits.push(`<div class="agent-approval-actions"><button class="allow" data-agent-approval="${e.id}" data-agent-decision="allow" type="button">允许</button><button class="deny" data-agent-approval="${e.id}" data-agent-decision="deny" type="button">拒绝</button></div>`);
        }
        bits.push('</div>');
      }
      bits.push('</div>');
    }
    if(task.live_text && !task.result){
      bits.push(`<div style="padding:0 10px 10px"><div class="agent-live">${esc(task.live_text)}</div></div>`);
    }
    if(task.result){
      bits.push(`<div style="padding:0 10px 10px"><div class="agent-answer">${esc(task.result)}</div></div>`);
    }
    if(task.error && task.status === 'error'){
      bits.push(`<div style="padding:0 10px 10px"><div class="agent-event"><div class="agent-ev-top"><span class="agent-ev-type">错误</span></div>${esc(task.error)}</div></div>`);
    }
    bits.push('</div>');
    host.innerHTML = bits.join('');
    const body = $('#agentBody'); if(body) body.scrollTop = body.scrollHeight;
  }
};


/* ================= 批次 2：设备台账 / 证据回放 / 联动 ================= */
function fmtHeartbeatAge(sec){
  const s = Math.max(0, Number(sec) || 0);
  if(s < 60) return `${Math.round(s)} 秒前`;
  if(s < 3600) return `${Math.round(s / 60)} 分钟前`;
  if(s < 86400) return `${(s / 3600).toFixed(1)} 小时前`;
  return `${(s / 86400).toFixed(1)} 天前`;
}
function domainLabel(id){ return (state.domains.find(d => d.id === id) || {}).name || (id === 'deep_pit' ? '深基坑工程' : id || '—'); }

const AssetsUI = {
  items: [], summary: {}, filters: { search: '', kind: '', status: '' },
  init(){
    const search = $('#assetSearch'), kind = $('#assetKindFilter'), status = $('#assetStatusFilter');
    search?.addEventListener('input', () => { this.filters.search = search.value; this.renderList(); });
    kind?.addEventListener('change', () => { this.filters.kind = kind.value; this.renderList(); });
    status?.addEventListener('change', () => { this.filters.status = status.value; this.renderList(); });
    $('#assetFilterReset')?.addEventListener('click', () => {
      this.filters = { search: '', kind: '', status: '' };
      if(search) search.value = ''; if(kind) kind.value = ''; if(status) status.value = '';
      this.renderList();
    });
    $('#assetRefreshBtn')?.addEventListener('click', () => this.load());
  },
  kindLabel(k){ return ({ camera: '摄像头', sensor: '监测点', gateway: '边缘网关' })[k] || k; },
  async load(){
    if(!state.apiEnabled){
      const sum = $('#assetSummary');
      if(sum) sum.innerHTML = '<div class="sys-card"><div class="sc-label">当前状态</div><div class="sc-value" style="font-size:14px">静态演示模式</div><div class="sc-sub">连接 FastAPI 后端后显示设备台账与心跳状态</div></div>';
      const list = $('#assetList'); if(list) list.innerHTML = '<div class="empty">静态演示模式无设备台账</div>';
      return;
    }
    try {
      const d = await API.request('/api/assets');
      this.items = d.items || []; this.summary = d.summary || {};
      this.renderSummary(); this.renderList();
    } catch(e){
      const list = $('#assetList'); if(list) list.innerHTML = '<div class="empty">设备台账加载失败：' + esc(e.message || '请重试') + '</div>';
    }
  },
  renderSummary(){
    const s = this.summary || {}; const k = s.by_kind || {};
    const host = $('#assetSummary'); if(!host) return;
    host.innerHTML = `
      <div class="sys-card"><div class="sc-label">资产总数</div><div class="sc-value">${s.total ?? 0}</div><div class="sc-sub">摄像头 ${k.camera ?? 0} · 监测点 ${k.sensor ?? 0} · 网关 ${k.gateway ?? 0}</div></div>
      <div class="sys-card ok"><div class="sc-label">在线设备</div><div class="sc-value">${s.online ?? 0}</div><div class="sc-sub">心跳间隔 ≤ 300 秒</div></div>
      <div class="sys-card warn"><div class="sc-label">心跳延迟</div><div class="sc-value">${s.stale ?? 0}</div><div class="sc-sub">300–900 秒未上报 · 建议巡检</div></div>
      <div class="sys-card bad"><div class="sc-label">离线设备</div><div class="sc-value">${s.offline ?? 0}</div><div class="sc-sub">&gt; 900 秒未上报 · 优先排查</div></div>`;
  },
  filtered(){
    const q = (this.filters.search || '').trim().toLowerCase();
    return this.items.filter(a => {
      if(this.filters.kind && a.kind !== this.filters.kind) return false;
      if(this.filters.status && a.status !== this.filters.status) return false;
      if(q){
        const hay = [a.id, a.name, a.kind, a.location, a.domain, domainLabel(a.domain), JSON.stringify(a.meta || {})].join(' ').toLowerCase();
        if(!hay.includes(q)) return false;
      }
      return true;
    });
  },
  renderList(){
    const host = $('#assetList'); if(!host) return;
    const list = this.filtered(); const tag = $('#assetCountTag');
    if(tag) tag.textContent = `显示 ${list.length} / ${this.items.length} 台`;
    host.innerHTML = list.length ? list.map(a => {
      const meta = a.meta || {};
      const metaBits = [];
      if(meta.protocol) metaBits.push(meta.protocol);
      if(meta.resolution) metaBits.push(meta.resolution);
      if(meta.sensor_kind) metaBits.push(meta.sensor_kind);
      if(meta.firmware) metaBits.push('fw ' + meta.firmware);
      return `<div class="asset-row">
        <span class="asset-kind ${esc(a.kind)}">${esc(this.kindLabel(a.kind))}</span>
        <div class="asset-main"><b>${esc(a.name)}</b><span>${esc(a.id)} · ${esc(domainLabel(a.domain))}${metaBits.length ? ' · ' + esc(metaBits.join(' · ')) : ''}</span></div>
        <div class="asset-loc">${esc(a.location || '—')}</div>
        <div><div class="asset-hb">${esc(fmtHeartbeatAge(a.heartbeat_age_s))}</div><span class="asset-status ${esc(a.status)}">${esc(a.status_label || a.status)}</span></div>
        <div class="asset-actions"><button type="button" class="asset-hb-btn" data-asset-hb="${esc(a.id)}">发送心跳</button></div>
      </div>`;
    }).join('') : '<div class="empty">没有匹配的设备，试试重置筛选</div>';
  },
  async heartbeat(id){
    try {
      await API.request('/api/assets/' + encodeURIComponent(id) + '/heartbeat', {
        method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({actor:'web-operator'})
      });
      toast('已收到 ' + id + ' 心跳并写入审计');
      await this.load();
    } catch(e){ toast('心跳上报失败：' + (e.message || '请重试')); }
  }
};

const EvidenceUI = {
  data: null, chart: null, playing: false, raf: null, progress: 0, snapIndex: 0, alertId: null,
  init(){
    $('#evClose')?.addEventListener('click', () => this.close());
    $('#evPlayBtn')?.addEventListener('click', () => this.togglePlay());
    $('#evScrub')?.addEventListener('input', e => { this.stop(); this.setProgress(Number(e.target.value) / 100); });
    $('#evCopyJson')?.addEventListener('click', () => this.copyJson());
    $('#evArchiveBtn')?.addEventListener('click', () => this.archive());
    $('#evDownloadBtn')?.addEventListener('click', () => this.download());
    $('#evidenceModal')?.addEventListener('click', e => { if(e.target.id === 'evidenceModal') this.close(); });
    $('#evSnapshots')?.addEventListener('click', e => {
      const b = e.target.closest('[data-ev-snap]'); if(!b) return;
      this.snapIndex = Number(b.dataset.evSnap) || 0;
      $$('#evSnapshots [data-ev-snap]').forEach(x => x.classList.toggle('active', Number(x.dataset.evSnap) === this.snapIndex));
      this.setProgress(0);
    });
    document.addEventListener('keydown', e => { if(e.key === 'Escape' && $('#evidenceModal')?.classList.contains('open')) this.close(); });
    window.addEventListener('resize', () => {
      if(this.chart) this.chart.resize();
      if($('#evidenceModal')?.classList.contains('open')) this.draw(this.progress);
    });
  },
  async open(alertId){
    if(!alertId) return;
    if(!state.apiEnabled){ toast('连接 FastAPI 后端后可查看证据回放'); return; }
    this.alertId = alertId; this.stop(); this.progress = 0; this.snapIndex = 0; this.data = null;
    const modal = $('#evidenceModal'); if(!modal) return;
    modal.classList.add('open'); modal.setAttribute('aria-hidden', 'false');
    $('#evTitle').textContent = '告警证据回放'; $('#evMeta').textContent = '加载证据包…';
    const ab = $('#evArchiveBtn'); if(ab){ ab.disabled = false; ab.textContent = '归档证据'; }
    $('#evTimeline').innerHTML = '<div class="empty">加载中…</div>';
    $('#evClips').innerHTML = '<div class="empty">加载中…</div>'; $('#evClipCount').textContent = '0 个';
    $('#evSnapshots').innerHTML = '<div class="empty">加载中…</div>';
    $('#evStats').innerHTML = ''; $('#evJson').textContent = '{}';
    $('#evSensorChart').innerHTML = '<div class="empty">加载中…</div>';
    try {
      const d = await API.request('/api/alerts/' + encodeURIComponent(alertId) + '/evidence');
      if(this.alertId !== alertId) return;
      if(!Array.isArray(d.clips)){
        try { const c = await API.request('/api/alerts/' + encodeURIComponent(alertId) + '/clips'); d.clips = c.items || []; } catch(e){ d.clips = []; }
      }
      this.data = d;
      this.snapIndex = Math.max(0, (d.snapshots || []).length - 1);
      this.render();
    } catch(e){
      $('#evMeta').textContent = '证据加载失败：' + (e.message || '请重试');
      $('#evTimeline').innerHTML = '<div class="empty">无法加载证据包</div>';
      toast('证据加载失败：' + (e.message || '请重试'));
    }
  },
  close(){
    this.stop();
    if(this.chart){ try { this.chart.dispose(); } catch(e){} this.chart = null; }
    const m = $('#evidenceModal'); if(m){ m.classList.remove('open'); m.setAttribute('aria-hidden', 'true'); }
  },
  togglePlay(){
    if(!this.data) return;
    if(this.playing){ this.stop(); return; }
    if(this.progress >= 1) this.setProgress(0);
    this.playing = true;
    const btn = $('#evPlayBtn'); if(btn) btn.textContent = '⏸ 暂停';
    const duration = 8000; const started = performance.now() - this.progress * duration;
    const tick = now => {
      if(!this.playing) return;
      const p = Math.min(1, (now - started) / duration);
      this.setProgress(p);
      if(p >= 1){ this.stop(); return; }
      this.raf = requestAnimationFrame(tick);
    };
    this.raf = requestAnimationFrame(tick);
  },
  stop(){
    this.playing = false;
    if(this.raf){ cancelAnimationFrame(this.raf); this.raf = null; }
    const b = $('#evPlayBtn'); if(b) b.textContent = '▶ 播放回放';
  },
  setProgress(p){
    this.progress = Math.max(0, Math.min(1, p));
    const sc = $('#evScrub'); if(sc) sc.value = String(Math.round(this.progress * 100));
    const tm = $('#evTime'); if(tm) tm.textContent = `00:${String(Math.floor(this.progress * 10)).padStart(2, '0')} / 00:10`;
    this.draw(this.progress);
  },
  actionLabel(action){
    return ({
      'alert.created':'告警触发', 'alert.confirm':'确认告警', 'alert.start':'开始处置', 'alert.close':'确认销项',
      'agent.dispatch':'Agent 派单', 'config.thresholds.update':'修改阈值', 'config.thresholds.rollback':'回滚阈值'
    })[action] || action;
  },
  render(){
    const d = this.data, a = d.alert || {}, ev = d.evidence || {};
    $('#evTitle').textContent = a.title || '告警证据回放';
    $('#evMeta').textContent = `${a.id || ''} · ${domainLabel(a.domain)} · ${a.camera_id || '—'} · ${a.status_label || a.status || ''} · 置信度 ${typeof a.confidence === 'number' ? a.confidence.toFixed(2) : '—'}`;
    $('#evBadge').textContent = `${a.rule || 'rule'} · 证据片段`;
    const evValue = ev.distance_m != null ? `距离 ${ev.distance_m} m` : (ev.value != null ? `${ev.value} ${ev.unit || ''}` : '—');
    const stats = [
      ['触发规则', a.rule || '—'],
      ['置信度', typeof a.confidence === 'number' ? a.confidence.toFixed(2) : '—'],
      ['关键证据', evValue],
      ['证据快照', `${(d.snapshots || []).length} 帧`]
    ];
    $('#evStats').innerHTML = stats.map(x => `<div class="ev-stat"><span>${esc(x[0])}</span><b>${esc(String(x[1]))}</b></div>`).join('');
    const tl = d.timeline || [];
    $('#evTimeline').innerHTML = tl.length ? tl.map(t => {
      const ts = t.ts ? new Date(Number(t.ts) * 1000).toLocaleTimeString('zh-CN', {hour12:false}) : '--:--:--';
      let detail = '';
      if(t.detail && typeof t.detail === 'object'){
        detail = Object.entries(t.detail).filter(([,v]) => v !== null && v !== undefined && v !== '').map(([k,v]) => `${k}=${typeof v === 'object' ? JSON.stringify(v) : v}`).join(' · ');
      } else detail = String(t.detail || '');
      return `<div class="ev-tl-row"><span class="ev-tl-time">${esc(ts)}</span><div class="ev-tl-body"><b>${esc(this.actionLabel(t.action) || t.action || '')}</b> <span>${esc(t.actor || 'system')}${detail ? ' · ' + esc(detail.slice(0, 140)) : ''}</span></div></div>`;
    }).join('') : '<div class="empty">暂无时间线记录</div>';
    const snaps = d.snapshots || [];
    const scount = $('#evSnapshotCount'); if(scount) scount.textContent = `${snaps.length} 帧`;
    $('#evSnapshots').innerHTML = snaps.length ? snaps.map((sn, i) => {
      const ts = sn.ts ? new Date(Number(sn.ts) * 1000).toLocaleTimeString('zh-CN', {hour12:false}) : '--:--:--';
      const p = sn.payload || {};
      return `<button type="button" class="ev-snap-btn ${i === this.snapIndex ? 'active' : ''}" data-ev-snap="${i}"><b>${esc(p.camera_id || a.camera_id || 'CAM')} · ${esc(sn.kind || 'frame')}</b><span>${esc(ts)}</span></button>`;
    }).join('') : '<div class="empty">该告警没有帧快照，仅显示结构化证据</div>';
    $('#evJson').textContent = JSON.stringify({ alert: {id:a.id, title:a.title, rule:a.rule, severity:a.severity, status:a.status, camera_id:a.camera_id, created_at:a.created_at}, evidence: ev, snapshots: snaps.map(x => ({ts:x.ts, kind:x.kind, payload:x.payload})) }, null, 2);
    this.renderClips(d);
    this.renderSensorChart(d);
    this.setProgress(0);
  },
  renderClips(d){
    const box = $('#evClips'), count = $('#evClipCount'); if(!box) return;
    const clips = Array.isArray(d.clips) ? d.clips : [];
    if(count) count.textContent = `${clips.length} 个`;
    if(!clips.length){ box.innerHTML = '<div class="empty">该告警暂无本地证据片段（摄像头触发事件后自动录制，或片段文件已清理）</div>'; return; }
    box.innerHTML = clips.map(c => {
      const ts = c.started_at ? new Date(Number(c.started_at) * 1000).toLocaleTimeString('zh-CN', {hour12:false}) : '--:--:--';
      const kb = c.size_bytes ? Math.round(Number(c.size_bytes) / 1024) + ' KB' : '';
      const snap = c.snapshot_url ? `<img class="ev-clip-thumb" src="${esc(c.snapshot_url)}" alt="触发帧快照" loading="lazy">` : '';
      const links = [
        c.clip_url ? `<a href="${esc(c.clip_url)}" target="_blank" rel="noopener">下载 MP4 片段</a>` : '',
        c.snapshot_url ? `<a href="${esc(c.snapshot_url)}" target="_blank" rel="noopener">查看触发帧</a>` : ''
      ].filter(Boolean).join('');
      return `<div class="ev-clip-row">${snap}<div class="ev-clip-info"><b>${esc(String(c.event_key || c.clip_id || '证据片段'))}</b><span>${esc(c.camera_id || '')} · ${ts} · ${c.frames || 0} 帧${kb ? ' · ' + kb : ''}</span><div class="ev-clip-links">${links || '<span>暂无可下载文件</span>'}</div></div></div>`;
    }).join('');
  },
  renderSensorChart(d){
    const host = $('#evSensorChart'); if(!host) return;
    if(this.chart){ try { this.chart.dispose(); } catch(e){} this.chart = null; }
    host.innerHTML = '';
    const sid = d.sensor_id;
    const label = $('#evSensorLabel'); if(label) label.textContent = sid ? `测点 ${sid} · ±6h` : '无关联测点';
    const series = d.sensor_series || [];
    if(!series.length){ host.innerHTML = '<div class="empty">该告警没有关联传感器时序（视频/规则类告警）</div>'; return; }
    if(!window.echarts){ host.innerHTML = '<div class="empty">ECharts 未加载</div>'; return; }
    this.chart = echarts.init(host);
    const isDark = document.documentElement.dataset.theme === 'dark';
    const labels = series.map(x => new Date(Number(x.timestamp) * 1000).toLocaleTimeString('zh-CN', {hour12:false}));
    const vals = series.map(x => Number(x.value));
    const unit = series[0].unit || '';
    this.chart.setOption({
      backgroundColor: 'transparent',
      grid: {left: 44, right: 12, top: 18, bottom: 26},
      tooltip: {trigger:'axis', formatter: p => `${p[0].axisValue}<br/>${p[0].data} ${unit}`},
      xAxis: {type:'category', data: labels, axisLabel:{color: isDark ? '#9bb1af' : '#5f6e70', fontSize:9}, axisLine:{lineStyle:{color: isDark ? '#274047' : '#d9dfda'}}},
      yAxis: {type:'value', scale:true, axisLabel:{color: isDark ? '#9bb1af' : '#5f6e70', fontSize:9}, splitLine:{lineStyle:{color: isDark ? '#1f363d' : '#e9ece7'}}},
      series: [{type:'line', data: vals, smooth:true, symbol:'circle', symbolSize:4, lineStyle:{color:'#e8590c', width:2}, itemStyle:{color:'#e8590c'}, areaStyle:{color:'rgba(232,89,12,.12)'}}]
    });
    setTimeout(() => this.chart && this.chart.resize(), 60);
  },
  draw(progress){
    const cv = $('#evCanvas'); if(!cv) return;
    const rect = cv.getBoundingClientRect(); if(rect.width < 10 || rect.height < 10) return;
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    if(cv.width !== Math.round(rect.width * dpr) || cv.height !== Math.round(rect.height * dpr)){
      cv.width = Math.round(rect.width * dpr); cv.height = Math.round(rect.height * dpr);
    }
    const ctx = cv.getContext('2d'); const W = rect.width, H = rect.height;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    const g = ctx.createLinearGradient(0, 0, W, H); g.addColorStop(0, '#09171b'); g.addColorStop(1, '#102a31');
    ctx.fillStyle = g; ctx.fillRect(0, 0, W, H);
    ctx.strokeStyle = 'rgba(160,190,190,.07)'; ctx.lineWidth = 1;
    for(let x = 0; x < W; x += 40){ ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, H); ctx.stroke(); }
    for(let y = 0; y < H; y += 40){ ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(W, y); ctx.stroke(); }
    const d = this.data || {}; const a = d.alert || {};
    const snaps = d.snapshots || []; const snap = snaps[this.snapIndex]; const payload = snap?.payload || {};
    const cam = payload.camera_id || a.camera_id || 'CAM';
    const tsText = snap?.ts ? new Date(Number(snap.ts) * 1000).toLocaleTimeString('zh-CN', {hour12:false}) : '';
    ctx.fillStyle = '#e8f2ef'; ctx.font = '600 12px "IBM Plex Mono",monospace';
    ctx.fillText(`${cam} · ${tsText}`, 16, 78);
    ctx.fillStyle = '#9bb1af'; ctx.font = '10px "IBM Plex Mono",monospace';
    ctx.fillText(`EVIDENCE SNAPSHOT · ${String(Math.round(progress * 100)).padStart(2,'0')}%`, 16, 94);
    const areaX = 20, areaY = 108, areaW = W - 40, areaH = H - 162;
    // 证据回放底图：按摄像头复用现场演示底图，叠加暗角与扫描线，检测框绘制在其上
    const bgKey = String(cam).includes('02') ? 'asset-cam02' : (String(cam).includes('03') ? 'asset-cam03' : 'asset-cam01');
    const bgImg = document.getElementById(bgKey);
    ctx.save(); ctx.beginPath(); ctx.rect(areaX, areaY, areaW, areaH); ctx.clip();
    if(!drawImageCover(ctx, bgImg, areaX, areaY, areaW, areaH)){
      const bg = ctx.createLinearGradient(areaX, areaY, areaX + areaW, areaY + areaH);
      bg.addColorStop(0, '#11272d'); bg.addColorStop(1, '#1b3c43'); ctx.fillStyle = bg; ctx.fillRect(areaX, areaY, areaW, areaH);
    }
    const vig = ctx.createRadialGradient(W / 2, areaY + areaH / 2, Math.min(areaW, areaH) * .25, W / 2, areaY + areaH / 2, Math.max(areaW, areaH) * .75);
    vig.addColorStop(0, 'rgba(4,12,16,.06)'); vig.addColorStop(1, 'rgba(4,12,16,.56)'); ctx.fillStyle = vig; ctx.fillRect(areaX, areaY, areaW, areaH);
    ctx.fillStyle = 'rgba(255,255,255,.018)';
    for(let y = areaY; y < areaY + areaH; y += 5) ctx.fillRect(areaX, y, areaW, 1);
    ctx.restore();
    // 取景角标
    ctx.save(); ctx.strokeStyle = 'rgba(190,230,224,.55)'; ctx.lineWidth = 1.4;
    const bl = 18;
    [[areaX, areaY, 1, 1], [areaX + areaW, areaY, -1, 1], [areaX, areaY + areaH, 1, -1], [areaX + areaW, areaY + areaH, -1, -1]].forEach(([px, py, sx, sy]) => {
      ctx.beginPath(); ctx.moveTo(px + sx * bl, py); ctx.lineTo(px, py); ctx.lineTo(px, py + sy * bl); ctx.stroke();
    });
    ctx.fillStyle = 'rgba(232,242,239,.62)'; ctx.font = '9px "IBM Plex Mono",monospace'; ctx.textAlign = 'right';
    ctx.fillText('EVIDENCE FRAME · AI 演示底图', areaX + areaW - 10, areaY + 16); ctx.textAlign = 'left';
    ctx.restore();
    const dets = Array.isArray(payload.detections) ? payload.detections : [];
    const ev = payload.evidence || d.evidence || a.evidence || {};
    if(dets.length){
      const scale = Math.min(areaW / 960, areaH / 540);
      const ox = areaX + (areaW - 960 * scale) / 2, oy = areaY + (areaH - 540 * scale) / 2;
      ctx.strokeStyle = 'rgba(160,190,190,.18)'; ctx.strokeRect(ox, oy, 960 * scale, 540 * scale);
      dets.forEach(det => {
        const b = det.bbox; if(!Array.isArray(b) || b.length < 4) return;
        const x = ox + Number(b[0]) * scale, y = oy + Number(b[1]) * scale;
        const w = (Number(b[2]) - Number(b[0])) * scale, h = (Number(b[3]) - Number(b[1])) * scale;
        const isPerson = ['person', 'worker', 'no_helmet'].includes(det.label);
        ctx.strokeStyle = isPerson ? '#ffd43b' : '#ff6b6b'; ctx.lineWidth = 2; ctx.strokeRect(x, y, w, h);
        const label = `${det.track_id || ''} ${det.label || ''} ${typeof det.confidence === 'number' ? det.confidence.toFixed(2) : ''}`.trim();
        ctx.font = '10px "IBM Plex Mono",monospace'; const tw = ctx.measureText(label).width + 8;
        const ly = Math.max(areaY, y - 18); ctx.fillStyle = 'rgba(6,16,20,.82)'; ctx.fillRect(x, ly, tw, 16);
        ctx.fillStyle = '#f4fbf8'; ctx.fillText(label, x + 4, ly + 12);
      });
    } else if(Number.isFinite(Number(ev.distance_m))){
      const cx = W * 0.5 - 30, cy = areaY + areaH * 0.52;
      const radius = Math.min(areaH * 0.36, Math.max(42, Number(ev.swing_radius_m || 6.5) * 10));
      ctx.strokeStyle = 'rgba(255,107,107,.75)'; ctx.lineWidth = 1.5; ctx.setLineDash([5, 4]);
      ctx.beginPath(); ctx.arc(cx, cy, radius, 0, Math.PI * 2); ctx.stroke(); ctx.setLineDash([]);
      ctx.fillStyle = '#c92a2a'; ctx.beginPath(); ctx.arc(cx, cy, 12, 0, Math.PI * 2); ctx.fill();
      const ratio = Math.min(1, Number(ev.distance_m) / Math.max(0.1, Number(ev.swing_radius_m || 6.5)));
      const px = cx + Math.cos(-0.35) * radius * ratio, py = cy + Math.sin(-0.35) * radius * ratio;
      ctx.strokeStyle = '#ffd43b'; ctx.lineWidth = 1.5; ctx.beginPath(); ctx.moveTo(cx, cy); ctx.lineTo(px, py); ctx.stroke();
      ctx.fillStyle = '#ffd43b'; ctx.beginPath(); ctx.arc(px, py, 7, 0, Math.PI * 2); ctx.fill();
      ctx.fillStyle = '#dcece8'; ctx.font = '11px "IBM Plex Mono",monospace';
      ctx.fillText(`distance ${ev.distance_m} m / radius ${ev.swing_radius_m || '-'} m`, areaX, H - 56);
    } else {
      ctx.fillStyle = '#dcece8'; ctx.font = '600 14px sans-serif'; ctx.textAlign = 'center';
      ctx.fillText(a.title || '告警摘要', W / 2, H * 0.46);
      ctx.fillStyle = '#9bb1af'; ctx.font = '11px sans-serif';
      const detail = String(a.detail || '').slice(0, 46);
      ctx.fillText(detail, W / 2, H * 0.46 + 24);
      ctx.textAlign = 'left';
    }
    const chips = [];
    if(ev.distance_m != null) chips.push(`distance ${ev.distance_m} m`);
    if(ev.threshold_m != null) chips.push(`limit ${ev.threshold_m} m`);
    if(ev.swing_radius_m != null) chips.push(`radius ${ev.swing_radius_m} m`);
    if(ev.value != null) chips.push(`value ${ev.value} ${ev.unit || ''}`);
    if(ev.kind) chips.push(String(ev.kind));
    if(chips.length){
      ctx.font = '10px "IBM Plex Mono",monospace'; ctx.fillStyle = '#c7dbd7';
      ctx.fillText(chips.join('  ·  '), 16, H - 56);
    }
    const sx = 14 + progress * (W - 28);
    ctx.strokeStyle = 'rgba(255,146,43,.86)'; ctx.lineWidth = 1.5;
    ctx.beginPath(); ctx.moveTo(sx, 102); ctx.lineTo(sx, H - 42); ctx.stroke();
    ctx.fillStyle = 'rgba(255,146,43,.95)'; ctx.fillRect(sx - 2, 102, 4, 2);
    ctx.fillStyle = 'rgba(255,255,255,.12)'; ctx.fillRect(14, H - 28, W - 28, 4);
    ctx.fillStyle = '#ff922b'; ctx.fillRect(14, H - 28, (W - 28) * progress, 4);
  },
  async archive(){
    if(!this.alertId || !this.data) return;
    const btn = $('#evArchiveBtn'); if(btn) btn.disabled = true;
    try {
      const r = await API.request('/api/alerts/' + encodeURIComponent(this.alertId) + '/evidence/archive', {
        method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({note:'前端证据回放归档'})
      });
      const key = r.archive?.key || '';
      if(btn){ btn.textContent = '已归档 ✓'; }
      toast('证据已归档：' + key);
    } catch(e){
      if(btn) btn.disabled = false;
      toast('归档失败：' + (e.message || '请重试'));
    }
  },
  download(){
    const cv = $('#evCanvas'); if(!cv) return;
    try {
      const a = document.createElement('a');
      a.download = `${this.alertId || 'alert'}-evidence.png`;
      a.href = cv.toDataURL('image/png');
      document.body.appendChild(a); a.click(); a.remove();
      toast('已导出当前证据帧图片');
    } catch(e){ toast('导出证据图失败'); }
  },
  async copyJson(){
    const text = $('#evJson')?.textContent || '{}';
    const done = () => toast('证据 JSON 已复制到剪贴板');
    try {
      if(navigator.clipboard && navigator.clipboard.writeText){ await navigator.clipboard.writeText(text); done(); }
      else fallbackCopy(text, done);
    } catch(e){ fallbackCopy(text, done); }
  }
};

function initBatch2(){
  SystemUI.init();
  (function tokenUI(){
    const inp = $('#apiTokenInput'), tag = $('#authTokenTag');
    const sync = () => { const t = API.token(); if(inp && !inp.value) inp.value = ''; if(tag){ tag.textContent = t ? '已设置' : '未设置'; tag.className = 'tag ' + (t ? 'green' : ''); } };
    $('#apiTokenSave')?.addEventListener('click', () => {
      const v = (inp?.value || '').trim();
      try { v ? localStorage.setItem('ps_api_token', v) : localStorage.removeItem('ps_api_token'); } catch(e){}
      sync(); if(inp) inp.value = '';
      toast(v ? '访问令牌已保存到本机，刷新后生效' : '访问令牌已清除');
      if(state.apiEnabled) API.init();
    });
    $('#apiTokenClear')?.addEventListener('click', () => {
      try { localStorage.removeItem('ps_api_token'); } catch(e){}
      if(inp) inp.value=''; sync(); toast('访问令牌已清除');
    });
    sync();
  })();
  AssetsUI.init();
  EvidenceUI.init();
  document.addEventListener('click', e => {
    const evBtn = e.target.closest('[data-alert-evidence]');
    if(evBtn){ e.preventDefault(); EvidenceUI.open(evBtn.dataset.alertEvidence); return; }
    const hb = e.target.closest('[data-asset-hb]');
    if(hb){ e.preventDefault(); AssetsUI.heartbeat(hb.dataset.assetHb); return; }
    const rb = e.target.closest('[data-config-rollback]');
    if(rb){ e.preventDefault(); SystemUI.rollbackThreshold(Number(rb.dataset.configRollback)); return; }
    const ga = e.target.closest('[data-graph-action]');
    if(ga){
      const id = ga.dataset.id || '';
      if(ga.dataset.graphAction === 'evidence') EvidenceUI.open(id);
      else if(ga.dataset.graphAction === 'sensor'){ state.sensorFocus = id; switchView('sensors'); toast('已联动监测数据：' + id); }
      else if(ga.dataset.graphAction === 'alert'){ state.alertSearch = id; const se = $('#alertSearch'); if(se) se.value = id; switchView('alerts'); }
      return;
    }
    const sfc = e.target.closest('[data-sensor-focus-clear]');
    if(sfc){ state.sensorFocus = ''; renderSensors(); }
  });
}

/* ================= 启动 ================= */
ThemeUI.init();
initFiltersMenus();
CommandUI.init();
initBatch2();
renderAll();
renderDomainBar();
switchView('overview');
AgentUI.init();
LiveCamerasUI.init();
API.init();
window.addEventListener('pit-view', e => {
  if(e.detail === 'graph') GraphUI.load();
  if(e.detail === 'system') SystemUI.load();
  if(e.detail === 'assets') AssetsUI.load();
});
$('#graphRefreshBtn')?.addEventListener('click', () => GraphUI.load());
$('#graphDomainSelect')?.addEventListener('change', e => { GraphUI.domain = e.target.value; GraphUI.load(); });
$('#systemRefreshBtn')?.addEventListener('click', () => SystemUI.load());
$('#infraRefreshBtn')?.addEventListener('click', () => SystemUI.load());
