/* 基坑哨兵 · HSE 管理台（零构建，原生 JS）。所有操作走同源 API，使用当前登录会话 Cookie。 */
(() => {
  "use strict";
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => [...r.querySelectorAll(s)];
  const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const fmt = (ts) => {
    if (ts === null || ts === undefined || ts === "") return "—";
    const d = new Date(Number(ts) * 1000);
    return Number.isNaN(d.getTime()) ? "—" : d.toLocaleString("zh-CN", { month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit" });
  };
  const day = (ts) => (ts ? new Date(Number(ts) * 1000).toLocaleDateString("zh-CN") : "—");
  const S = { tab: "overview", project: "default", busy: false, pendingRefresh: false, cache: {}, personnelFilter: "all", hazardFilter: "all" };
  const TAB_META = {
    overview: ["HSE 总览与提醒", "证书到期、工单逾期与作业票到期聚合"],
    personnel: ["人员与证书培训", "人员台账、证书到期状态与三级安全教育记录"],
    inspections: ["安全巡检", "模板化巡检、逐项不符合项与签名记录"],
    hazards: ["危险源辨识", "5×5 风险矩阵自动分级与受控状态"],
    permits: ["作业票管理", "动火 / 有限空间 / 高处 / 吊装 / 开挖 / 临时用电审批"],
    incidents: ["事故与险情调查", "分级、时间线、根因与纠正措施"],
    capa: ["整改复核", "工单 CAPA：复核人 + 复核说明后才能关闭"],
    regulatory: ["监管平台上报", "浙江智安工兵 RSK 编码导出、载荷预览与可配置上报回执"],
  };
  const roleLabel = { worker: "作业人员", safety_officer: "安全员", manager: "管理人员", special: "特种作业", other: "其他" };
  const certLabel = { safety_officer: "安全员证", special_operation: "特种作业证", three_level_education: "三级教育", other: "其他证书" };
  const statePill = { valid: ["ok", "有效"], expiring: ["warn", "临期"], expired: ["bad", "已过期"] };
  const permitLabel = { hot_work: "动火作业", confined_space: "有限空间", height: "高处作业", lifting: "吊装作业", excavation: "开挖作业", electrical: "临时用电" };
  const permitState = { pending: ["warn", "待审批"], approved: ["ok", "已批准"], rejected: ["bad", "已驳回"], revoked: ["muted", "已吊销"] };
  const riskLabel = { high: ["bad", "高风险"], medium: ["warn", "中风险"], low: ["ok", "低风险"] };
  const incLevel = { near_miss: ["muted", "未遂事件"], minor: ["warn", "一般事故"], major: ["bad", "较大事故"], fatal: ["bad", "重大事故"] };
  const incState = { open: ["warn", "待处理"], investigating: ["blue", "调查中"], closed: ["ok", "已结案"] };
  const woState = { open: ["warn", "待整改"], in_progress: ["blue", "整改中"], closed: ["ok", "已复核"] };
  const regState = { submitted: ["ok", "已受理"], failed: ["bad", "上报失败"], not_configured: ["muted", "未配置通道"], preview: ["blue", "仅预览"], empty: ["muted", "无记录"] };

  function toast(msg, err = false) {
    const el = document.createElement("div");
    el.textContent = msg; if (err) el.className = "err";
    $("#toast").appendChild(el);
    setTimeout(() => el.remove(), 3200);
  }
  async function api(path, opt = {}) {
    const tk = (() => { try { return localStorage.getItem("ps_api_token") || ""; } catch (e) { return ""; } })();
    const headers = { "Content-Type": "application/json", ...(opt.headers || {}) };
    if (tk) headers["X-API-Key"] = tk;
    const res = await fetch(path, { credentials: "same-origin", headers, ...opt });
    let data = null;
    try { data = await res.json(); } catch { /* ignore */ }
    if (!res.ok) {
      const detail = data && (typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail || data));
      const e = new Error(detail || `请求失败 (${res.status})`); e.status = res.status; throw e;
    }
    return data;
  }
  const q = (params) => new URLSearchParams(Object.entries(params).filter(([, v]) => v !== "" && v !== null && v !== undefined)).toString();
  const dtToTs = (v) => (v ? Math.floor(new Date(v).getTime() / 1000) : null);
  function badge(map, key) { const m = map[key] || ["muted", key || "—"]; return `<span class="pill ${m[0]}">${esc(m[1])}</span>`; }
  function setStatus(ok, text) { const el = $("#apiStatus"); el.className = `pill ${ok ? "ok" : "bad"}`; el.innerHTML = `<span class="dot"></span>${esc(text)}`; }

  async function loadProjects() {
    try {
      const data = await api("/api/projects");
      const items = data.items || [];
      const sel = $("#projectSelect");
      sel.innerHTML = items.map((p) => `<option value="${esc(p.id)}">${esc(p.name || p.id)}</option>`).join("") || '<option value="default">默认项目</option>';
      const saved = localStorage.getItem("pit_hse_project") || "default";
      S.project = items.some((p) => p.id === saved) ? saved : (items[0]?.id || "default");
      sel.value = S.project;
    } catch { S.project = "default"; }
  }

  async function refresh() {
    if (S.busy) { S.pendingRefresh = true; return; }
    S.busy = true;
    const box = $("#content");
    box.innerHTML = '<div class="empty">加载中…</div>';
    try {
      await loadTab();
      render();
      setStatus(true, "后端在线");
    } catch (e) {
      if (e.status === 401) box.innerHTML = '<div class="empty">需要登录后访问：请先 <a href="/" style="color:var(--orange);font-weight:700">返回态势总览登录</a>，或检查当前账号是否有该项目权限。</div>';
      else box.innerHTML = `<div class="empty">加载失败：${esc(e.message)}</div>`;
      setStatus(false, "连接异常");
    } finally {
      S.busy = false;
      if (S.pendingRefresh) { S.pendingRefresh = false; refresh(); }
    }
  }

  async function loadTab() {
    const pid = S.project;
    if (S.tab === "overview") {
      const [rem, per] = await Promise.all([api(`/api/reminders?${q({ project_id: pid, days: 30 })}`), api(`/api/personnel?${q({ project_id: pid })}`)]);
      S.cache = { rem, per };
    } else if (S.tab === "personnel") {
      const [per, certs] = await Promise.all([api(`/api/personnel?${q({ project_id: pid })}`), api(`/api/certificates/expiring?${q({ project_id: pid, days: 90 })}`)]);
      S.cache = { per, certs };
    } else if (S.tab === "inspections") {
      S.cache.inspections = await api(`/api/inspections?${q({ project_id: pid })}`);
    } else if (S.tab === "hazards") {
      S.cache.hazards = await api(`/api/hazards?${q({ project_id: pid })}`);
    } else if (S.tab === "permits") {
      S.cache.permits = await api(`/api/work-permits?${q({ project_id: pid })}`);
    } else if (S.tab === "incidents") {
      S.cache.incidents = await api(`/api/incidents?${q({ project_id: pid })}`);
    } else if (S.tab === "capa") {
      S.cache.orders = await api(`/api/work-orders?${q({ project_id: pid })}`);
    } else if (S.tab === "regulatory") {
      const [exp, status, subs] = await Promise.all([
        api(`/api/regulatory/export?${q({ project_id: pid, format: "json" })}`),
        api(`/api/regulatory/status?${q({ project_id: pid })}`),
        api(`/api/regulatory/submissions?${q({ project_id: pid, limit: 50 })}`),
      ]);
      S.cache = { exp, status, subs };
    }
  }

  function renderOverview() {
    const { rem, per } = S.cache;
    const sum = per.summary || {};
    const counts = rem.counts || {};
    const c = sum.certificates || {};
    const remList = (title, arr, fn, empty) => `<div class="panel"><h2>${title}</h2><div class="desc">${arr.length} 项待关注</div>${arr.length ? arr.slice(0, 6).map(fn).join("") : `<div class="empty">${empty}</div>`}</div>`;
    $("#content").innerHTML = `
      <div class="cards">
        <div class="stat"><div class="k">在册人员</div><div class="v">${esc(sum.total ?? 0)}</div><div class="hint">在场 ${esc(sum.active ?? 0)} 人</div></div>
        <div class="stat"><div class="k">证书预警</div><div class="v" style="color:${(c.expired || 0) > 0 ? "var(--red)" : "var(--amber)"}">${esc((c.expired || 0) + (c.expiring || 0))}</div><div class="hint">过期 ${esc(c.expired || 0)} · 30 天内到期 ${esc(c.expiring || 0)}</div></div>
        <div class="stat"><div class="k">逾期未关闭工单</div><div class="v" style="color:${counts.overdue_work_orders ? "var(--red)" : "var(--green)"}">${esc(counts.overdue_work_orders || 0)}</div><div class="hint">需要现场复核与闭环</div></div>
        <div class="stat"><div class="k">即将到期作业票</div><div class="v">${esc(counts.expiring_permits || 0)}</div><div class="hint">30 天内到期的已批准作业票</div></div>
      </div>
      <div class="grid2" style="grid-template-columns:repeat(3,minmax(0,1fr))">
        ${remList("证书到期提醒", rem.certificates || [], (x) => `<div class="item"><div class="item-head"><div class="item-title">${esc(x.person_name || ("人员 #" + x.personnel_id))} · ${esc(certLabel[x.cert_type] || x.cert_type)}</div>${badge(statePill, x.state)}</div><div class="item-meta">证书编号 ${esc(x.cert_no || "—")} · 到期 ${day(x.expires_at)}</div></div>`, "暂无证书到期或临期")}
        ${remList("逾期工单", rem.overdue_work_orders || [], (x) => `<div class="item"><div class="item-head"><div class="item-title">${esc(x.title)}</div>${badge(woState, x.status)}</div><div class="item-meta">负责人 ${esc(x.assignee || "未指派")} · 截止 ${fmt(x.due_at)}</div></div>`, "暂无逾期工单")}
        ${remList("即将到期作业票", rem.expiring_permits || [], (x) => `<div class="item"><div class="item-head"><div class="item-title">${esc(x.title || permitLabel[x.permit_type])}</div><span class="pill ok">已批准</span></div><div class="item-meta">${esc(permitLabel[x.permit_type] || x.permit_type)} · 有效至 ${fmt(x.valid_to)}</div></div>`, "暂无到期作业票")}
      </div>
      <div class="panel" style="margin-top:16px"><h2>快捷入口</h2><div class="desc">按职责进入相应模块；所有写操作记审计日志</div>
        <div class="actions">${Object.entries(TAB_META).filter(([k]) => k !== "overview").map(([k, m]) => `<button class="btn sm" data-tab="${k}">${esc(m[0])}</button>`).join("")}</div>
      </div>`;
  }

  function renderPersonnel() {
    const { per, certs } = S.cache;
    const items = per.items || [];
    const sum = per.summary || {};
    const shown = items.filter((p) => S.personnelFilter === "all" || p.cert_worst === S.personnelFilter);
    $("#content").innerHTML = `
      <div class="cards">
        <div class="stat"><div class="k">人员总数</div><div class="v">${esc(sum.total ?? items.length)}</div><div class="hint">在场 ${esc(sum.active ?? 0)}</div></div>
        <div class="stat"><div class="k">证书有效</div><div class="v">${esc(sum.certificates?.total ?? 0)}</div><div class="hint">全部证书记录</div></div>
        <div class="stat"><div class="k">临期证书</div><div class="v" style="color:var(--amber)">${esc(sum.certificates?.expiring ?? 0)}</div><div class="hint">30 天内到期</div></div>
        <div class="stat"><div class="k">过期证书</div><div class="v" style="color:var(--red)">${esc(sum.certificates?.expired ?? 0)}</div><div class="hint">必须停岗复核</div></div>
      </div>
      <div class="grid2">
        <div class="panel">
          <h2>登记人员</h2><div class="desc">证件只保留后四位；不采集人脸与完整身份证号</div>
          <form data-form="personnel">
            <div class="field"><label>姓名 *</label><input name="name" required maxlength="100" placeholder="如：张三"></div>
            <div class="row"><div class="field"><label>岗位</label><select name="role_type">${Object.entries(roleLabel).map(([k, v]) => `<option value="${k}">${v}</option>`).join("")}</select></div><div class="field"><label>班组</label><input name="team" placeholder="土方一班"></div></div>
            <div class="row"><div class="field"><label>联系电话</label><input name="phone"></div><div class="field"><label>证件后四位</label><input name="id_card_last4" maxlength="4" placeholder="仅后四位"></div></div>
            <button class="btn primary" type="submit">登记人员</button>
          </form>
        </div>
        <div class="panel">
          <div class="item-head"><div><h2>人员台账</h2><div class="desc">点击“证书/培训”管理个人档案</div></div><div class="tabs-inline" style="margin:0">${[["all", "全部"], ["expired", "有过期"], ["expiring", "有临期"], ["valid", "全部有效"]].map(([k, v]) => `<button data-pfilter="${k}" class="${S.personnelFilter === k ? "active" : ""}">${v}</button>`).join("")}</div></div>
          ${shown.length ? `<div class="table-wrap"><table><thead><tr><th>姓名</th><th>岗位 / 班组</th><th>电话</th><th>证书状态</th><th>操作</th></tr></thead><tbody>
            ${shown.map((p) => `<tr><td><b>${esc(p.name)}</b><div class="item-meta">${esc(p.id_card_last4 ? "证件尾号 " + p.id_card_last4 : "")}</div></td><td>${esc(roleLabel[p.role_type] || p.role_type)}<div class="item-meta">${esc(p.team || "—")}</div></td><td>${esc(p.phone || "—")}</td><td>${badge(statePill, p.cert_worst)}<div class="item-meta">${(p.certificates || []).length} 张证书</div></td><td><div class="actions"><button class="btn sm" data-act="person-modal" data-id="${p.id}">证书/培训</button></div></td></tr>`).join("")}
          </tbody></table></div>` : '<div class="empty">暂无人员，先在左侧登记</div>'}
          <div style="margin-top:14px"><h2>90 天内到期证书</h2><div class="desc">过期与临期证书优先复核</div>
            ${(certs.items || []).length ? (certs.items || []).slice(0, 8).map((x) => `<div class="item"><div class="item-head"><div class="item-title">${esc(x.person_name || ("人员 #" + x.personnel_id))} · ${esc(certLabel[x.cert_type] || x.cert_type)}</div>${badge(statePill, x.state)}</div><div class="item-meta">${esc(x.cert_no || "无编号")} · 到期 ${day(x.expires_at)}</div></div>`).join("") : '<div class="empty">90 天内没有到期证书</div>'}
          </div>
        </div>
      </div>`;
  }

  async function openPersonModal(id) {
    const p = (S.cache.per?.items || []).find((x) => String(x.id) === String(id));
    if (!p) return;
    let certs = [], training = [];
    try { [certs, training] = await Promise.all([api(`/api/personnel/${id}/certificates?days=90`), api(`/api/personnel/${id}/training`)]); } catch (e) { toast(e.message, true); }
    $("#modal").innerHTML = `
      <div class="modal-head"><div><h2>${esc(p.name)} · 个人档案</h2><div class="item-meta">${esc(roleLabel[p.role_type] || p.role_type)} · ${esc(p.team || "未分班组")}</div></div><button class="btn sm" data-act="modal-close">关闭</button></div>
      <div class="grid2" style="grid-template-columns:1fr 1fr">
        <div>
          <h2>证书记录</h2>
          ${(certs.items || []).length ? (certs.items || []).map((c) => `<div class="item"><div class="item-head"><div class="item-title">${esc(certLabel[c.cert_type] || c.cert_type)}</div>${badge(statePill, c.state)}</div><div class="item-meta">编号 ${esc(c.cert_no || "—")} · 到期 ${day(c.expires_at)} <button class="btn sm danger" data-act="cert-del" data-id="${c.id}" data-person="${p.id}" style="margin-left:6px">删除</button></div></div>`).join("") : '<div class="empty">暂无证书</div>'}
          <form data-form="cert" data-person="${p.id}" style="margin-top:10px">
            <div class="row"><div class="field"><label>证书类型</label><select name="cert_type">${Object.entries(certLabel).map(([k, v]) => `<option value="${k}">${v}</option>`).join("")}</select></div><div class="field"><label>证书编号</label><input name="cert_no"></div></div>
            <div class="field"><label>到期日</label><input type="date" name="expires_at"></div>
            <button class="btn primary sm" type="submit">添加证书</button>
          </form>
        </div>
        <div>
          <h2>培训记录</h2>
          ${(training.items || []).length ? (training.items || []).map((t) => `<div class="item"><div class="item-title">${esc(t.title || t.training_type)}</div><div class="item-meta">${day(t.trained_at)} · 讲师 ${esc(t.trainer || "—")} · ${esc(t.hours)} 学时</div><div class="item-body">${esc(t.evidence_note || "")}</div></div>`).join("") : '<div class="empty">暂无培训记录</div>'}
          <form data-form="training" data-person="${p.id}" style="margin-top:10px">
            <div class="row"><div class="field"><label>培训类型</label><select name="training_type"><option value="three_level">三级安全教育</option><option value="entry">入场教育</option><option value="toolbox">班前交底</option><option value="special">专项培训</option></select></div><div class="field"><label>标题</label><input name="title" placeholder="如：三级安全教育" required></div></div>
            <div class="row3"><div class="field"><label>讲师</label><input name="trainer"></div><div class="field"><label>学时</label><input name="hours" type="number" step="0.5" value="8"></div><div class="field"><label>培训日期</label><input type="date" name="trained_at"></div></div>
            <div class="field"><label>签到/照片证据编号</label><input name="evidence_note" placeholder="如：签到表编号 / 照片编号"></div>
            <button class="btn primary sm" type="submit">添加培训</button>
          </form>
        </div>
      </div>`;
    $("#modalBg").classList.add("open");
  }
  function closeModal() { $("#modalBg").classList.remove("open"); }

  function renderInspections() {
    const items = S.cache.inspections?.items || [];
    $("#content").innerHTML = `
      <div class="grid2">
        <div class="panel">
          <h2>新建巡检</h2><div class="desc">逐项检查每行一条：检查标准 | 结果(pass/fail/na) | 处置措施</div>
          <form data-form="inspection">
            <div class="field"><label>巡检标题 *</label><input name="title" required placeholder="如：临边防护专项巡检"></div>
            <div class="row"><div class="field"><label>巡检人</label><input name="inspector"></div><div class="field"><label>模板编号</label><input name="template_code" value="general"></div></div>
            <div class="row"><div class="field"><label>位置</label><input name="location" placeholder="基坑北侧"></div><div class="field"><label>签名</label><input name="signature" placeholder="电子签名文本"></div></div>
            <div class="field"><label>检查项（每行：标准|结果|处置）*</label><textarea name="items" rows="5" required placeholder="临边护栏完好|fail|立即停作业并补设护栏
安全帽佩戴|pass|"></textarea></div>
            <button class="btn primary" type="submit">提交巡检</button>
          </form>
        </div>
        <div class="panel"><h2>巡检记录</h2><div class="desc">共 ${items.length} 条；点击查看逐项明细</div>
          ${items.length ? items.map((x) => `<div class="item"><div class="item-head"><div class="item-title">${esc(x.title)}</div><span class="pill ${x.findings_count ? "warn" : "ok"}">不符合项 ${esc(x.findings_count)}</span></div><div class="item-meta">${esc(x.inspector || "未填写巡检人")} · ${fmt(x.inspected_at)} · 模板 ${esc(x.template_code)}${x.signature ? " · 已签名" : ""}</div><div class="actions" style="margin-top:6px"><button class="btn sm" data-act="inspection-view" data-id="${x.id}">查看明细</button></div></div>`).join("") : '<div class="empty">暂无巡检记录</div>'}
        </div>
      </div>`;
  }
  async function openInspectionModal(id) {
    try {
      const { item } = await api(`/api/inspections/${id}`);
      $("#modal").innerHTML = `<div class="modal-head"><div><h2>${esc(item.title)}</h2><div class="item-meta">${esc(item.inspector || "—")} · ${fmt(item.inspected_at)} · 签名：${esc(item.signature || "无")}</div></div><button class="btn sm" data-act="modal-close">关闭</button></div>
        <div class="table-wrap"><table><thead><tr><th>检查项</th><th>结果</th><th>处置</th></tr></thead><tbody>${(item.items || []).map((it) => `<tr><td>${esc(it.criterion)}</td><td>${it.result === "pass" ? "✅ 符合" : (it.result === "na" ? "— 不适用" : "❌ 不符合（" + esc(it.severity) + "）")}</td><td>${esc(it.action_taken || "—")}</td></tr>`).join("")}</tbody></table></div>`;
      $("#modalBg").classList.add("open");
    } catch (e) { toast(e.message, true); }
  }

  function renderHazards() {
    const items = (S.cache.hazards?.items || []).filter((h) => S.hazardFilter === "all" || h.status === S.hazardFilter);
    $("#content").innerHTML = `
      <div class="grid2">
        <div class="panel"><h2>辨识危险源</h2><div class="desc">可能性 L 与严重性 S 各 1-5，自动计算风险值并分级</div>
          <form data-form="hazard">
            <div class="field"><label>危险源标题 *</label><input name="title" required placeholder="如：基坑临边坠落"></div>
            <div class="row"><div class="field"><label>类别</label><input name="category" placeholder="高处坠落 / 坍塌"></div><div class="field"><label>管控措施</label><input name="controls" placeholder="护栏 + 警戒"></div></div>
            <div class="row"><div class="field"><label>可能性 L (1-5)</label><input type="number" name="likelihood" min="1" max="5" value="3"></div><div class="field"><label>严重性 S (1-5)</label><input type="number" name="severity" min="1" max="5" value="3"></div></div>
            <button class="btn primary" type="submit">登记危险源</button>
          </form>
        </div>
        <div class="panel"><div class="item-head"><div><h2>危险源清单</h2><div class="desc">按风险值降序</div></div><div class="tabs-inline" style="margin:0">${[["all", "全部"], ["open", "未受控"], ["controlled", "已受控"], ["closed", "已关闭"]].map(([k, v]) => `<button data-hfilter="${k}" class="${S.hazardFilter === k ? "active" : ""}">${v}</button>`).join("")}</div></div>
          ${items.length ? `<div class="table-wrap"><table><thead><tr><th>危险源</th><th>L×S</th><th>等级</th><th>状态</th><th>操作</th></tr></thead><tbody>${items.map((h) => `<tr><td><b>${esc(h.title)}</b><div class="item-meta">${esc(h.category || "未分类")} · ${esc(h.controls || "未填措施")}</div></td><td><b>${esc(h.risk_score)}</b></td><td>${badge(riskLabel, h.risk_level)}</td><td>${h.status === "open" ? '<span class="pill warn">未受控</span>' : (h.status === "controlled" ? '<span class="pill blue">已受控</span>' : '<span class="pill ok">已关闭</span>')}</td><td><div class="actions">${h.status === "open" ? `<button class="btn sm" data-act="hazard-status" data-id="${h.id}" data-status="controlled">标为受控</button>` : ""}${h.status !== "closed" ? `<button class="btn sm" data-act="hazard-status" data-id="${h.id}" data-status="closed">关闭</button>` : ""}</div></td></tr>`).join("")}</tbody></table></div>` : '<div class="empty">暂无危险源</div>'}
        </div>
      </div>`;
  }

  function renderPermits() {
    const items = S.cache.permits?.items || [];
    $("#content").innerHTML = `
      <div class="grid2">
        <div class="panel"><h2>申请作业票</h2><div class="desc">提交后处于待审批；审批通过后才可作业</div>
          <form data-form="permit">
            <div class="field"><label>作业类型</label><select name="permit_type">${Object.entries(permitLabel).map(([k, v]) => `<option value="${k}">${v}</option>`).join("")}</select></div>
            <div class="field"><label>作业标题 *</label><input name="title" required placeholder="如：钢支撑焊接动火"></div>
            <div class="row"><div class="field"><label>作业地点</label><input name="location"></div><div class="field"><label>申请人</label><input name="applicant"></div></div>
            <div class="field"><label>审批人</label><input name="approver" placeholder="提交后由审批人填写"></div>
            <div class="row"><div class="field"><label>生效时间</label><input type="datetime-local" name="valid_from"></div><div class="field"><label>截止时间</label><input type="datetime-local" name="valid_to"></div></div>
            <div class="field"><label>安全条件 / 备注</label><input name="conditions"></div>
            <button class="btn primary" type="submit">提交申请</button>
          </form>
        </div>
        <div class="panel"><h2>作业票台账</h2><div class="desc">共 ${items.length} 条</div>
          ${items.length ? items.map((x) => `<div class="item"><div class="item-head"><div><div class="item-title">${esc(x.title || permitLabel[x.permit_type])}</div><div class="item-meta">${esc(permitLabel[x.permit_type] || x.permit_type)} · ${esc(x.location || "未填地点")} · 申请人 ${esc(x.applicant || "—")} · 审批人 ${esc(x.approver || "—")}</div></div>${badge(permitState, x.status)}</div><div class="item-meta" style="margin-top:4px">有效期 ${fmt(x.valid_from)} ~ ${fmt(x.valid_to)}${x.conditions ? " · 条件：" + esc(x.conditions) : ""}</div>
            <div class="actions" style="margin-top:6px">${x.status === "pending" ? `<button class="btn sm primary" data-act="permit-decision" data-id="${x.id}" data-decision="approve">批准</button><button class="btn sm danger" data-act="permit-decision" data-id="${x.id}" data-decision="reject">驳回</button>` : ""}${x.status === "approved" ? `<button class="btn sm danger" data-act="permit-decision" data-id="${x.id}" data-decision="revoke">吊销</button>` : ""}</div></div>`).join("") : '<div class="empty">暂无作业票</div>'}
        </div>
      </div>`;
  }

  function renderIncidents() {
    const items = S.cache.incidents?.items || [];
    $("#content").innerHTML = `
      <div class="grid2">
        <div class="panel"><h2>登记事故 / 险情</h2><div class="desc">如实记录分级与经过，后续可补充时间线、根因与纠正措施</div>
          <form data-form="incident">
            <div class="field"><label>标题 *</label><input name="title" required placeholder="如：东侧未戴安全帽险情"></div>
            <div class="row"><div class="field"><label>等级</label><select name="level">${Object.entries(incLevel).map(([k, v]) => `<option value="${k}">${v[1]}</option>`).join("")}</select></div><div class="field"><label>地点</label><input name="location"></div></div>
            <div class="field"><label>发生时间</label><input type="datetime-local" name="occurred_at"></div>
            <div class="field"><label>经过描述</label><textarea name="description" rows="4"></textarea></div>
            <button class="btn primary" type="submit">登记事件</button>
          </form>
        </div>
        <div class="panel"><h2>事故 / 险情记录</h2><div class="desc">共 ${items.length} 条</div>
          ${items.length ? items.map((x) => `<div class="item"><div class="item-head"><div><div class="item-title">${esc(x.title)}</div><div class="item-meta">${esc(incLevel[x.level]?.[1] || x.level)} · ${esc(x.location || "未填地点")} · 发生 ${fmt(x.occurred_at)}</div></div><div class="actions">${badge(incState, x.status)}</div></div>
            <div class="item-body">${esc(x.description || "无描述")}</div>
            ${x.root_cause || x.corrective_actions ? `<div class="item-body"><b>根因：</b>${esc(x.root_cause || "—")}<br><b>纠正措施：</b>${esc(x.corrective_actions || "—")}</div>` : ""}
            <details style="margin-top:6px"><summary style="cursor:pointer;color:var(--orange);font-size:12px;font-weight:600">更新调查 / 时间线</summary>
              <form data-form="incident-update" data-id="${x.id}" style="margin-top:8px">
                <div class="row"><div class="field"><label>状态</label><select name="status"><option value="open" ${x.status === "open" ? "selected" : ""}>待处理</option><option value="investigating" ${x.status === "investigating" ? "selected" : ""}>调查中</option><option value="closed" ${x.status === "closed" ? "selected" : ""}>已结案</option></select></div><div class="field"><label>新增时间线节点</label><input name="timeline_event" placeholder="如：完成班前教育补训"></div></div>
                <div class="field"><label>根因</label><input name="root_cause" value="${esc(x.root_cause || "")}"></div>
                <div class="field"><label>纠正措施</label><input name="corrective_actions" value="${esc(x.corrective_actions || "")}"></div>
                <button class="btn sm primary" type="submit">保存更新</button>
              </form></details></div>`).join("") : '<div class="empty">暂无事故 / 险情记录</div>'}
        </div>
      </div>`;
  }

  function renderCapa() {
    const items = S.cache.orders?.items || [];
    const stats = S.cache.orders?.stats || {};
    $("#content").innerHTML = `
      <div class="cards">
        <div class="stat"><div class="k">待整改</div><div class="v">${esc(stats.open ?? 0)}</div><div class="hint">未开始整改</div></div>
        <div class="stat"><div class="k">整改中</div><div class="v" style="color:var(--blue)">${esc(stats.in_progress ?? 0)}</div><div class="hint">已派单处理</div></div>
        <div class="stat"><div class="k">已复核关闭</div><div class="v" style="color:var(--green)">${esc(stats.closed ?? 0)}</div><div class="hint">复核人确认后关闭</div></div>
        <div class="stat"><div class="k">工单总数</div><div class="v">${esc(items.length)}</div><div class="hint">当前项目</div></div>
      </div>
      <div class="panel"><h2>整改工单与 CAPA 复核</h2><div class="desc">关闭工单必须填写复核人与现场复核说明；整改后证据填照片/资料编号</div>
        ${items.length ? items.map((w) => `<div class="item"><div class="item-head"><div><div class="item-title">#${esc(w.id)} ${esc(w.title)}</div><div class="item-meta">来源 ${esc(w.source_type || "—")}${w.source_id ? " #" + esc(w.source_id) : ""} · 负责人 ${esc(w.assignee || "未指派")} · 截止 ${fmt(w.due_at)}</div></div>${badge(woState, w.status)}</div>
          <div class="item-body">${w.notes ? esc(w.notes) : ""}${w.verified_by ? `<div class="item-meta">复核人 ${esc(w.verified_by)} · ${fmt(w.verified_at)}</div>` : ""}${w.evidence_before ? `<div class="item-meta">整改前证据：${esc(w.evidence_before)}</div>` : ""}${w.evidence_after ? `<div class="item-meta">整改后证据：${esc(w.evidence_after)}</div>` : ""}</div>
          ${w.status !== "closed" ? `<form data-form="capa-verify" data-id="${w.id}" class="inline-form"><input name="verified_by" placeholder="复核人 *" required><input name="notes" placeholder="复核说明"><input name="evidence_after" placeholder="整改后证据编号"><button class="btn sm primary" type="submit">复核关闭</button></form>` : ""}</div>`).join("") : '<div class="empty">暂无整改工单；可在告警闭环中由告警生成，或通过 API 创建</div>'}
      </div>`;
  }


  function renderRegulatory() {
    const { exp, status, subs } = S.cache;
    const cfg = status.config || {};
    const records = exp.records || [];
    const history = subs.items || [];
    const latest = status.latest_submission;
    const configured = !!cfg.configured;
    const channelPill = configured ? '<span class="pill ok">已配置上报端点</span>'
      : (cfg.endpoint_present ? '<span class="pill bad">端点格式无效</span>' : '<span class="pill muted">未配置（仅本地导出）</span>');
    const statusText = configured ? "可提交（尚不代表已受理）" : "仅导出/预览，不自动标记已上报";
    let endpointHost = "—";
    if (cfg.endpoint) {
      try { const u = new URL(cfg.endpoint); endpointHost = `${u.origin}${u.pathname}`; } catch { endpointHost = cfg.endpoint; }
    }
    const historyRows = history.map((h) => `<tr>
      <td>${esc(fmt(h.created_at))}</td>
      <td>${badge(regState, h.status)}</td>
      <td>${h.http_status ?? "—"}</td>
      <td>${esc(h.record_count)}</td>
      <td>${esc(h.created_by || "—")}</td>
      <td><div class="item-meta" style="margin:0;max-width:320px;white-space:pre-wrap;word-break:break-all">${esc((h.receipt || h.detail || "—").slice(0, 300))}</div></td>
    </tr>`).join("");
    const recordRows = records.slice(0, 60).map((r) => `<tr>
      <td><b>${esc(r.title || "—")}</b><div class="item-meta">告警 ${esc(r.alert_id || "—")} · ${esc(r.severity || "—")} · ${esc(r.status || "—")}</div></td>
      <td>${esc(r.rule || "—")}</td>
      <td>${(r.rsk_codes || []).map((c) => `<div><b>${esc(c.code)}</b> <span class="item-meta">${esc(c.name || "")}</span></div>`).join("") || "—"}</td>
      <td><span class="pill muted">未上报</span></td>
    </tr>`).join("");
    $("#content").innerHTML = `
      <div class="cards">
        <div class="stat"><div class="k">可映射告警记录</div><div class="v">${esc(records.length)}</div><div class="hint">当前项目 RSK 编码映射</div></div>
        <div class="stat"><div class="k">上报通道</div><div class="v" style="font-size:20px;margin-top:8px">${configured ? "已配置" : "未配置"}</div><div class="hint">${configured ? "仅服务端环境变量，不回显令牌" : "导出与预览可用"}</div></div>
        <div class="stat"><div class="k">已受理上报（2xx）</div><div class="v" style="color:${status.submitted_count ? "var(--green)" : "var(--muted)"}">${esc(status.submitted_count ?? 0)}</div><div class="hint">只统计收到平台 2xx 回执的记录</div></div>
        <div class="stat"><div class="k">最近一次上报</div><div class="v" style="font-size:20px;margin-top:8px">${latest ? badge(regState, latest.status) : '<span class="pill muted">暂无</span>'}</div><div class="hint">${latest ? esc(fmt(latest.created_at)) : "尚未发起过真实上报"}</div></div>
      </div>
      <div class="grid2 reg-layout">
        <div class="panel">
          <div class="item-head"><div><h2>上报通道与操作</h2><div class="desc">${esc(status.note || "")}</div></div>${channelPill}</div>
          <div class="reg-banner"><b>${esc(statusText)}</b><br>只有配置 <code>PITSENTINEL_REGULATORY_ENDPOINT</code> 并收到平台 2xx 响应，系统才记录为“已受理”；未配置或失败时保持本地导出/预览，不会伪造上报状态。</div>
          <dl class="kv">
            <dt>上报端点</dt><dd>${esc(endpointHost)}</dd>
            <dt>鉴权令牌</dt><dd>${cfg.token_configured ? "已配置（Bearer，不回显）" : "未配置（不发送 Authorization）"}</dd>
            <dt>超时</dt><dd>${esc(cfg.timeout_s ?? 15)} 秒</dd>
            <dt>当前项目</dt><dd>${esc(status.project_id || S.project)}</dd>
          </dl>
          <div class="actions">
            <button class="btn sm" data-act="regulatory-export" data-format="json">导出 JSON</button>
            <button class="btn sm" data-act="regulatory-export" data-format="csv">导出 CSV</button>
            <button class="btn sm" data-act="regulatory-preview">预览上报载荷</button>
            <button class="btn sm primary" data-act="regulatory-submit" ${configured && records.length ? "" : "disabled"}>正式上报</button>
          </div>
          <div class="item-meta" style="margin-top:9px">上报前会二次确认；正式上报会写入审计日志与上报历史。未配置端点时按钮禁用。</div>
        </div>
        <div class="panel"><h2>RSK 编码映射记录</h2><div class="desc">共 ${esc(records.length)} 条${records.length > 60 ? "，此处显示前 60 条" : ""}；告警本地状态不因上报自动改写，受理结果以右侧历史回执为准</div>
          ${recordRows ? `<div class="table-wrap"><table><thead><tr><th>告警</th><th>规则</th><th>浙江 RSK 映射</th><th>上报名义状态</th></tr></thead><tbody>${recordRows}</tbody></table></div>` : '<div class="empty">当前项目暂无可映射的告警记录</div>'}
        </div>
      </div>
      <div class="panel" style="margin-top:16px"><h2>上报历史与平台回执</h2><div class="desc">只记录已配置端点的真实请求（成功/失败均留痕）；未配置时的预览不会写入历史</div>
        ${historyRows ? `<div class="table-wrap"><table><thead><tr><th>时间</th><th>结果</th><th>HTTP</th><th>记录数</th><th>操作人</th><th>回执 / 详情</th></tr></thead><tbody>${historyRows}</tbody></table></div>` : '<div class="empty">暂无上报历史：配置端点并完成一次真实提交后，这里会显示平台响应回执或失败原因</div>'}
      </div>`;
  }

  async function downloadExport(format) {
    const tk = (() => { try { return localStorage.getItem("ps_api_token") || ""; } catch (e) { return ""; } })();
    const headers = tk ? { "X-API-Key": tk } : {};
    const res = await fetch(`/api/regulatory/export?${q({ project_id: S.project, format })}`, { credentials: "same-origin", headers });
    if (!res.ok) { let msg = `导出失败 (${res.status})`; try { const d = await res.json(); msg = d.detail || msg; } catch {} throw new Error(msg); }
    const blob = await res.blob();
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `regulatory_export_${S.project}.${format === "csv" ? "csv" : "json"}`;
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 2000);
    toast(format === "csv" ? "CSV 已导出" : "JSON 已导出");
  }

  async function previewRegulatory() {
    const data = await api("/api/regulatory/submit", { method: "POST", body: JSON.stringify({ project_id: S.project, dry_run: true }) });
    $("#modal").innerHTML = `<div class="modal-head"><div><h2>上报载荷预览</h2><div class="item-meta">仅预览，不发送网络请求、不写入上报历史；共 ${esc(data.record_count)} 条记录</div></div><button class="btn sm" data-act="modal-close">关闭</button></div>
      <pre class="code">${esc(JSON.stringify(data.payload, null, 2))}</pre>`;
    $("#modalBg").classList.add("open");
  }

  async function submitRegulatory(btn) {
    if (!confirm(`确认将当前项目（${S.project}）的映射告警上报到已配置的监管端点？此操作会发送真实网络请求并写入审计日志。`)) return;
    if (btn) btn.disabled = true;
    try {
      const r = await api("/api/regulatory/submit", { method: "POST", body: JSON.stringify({ project_id: S.project, dry_run: false }) });
      if (r.status === "submitted") {
        toast(`平台已受理 ${r.record_count} 条记录（HTTP ${r.http_status}）`);
        $("#modal").innerHTML = `<div class="modal-head"><div><h2>监管平台已受理</h2><div class="item-meta">提交编号 ${esc(r.submission_id)} · HTTP ${esc(r.http_status)} · ${esc(r.record_count)} 条记录</div></div><button class="btn sm" data-act="modal-close">关闭</button></div><pre class="code">${esc(r.receipt || "（平台未返回正文，仅 2xx 状态）")}</pre>`;
        $("#modalBg").classList.add("open");
      } else if (r.status === "not_configured") {
        toast("未配置上报端点：仅本地导出/预览，未发送请求");
      } else if (r.status === "empty") {
        toast("当前项目没有可映射的告警记录");
      } else {
        toast(r.detail || "监管平台上报失败", true);
      }
      await reloadTab();
    } catch (e) { toast(e.message, true); if (btn) btn.disabled = false; }
  }

  function render() {
    const m = TAB_META[S.tab] || TAB_META.overview;
    $("#pageTitle").textContent = m[0];
    $("#pageSub").textContent = m[1];
    $$(".nav button[data-tab]").forEach((b) => b.classList.toggle("active", b.dataset.tab === S.tab));
    if (S.tab === "overview") renderOverview();
    else if (S.tab === "personnel") renderPersonnel();
    else if (S.tab === "inspections") renderInspections();
    else if (S.tab === "hazards") renderHazards();
    else if (S.tab === "permits") renderPermits();
    else if (S.tab === "incidents") renderIncidents();
    else if (S.tab === "capa") renderCapa();
    else if (S.tab === "regulatory") renderRegulatory();
  }

  async function reloadTab() {
    try { await loadTab(); render(); setStatus(true, "后端在线"); } catch (e) { toast(e.message, true); }
  }

  async function onForm(form) {
    const kind = form.dataset.form;
    const btn = form.querySelector('button[type="submit"]');
    const fd = new FormData(form);
    if (btn) btn.disabled = true;
    try {
      if (kind === "personnel") {
        await api("/api/personnel", { method: "POST", body: JSON.stringify({ project_id: S.project, name: fd.get("name"), role_type: fd.get("role_type"), team: fd.get("team") || "", phone: fd.get("phone") || "", id_card_last4: fd.get("id_card_last4") || "" }) });
        form.reset(); toast("人员已登记"); await reloadTab();
      } else if (kind === "cert") {
        const pid = form.dataset.person;
        await api(`/api/personnel/${pid}/certificates`, { method: "POST", body: JSON.stringify({ cert_type: fd.get("cert_type"), cert_no: fd.get("cert_no") || "", expires_at: fd.get("expires_at") ? dtToTs(fd.get("expires_at") + "T23:59") : null }) });
        toast("证书已添加"); await openPersonModal(pid); await reloadTab(); if (S.tab === "personnel") { /* modal remains */ }
      } else if (kind === "training") {
        const pid = form.dataset.person;
        await api(`/api/personnel/${pid}/training`, { method: "POST", body: JSON.stringify({ training_type: fd.get("training_type"), title: fd.get("title"), trainer: fd.get("trainer") || "", hours: Number(fd.get("hours") || 0), trained_at: fd.get("trained_at") ? dtToTs(fd.get("trained_at") + "T09:00") : null, evidence_note: fd.get("evidence_note") || "" }) });
        toast("培训记录已添加"); await openPersonModal(pid);
      } else if (kind === "inspection") {
        const lines = String(fd.get("items") || "").split(/\n+/).map((l) => l.trim()).filter(Boolean);
        const items = lines.map((l) => { const [criterion, result = "pass", action_taken = ""] = l.split("|").map((s) => s.trim()); return { criterion, result: ["pass", "fail", "na"].includes(result) ? result : "fail", action_taken, severity: result === "fail" ? "major" : "minor" }; });
        if (!items.length) throw new Error("至少填写一条检查项，格式：标准|结果|处置");
        await api("/api/inspections", { method: "POST", body: JSON.stringify({ project_id: S.project, title: fd.get("title"), template_code: fd.get("template_code") || "general", inspector: fd.get("inspector") || "", location: fd.get("location") || "", signature: fd.get("signature") || "", items }) });
        form.reset(); toast("巡检已提交"); await reloadTab();
      } else if (kind === "hazard") {
        await api("/api/hazards", { method: "POST", body: JSON.stringify({ project_id: S.project, title: fd.get("title"), category: fd.get("category") || "", controls: fd.get("controls") || "", likelihood: Number(fd.get("likelihood") || 3), severity: Number(fd.get("severity") || 3) }) });
        form.reset(); toast("危险源已登记"); await reloadTab();
      } else if (kind === "permit") {
        await api("/api/work-permits", { method: "POST", body: JSON.stringify({ project_id: S.project, permit_type: fd.get("permit_type"), title: fd.get("title"), location: fd.get("location") || "", applicant: fd.get("applicant") || "", approver: fd.get("approver") || "", valid_from: dtToTs(fd.get("valid_from")), valid_to: dtToTs(fd.get("valid_to")), conditions: fd.get("conditions") || "" }) });
        form.reset(); toast("作业票已提交"); await reloadTab();
      } else if (kind === "incident") {
        await api("/api/incidents", { method: "POST", body: JSON.stringify({ project_id: S.project, title: fd.get("title"), level: fd.get("level"), location: fd.get("location") || "", occurred_at: dtToTs(fd.get("occurred_at")), description: fd.get("description") || "" }) });
        form.reset(); toast("事件已登记"); await reloadTab();
      } else if (kind === "incident-update") {
        const id = form.dataset.id;
        const cur = (S.cache.incidents?.items || []).find((x) => String(x.id) === String(id));
        const tl = Array.isArray(cur?.timeline) ? [...cur.timeline] : [];
        const ev = String(fd.get("timeline_event") || "").trim();
        if (ev) tl.push({ ts: Math.floor(Date.now() / 1000), event: ev });
        await api(`/api/incidents/${id}`, { method: "PATCH", body: JSON.stringify({ status: fd.get("status"), root_cause: fd.get("root_cause") || "", corrective_actions: fd.get("corrective_actions") || "", timeline: tl }) });
        toast("事故记录已更新"); await reloadTab();
      } else if (kind === "capa-verify") {
        const id = form.dataset.id;
        await api(`/api/work-orders/${id}/verify`, { method: "POST", body: JSON.stringify({ verified_by: fd.get("verified_by"), notes: fd.get("notes") || "", evidence_after: fd.get("evidence_after") || "" }) });
        toast("工单已复核关闭"); await reloadTab();
      }
    } catch (e) {
      toast(e.message, true);
      if (btn) btn.disabled = false;
    }
  }

  async function onClick(t) {
    const tab = t.closest("[data-tab]");
    if (tab) { S.tab = tab.dataset.tab; refresh(); return; }
    const pf = t.closest("[data-pfilter]");
    if (pf) { S.personnelFilter = pf.dataset.pfilter; render(); return; }
    const hf = t.closest("[data-hfilter]");
    if (hf) { S.hazardFilter = hf.dataset.hfilter; render(); return; }
    const act = t.closest("[data-act]");
    if (!act) return;
    const { act: name, id, status, decision } = act.dataset;
    try {
      if (name === "modal-close") return closeModal();
      if (name === "person-modal") return openPersonModal(id);
      if (name === "inspection-view") return openInspectionModal(id);
      if (name === "cert-del") {
        if (!confirm("确认删除该证书记录？")) return;
        await api(`/api/certificates/${act.dataset.id}`, { method: "DELETE" });
        toast("证书已删除"); await openPersonModal(act.dataset.person); return reloadTab();
      }
      if (name === "hazard-status") {
        await api(`/api/hazards/${act.dataset.id}`, { method: "PATCH", body: JSON.stringify({ status: act.dataset.status }) });
        toast("危险源状态已更新"); return reloadTab();
      }
      if (name === "permit-decision") {
        const payload = { decision: act.dataset.decision };
        if (decision !== "revoke") { const who = prompt("请输入审批人姓名"); if (who === null) return; payload.approver = who.trim(); }
        await api(`/api/work-permits/${act.dataset.id}/decision`, { method: "POST", body: JSON.stringify(payload) });
        toast("作业票状态已更新"); return reloadTab();
      }
      if (name === "regulatory-export") return downloadExport(act.dataset.format || "json");
      if (name === "regulatory-preview") return previewRegulatory();
      if (name === "regulatory-submit") return submitRegulatory(act);
    } catch (e) { toast(e.message, true); }
  }

  document.addEventListener("click", (e) => { onClick(e.target); });
  document.addEventListener("submit", (e) => { if (e.target.matches("form[data-form]")) { e.preventDefault(); onForm(e.target); } });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeModal(); });
  $("#modalBg").addEventListener("click", (e) => { if (e.target.id === "modalBg") closeModal(); });
  $("#refreshBtn").addEventListener("click", refresh);
  $("#tokenBtn").addEventListener("click", () => {
    let cur = ""; try { cur = localStorage.getItem("ps_api_token") || ""; } catch (e) {}
    const v = prompt("输入接口访问令牌（API Key 或 JWT），留空则清除：", cur);
    if (v === null) return;
    try { v.trim() ? localStorage.setItem("ps_api_token", v.trim()) : localStorage.removeItem("ps_api_token"); } catch (e) {}
    toast(v.trim() ? "令牌已保存" : "令牌已清除"); refresh();
  });
  $("#projectSelect").addEventListener("change", (e) => { S.project = e.target.value; localStorage.setItem("pit_hse_project", S.project); refresh(); });

  (async () => { await loadProjects(); await refresh(); })();
})();
