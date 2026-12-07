/** 右侧产物面板渲染器 & 独立工具视图（聊天分析、客户总览/详情、知识库、工单、智能眼镜、设置）。 */
import {
  CALIBRATE_SAMPLE, DEMO_TIPS, Hud, LIVE_SAMPLE,
  api, download, esc, loadSkills, loadStages, loadStatus,
  logEvent, openArtifactById, openTextModal, pushToGlasses,
  refreshSidebar, state, syncPaneChrome, toast, upsertArtifact,
} from "./core.mjs";
import {
  renderFriendResult, renderMarkdownArtifact, renderProfileTable,
  renderSalesResult, renderStageResult,
} from "./results.mjs";

const KIND_ICONS = {
  skill_run: "⚡",
  analyze: "📊",
  ticket_reply: "🎫",
  deal_status: "🏆",
  export: "📄",
  roleplay_review: "🎭",
  copy_script: "📋",
};

export function renderTimeline(items, limit = 50) {
  const list = (items || []).slice(-limit).reverse();
  if (!list.length) return `<div class="muted">暂无行为记录</div>`;
  return `<div class="timeline">${list.map((it) => `
    <div class="tl-item">
      <div class="tl-dot"></div>
      <div class="tl-ts">${esc(it.ts)}</div>
      <div class="tl-title">${KIND_ICONS[it.kind] || "•"} ${esc(it.title)}</div>
      ${it.detail_text ? `<div class="tl-sub">${esc(it.detail_text)}</div>` : ""}
    </div>`).join("")}</div>`;
}

function dealTag(st) {
  const s = st || "跟进中";
  const cls = s === "赢单" ? "tag-green" : s === "丢单" ? "tag-red" : "tag-blue";
  return `<span class="tag ${cls}">${esc(s)}</span>`;
}

// ======================= 右侧可开合产物面板渲染 =======================
export async function renderArtifactPane() {
  const selectorEl = document.getElementById("ag-ap-selector");
  const bodyEl = document.getElementById("ag-ap-body");
  if (!bodyEl || !selectorEl) return;
  syncPaneChrome();

  if (state.paneTab === "doc") {
    const list = state.artifacts || [];
    if (list.length > 1) {
      selectorEl.classList.remove("hidden");
      selectorEl.innerHTML = `
        <span class="muted" style="white-space:nowrap">产物列表</span>
        <select id="ag-ap-sel">
          ${list.map((a) => `<option value="${esc(a.id)}" ${a.id === state.activeArtifactId ? "selected" : ""}>${esc(a.title)}</option>`).join("")}
        </select>
      `;
      selectorEl.querySelector("#ag-ap-sel")?.addEventListener("change", (e) => {
        openArtifactById(e.target.value);
      });
    } else {
      selectorEl.classList.add("hidden");
      selectorEl.innerHTML = "";
    }

    const active = list.find((a) => a.id === state.activeArtifactId) || list[0];
    if (!active) {
      bodyEl.innerHTML = `
        <div class="card" style="text-align:center;padding:28px 16px">
          <div style="font-size:26px;margin-bottom:8px">◫</div>
          <div style="font-weight:600;margin-bottom:4px">当前暂无打开的产物</div>
          <div class="muted">在左侧对话中调用任意 Skill（如报价、调研、异议处理）或点击消息中的「打开产物」，完整报告与表格将在此处展开。</div>
        </div>
      `;
      return;
    }
    state.activeArtifactId = active.id;
    syncPaneChrome();
    bodyEl.innerHTML = "";
    if (active.kind === "stage") {
      renderStageResult(active.data, bodyEl, {
        customer: state.currentCustomer,
        onSelectStage: state.paneCallbacks.onSelectStage,
        onCustomersChanged: state.paneCallbacks.onCustomersChanged,
      });
    } else if (active.kind === "sales") {
      renderSalesResult(active.data, bodyEl);
    } else if (active.kind === "friend") {
      renderFriendResult(active.data, bodyEl);
    } else if (active.kind === "markdown") {
      renderMarkdownArtifact(active, bodyEl);
    }
    return;
  }

  selectorEl.classList.add("hidden");
  selectorEl.innerHTML = "";
  const custName = state.currentCustomer;
  if (!custName) {
    bodyEl.innerHTML = `<div class="card"><div class="muted">请先在左侧选择一个客户会话，再查看客户画像与成交旅程。</div></div>`;
    return;
  }

  bodyEl.innerHTML = `<div class="muted">加载中…</div>`;
  if (state.paneTab === "profile") {
    try {
      const c = await api(`/api/customer?name=${encodeURIComponent(custName)}`, { silent: true });
      const deal = c.deal_status || "跟进中";
      const f = c.friend || {};
      const fTopics = (f.data && f.data.topics) || [];
      bodyEl.innerHTML = `
        <div class="card">
          <div class="card-head">
            <div class="row">
              <strong>${esc(c.name)}</strong>
              <select id="ap-deal" style="padding:3px 7px;font-size:12px">
                <option value="跟进中" ${deal === "跟进中" ? "selected" : ""}>跟进中</option>
                <option value="赢单" ${deal === "赢单" ? "selected" : ""}>🏆 赢单</option>
                <option value="丢单" ${deal === "丢单" ? "selected" : ""}>❌ 丢单</option>
              </select>
              <span class="tag tag-blue">${esc(c.sales_stage)}</span>
            </div>
            <div class="row">
              <button class="btn btn-sm btn-primary" id="ap-exp-prof">📄 画像 Word</button>
              <button class="btn btn-sm" id="ap-exp-min">📄 纪要 Word</button>
            </div>
          </div>
          <div class="muted">销售环节：${esc(c.sales_step || "-")} · 更新：${esc(c.updated_at)}</div>
        </div>
        <div class="card">
          <h3 class="card-title mb-8">累计客户画像</h3>
          ${renderProfileTable(c.profile)}
        </div>
        <div class="card">
          <h3 class="card-title mb-8">朋友模块状态</h3>
          ${f.stage ? `<div>阶段：<span class="tag tag-green">${esc(f.stage)}</span> · 兴趣：${esc(fTopics.join("、") || "-")}</div>` : `<div class="muted">未开启朋友模块</div>`}
        </div>
        <div class="card">
          <h3 class="card-title mb-8">相关工单（${(c.tickets || []).length}）</h3>
          ${(c.tickets || []).length ? `<div class="table-wrap"><table><thead><tr><th>编号</th><th>状态</th><th>部门</th><th>内容</th></tr></thead><tbody>
            ${c.tickets.map((t) => `<tr><td>#${t.id}</td><td><span class="tag ${t.status === "open" ? "tag-amber" : "tag-green"}">${esc(t.status)}</span></td><td>${esc(t.department)}</td><td>${esc(t.content)}</td></tr>`).join("")}
          </tbody></table></div>` : `<div class="muted">暂无工单</div>`}
        </div>
      `;
      bodyEl.querySelector("#ap-deal")?.addEventListener("change", async (e) => {
        await api("/api/customer/deal", { method: "POST", body: { name: c.name, status: e.target.value } });
        toast(`已更新成交状态为「${e.target.value}」`, "ok");
        await refreshSidebar();
        await renderArtifactPane();
      });
      bodyEl.querySelector("#ap-exp-prof")?.addEventListener("click", () =>
        download(`/api/export/profile?customer=${encodeURIComponent(c.name)}`));
      bodyEl.querySelector("#ap-exp-min")?.addEventListener("click", () =>
        download(`/api/export/minutes?customer=${encodeURIComponent(c.name)}&n=3`));
    } catch {
      bodyEl.innerHTML = `<div class="card"><div class="muted">客户「${esc(custName)}」尚未建档，发送一条消息或运行 Skill 后自动生成画像。</div></div>`;
    }
    return;
  }

  // journey tab
  try {
    const [jr, runs, stages] = await Promise.all([
      api(`/api/journey?customer=${encodeURIComponent(custName)}`, { silent: true }),
      api(`/api/pipeline/runs?customer=${encodeURIComponent(custName)}`, { silent: true }).catch(() => []),
      loadStages(),
    ]);
    const stageMap = Object.fromEntries(stages.map((s) => [s.id, s]));
    const pathChips = (jr.path || []).length
      ? jr.path.map((sid) => `<span class="tag tag-blue">${esc((stageMap[sid] && stageMap[sid].name) || sid)}</span>`).join(" → ")
      : '<span class="muted">暂无路径</span>';

    bodyEl.innerHTML = `
      <div class="card">
        <div class="row mb-8">
          ${dealTag(jr.deal_status)}
          <span class="muted">跟进周期：${jr.days} 天</span>
        </div>
        <div><strong>推进路径：</strong>${pathChips}</div>
      </div>
      <div class="card">
        <h3 class="card-title mb-8">历史环节产物（${runs.length}）</h3>
        ${runs.length ? runs.slice(0, 10).map((r) => `
          <div class="reply-item" style="cursor:pointer" data-open-run="${r.id}">
            <div>
              <div style="font-weight:600">${esc(r.title)}</div>
              <div class="muted">${esc(r.created_at)} · ${esc(r.summary || "")}</div>
            </div>
            <span class="btn btn-sm">打开</span>
          </div>`).join("") : `<div class="muted">暂无历史产物</div>`}
      </div>
      <div class="card">
        <h3 class="card-title mb-8">行为时间线</h3>
        ${renderTimeline(jr.items || [], 50)}
      </div>
    `;
    bodyEl.querySelectorAll("[data-open-run]").forEach((el) => {
      el.addEventListener("click", async () => {
        const rid = Number(el.dataset.openRun);
        const r = await api(`/api/pipeline/run?id=${rid}`);
        const res = Object.assign({}, r.result, { run_id: r.id, created_at: r.created_at });
        upsertArtifact({
          id: `run-${r.id}`,
          kind: "stage",
          title: res.title || `记录 #${r.id}`,
          subtitle: r.created_at,
          data: res,
        }, true);
      });
    });
  } catch {
    bodyEl.innerHTML = `<div class="card"><div class="muted">暂无客户「${esc(custName)}」的成交旅程记录。</div></div>`;
  }
}

