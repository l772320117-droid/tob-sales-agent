/** 对话内嵌产物卡片渲染 & 右侧产物面板文档渲染（销售分析 / 朋友模块 / Skill 产物 / Markdown）。 */
import {
  api, download, esc, logEvent, openArtifactById, openHudModal,
  pushToGlasses, refreshSidebar, state, toast,
} from "./core.mjs";

export function renderProfileTable(profile) {
  const order = ["企业", "个人", "需求"];
  const secs = [...order, ...Object.keys(profile || {}).filter((k) => !order.includes(k))];
  const rows = [];
  for (const sec of secs) {
    const fields = (profile || {})[sec] || {};
    for (const [field, entries] of Object.entries(fields)) {
      if (!entries || !entries.length) continue;
      const vals = entries.map((e) => e.v).join("、");
      const srcs = [...new Set(entries.map((e) => e.src))].join("、");
      const latest = entries.map((e) => e.t).sort().slice(-1)[0] || "";
      rows.push(`<tr><td>${esc(sec)}层</td><td>${esc(field)}</td><td>${esc(vals)}</td><td>${esc(srcs)}</td><td>${esc(latest)}</td></tr>`);
    }
  }
  if (!rows.length) return `<div class="muted">暂无画像信息</div>`;
  return `<div class="table-wrap"><table><thead><tr><th>分类</th><th>字段</th><th>内容</th><th>来源</th><th>时间</th></tr></thead><tbody>${rows.join("")}</tbody></table></div>`;
}

function copyText(txt, meta = null) {
  if (navigator.clipboard && navigator.clipboard.writeText) {
    navigator.clipboard.writeText(txt).then(() => toast("已复制到剪贴板", "ok")).catch(() => toast("已复制", "ok"));
  } else {
    toast("已复制", "ok");
  }
  if (meta) logEvent("copy_script", meta);
}

/** 对话流中的紧凑型 Agent 回合渲染（含关键摘要、快捷复制话术与 Antigravity 产物芯片） */
export function renderChatTurnResult(msg, container, opts = {}) {
  const res = msg.result || {};
  const meta = msg.meta || {};
  const stages = state.stages || [];
  const skills = state.skills || [];
  const stageMap = Object.fromEntries(stages.map((s) => [s.id, s]));
  const skillMap = Object.fromEntries(skills.map((s) => [s.id, s]));
  const sk = msg.skill ? skillMap[msg.skill] : null;
  const nextMeta = res.next ? stageMap[res.next] : null;
  const artId = opts.artifactId || `run-${res.run_id || msg.id}`;

  // 提取最多 2 条可复制话术放在对话回合内，方便直接复制；完整表格与卡片放入右侧产物面板
  const copyItems = [];
  for (const sec of res.sections || []) {
    if (sec.type === "copy") {
      for (const txt of sec.items || []) {
        if (copyItems.length < 2) copyItems.push({ title: sec.title || "", text: txt });
      }
    }
  }

  // 若是报价或评分，提取一条精简高亮行
  let highlightHtml = "";
  const firstTbl = (res.sections || []).find((s) => s.type === "table" && s.rows && s.rows.length);
  if (firstTbl && res.stage === "proposal") {
    const preview = firstTbl.rows.slice(0, 2).map((r) => `${esc(r[0])} (${esc(r[2])} pcs · ${esc(r[5])})`).join("；");
    highlightHtml = `<div class="muted mb-8">📌 匹配预览：${preview}${firstTbl.rows.length > 2 ? ` 等 ${firstTbl.rows.length} 项` : ""}</div>`;
  }

  const secNames = (res.sections || []).map((s) => s.title).filter(Boolean).slice(0, 4).join(" · ");
  const isArtActive = state.paneOpen && state.paneTab === "doc" && state.activeArtifactId === artId;

  const actionsHtml = (res.actions || []).map((a, i) =>
    a.type === "create_customers"
      ? `<button class="btn btn-primary btn-sm" data-turn-act="${i}">➕ ${esc(a.label)}</button>`
      : ""
  ).join("");

  container.innerHTML = `
    <div class="ag-step-head">
      <span class="ag-step-badge">${esc(sk ? sk.icon : "⚡")} ${esc(sk ? sk.display_name : (res.title || "Skill"))}</span>
      ${meta.routed ? `<span class="tag tag-amber">已自动选择：${esc(meta.reason || "")}</span>` : ""}
      <span class="muted">${esc(res.engine || "")}</span>
      <span class="muted" style="margin-left:auto">${esc(msg.created_at || "")}</span>
    </div>
    ${res.llm_error ? `<div class="tag tag-amber mb-8">大模型调用失败，已使用规则引擎：${esc(res.llm_error)}</div>` : ""}
    ${res.summary ? `<div class="ag-turn-summary">${esc(res.summary)}</div>` : ""}
    ${highlightHtml}
    ${copyItems.map((it, idx) => `
      <div class="reply-item">
        <div>${esc(it.text)}</div>
        <button class="btn btn-sm" data-turn-copy="${idx}">复制</button>
      </div>`).join("")}

    <div class="ag-artifact-chip ${isArtActive ? "active" : ""}" data-art-chip="${esc(artId)}">
      <div class="ag-ac-left">
        <div class="ag-ac-icon">${esc(sk ? sk.icon : "📄")}</div>
        <div>
          <div class="ag-ac-title">${esc(res.title || "运行产物")}</div>
          <div class="ag-ac-meta">${esc(secNames || "点击在右侧产物面板查看完整报告与表格")}</div>
        </div>
      </div>
      <div class="ag-ac-actions">
        ${res.run_id ? `<button class="btn btn-sm" data-turn-exp="1">📄 导出 Word</button>` : ""}
        ${res.hud_tips && res.hud_tips.length ? `<button class="btn btn-sm" data-turn-hud="1">👓 眼镜预览</button>` : ""}
        <button class="btn btn-sm btn-primary" data-turn-open="1">◫ 打开产物</button>
      </div>
    </div>

    ${(actionsHtml || nextMeta) ? `
      <div class="row mt-8">
        ${actionsHtml}
        ${nextMeta ? `<button class="btn btn-sm" data-turn-next="1">下一步：${esc(nextMeta.icon || "")} ${esc(nextMeta.name)} →</button>` : ""}
      </div>` : ""}
  `;

  container.querySelectorAll("[data-turn-copy]").forEach((b) => {
    b.addEventListener("click", () => {
      const it = copyItems[Number(b.dataset.turnCopy)];
      copyText(it.text, { skill: res.stage, customer: opts.customer || "", detail: { title: it.title, text: it.text } });
    });
  });

  const chip = container.querySelector("[data-art-chip]");
  chip?.addEventListener("click", (e) => {
    if (e.target.closest("[data-turn-exp],[data-turn-hud]")) return;
    openArtifactById(artId);
  });
  container.querySelector("[data-turn-exp]")?.addEventListener("click", (e) => {
    e.stopPropagation();
    download(`/api/pipeline/export?id=${res.run_id}`);
  });
  container.querySelector("[data-turn-hud]")?.addEventListener("click", (e) => {
    e.stopPropagation();
    openHudModal(res.hud_tips, res.title);
  });
  container.querySelector("[data-turn-next]")?.addEventListener("click", () => {
    logEvent("suggest_click", { skill: res.next, customer: opts.customer || "", detail: { from: res.stage } });
    if (opts.onSelectStage && res.next) opts.onSelectStage(res.next, "suggest");
  });
  container.querySelectorAll("[data-turn-act]").forEach((b) => {
    b.addEventListener("click", async () => {
      const act = res.actions[Number(b.dataset.turnAct)];
      if (act && act.type === "create_customers") {
        const out = await api("/api/customers/create", { method: "POST", body: { names: act.names } });
        toast(`已导入 ${out.created.length} 家客户：${out.created.join("、")}`, "ok");
        await refreshSidebar();
        if (opts.onCustomersChanged) opts.onCustomersChanged();
      }
    });
  });
}