// ======================= 聊天分析视图 =======================
export async function viewAnalyze(el, defaultCustomer = "") {
  const customers = await api("/api/customers", { silent: true }).catch(() => []);
  const llmOn = state.status && state.status.llm && state.status.llm.enabled;
  const savedChannel = localStorage.getItem("tob_channel") || "微信";
  const savedMe = localStorage.getItem("tob_me") || ((state.status && state.status.me_names) || ["我"]).join(",");

  el.innerHTML = `
    <div class="ag-page-scroll">
      <div class="card">
        <div class="card-head">
          <div>
            <h3 class="card-title">📊 微信/飞书/线下聊天深度分析</h3>
            <div class="muted">自动识别关系阶段、机会窗口、产品库存匹配、部门工单与朋友模块战术</div>
          </div>
        </div>
        <div class="row">
          <div class="field" style="flex:1;min-width:160px">
            <label>客户名</label>
            <input type="text" id="a-customer" list="customer-datalist" value="${esc(defaultCustomer)}" placeholder="例如：王工">
            <datalist id="customer-datalist">${customers.map((c) => `<option value="${esc(c.name)}"></option>`).join("")}</datalist>
          </div>
          <div class="field">
            <label>渠道</label>
            <select id="a-channel">
              <option value="微信" ${savedChannel === "微信" ? "selected" : ""}>微信</option>
              <option value="飞书" ${savedChannel === "飞书" ? "selected" : ""}>飞书</option>
              <option value="线下" ${savedChannel === "线下" ? "selected" : ""}>线下</option>
            </select>
          </div>
          <div class="field">
            <label>分析模块</label>
            <div class="radio-group">
              <label><input type="radio" name="a-module" value="sales" checked> 销售主流程</label>
              <label><input type="radio" name="a-module" value="friend"> 朋友模块</label>
            </div>
          </div>
          <div class="field" style="flex:1;min-width:140px">
            <label>我的名字（逗号分隔）</label>
            <input type="text" id="a-me" value="${esc(savedMe)}">
          </div>
        </div>
        <div class="field mt-12">
          <label>聊天记录</label>
          <textarea id="a-text" rows="8" placeholder="直接粘贴微信/飞书聊天记录，例如：&#10;王工 2026-11-20 10:02&#10;你好，0805 10uF 50V X7R 有现货吗？&#10;我 2026-11-20 10:05&#10;王工您好，我马上帮您查一下库存。"></textarea>
        </div>
        <div class="row mt-12" style="justify-content:space-between">
          <label class="row" style="gap:6px;cursor:pointer">
            <input type="checkbox" id="a-llm" ${llmOn ? "checked" : "disabled"}>
            <span>使用大模型</span>
            ${llmOn ? "" : '<span class="muted">（未配置大模型，可在左下角 ⚙ 设置 中配置）</span>'}
          </label>
          <button class="btn btn-primary" id="a-submit">开始分析</button>
        </div>
      </div>
      <div id="a-result"></div>
    </div>
  `;

  const btn = el.querySelector("#a-submit");
  btn.addEventListener("click", async () => {
    const customer = el.querySelector("#a-customer").value.trim();
    const channel = el.querySelector("#a-channel").value;
    const module = el.querySelector('input[name="a-module"]:checked').value;
    const meStr = el.querySelector("#a-me").value.trim();
    const text = el.querySelector("#a-text").value.trim();
    const use_llm = el.querySelector("#a-llm").checked;
    if (!customer || !text) {
      toast("请填写客户名并粘贴聊天记录", "error");
      return;
    }
    localStorage.setItem("tob_channel", channel);
    localStorage.setItem("tob_me", meStr);
    btn.disabled = true;
    btn.textContent = "分析中…";
    try {
      const res = await api("/api/analyze", {
        method: "POST",
        body: {
          customer, channel, module,
          me_names: meStr.split(/[,，]/).map((x) => x.trim()).filter(Boolean),
          text, use_llm,
        },
      });
      await refreshSidebar();
      const box = el.querySelector("#a-result");
      if (res.module === "friend") {
        renderFriendResult(res, box);
        upsertArtifact({ id: `friend-${res.conversation_id || Date.now()}`, kind: "friend", title: `朋友分析 · ${customer}`, data: res }, false);
      } else {
        renderSalesResult(res, box);
        upsertArtifact({ id: `sales-${res.conversation_id || Date.now()}`, kind: "sales", title: `聊天分析 · ${customer}`, data: res }, false);
      }
    } finally {
      btn.disabled = false;
      btn.textContent = "开始分析";
    }
  });
}

// ======================= 客户总览 & 客户详情 =======================
export async function viewCustomers(el) {
  const rows = await api("/api/customers");
  el.innerHTML = `
    <div class="ag-page-scroll">
      <div class="card">
        <div class="card-head">
          <h3 class="card-title">👥 客户总览（${rows.length}）</h3>
          <span class="muted">点击行查看完整客户档案，或点击右侧按钮直接进入该客户的 Agent 会话</span>
        </div>
        ${rows.length ? `<div class="table-wrap"><table>
          <thead><tr><th>客户</th><th>成交状态</th><th>关系阶段</th><th>销售环节</th><th>朋友阶段</th><th>最近更新</th><th>操作</th></tr></thead>
          <tbody>${rows.map((r) => `
            <tr class="clickable" data-name="${esc(r.name)}">
              <td><strong>${esc(r.name)}</strong></td>
              <td>${dealTag(r.deal_status)}</td>
              <td><span class="tag tag-blue">${esc(r.sales_stage)}</span></td>
              <td>${esc(r.sales_step || "-")}</td>
              <td>${r.friend_stage ? `<span class="tag tag-green">${esc(r.friend_stage)}</span>` : "-"}</td>
              <td class="muted">${esc(r.updated_at)}</td>
              <td><a class="btn btn-sm btn-primary" href="#/pipeline?tab=chat&customer=${encodeURIComponent(r.name)}" data-chat-jump="1">💬 进入会话</a></td>
            </tr>`).join("")}
          </tbody></table></div>` : `<div class="muted">还没有客户记录，可在左上角点击「＋ 新建客户会话」。</div>`}
      </div>
    </div>
  `;
  el.querySelectorAll("tr.clickable").forEach((tr) => {
    tr.addEventListener("click", (e) => {
      if (e.target.closest("[data-chat-jump]")) return;
      location.hash = `#/pipeline?tab=customers&name=${encodeURIComponent(tr.dataset.name)}`;
    });
  });
}