// ======================= 完整产物渲染器（用于右侧面板及独立视图） =======================
export function renderSalesResult(r, container) {
  const st = r.stage;
  const m = r.metrics;
  const s = r.summary || {};
  const barCls = m.score >= 65 ? "high" : m.score < 35 ? "low" : "";
  const gap = m.avg_reply_minutes != null ? ` · 平均回复 ${m.avg_reply_minutes} 分钟` : "";

  const winHtml = (r.windows || []).length
    ? r.windows.map((w) => `
        <div class="win-item ${w.type === "risk" ? "risk" : ""}">
          <div class="row">
            <span class="tag ${w.type === "risk" ? "tag-red" : "tag-green"}">${w.type === "risk" ? "风险" : "机会"}</span>
            ${w.open_now ? '<span class="tag tag-amber">正在发生</span>' : ""}
            <strong>${esc(w.name)}</strong>
            ${w.keywords && w.keywords.length ? `<span class="muted">（${esc(w.keywords.join("、"))}）</span>` : ""}
          </div>
          <div class="muted mt-8">依据：「${esc(w.evidence)}」</div>
          <div class="mt-8">建议：${esc(w.advice)}</div>
        </div>`).join("")
    : `<div class="muted">暂无</div>`;

  const termHtml = (r.terms || []).length
    ? `<div class="table-wrap"><table><thead><tr><th>术语</th><th>来源</th><th>解释</th><th>给客户讲</th><th>可补充</th></tr></thead><tbody>` +
      r.terms.map((t) => `<tr><td><strong>${esc(t.term)}</strong></td><td>${esc(t.source || "")}</td><td>${esc(t.explain || "")}</td><td>${esc(t.customer_explain || "")}</td><td>${esc(t.extra || "")}</td></tr>`).join("") +
      `</tbody></table></div>`
    : `<div class="muted">未发现专业术语</div>`;

  const prodRows = [];
  for (const p of r.products || []) {
    const qty = p.qty ? `${Number(p.qty).toLocaleString()} pcs` : "-";
    if (p.matches && p.matches.length) {
      for (const x of p.matches) {
        const stock = x.stock != null ? Number(x.stock).toLocaleString() : "未知";
        prodRows.push(`<tr><td>${esc(p.need)}</td><td>${esc(qty)}</td><td>${x.enough ? "✅" : "⚠"} ${esc(x.part)}<div class="muted">${esc(x.spec)}</div></td><td>${esc(stock)}</td><td>¥${esc(x.price)}</td><td>${esc(x.leadtime)} 周</td><td>${esc(p.status)}</td></tr>`);
      }
    } else {
      const ans = p.answer ? `<div class="muted mt-8">${esc(p.answer).replace(/\n/g, "<br>")}</div>` : "";
      prodRows.push(`<tr><td>${esc(p.need)}</td><td>${esc(qty)}</td><td colspan="4" class="muted">无匹配型号</td><td>${esc(p.status)}${ans}</td></tr>`);
    }
  }
  const prodHtml = prodRows.length
    ? `<div class="table-wrap"><table><thead><tr><th>需求规格</th><th>用量</th><th>匹配型号</th><th>库存</th><th>单价</th><th>交期</th><th>状态</th></tr></thead><tbody>${prodRows.join("")}</tbody></table></div>`
    : `<div class="muted">对话中没有识别到具体规格</div>`;

  const ticketHtml = (r.tickets || []).length
    ? `<div class="table-wrap"><table><thead><tr><th>编号</th><th>部门</th><th>类型</th><th>内容</th><th>推送</th></tr></thead><tbody>` +
      r.tickets.map((t) => `<tr><td>#${esc(t.id)}</td><td>${esc(t.department)}</td><td>${esc(t.kind)}</td><td>${esc(t.content)}</td><td>${t.pushed ? "已推送" : t.new ? "本地记录" : "已存在"}</td></tr>`).join("") +
      `</tbody></table></div>`
    : `<div class="muted">无需开工单</div>`;

  const repliesHtml = (r.replies || []).length
    ? r.replies.map((rep, i) => `
        <div class="reply-item">
          <div>${esc(rep)}</div>
          <button class="btn btn-sm" data-copy="${i}">复制</button>
        </div>`).join("")
    : `<div class="muted">未配置大模型，暂无定制回复（请参考下方行动建议与话术模板）</div>`;

  container.innerHTML = `
    <div class="card">
      <div class="card-head">
        <div class="row">
          <span class="card-title">分析结果 · ${esc(r.customer)}</span>
          <span class="tag tag-blue">${esc(r.channel)}</span>
          <span class="muted">${esc(r.engine)}</span>
        </div>
        <div class="row">
          <button class="btn btn-sm" data-exp-prof="1">📄 导出画像 Word</button>
          ${r.conversation_id ? `<button class="btn btn-sm" data-exp-min="1">📄 导出纪要 Word</button>` : ""}
        </div>
      </div>
      ${r.llm_error ? `<div class="tag tag-amber">大模型调用失败，已使用规则引擎：${esc(r.llm_error)}</div>` : ""}
    </div>

    <div class="card">
      <div class="card-head">
        <h3 class="card-title">1. 关系阶段</h3>
        <div><span class="tag tag-blue">${esc(st.name)}（置信度 ${esc(st.confidence)}）</span> <span class="muted">历史：${esc(st.previous || "无")} → 下一阶段：${esc(st.next)}</span></div>
      </div>
      <div><strong>依据：</strong>${esc(st.llm_evidence || st.evidence)}</div>
      ${st.note ? `<div class="tag tag-amber mt-8">${esc(st.note)}</div>` : ""}
      <div class="mt-8"><strong>目标：</strong>${esc(st.goal)}</div>
      <div class="grid-2 mt-12">
        <div><strong>可以聊</strong><ul class="bullets">${(st.allowed || []).map((x) => `<li>${esc(x)}</li>`).join("")}</ul></div>
        <div><strong>禁忌</strong><ul class="bullets">${(st.taboo || []).map((x) => `<li>${esc(x)}</li>`).join("")}</ul></div>
      </div>
      <div class="mt-8 muted"><strong>升级条件：</strong>${esc((st.upgrade_when || []).join("；"))}</div>
    </div>

    <div class="card">
      <div class="card-head">
        <h3 class="card-title">2. 销售环节 & 回应强度</h3>
        <span class="tag tag-blue">${esc(r.sales_step)}</span>
      </div>
      <div class="row">
        <strong>${esc(m.score)} 分</strong>
        <div class="bar-wrap"><div class="bar-fill ${barCls}" style="width:${Math.min(100, m.score)}%"></div></div>
      </div>
      <div class="muted mt-8">字数：客户 ${m.customer_chars} / 我 ${m.my_chars}（平衡 ${m.balance}） · 客户提问 ${m.customer_questions} 次 · 积极回应 ${m.positive} 次${esc(gap)}</div>
    </div>

    <div class="card"><h3 class="card-title mb-8">3. 机会窗口</h3>${winHtml}</div>
    <div class="card"><h3 class="card-title mb-8">4. 专业术语</h3>${termHtml}</div>
    <div class="card"><h3 class="card-title mb-8">5. 产品匹配</h3>${prodHtml}</div>
    <div class="card"><h3 class="card-title mb-8">6. 工单</h3>${ticketHtml}</div>
    <div class="card"><h3 class="card-title mb-8">7. 客户画像（累计）</h3>${renderProfileTable(r.profile)}</div>

    <div class="card">
      <h3 class="card-title mb-8">8. 对话纪要</h3>
      ${s["一句话总结"] ? `<div class="mb-8"><strong>总结：</strong>${esc(s["一句话总结"])}</div>` : ""}
      <div class="muted">消息数：${esc(s["消息数"])} · 客户最后一句：「${esc((s["客户最后一句"] || "").slice(0, 80))}」</div>
      ${(s["我方承诺"] || []).length ? `<div class="mt-8"><strong>我方承诺（需兑现）：</strong><ul class="bullets">${s["我方承诺"].map((x) => `<li>${esc(x)}</li>`).join("")}</ul></div>` : ""}
      ${(s["客户动作"] || []).length ? `<div class="mt-8"><strong>客户动作：</strong><ul class="bullets">${s["客户动作"].map((x) => `<li>${esc(x)}</li>`).join("")}</ul></div>` : ""}
      ${(s["待办"] || []).length ? `<div class="mt-8"><strong>待办：</strong><ul class="bullets">${s["待办"].map((x) => `<li>${esc(x)}</li>`).join("")}</ul></div>` : ""}
    </div>

    <div class="card"><h3 class="card-title mb-8">9. 建议回复</h3>${repliesHtml}</div>
    <div class="card"><h3 class="card-title mb-8">10. 行动建议</h3><ul class="bullets">${(r.suggestions || []).map((x) => `<li>${esc(x)}</li>`).join("")}</ul></div>

    <div class="card">
      <div class="card-head">
        <h3 class="card-title">11. 眼镜提示</h3>
        <div class="row">
          <button class="btn btn-sm btn-primary" data-hud-prev="1">👓 眼镜预览</button>
          <button class="btn btn-sm" data-hud-push="1">📡 推送到眼镜</button>
        </div>
      </div>
      <div>${(r.hud_tips || []).map((t) => `<span class="tip-pill">${esc(t)}</span>`).join("")}</div>
    </div>
  `;

  container.querySelector("[data-exp-prof]")?.addEventListener("click", () =>
    download(`/api/export/profile?customer=${encodeURIComponent(r.customer)}`));
  container.querySelector("[data-exp-min]")?.addEventListener("click", () =>
    download(`/api/export/minutes?customer=${encodeURIComponent(r.customer)}&conv=${r.conversation_id}`));
  container.querySelectorAll("[data-copy]").forEach((b) => {
    b.addEventListener("click", () => {
      const txt = r.replies[Number(b.dataset.copy)];
      copyText(txt, { skill: "analyze", customer: r.customer, detail: { title: "建议回复", text: txt } });
    });
  });
  container.querySelector("[data-hud-prev]")?.addEventListener("click", () =>
    openHudModal(r.hud_tips, `${r.customer} · 销售`));
  container.querySelector("[data-hud-push]")?.addEventListener("click", () =>
    pushToGlasses(r.hud_tips, `${r.customer} · 销售`));
}