export async function viewCustomerDetail(el, params) {
  const name = params.get("name") || "";
  const [c, pStatus, pRuns, stages, jr] = await Promise.all([
    api(`/api/customer?name=${encodeURIComponent(name)}`),
    api(`/api/pipeline/status?customer=${encodeURIComponent(name)}`, { silent: true }).catch(() => ({ current: "lead", counts: {} })),
    api(`/api/pipeline/runs?customer=${encodeURIComponent(name)}`, { silent: true }).catch(() => []),
    loadStages(),
    api(`/api/journey?customer=${encodeURIComponent(name)}`, { silent: true }).catch(() => null),
  ]);
  const f = c.friend || {};
  const fTopics = (f.data && f.data.topics) || [];
  const stageMap = Object.fromEntries(stages.map((s) => [s.id, s]));
  const nums = ["①", "②", "③", "④", "⑤", "⑥", "⑦"];
  const linear = stages.filter((s) => s.id !== "roleplay");
  const rpStage = stageMap.roleplay;
  const deal = c.deal_status || "跟进中";

  const miniRail = linear.map((s, idx) => {
    const info = (pStatus.counts || {})[s.id];
    const cls = info ? "done" : (pStatus.current === s.id ? "current" : "");
    const mark = info ? "✓" : (pStatus.current === s.id ? "●" : "○");
    return `<a class="stage-chip ${cls}" href="#/pipeline?tab=chat&customer=${encodeURIComponent(c.name)}&skill=${s.id}">${mark} ${nums[idx] || ""} ${esc(s.name)}${info ? `<span class="chip-cnt">${info.runs}</span>` : ""}</a>`;
  }).join('<span class="stage-arrow">→</span>') +
    (rpStage ? `<span class="stage-divider"></span><a class="stage-chip ${(pStatus.counts || {}).roleplay ? "done" : ""}" href="#/pipeline?tab=roleplay&customer=${encodeURIComponent(c.name)}">${esc(rpStage.icon)} ${esc(rpStage.name)}${(pStatus.counts || {}).roleplay ? `<span class="chip-cnt">${pStatus.counts.roleplay.runs}</span>` : ""}</a>` : "");

  const pathChips = (jr && jr.path && jr.path.length)
    ? jr.path.map((sid) => `<span class="tag tag-blue">${esc((stageMap[sid] && stageMap[sid].name) || sid)}</span>`).join(" → ")
    : '<span class="muted">暂无路径</span>';

  el.innerHTML = `
    <div class="ag-page-scroll">
      <div class="card">
        <div class="card-head">
          <div class="row">
            <a class="btn btn-sm" href="#/pipeline?tab=customers">← 客户总览</a>
            <h2 style="margin:0;font-size:17px">${esc(c.name)}</h2>
            <select id="cd-deal" style="padding:4px 8px;font-size:13px">
              <option value="跟进中" ${deal === "跟进中" ? "selected" : ""}>跟进中</option>
              <option value="赢单" ${deal === "赢单" ? "selected" : ""}>🏆 赢单</option>
              <option value="丢单" ${deal === "丢单" ? "selected" : ""}>❌ 丢单</option>
            </select>
            <span class="tag tag-blue">${esc(c.sales_stage)}</span>
            ${c.sales_step ? `<span class="tag">${esc(c.sales_step)}</span>` : ""}
            ${f.stage ? `<span class="tag tag-green">朋友·${esc(f.stage)}</span>` : ""}
          </div>
          <div class="row">
            <a class="btn btn-sm btn-primary" href="#/pipeline?tab=chat&customer=${encodeURIComponent(c.name)}">💬 打开客户会话</a>
            <button class="btn btn-sm" id="cd-exp-prof">📄 导出画像 Word</button>
            <span>最近</span>
            <input type="number" id="cd-n" value="3" min="1" max="20" style="width:58px;padding:4px 6px">
            <span>次</span>
            <button class="btn btn-sm" id="cd-exp-min">📄 导出纪要 Word</button>
          </div>
        </div>
        <div class="muted">更新时间：${esc(c.updated_at)}${c.won_at ? ` · 赢单时间：${esc(c.won_at)}` : ""}</div>
      </div>

      <div class="card">
        <h3 class="card-title mb-8">销售进度</h3>
        <div class="ag-rail-bar" style="padding:0;border:none;background:none">${miniRail}</div>
      </div>

      <div class="card">
        <h3 class="card-title mb-8">🛤 成交旅程</h3>
        <div class="row mb-8">
          ${dealTag(jr ? jr.deal_status : deal)}
          <span class="muted">周期：${jr ? jr.days : 0} 天</span>
          <div>路径：${pathChips}</div>
        </div>
        ${renderTimeline(jr ? jr.items : [], 40)}
      </div>

      <div class="card">
        <h3 class="card-title mb-8">环节记录（${pRuns.length}）</h3>
        ${pRuns.length ? `<div class="table-wrap"><table><thead><tr><th>环节</th><th>标题</th><th>摘要</th><th>时间</th></tr></thead><tbody>
          ${pRuns.map((r) => `<tr class="clickable" data-run-id="${r.id}">
            <td><span class="tag tag-blue">${esc((stageMap[r.stage] && stageMap[r.stage].name) || r.stage)}</span></td>
            <td><strong>${esc(r.title)}</strong></td>
            <td class="muted">${esc(r.summary)}</td>
            <td class="muted">${esc(r.created_at)}</td>
          </tr>`).join("")}
        </tbody></table></div>` : `<div class="muted">暂无工作台运行记录，点击上方进度条进入对应 Skill。</div>`}
      </div>

      <div class="card">
        <h3 class="card-title mb-8">客户画像</h3>
        ${renderProfileTable(c.profile)}
      </div>

      <div class="card">
        <h3 class="card-title mb-8">朋友模块状态</h3>
        ${f.stage ? `<div>阶段：<span class="tag tag-green">${esc(f.stage)}</span>　兴趣话题：${esc(fTopics.join("、") || "-")}</div>` : `<div class="muted">未开启朋友模块</div>`}
      </div>

      <div class="card">
        <h3 class="card-title mb-8">相关工单（${(c.tickets || []).length}）</h3>
        ${(c.tickets || []).length ? `<div class="table-wrap"><table><thead><tr><th>编号</th><th>状态</th><th>部门</th><th>类型</th><th>内容</th><th>答复</th></tr></thead><tbody>
          ${c.tickets.map((t) => `<tr><td>#${t.id}</td><td><span class="tag ${t.status === "open" ? "tag-amber" : "tag-green"}">${esc(t.status)}</span></td><td>${esc(t.department)}</td><td>${esc(t.kind)}</td><td>${esc(t.content)}</td><td>${esc(t.reply || "-")}</td></tr>`).join("")}
        </tbody></table></div>` : `<div class="muted">暂无工单</div>`}
      </div>

      <div class="card">
        <h3 class="card-title mb-8">对话记录（${(c.history || []).length}）</h3>
        ${(c.history || []).map((conv) => {
          const a = conv.analysis || {};
          const stName = conv.module === "friend" ? a.stage : a.stage && a.stage.name;
          return `
            <details class="conv-item">
              <summary>
                <span>对话#${conv.id} · ${esc(conv.created_at)} · ${esc(conv.channel)} · ${conv.module === "friend" ? "朋友模块" : "销售"}${stName ? ` · ${esc(stName)}` : ""}</span>
                <button class="btn btn-sm" data-exp-conv="${conv.id}">📄 导出此次纪要</button>
              </summary>
              <div class="chat-log mt-12">
                ${(conv.messages || []).map((m) => `
                  <div class="bubble-row ${m.is_me ? "me" : ""}">
                    <div class="bubble-meta">${esc(m.is_me ? "我" : m.speaker)} ${esc(m.ts || "")}</div>
                    <div class="bubble">${esc(m.content)}</div>
                  </div>`).join("")}
              </div>
            </details>`;
        }).join("") || `<div class="muted">暂无对话</div>`}
      </div>
    </div>
  `;

  el.querySelector("#cd-deal").addEventListener("change", async (e) => {
    await api("/api/customer/deal", { method: "POST", body: { name: c.name, status: e.target.value } });
    toast(`已更新成交状态为「${e.target.value}」`, "ok");
    await refreshSidebar();
    await viewCustomerDetail(el, params);
  });
  el.querySelectorAll("[data-run-id]").forEach((tr) => {
    tr.addEventListener("click", () => {
      location.hash = `#/pipeline?tab=chat&customer=${encodeURIComponent(c.name)}&run=${tr.dataset.runId}`;
    });
  });
  el.querySelector("#cd-exp-prof").addEventListener("click", () =>
    download(`/api/export/profile?customer=${encodeURIComponent(c.name)}`));
  el.querySelector("#cd-exp-min").addEventListener("click", () => {
    const n = Math.max(1, Number(el.querySelector("#cd-n").value) || 1);
    download(`/api/export/minutes?customer=${encodeURIComponent(c.name)}&n=${n}`);
  });
  el.querySelectorAll("[data-exp-conv]").forEach((b) => {
    b.addEventListener("click", (e) => {
      e.preventDefault();
      e.stopPropagation();
      download(`/api/export/minutes?customer=${encodeURIComponent(c.name)}&conv=${b.dataset.expConv}`);
    });
  });
}

// ======================= 知识库 =======================
export async function viewKb(el) {
  const [sources, products, glossary] = await Promise.all([
    api("/api/kb/sources"),
    api("/api/kb/products"),
    api("/api/kb/glossary"),
  ]);

  const pCols = products.length ? Object.keys(products[0]) : [];
  el.innerHTML = `
    <div class="card">
      <h3 class="card-title mb-8">上传文件建立知识库</h3>
      <div class="row">
        <input type="file" id="kb-files" multiple>
        <select id="kb-kind">
          <option value="auto">自动识别类型</option>
          <option value="products">产品/库存/报价 (products)</option>
          <option value="glossary">术语表 (glossary)</option>
          <option value="style">话术风格 (style)</option>
          <option value="doc">其他资料 (doc)</option>
        </select>
        <button class="btn btn-primary" id="kb-upload">上传</button>
      </div>
      <div class="muted mt-8">同名文件重新上传即更新库存和价格；支持 csv / xlsx / pdf / docx / md / txt（上传 Excel/PDF/Word 需安装对应可选包）。</div>
    </div>

    <div class="card">
      <h3 class="card-title mb-8">知识库检索</h3>
      <div class="row">
        <input type="text" id="kb-q" style="flex:1" placeholder="输入规格（如 0805 10uF 50V）或关键词">
        <button class="btn btn-primary" id="kb-search">检索</button>
      </div>
      <div id="kb-search-res" class="mt-12"></div>
    </div>

    <div class="card">
      <h3 class="card-title mb-8">已导入文件（${sources.length}）</h3>
      ${sources.length ? `<div class="table-wrap"><table><thead><tr><th>文件名</th><th>类型</th><th>条数</th><th>导入时间</th><th>操作</th></tr></thead><tbody>
        ${sources.map((s) => `<tr><td>${esc(s.name)}</td><td><span class="tag">${esc(s.kind)}</span></td><td>${s.items}</td><td class="muted">${esc(s.created_at)}</td><td><button class="btn btn-sm btn-danger" data-del="${esc(s.name)}">删除</button></td></tr>`).join("")}
      </tbody></table></div>` : `<div class="muted">知识库为空</div>`}
    </div>

    <div class="card">
      <div class="tabs">
        <button class="tab active" data-tab="prod">产品库（${products.length}）</button>
        <button class="tab" data-tab="gloss">术语库（${glossary.length}）</button>
      </div>
      <div id="kb-tab-prod">
        ${products.length ? `<div class="table-wrap"><table><thead><tr>${pCols.map((k) => `<th>${esc(k)}</th>`).join("")}</tr></thead><tbody>
          ${products.map((p) => `<tr>${pCols.map((k) => `<td>${esc(p[k])}</td>`).join("")}</tr>`).join("")}
        </tbody></table></div>` : `<div class="muted">暂无产品</div>`}
      </div>
      <div id="kb-tab-gloss" style="display:none">
        ${glossary.length ? `<div class="table-wrap"><table><thead><tr><th>术语</th><th>别名</th><th>解释</th><th>给客户讲</th><th>可补充</th></tr></thead><tbody>
          ${glossary.map((g) => `<tr><td><strong>${esc(g.term)}</strong></td><td>${esc(g.aliases || "")}</td><td>${esc(g.explain || "")}</td><td>${esc(g.customer_explain || "")}</td><td>${esc(g.extra || "")}</td></tr>`).join("")}
        </tbody></table></div>` : `<div class="muted">暂无术语</div>`}
      </div>
    </div>
  `;

  el.querySelector("#kb-upload").addEventListener("click", async () => {
    const files = el.querySelector("#kb-files").files;
    const kind = el.querySelector("#kb-kind").value;
    if (!files || !files.length) { toast("请先选择文件", "error"); return; }
    const out = [];
    for (const f of files) {
      try {
        const r = await api(`/api/kb/upload?name=${encodeURIComponent(f.name)}&kind=${encodeURIComponent(kind)}`, {
          method: "POST", raw: f,
        });
        out.push(`✅ ${r.name} → ${r.kind}（${r.items} 条）`);
      } catch (e) {
        out.push(`❌ ${f.name}：${e.message}`);
      }
    }
    toast(out.join("；"), "ok");
    await viewKb(el);
  });

  el.querySelectorAll("[data-del]").forEach((b) => {
    b.addEventListener("click", async () => {
      const name = b.dataset.del;
      if (!confirm(`确定删除知识库文件「${name}」吗？`)) return;
      await api("/api/kb/remove", { method: "POST", body: { name } });
      toast(`已删除 ${name}`, "ok");
      await viewKb(el);
    });
  });

  const doSearch = async () => {
    const q = el.querySelector("#kb-q").value.trim();
    if (!q) return;
    const r = await api(`/api/kb/search?q=${encodeURIComponent(q)}`);
    const box = el.querySelector("#kb-search-res");
    const docHtml = (r.docs || []).map((d) => `<div class="win-item"><strong>[${esc(d.name)}]</strong>（相关度 ${d.score}）<div>${esc(d.text.slice(0, 260))}</div></div>`).join("");
    const prodHtml = (r.products || []).map((p) => {
      const ms = p.matches || [];
      return `<div class="mt-8"><strong>产品检索「${esc(p.need)}」：${ms.length} 个匹配</strong>` +
        (ms.length ? `<ul class="bullets">${ms.map((m) => `<li>${esc(m.part)} · ${esc(m.package || "")} ${esc(m.cap || "")} ${esc(m.volt || "")} ${esc(m.dielectric || "")} · 库存 ${esc(m.stock)} · ¥${esc(m.price)}</li>`).join("")}</ul>` : "") + `</div>`;
    }).join("");
    box.innerHTML = (docHtml || prodHtml) ? (docHtml + prodHtml) : `<div class="muted">没有检索到相关内容</div>`;
  };
  el.querySelector("#kb-search").addEventListener("click", doSearch);
  el.querySelector("#kb-q").addEventListener("keydown", (e) => { if (e.key === "Enter") doSearch(); });

  el.querySelectorAll(".tab").forEach((t) => {
    t.addEventListener("click", () => {
      el.querySelectorAll(".tab").forEach((x) => x.classList.remove("active"));
      t.classList.add("active");
      el.querySelector("#kb-tab-prod").style.display = t.dataset.tab === "prod" ? "" : "none";
      el.querySelector("#kb-tab-gloss").style.display = t.dataset.tab === "gloss" ? "" : "none";
    });
  });
}