export function renderFriendResult(r, container) {
  const pct = Math.round((r.progress || 0) * 100);
  const topics = r.all_topics || r.topics || [];
  container.innerHTML = `
    <div class="card">
      <div class="card-head">
        <div class="row">
          <span class="card-title">朋友模块 · ${esc(r.customer)}</span>
          <span class="tag tag-green">${esc(r.stage)}</span>
          <span class="muted">${esc(r.engine)}</span>
        </div>
        ${r.conversation_id ? `<button class="btn btn-sm" data-exp-fmin="1">📄 导出本次纪要 Word</button>` : ""}
      </div>
      <div><strong>目标：</strong>${esc(r.goal)}</div>
      <div class="row mt-12">
        <span>战术完成度 <strong>${pct}%</strong></span>
        <div class="bar-wrap"><div class="bar-fill high" style="width:${pct}%"></div></div>
      </div>
    </div>

    <div class="card">
      <h3 class="card-title mb-8">本阶段战术检查</h3>
      <div class="table-wrap"><table><thead><tr><th>状态</th><th>战术</th><th>执行方</th><th>依据</th></tr></thead><tbody>
        ${(r.checklist || []).map((c) => `<tr><td>${c.done ? "☑" : "☐"}</td><td>${esc(c.name)}</td><td>${esc(c.by)}</td><td>${esc((c.evidence || []).join("、"))}</td></tr>`).join("")}
      </tbody></table></div>
    </div>

    <div class="card grid-2">
      <div><h3 class="card-title mb-8">方法</h3><ul class="bullets">${(r.advice || []).map((x) => `<li>${esc(x)}</li>`).join("")}</ul></div>
      <div><h3 class="card-title mb-8">禁忌</h3><ul class="bullets">${(r.taboo || []).map((x) => `<li>${esc(x)}</li>`).join("")}</ul></div>
    </div>

    <div class="card">
      <h3 class="card-title mb-8">对方兴趣话题</h3>
      ${topics.length ? topics.map((t) => `<span class="tag tag-blue" style="margin-right:6px">${esc(t)}</span>`).join("") : '<span class="muted">暂无</span>'}
      ${r.observations ? `<div class="mt-8"><strong>观察：</strong>${esc(r.observations)}</div>` : ""}
    </div>

    ${(r.replies || []).length ? `<div class="card"><h3 class="card-title mb-8">建议回复</h3>${r.replies.map((rep, i) => `<div class="reply-item"><div>${esc(rep)}</div><button class="btn btn-sm" data-fcopy="${i}">复制</button></div>`).join("")}</div>` : ""}

    <div class="card"><h3 class="card-title mb-8">下一步</h3><ul class="bullets">${(r.suggestions || []).map((x) => `<li>${esc(x)}</li>`).join("")}</ul></div>

    <div class="card">
      <div class="card-head">
        <h3 class="card-title">眼镜提示</h3>
        <div class="row">
          <button class="btn btn-sm btn-primary" data-fhud-prev="1">👓 眼镜预览</button>
          <button class="btn btn-sm" data-fhud-push="1">📡 推送到眼镜</button>
        </div>
      </div>
      <div>${(r.hud_tips || []).map((t) => `<span class="tip-pill">${esc(t)}</span>`).join("")}</div>
    </div>
  `;
  container.querySelector("[data-exp-fmin]")?.addEventListener("click", () =>
    download(`/api/export/minutes?customer=${encodeURIComponent(r.customer)}&conv=${r.conversation_id}`));
  container.querySelectorAll("[data-fcopy]").forEach((b) => {
    b.addEventListener("click", () => copyText(r.replies[Number(b.dataset.fcopy)]));
  });
  container.querySelector("[data-fhud-prev]")?.addEventListener("click", () =>
    openHudModal(r.hud_tips, `${r.customer} · 朋友`));
  container.querySelector("[data-fhud-push]")?.addEventListener("click", () =>
    pushToGlasses(r.hud_tips, `${r.customer} · 朋友`));
}