// ======================= 部门工单 =======================
export async function viewTickets(el, showAll = false) {
  const rows = await api(`/api/tickets?all=${showAll ? "1" : "0"}`);
  el.innerHTML = `
    <div class="ag-page-scroll">
      <div class="card">
        <div class="card-head">
          <h3 class="card-title">🎫 部门协同工单（${rows.length}）</h3>
          <div class="row">
            <button class="btn btn-sm ${!showAll ? "btn-primary" : ""}" id="tk-open">待处理</button>
            <button class="btn btn-sm ${showAll ? "btn-primary" : ""}" id="tk-all">全部</button>
          </div>
        </div>
        ${rows.length ? "" : `<div class="muted">暂无待处理工单</div>`}
      </div>
      ${rows.map((t) => `
        <div class="card">
          <div class="card-head">
            <div class="row">
              <strong>#${t.id}</strong>
              <span class="tag ${t.status === "open" ? "tag-amber" : "tag-green"}">${esc(t.status)}</span>
              <span class="tag tag-blue">${esc(t.customer || "-")}</span>
              <span>→ <strong>${esc(t.department)}</strong>（${esc(t.kind)}）</span>
            </div>
            <span class="muted">${esc(t.created_at)}</span>
          </div>
          <div>${esc(t.content)}</div>
          ${t.reply ? `<div class="win-item mt-8"><strong>部门答复：</strong>${esc(t.reply)}</div>` : ""}
          ${t.status !== "closed" ? `
            <div class="mt-12">
              <textarea rows="2" id="tk-reply-${t.id}" placeholder="输入部门答复（提交后会自动写回知识库）"></textarea>
              <div class="row mt-8">
                <button class="btn btn-sm btn-primary" data-reply="${t.id}">提交答复</button>
                <button class="btn btn-sm" data-close="${t.id}">关闭工单</button>
              </div>
            </div>` : ""}
        </div>`).join("")}
    </div>
  `;
  el.querySelector("#tk-open").addEventListener("click", () => viewTickets(el, false));
  el.querySelector("#tk-all").addEventListener("click", () => viewTickets(el, true));
  el.querySelectorAll("[data-reply]").forEach((b) => {
    b.addEventListener("click", async () => {
      const id = Number(b.dataset.reply);
      const text = el.querySelector(`#tk-reply-${id}`).value.trim();
      if (!text) { toast("请输入答复内容", "error"); return; }
      await api("/api/tickets/reply", { method: "POST", body: { id, text } });
      toast("答复已写入知识库", "ok");
      await refreshSidebar();
      await viewTickets(el, showAll);
    });
  });
  el.querySelectorAll("[data-close]").forEach((b) => {
    b.addEventListener("click", async () => {
      const id = Number(b.dataset.close);
      await api("/api/tickets/close", { method: "POST", body: { id } });
      toast(`工单 #${id} 已关闭`, "ok");
      await refreshSidebar();
      await viewTickets(el, showAll);
    });
  });
}

// ======================= 智能眼镜 =======================
export async function viewHud(el) {
  const hcfg = (state.status && state.status.hud) || {};
  const curMode = hcfg.mode || "fixed";
  const fixedCps = hcfg.fixed_cps || 6;
  const followCps = hcfg.follow_cps || 5;

  el.innerHTML = `
    <div class="ag-page-scroll">
      <div class="card">
        <div class="card-head">
          <h3 class="card-title">👓 眼镜滚动演示</h3>
          <div class="row">
            <select id="hud-mode">
              <option value="fixed" ${curMode === "fixed" ? "selected" : ""}>固定速度</option>
              <option value="follow" ${curMode === "follow" ? "selected" : ""}>跟随读速（当前 ${followCps} 字/秒）</option>
            </select>
            <label id="hud-slider-wrap" class="row" style="gap:6px;${curMode === "follow" ? "display:none" : ""}">
              <span class="muted">速度</span>
              <input type="range" id="hud-cps" min="1" max="20" step="0.5" value="${fixedCps}">
              <span id="hud-cps-val">${fixedCps} 字/秒</span>
            </label>
          </div>
        </div>
        <div id="hud-stage"></div>
        <div class="field mt-12">
          <label>演示提示（每行一条）</label>
          <textarea id="hud-demo-text" rows="4">${esc(DEMO_TIPS.join("\n"))}</textarea>
        </div>
        <div class="row mt-8">
          <button class="btn btn-primary" id="hud-play">▶ 播放演示</button>
          <button class="btn" id="hud-push-demo">📡 推送到眼镜端</button>
        </div>
      </div>

      <div class="card">
        <h3 class="card-title mb-8">阅读速度校准（用于「跟随读速」模式）</h3>
        <div class="muted mb-8">点击「开始」后按平时速度默读下方文字，读完立刻点「读完了」。</div>
        <div id="cal-text" class="win-item" style="display:none">${esc(CALIBRATE_SAMPLE)}</div>
        <div class="row mt-8">
          <button class="btn btn-primary" id="cal-start">开始校准</button>
          <button class="btn" id="cal-done" disabled>读完了</button>
          <span id="cal-res" class="muted">当前已保存：${followCps} 字/秒</span>
        </div>
      </div>

      <div class="card">
        <h3 class="card-title mb-8">线下会谈模拟（逐句分析并实时推到眼镜）</h3>
        <div class="row">
          <div class="field"><label>客户名</label><input type="text" id="live-cust" value="王工"></div>
          <div class="field"><label>每句间隔（秒）</label><input type="number" id="live-int" value="1" min="0" max="10" step="0.5" style="width:90px"></div>
        </div>
        <div class="field mt-8">
          <label>会谈转写文本（每行「姓名：内容」）</label>
          <textarea id="live-text" rows="6">${esc(LIVE_SAMPLE)}</textarea>
        </div>
        <div class="row mt-8">
          <button class="btn btn-primary" id="live-start">🎙 开始会谈模拟</button>
          <button class="btn" id="live-stop" disabled>停止</button>
        </div>
        <div id="live-pane" class="live-pane mt-12" style="display:none"></div>
      </div>
      <div id="live-final"></div>
    </div>
  `;

  const hud = new Hud(el.querySelector("#hud-stage"), { mode: curMode, fixedCps, followCps });
  state.activeHud = hud;

  const modeSel = el.querySelector("#hud-mode");
  const sliderWrap = el.querySelector("#hud-slider-wrap");
  const cpsSlider = el.querySelector("#hud-cps");
  const cpsVal = el.querySelector("#hud-cps-val");

  modeSel.addEventListener("change", () => {
    sliderWrap.style.display = modeSel.value === "follow" ? "none" : "";
    hud.setMode(modeSel.value, Number(cpsSlider.value));
  });
  cpsSlider.addEventListener("input", () => {
    cpsVal.textContent = `${cpsSlider.value} 字/秒`;
    if (modeSel.value === "fixed") hud.setMode("fixed", Number(cpsSlider.value));
  });

  el.querySelector("#hud-play").addEventListener("click", () => {
    const tips = el.querySelector("#hud-demo-text").value.split("\n").map((x) => x.trim()).filter(Boolean);
    hud.play(tips, "演示");
  });
  el.querySelector("#hud-push-demo").addEventListener("click", () => {
    const tips = el.querySelector("#hud-demo-text").value.split("\n").map((x) => x.trim()).filter(Boolean);
    pushToGlasses(tips, "演示");
  });

  let calT0 = 0;
  const calStart = el.querySelector("#cal-start");
  const calDone = el.querySelector("#cal-done");
  const calText = el.querySelector("#cal-text");
  const calRes = el.querySelector("#cal-res");
  calStart.addEventListener("click", () => {
    calText.style.display = "";
    calStart.disabled = true;
    calDone.disabled = false;
    calT0 = performance.now();
  });
  calDone.addEventListener("click", async () => {
    const sec = Math.max(0.5, (performance.now() - calT0) / 1000);
    const cps = Math.max(1.5, Math.min(25, CALIBRATE_SAMPLE.length / sec));
    calStart.disabled = false;
    calDone.disabled = true;
    const res = await api("/api/settings/hud", { method: "POST", body: { follow_cps: cps } });
    if (state.status && state.status.hud) state.status.hud.follow_cps = res.follow_cps;
    hud.followCps = res.follow_cps;
    if (hud.mode === "follow") hud.setMode("follow");
    calRes.textContent = `校准完成：${res.follow_cps} 字/秒（已保存）`;
    toast(`已保存你的阅读速度：${res.follow_cps} 字/秒`, "ok");
  });

  let liveAborted = false;
  const liveStart = el.querySelector("#live-start");
  const liveStop = el.querySelector("#live-stop");
  const livePane = el.querySelector("#live-pane");
  const liveFinal = el.querySelector("#live-final");

  liveStop.addEventListener("click", () => { liveAborted = true; });
  liveStart.addEventListener("click", async () => {
    const customer = el.querySelector("#live-cust").value.trim() || "客户";
    const text = el.querySelector("#live-text").value.trim();
    const interval = Math.max(0, Number(el.querySelector("#live-int").value) || 0) * 1000;
    if (!text) { toast("请填写转写文本", "error"); return; }

    liveAborted = false;
    liveStart.disabled = true;
    liveStop.disabled = false;
    livePane.style.display = "";
    livePane.innerHTML = "";
    liveFinal.innerHTML = "";
    hud.stop(false);
    hud.queue = [];
    hud.idx = 0;

    try {
      const parsed = await api("/api/live/parse", { method: "POST", body: { customer, text } });
      const msgs = parsed.messages || [];
      const shown = new Set();
      for (let i = 0; i < msgs.length; i++) {
        if (liveAborted) break;
        const m = msgs[i];
        const line = document.createElement("div");
        line.className = "mb-8";
        line.innerHTML = `<strong>${esc(m.is_me ? "我" : m.speaker)}：</strong>${esc(m.content)}`;
        livePane.appendChild(line);
        livePane.scrollTop = livePane.scrollHeight;

        if (!m.is_me) {
          const step = await api("/api/live/step", { method: "POST", body: { customer, text, upto: i + 1 } });
          const fresh = (step.tips || []).filter((t) => !shown.has(t));
          fresh.forEach((t) => shown.add(t));
          if (fresh.length) hud.enqueue(fresh);
        }
        if (interval > 0 && i < msgs.length - 1) {
          await new Promise((r) => setTimeout(r, interval));
        }
      }
      if (!liveAborted && msgs.length) {
        const fullText = msgs.map((m) => `${m.is_me ? "我" : m.speaker}：${m.content}`).join("\n");
        const res = await api("/api/analyze", {
          method: "POST",
          body: { customer, text: fullText, channel: "线下", module: "sales", use_llm: Boolean(state.status && state.status.llm && state.status.llm.enabled) },
        });
        await refreshSidebar();
        renderSalesResult(res, liveFinal);
      }
    } finally {
      liveStart.disabled = false;
      liveStop.disabled = true;
    }
  });
}