export function renderStageResult(res, container, opts = {}) {
  const stages = state.stages || [];
  const stageMap = Object.fromEntries(stages.map((s) => [s.id, s]));
  const nextMeta = res.next ? stageMap[res.next] : null;
  const copyItems = [];

  const secHtml = (res.sections || []).map((sec) => {
    let body = "";
    if (sec.type === "kv") {
      const rows = (sec.items || []).map(([k, v]) => `<tr><th style="width:130px">${esc(k)}</th><td>${esc(v)}</td></tr>`).join("");
      body = `<div class="table-wrap"><table><tbody>${rows}</tbody></table></div>`;
    } else if (sec.type === "list") {
      const items = sec.items || [];
      body = items.length ? `<ul class="bullets">${items.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>` : `<div class="muted">（无）</div>`;
    } else if (sec.type === "copy") {
      const items = sec.items || [];
      body = items.map((txt) => {
        const ci = copyItems.length;
        copyItems.push({ title: sec.title || "", text: txt });
        return `<div class="reply-item"><div>${esc(txt)}</div><button class="btn btn-sm" data-scopy="${ci}">复制</button></div>`;
      }).join("") || `<div class="muted">（无）</div>`;
    } else if (sec.type === "table") {
      const cols = sec.columns || [];
      const rows = sec.rows || [];
      body = rows.length
        ? `<div class="table-wrap"><table><thead><tr>${cols.map((c) => `<th>${esc(c)}</th>`).join("")}</tr></thead><tbody>${rows.map((r) => `<tr>${r.map((cell) => `<td>${esc(cell)}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`
        : `<div class="muted">（无）</div>`;
    } else {
      body = `<div>${esc(sec.text || "").replace(/\n/g, "<br>")}</div>`;
    }
    return `<div class="card"><h3 class="card-title mb-8">${esc(sec.title)}</h3>${body}</div>`;
  }).join("");

  const actionsHtml = (res.actions || []).map((a, i) =>
    a.type === "create_customers"
      ? `<button class="btn btn-primary btn-sm" data-sact="${i}">➕ ${esc(a.label)}</button>`
      : ""
  ).join("");

  container.innerHTML = `
    <div class="card">
      <div class="card-head">
        <div>
          <div class="row">
            <span class="card-title">${esc(res.title || "运行结果")}</span>
            <span class="muted">${esc(res.engine || "")}</span>
          </div>
          ${res.summary ? `<div class="muted mt-8">${esc(res.summary)}</div>` : ""}
        </div>
        <div class="row">
          ${actionsHtml}
          ${res.run_id ? `<button class="btn btn-sm" data-sr-exp="1">📄 导出 Word</button>` : ""}
          ${res.hud_tips && res.hud_tips.length ? `<button class="btn btn-sm" data-sr-hud="1">👓 眼镜预览</button>` : ""}
          ${nextMeta && opts.onSelectStage ? `<button class="btn btn-sm btn-primary" data-sr-next="1">下一步：${esc(nextMeta.name)} →</button>` : ""}
        </div>
      </div>
      ${res.llm_error ? `<div class="tag tag-amber">大模型调用失败，已使用规则引擎：${esc(res.llm_error)}</div>` : ""}
    </div>
    ${secHtml}
    <div data-sr-analysis="1"></div>
  `;

  container.querySelectorAll("[data-scopy]").forEach((b) => {
    b.addEventListener("click", () => {
      const it = copyItems[Number(b.dataset.scopy)];
      copyText(it.text, { skill: res.stage, customer: opts.customer || "", detail: { title: it.title, text: it.text } });
    });
  });
  container.querySelector("[data-sr-exp]")?.addEventListener("click", () =>
    download(`/api/pipeline/export?id=${res.run_id}`));
  container.querySelector("[data-sr-hud]")?.addEventListener("click", () =>
    openHudModal(res.hud_tips, res.title));
  container.querySelector("[data-sr-next]")?.addEventListener("click", () => {
    logEvent("suggest_click", { skill: res.next, customer: opts.customer || "", detail: { from: res.stage } });
    if (opts.onSelectStage && res.next) opts.onSelectStage(res.next, "suggest");
  });
  container.querySelectorAll("[data-sact]").forEach((b) => {
    b.addEventListener("click", async () => {
      const act = res.actions[Number(b.dataset.sact)];
      if (act && act.type === "create_customers") {
        const out = await api("/api/customers/create", { method: "POST", body: { names: act.names } });
        toast(`已导入 ${out.created.length} 家客户：${out.created.join("、")}`, "ok");
        await refreshSidebar();
        if (opts.onCustomersChanged) opts.onCustomersChanged();
      }
    });
  });
  if (res.analysis) {
    renderSalesResult(res.analysis, container.querySelector("[data-sr-analysis]"));
  }
}

export function renderMarkdownArtifact(art, container) {
  const d = art.data || {};
  container.innerHTML = `
    <div class="card">
      <div class="card-head">
        <div>
          <div class="card-title">${esc(art.title)}</div>
          ${art.subtitle ? `<div class="muted">${esc(art.subtitle)}</div>` : ""}
        </div>
        <div class="row">
          <button class="btn btn-sm" id="md-copy-btn">📋 复制全文</button>
          ${d.exportUrl ? `<button class="btn btn-sm btn-primary" id="md-exp-btn">📦 导出 .zip</button>` : ""}
        </div>
      </div>
      ${d.files && d.files.length ? `<div class="muted mb-8">包含文件：${d.files.map((f) => `<code>${esc(f)}</code>`).join(" · ")}</div>` : ""}
      <div class="md-doc">${esc(d.content || "")}</div>
    </div>
  `;
  container.querySelector("#md-copy-btn")?.addEventListener("click", () => copyText(d.content || ""));
  container.querySelector("#md-exp-btn")?.addEventListener("click", () => download(d.exportUrl));
}