// ======================= 设置（大模型 / 知识库 / Skills） =======================
export async function viewSettings(el, params) {
  const tParam = params.get("tab");
  let tab = (tParam === "kb" || tParam === "skills") ? tParam : "llm";
  el.innerHTML = `
    <div class="ag-page-scroll">
      <div class="tabs">
        <button class="tab ${tab === "llm" ? "active" : ""}" data-stab="llm">🤖 大模型</button>
        <button class="tab ${tab === "kb" ? "active" : ""}" data-stab="kb">📚 知识库</button>
        <button class="tab ${tab === "skills" ? "active" : ""}" data-stab="skills">⚡ Skills</button>
      </div>
      <div id="set-body"></div>
    </div>
  `;
  const body = el.querySelector("#set-body");

  async function renderLlmTab() {
    const cfg = await api("/api/settings/llm");
    const srcLabel = { settings: "本机设置", env: "环境变量", none: "无" }[cfg.key_source] || cfg.key_source;
    const keyPlaceholder = cfg.has_key ? `已保存：${cfg.key_masked}（留空则不修改）` : "未设置";

    body.innerHTML = `
      <div class="card">
        <div class="card-head">
          <h3 class="card-title">大模型配置</h3>
          <div class="row">
            <span class="tag ${cfg.enabled ? "tag-green" : ""}">${cfg.enabled ? "已启用" : "未启用（规则引擎）"}</span>
            <span class="muted">Key 来源：${esc(srcLabel)}</span>
          </div>
        </div>

        <div class="grid-2">
          <div class="field">
            <label>快速预设</label>
            <select id="llm-preset">
              <option value="">-- 选择预设自动填入 --</option>
              ${(cfg.presets || []).map((p, i) => `<option value="${i}">${esc(p.name)}</option>`).join("")}
            </select>
          </div>
          <div class="field">
            <label>模型提供商 (provider)</label>
            <select id="llm-provider">
              <option value="none" ${cfg.provider === "none" ? "selected" : ""}>规则引擎（离线）</option>
              <option value="openai_compatible" ${cfg.provider === "openai_compatible" ? "selected" : ""}>openai_compatible（DeepSeek / 通义 / OpenAI）</option>
              <option value="gemini" ${cfg.provider === "gemini" ? "selected" : ""}>gemini</option>
              <option value="claude" ${cfg.provider === "claude" ? "selected" : ""}>claude</option>
            </select>
          </div>
          <div class="field">
            <label>接口地址 Base URL（留空使用官方地址）</label>
            <input type="text" id="llm-url" value="${esc(cfg.base_url || "")}" placeholder="例如：https://api.deepseek.com/v1">
          </div>
          <div class="field">
            <label>模型名称 (model)</label>
            <input type="text" id="llm-model" value="${esc(cfg.model || "")}" placeholder="例如：deepseek-chat / qwen-plus">
          </div>
          <div class="field">
            <label>API Key</label>
            <input type="password" id="llm-key" placeholder="${esc(keyPlaceholder)}" autocomplete="new-password">
            <label class="row mt-8" style="gap:6px;cursor:pointer;font-weight:400;color:var(--text)">
              <input type="checkbox" id="llm-clear"> 清除已保存的 Key
            </label>
          </div>
          <div class="row">
            <div class="field" style="flex:1">
              <label>Temperature（0~2）</label>
              <input type="number" id="llm-temp" value="${esc(cfg.temperature)}" min="0" max="2" step="0.1">
            </div>
            <div class="field" style="flex:1">
              <label>超时秒数（5~300）</label>
              <input type="number" id="llm-timeout" value="${esc(cfg.timeout)}" min="5" max="300" step="1">
            </div>
          </div>
        </div>

        <div class="row mt-12">
          <button class="btn" id="llm-test">🔌 测试连接</button>
          <button class="btn btn-primary" id="llm-save">💾 保存</button>
          <span id="llm-test-res" class="muted"></span>
        </div>
        <div class="muted mt-12">API Key 仅保存在本机 data/tob.db；也可用环境变量 TOB_LLM_API_KEY。CLI 与 Web 共用此配置。</div>
      </div>
    `;

    const presetSel = body.querySelector("#llm-preset");
    const provSel = body.querySelector("#llm-provider");
    const urlInp = body.querySelector("#llm-url");
    const modelInp = body.querySelector("#llm-model");
    const keyInp = body.querySelector("#llm-key");
    const clearChk = body.querySelector("#llm-clear");
    const tempInp = body.querySelector("#llm-temp");
    const timeoutInp = body.querySelector("#llm-timeout");
    const testRes = body.querySelector("#llm-test-res");

    presetSel.addEventListener("change", () => {
      const idx = presetSel.value;
      if (idx === "") return;
      const p = cfg.presets[Number(idx)];
      if (!p) return;
      provSel.value = p.provider;
      urlInp.value = p.base_url;
      modelInp.value = p.model;
    });

    const readForm = () => ({
      provider: provSel.value,
      base_url: urlInp.value.trim(),
      model: modelInp.value.trim(),
      api_key: keyInp.value.trim(),
      clear_key: clearChk.checked,
      temperature: Number(tempInp.value),
      timeout: Number(timeoutInp.value),
    });

    body.querySelector("#llm-test").addEventListener("click", async () => {
      testRes.textContent = "测试中…";
      try {
        const r = await api("/api/settings/llm/test", { method: "POST", body: readForm() });
        if (r.ok) {
          testRes.innerHTML = `<span class="tag tag-green">✅ 连接成功（${r.latency_ms} ms）：${esc(r.reply)}</span>`;
        } else {
          testRes.innerHTML = `<span class="tag tag-red">❌ ${esc(r.error)}</span>`;
        }
      } catch (e) {
        testRes.innerHTML = `<span class="tag tag-red">❌ ${esc(e.message)}</span>`;
      }
    });

    body.querySelector("#llm-save").addEventListener("click", async () => {
      await api("/api/settings/llm", { method: "POST", body: readForm() });
      toast("大模型配置已保存", "ok");
      await loadStatus();
      await renderLlmTab();
    });
  }

  async function renderSkillsTab() {
    const skills = await loadSkills();
    body.innerHTML = `
      <div class="card">
        <div class="card-head">
          <h3 class="card-title">已加载的销售 Skills（${skills.length}）</h3>
          <span class="muted">编辑 skills/ 目录下的 SKILL.md 与 skill.json 后重启服务生效；点击「查看 SKILL.md」将在右侧产物面板打开</span>
        </div>
      </div>
      <div class="grid-2">
        ${skills.map((sk, i) => `
          <div class="card">
            <div class="card-head">
              <div class="row">
                <span>${esc(sk.icon)}</span>
                <strong>${esc(sk.display_name)}</strong>
                <span class="tag tag-blue">/${esc(sk.cmd)}</span>
              </div>
              <button class="btn btn-sm" data-view-sk="${i}">查看 SKILL.md</button>
            </div>
            <div class="muted mb-8"><code>${esc(sk.skill_name)}</code> · <code>skills/${esc(sk.folder)}/</code></div>
            <div>${esc(sk.description)}</div>
          </div>`).join("")}
      </div>
    `;
    body.querySelectorAll("[data-view-sk]").forEach((b) => {
      b.addEventListener("click", () => {
        const sk = skills[Number(b.dataset.viewSk)];
        logEvent("view_skill", { skill: sk.id, detail: { skill_name: sk.skill_name } });
        openTextModal(`⚡ ${sk.display_name}（skills/${sk.folder}/SKILL.md）`, sk.instructions || "");
      });
    });
  }

  async function switchTab(t) {
    tab = t;
    el.querySelectorAll("[data-stab]").forEach((b) => b.classList.toggle("active", b.dataset.stab === t));
    history.replaceState(null, "", `#/settings?tab=${t}`);
    if (t === "kb") await viewKb(body);
    else if (t === "skills") await renderSkillsTab();
    else await renderLlmTab();
  }

  el.querySelectorAll("[data-stab]").forEach((b) => {
    b.addEventListener("click", () => switchTab(b.dataset.stab));
  });
  await switchTab(tab);
}
