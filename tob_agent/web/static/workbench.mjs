/** Antigravity 三栏式销售工作台：中栏 Skill 对话流 + 浮动输入框，联动左栏客户会话与右侧产物面板。 */
import {
  api, download, esc, loadSkills, loadStages, logEvent, openPaneTab,
  openTextModal, refreshArtifactPane, refreshSidebar, setArtifacts,
  setCurrentCustomer, state, toast, upsertArtifact,
} from "./core.mjs";
import { renderChatTurnResult, renderStageResult } from "./results.mjs";
import { viewAnalyze, viewCustomerDetail, viewCustomers, viewTickets } from "./views.mjs";

const NUMS = ["①", "②", "③", "④", "⑤", "⑥", "⑦"];
const SOURCE_LABELS = {
  slash: "斜杠指令 (/)",
  picker: "Skill 选择器",
  rail: "进度条点击",
  suggest: "下一步建议",
  auto: "自动路由",
  form: "表单运行",
};

const VALID_SUBTABS = new Set(["chat", "analyze", "roleplay", "customers", "tickets", "habits"]);

export async function viewPipeline(el, params) {
  const [stages, skills] = await Promise.all([loadStages(), loadSkills(), refreshSidebar()]);
  const stageMap = Object.fromEntries(stages.map((s) => [s.id, s]));
  const skillMap = Object.fromEntries(skills.map((s) => [s.id, s]));

  let curTab = VALID_SUBTABS.has(params.get("tab")) ? params.get("tab") : "chat";
  state.activeSubTab = curTab;

  if (params.has("customer")) {
    setCurrentCustomer(params.get("customer") || "");
  } else {
    setCurrentCustomer(state.currentCustomer);
  }

  const initSkill = params.get("skill") || "";
  const initRun = params.get("run") ? Number(params.get("run")) : null;

  function syncUrl(extra = {}) {
    const qs = new URLSearchParams();
    qs.set("tab", curTab);
    if (state.currentCustomer || params.has("customer")) {
      qs.set("customer", state.currentCustomer);
    }
    for (const [k, v] of Object.entries(extra)) {
      if (v) qs.set(k, String(v));
    }
    history.replaceState(null, "", `#/pipeline?${qs.toString()}`);
  }

  function renderTopbar() {
    const ctxEl = document.getElementById("ag-topbar-context");
    const modesEl = document.getElementById("ag-topbar-modes");
    if (!ctxEl || !modesEl) return;

    // 同步左下角工具坞高亮
    document.querySelectorAll("#nav [data-dock]").forEach((a) => {
      a.classList.toggle("active", a.dataset.dock === curTab);
    });

    if (["customers", "tickets", "habits"].includes(curTab)) {
      const titles = { customers: "👥 客户总览", tickets: "🎫 部门协同工单", habits: "📈 使用习惯与思维蒸馏" };
      ctxEl.innerHTML = `
        <span class="page-title">${titles[curTab]}</span>
        <button class="btn btn-sm" id="tb-back-chat">← 返回当前会话</button>
      `;
      modesEl.innerHTML = "";
      ctxEl.querySelector("#tb-back-chat")?.addEventListener("click", () => switchTab("chat"));
      return;
    }

    const cust = state.currentCustomer;
    const found = (state.customers || []).find((c) => c.name === cust);
    const deal = found ? (found.deal_status || "跟进中") : "跟进中";

    if (cust) {
      ctxEl.innerHTML = `
        <span class="page-title">👤 ${esc(cust)}</span>
        <select id="tb-deal" style="padding:3px 7px;font-size:12px">
          <option value="跟进中" ${deal === "跟进中" ? "selected" : ""}>跟进中</option>
          <option value="赢单" ${deal === "赢单" ? "selected" : ""}>🏆 赢单</option>
          <option value="丢单" ${deal === "丢单" ? "selected" : ""}>❌ 丢单</option>
        </select>
        ${found ? `<span class="tag tag-blue">${esc(found.sales_stage)}</span>` : '<span class="tag">待建档</span>'}
        ${found && found.sales_step ? `<span class="muted">${esc(found.sales_step)}</span>` : ""}
        <button class="btn btn-sm" id="tb-open-prof" title="在右侧打开客户画像与旅程">📋 客户档案</button>
      `;
      ctxEl.querySelector("#tb-deal")?.addEventListener("change", async (e) => {
        if (!found) {
          await api("/api/customers/create", { method: "POST", body: { names: [cust] } });
        }
        await api("/api/customer/deal", { method: "POST", body: { name: cust, status: e.target.value } });
        toast(`已更新「${cust}」状态为 ${e.target.value}`, "ok");
        await refreshSidebar();
        renderTopbar();
        refreshArtifactPane();
      });
      ctxEl.querySelector("#tb-open-prof")?.addEventListener("click", () => openPaneTab("profile"));
    } else {
      ctxEl.innerHTML = `
        <span class="page-title">🔎 公共线索池</span>
        <span class="muted">未指定客户 · 适合行业线索挖掘，也可在左侧选择或新建客户会话</span>
      `;
    }

    modesEl.innerHTML = `
      <div class="ag-seg">
        <button class="ag-seg-btn ${curTab === "chat" ? "active" : ""}" data-topmode="chat">💬 Skill 对话</button>
        <button class="ag-seg-btn ${curTab === "analyze" ? "active" : ""}" data-topmode="analyze">📊 聊天分析</button>
        <button class="ag-seg-btn ${curTab === "roleplay" ? "active" : ""}" data-topmode="roleplay">🎭 销售陪练</button>
      </div>
    `;
    modesEl.querySelectorAll("[data-topmode]").forEach((b) => {
      b.addEventListener("click", () => switchTab(b.dataset.topmode));
    });
  }

  // ======================= 中栏核心模式：Antigravity Skill 对话流 =======================
  async function renderChatTab(container, opts = {}) {
    const linearStages = stages.filter((s) => s.id !== "roleplay");
    const llmOn = state.status && state.status.llm && state.status.llm.enabled;
    const curCustomer = state.currentCustomer;

    let selectedSkill = (opts.skill && skillMap[opts.skill]) ? opts.skill : null;
    let selectSource = selectedSkill ? "rail" : null;
    let paramsOpen = false;
    let pStatus = { current: "lead", counts: {} };

    container.innerHTML = `
      <div class="ag-chat-layout">
        <div id="ch-rail" class="ag-rail-bar"></div>

        <div id="ch-stream" class="ag-stream">
          <div id="ch-stream-inner" class="ag-stream-inner"></div>
        </div>

        <div class="ag-composer-wrap">
          <div class="composer">
            <div class="composer-top" id="ch-composer-top"></div>
            <div id="ch-params" class="params-drawer hidden"></div>
            <div class="composer-slash-wrap">
              <div id="ch-slash-menu" class="cmd-menu hidden"></div>
              <textarea id="ch-input" class="ag-prompt-input" rows="2" placeholder="${curCustomer ? `给「${esc(curCustomer)}」推进下一步：直接输入需求自动匹配 Skill，或键入 / 调用（如 /报价 0805 4.7uF 50V X7R 10k）…` : "当前为公共线索池：输入候选公司名单做 /线索 评分，或在左侧新建/选择客户会话…"}"></textarea>
            </div>
            <div class="composer-foot">
              <div class="composer-tools">
                <div class="skill-picker-wrap">
                  <button class="btn btn-sm" id="ch-picker-btn" type="button">⚡ Skill ▾</button>
                  <div id="ch-picker-menu" class="skill-menu hidden">
                    ${skills.map((s) => `
                      <div class="cmd-item" data-pick="${s.id}">
                        <span>${esc(s.icon)}</span>
                        <span class="cmd-slash">/${esc(s.cmd)}</span>
                        <div>
                          <div><strong>${esc(s.display_name)}</strong></div>
                          <div class="muted" style="font-size:11.5px">${esc(s.short)}</div>
                        </div>
                      </div>`).join("")}
                  </div>
                </div>
                <button class="btn btn-sm" id="ch-params-btn" type="button" style="display:none">⚙ 参数</button>
                <button class="btn btn-sm" id="ch-doc-btn" type="button" style="display:none">📖 指令</button>
                <button class="btn btn-sm" id="ch-jump-analyze" type="button" title="粘贴微信/飞书多轮聊天记录分析">📊 粘贴聊天记录</button>
                <label class="row" style="gap:5px;cursor:pointer;font-size:12px;margin-left:4px">
                  <input type="checkbox" id="ch-llm" ${llmOn ? "checked" : "disabled"}>
                  <span>使用大模型</span>
                </label>
              </div>
              <button class="btn btn-primary" id="ch-send" type="button">发送 ↵</button>
            </div>
          </div>
        </div>
      </div>
    `;

    const railEl = container.querySelector("#ch-rail");
    const streamEl = container.querySelector("#ch-stream");
    const innerEl = container.querySelector("#ch-stream-inner");
    const topSlot = container.querySelector("#ch-composer-top");
    const paramsBtn = container.querySelector("#ch-params-btn");
    const docBtn = container.querySelector("#ch-doc-btn");
    const paramsBox = container.querySelector("#ch-params");
    const pickerBtn = container.querySelector("#ch-picker-btn");
    const pickerMenu = container.querySelector("#ch-picker-menu");
    const slashMenu = container.querySelector("#ch-slash-menu");
    const inputEl = container.querySelector("#ch-input");
    const sendBtn = container.querySelector("#ch-send");

    state.paneCallbacks.onSelectStage = (nid, src) => selectSkill(nid, src || "suggest");
    state.paneCallbacks.onCustomersChanged = () => refreshSidebar().then(renderTopbar);

    function autoGrow() {
      inputEl.style.height = "auto";
      inputEl.style.height = Math.min(150, Math.max(46, inputEl.scrollHeight)) + "px";
    }
    inputEl.addEventListener("input", autoGrow);

    function renderRail() {
      railEl.innerHTML = linearStages.map((s, idx) => {
        const info = (pStatus.counts || {})[s.id];
        const cls = [info ? "done" : "", pStatus.current === s.id ? "current" : "", selectedSkill === s.id ? "selected" : ""].filter(Boolean).join(" ");
        const mark = info ? "✓" : (pStatus.current === s.id ? "●" : "○");
        return `<button class="stage-chip ${cls}" data-rail="${s.id}">${mark} ${NUMS[idx] || ""} ${esc(s.name)}${info ? `<span class="chip-cnt">${info.runs}</span>` : ""}</button>`;
      }).join('<span class="stage-arrow">→</span>');
      railEl.querySelectorAll("[data-rail]").forEach((b) => {
        b.addEventListener("click", () => selectSkill(b.dataset.rail, "rail"));
      });
    }

    function renderParamsDrawer() {
      const meta = selectedSkill ? stageMap[selectedSkill] : null;
      if (!meta) {
        paramsBtn.style.display = "none";
        docBtn.style.display = "none";
        paramsBox.classList.add("hidden");
        paramsOpen = false;
        return;
      }
      docBtn.style.display = "";
      const extras = (meta.inputs || []).filter((f) => f.name !== meta.primary);
      if (!extras.length) {
        paramsBtn.style.display = "none";
        paramsBox.classList.add("hidden");
        paramsBox.innerHTML = "";
        return;
      }
      paramsBtn.style.display = "";
      const saved = JSON.parse(localStorage.getItem(`tob_stage_${selectedSkill}`) || "{}");
      const today = new Date().toISOString().slice(0, 10);
      paramsBox.innerHTML = `<div class="grid-2">` + extras.map((f) => {
        let val = saved[f.name] !== undefined ? saved[f.name] : (f.default !== undefined ? f.default : "");
        if (f.type === "date" && !val) val = today;
        if (f.type === "select") {
          return `<div class="field"><label>${esc(f.label)}</label><select data-pinp="${esc(f.name)}">${(f.options || []).map((o) => `<option value="${esc(o)}" ${o === val ? "selected" : ""}>${esc(o)}</option>`).join("")}</select></div>`;
        }
        if (f.type === "multiselect") {
          const arr = Array.isArray(val) ? val : [];
          return `<div class="field" style="grid-column:1/-1"><label>${esc(f.label)}</label><div class="check-group" data-pmulti="${esc(f.name)}">${(f.options || []).map((o) => `<label><input type="checkbox" value="${esc(o)}" ${arr.includes(o) ? "checked" : ""}> ${esc(o)}</label>`).join("")}</div></div>`;
        }
        if (f.type === "number") {
          return `<div class="field"><label>${esc(f.label)}</label><input type="number" data-pinp="${esc(f.name)}" value="${esc(val)}" step="any"></div>`;
        }
        if (f.type === "date") {
          return `<div class="field"><label>${esc(f.label)}</label><input type="date" data-pinp="${esc(f.name)}" value="${esc(val)}"></div>`;
        }
        return `<div class="field"><label>${esc(f.label)}</label><input type="text" data-pinp="${esc(f.name)}" value="${esc(val)}" placeholder="${esc(f.placeholder || "")}"></div>`;
      }).join("") + `</div>`;
      paramsBox.classList.toggle("hidden", !paramsOpen);
    }

    function collectParams() {
      const obj = {};
      paramsBox.querySelectorAll("[data-pinp]").forEach((x) => { obj[x.dataset.pinp] = x.value; });
      paramsBox.querySelectorAll("[data-pmulti]").forEach((g) => {
        obj[g.dataset.pmulti] = [...g.querySelectorAll("input:checked")].map((c) => c.value);
      });
      return obj;
    }

    function selectSkill(sid, source = "picker") {
      if (sid && !skillMap[sid]) return;
      selectedSkill = sid || null;
      selectSource = sid ? source : null;
      if (selectedSkill) {
        const sk = skillMap[selectedSkill];
        topSlot.innerHTML = `
          <span class="skill-pill">${esc(sk.icon)} ${esc(sk.display_name)} <button type="button" id="ch-pill-x" title="取消选择">✕</button></span>
          <span class="muted">${esc(sk.short)}</span>
        `;
        topSlot.querySelector("#ch-pill-x").addEventListener("click", () => selectSkill(null));
      } else {
        topSlot.innerHTML = "";
      }
      renderRail();
      renderParamsDrawer();
      inputEl.focus();
    }

    function renderWelcome() {
      innerEl.innerHTML = `
        <div class="ag-welcome">
          <h2>${curCustomer ? `与「${esc(curCustomer)}」的销售推进工作区` : "🔎 公共线索池 · 潜在客户挖掘"}</h2>
          <p>${curCustomer ? "直接输入客户问题、规格或异议自动调用对应 Skill，或点击下方卡片开始；生成的报价单、调研卡与方案将在右侧产物面板打开。" : "你尚未选择具体客户会话：可直接在下方调用「线索挖掘」对候选企业打分，或在左侧栏选择/新建一位客户。"}</p>
          <div class="ag-skill-grid">
            ${skills.map((s) => `
              <div class="ag-skill-card" data-wsk="${s.id}">
                <div class="ag-skill-card-top">
                  <span>${esc(s.icon)}</span>
                  <span>${esc(s.display_name)}</span>
                  <span class="ag-skill-card-cmd">/${esc(s.cmd)}</span>
                </div>
                <div class="ag-skill-card-desc">${esc(s.short)}</div>
              </div>`).join("")}
          </div>
        </div>
      `;
      innerEl.querySelectorAll("[data-wsk]").forEach((c) => {
        c.addEventListener("click", () => selectSkill(c.dataset.wsk, "picker"));
      });
    }

    function appendMessage(msg) {
      const welcome = innerEl.querySelector(".ag-welcome");
      if (welcome) welcome.remove();

      const wrap = document.createElement("div");
      if (msg.role === "user") {
        const sk = msg.skill ? skillMap[msg.skill] : null;
        wrap.className = "msg-user";
        wrap.innerHTML = `
          <div class="bubble-meta">${sk ? `<span class="tag tag-blue">${esc(sk.icon)} ${esc(sk.display_name)}</span> ` : ""}${esc(msg.created_at || "")}</div>
          <div class="bubble">${esc(msg.content)}</div>`;
      } else {
        wrap.className = "msg-assistant";
        const meta = msg.meta || {};
        if (meta.type === "suggest") {
          const sugs = (meta.suggestions || []).map((id) => skillMap[id]).filter(Boolean);
          wrap.innerHTML = `
            <div class="mb-8">${esc(msg.content)}</div>
            <div class="row">${sugs.map((s) => `<button class="stage-chip" data-sug="${s.id}">${esc(s.icon)} ${esc(s.display_name)}</button>`).join("")}</div>`;
          wrap.querySelectorAll("[data-sug]").forEach((b) => {
            b.addEventListener("click", () => {
              logEvent("suggest_click", { skill: b.dataset.sug, customer: state.currentCustomer });
              selectSkill(b.dataset.sug, "suggest");
            });
          });
        } else if (msg.result) {
          const artId = `run-${msg.result.run_id || msg.id}`;
          renderChatTurnResult(msg, wrap, {
            artifactId: artId,
            customer: state.currentCustomer,
            onSelectStage: (nid, src) => selectSkill(nid, src || "suggest"),
            onCustomersChanged: () => refreshSidebar().then(renderTopbar),
          });
        } else {
          wrap.innerHTML = `<div>${esc(msg.content)}</div>`;
        }
      }
      innerEl.appendChild(wrap);
      streamEl.scrollTop = streamEl.scrollHeight;
      return wrap;
    }

    async function loadThread(loadRunId = null) {
      const [st, hist] = await Promise.all([
        api(`/api/pipeline/status?customer=${encodeURIComponent(state.currentCustomer)}`, { silent: true }).catch(() => ({ current: "lead", counts: {} })),
        api(`/api/chat/history?customer=${encodeURIComponent(state.currentCustomer)}`, { silent: true }).catch(() => []),
      ]);
      pStatus = st;
      renderRail();

      const collected = [];
      for (const m of hist) {
        if (m.role === "assistant" && m.result) {
          collected.unshift({
            id: `run-${m.result.run_id || m.id}`,
            kind: "stage",
            title: m.result.title || "运行产物",
            subtitle: m.created_at || "",
            data: m.result,
          });
        }
      }
      setArtifacts(collected, state.paneOpen);

      innerEl.innerHTML = "";
      if (!hist.length && !loadRunId) {
        renderWelcome();
      } else {
        hist.forEach((m) => appendMessage(m));
      }

      if (loadRunId) {
        try {
          const r = await api(`/api/pipeline/run?id=${loadRunId}`, { silent: true });
          const res = Object.assign({}, r.result, { run_id: r.id, created_at: r.created_at });
          upsertArtifact({
            id: `run-${r.id}`,
            kind: "stage",
            title: res.title || `历史记录 #${r.id}`,
            subtitle: r.created_at,
            data: res,
          }, true);
        } catch {}
      } else if (state.paneOpen) {
        refreshArtifactPane();
      }
    }

    // 工具栏交互
    pickerBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      pickerMenu.classList.toggle("hidden");
    });
    pickerMenu.querySelectorAll("[data-pick]").forEach((it) => {
      it.addEventListener("click", () => {
        pickerMenu.classList.add("hidden");
        selectSkill(it.dataset.pick, "picker");
      });
    });
    document.addEventListener("click", () => pickerMenu.classList.add("hidden"));

    paramsBtn.addEventListener("click", () => {
      paramsOpen = !paramsOpen;
      paramsBox.classList.toggle("hidden", !paramsOpen);
    });
    docBtn.addEventListener("click", () => {
      if (!selectedSkill) return;
      const sk = skillMap[selectedSkill];
      logEvent("view_skill", { skill: sk.id, customer: state.currentCustomer, detail: { skill_name: sk.skill_name } });
      openTextModal(`⚡ ${sk.display_name}（skills/${sk.folder}/SKILL.md）`, sk.instructions || "");
    });
    container.querySelector("#ch-jump-analyze")?.addEventListener("click", () => switchTab("analyze"));

    // 斜杠（/）命令菜单
    let slashMatches = [];
    let slashIdx = 0;

    function filterSkills(kw) {
      const k = kw.trim().toLowerCase();
      if (!k) return skills;
      return skills.filter((s) =>
        s.cmd.toLowerCase().startsWith(k) ||
        s.display_name.toLowerCase().includes(k) ||
        s.id.toLowerCase().startsWith(k) ||
        (s.aliases || []).some((a) => a.toLowerCase().startsWith(k))
      );
    }

    function renderSlashMenu() {
      const raw = inputEl.value;
      if (!raw.startsWith("/")) {
        slashMenu.classList.add("hidden");
        return;
      }
      const token = raw.slice(1).split(/\s+/)[0];
      slashMatches = filterSkills(token);
      if (!slashMatches.length) {
        slashMenu.classList.add("hidden");
        return;
      }
      slashIdx = Math.min(slashIdx, slashMatches.length - 1);
      slashMenu.innerHTML = slashMatches.map((s, i) => `
        <div class="cmd-item ${i === slashIdx ? "active" : ""}" data-si="${i}">
          <span>${esc(s.icon)}</span>
          <span class="cmd-slash">/${esc(s.cmd)}</span>
          <strong>${esc(s.display_name)}</strong>
          <span class="muted">${esc(s.short)}</span>
        </div>`).join("");
      slashMenu.classList.remove("hidden");
      slashMenu.querySelectorAll("[data-si]").forEach((it) => {
        it.addEventListener("mousedown", (e) => {
          e.preventDefault();
          pickSlash(slashMatches[Number(it.dataset.si)]);
        });
      });
    }

    function pickSlash(sk) {
      const raw = inputEl.value.trim();
      const sp = raw.search(/\s+/);
      const rest = sp > 0 ? raw.slice(sp).trim() : "";
      inputEl.value = rest;
      autoGrow();
      slashMenu.classList.add("hidden");
      selectSkill(sk.id, "slash");
    }

    inputEl.addEventListener("input", () => { slashIdx = 0; renderSlashMenu(); });
    inputEl.addEventListener("blur", () => setTimeout(() => slashMenu.classList.add("hidden"), 150));

    async function doSend() {
      const text = inputEl.value.trim();
      if (!selectedSkill && !text) {
        toast("请输入内容或选择一个 Skill", "error");
        return;
      }
      if (selectedSkill) {
        const sk = skillMap[selectedSkill];
        if (sk && sk.needs_customer && !state.currentCustomer) {
          toast("该 Skill 需要指定客户：请在左上角新建或选择一个客户会话", "error");
          document.getElementById("ag-new-thread-btn")?.click();
          return;
        }
      }
      const inputs = selectedSkill ? collectParams() : {};
      if (selectedSkill && Object.keys(inputs).length) {
        localStorage.setItem(`tob_stage_${selectedSkill}`, JSON.stringify(inputs));
      }
      const payload = {
        customer: state.currentCustomer,
        text,
        inputs,
        use_llm: container.querySelector("#ch-llm").checked,
      };
      if (selectedSkill) {
        payload.skill = selectedSkill;
        payload.source = selectSource || "picker";
      }

      const welcome = innerEl.querySelector(".ag-welcome");
      if (welcome) welcome.remove();
      const pending = document.createElement("div");
      pending.className = "msg-assistant muted";
      pending.textContent = "⏳ 正在执行 Skill 并生成产物…";
      innerEl.appendChild(pending);
      streamEl.scrollTop = streamEl.scrollHeight;

      sendBtn.disabled = true;
      try {
        const res = await api("/api/chat/send", { method: "POST", body: payload });
        pending.remove();
        if (res.assistant && res.assistant.result) {
          const r = res.assistant.result;
          const artId = `run-${r.run_id || res.assistant.id}`;
          // 先登记并自动打开右侧产物面板，这样回合内的产物芯片会直接处于高亮态
          upsertArtifact({
            id: artId,
            kind: "stage",
            title: r.title || "运行产物",
            subtitle: res.assistant.created_at || "",
            data: r,
          }, true);
        }
        appendMessage(res.user);
        appendMessage(res.assistant);
        inputEl.value = "";
        autoGrow();
        selectSkill(null);
        await refreshSidebar();
        renderTopbar();
        pStatus = await api(`/api/pipeline/status?customer=${encodeURIComponent(state.currentCustomer)}`, { silent: true }).catch(() => pStatus);
        renderRail();
      } catch {
        pending.remove();
      } finally {
        sendBtn.disabled = false;
        inputEl.focus();
      }
    }

    sendBtn.addEventListener("click", doSend);
    inputEl.addEventListener("keydown", (e) => {
      if (e.key === "Escape") { slashMenu.classList.add("hidden"); return; }
      if (!slashMenu.classList.contains("hidden") && slashMatches.length) {
        if (e.key === "ArrowDown") { e.preventDefault(); slashIdx = (slashIdx + 1) % slashMatches.length; renderSlashMenu(); return; }
        if (e.key === "ArrowUp") { e.preventDefault(); slashIdx = (slashIdx - 1 + slashMatches.length) % slashMatches.length; renderSlashMenu(); return; }
        if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); pickSlash(slashMatches[slashIdx]); return; }
      }
      if (e.key === "Enter" && !e.shiftKey) {
        e.preventDefault();
        doSend();
      }
    });

    if (selectedSkill) selectSkill(selectedSkill, selectSource || "rail");
    await loadThread(opts.runId || null);
  }

  // ======================= 销售陪练视图 =======================
  function renderRoleplayTab(container) {
    const meta = stageMap.roleplay;
    const llmOn = state.status && state.status.llm && state.status.llm.enabled;
    const scOpts = (meta.inputs.find((x) => x.name === "scenario")?.options) || [];
    const diffOpts = (meta.inputs.find((x) => x.name === "difficulty")?.options) || ["温和", "挑剔", "强硬"];
    let rpHistory = [];
    let rpStarted = false;

    container.innerHTML = `
      <div class="ag-page-scroll">
        <div class="card">
          <div class="card-head">
            <div>
              <h3 class="card-title">${esc(meta.icon)} ${esc(meta.name)}</h3>
              <div class="muted">${esc(meta.goal)}</div>
            </div>
          </div>
          <div class="row">
            <div class="field"><label>陪练对象</label><input type="text" id="rp-cust" value="${esc(state.currentCustomer || "王工")}" placeholder="客户称呼"></div>
            <div class="field"><label>演练场景</label><select id="rp-sc">${scOpts.map((o) => `<option value="${esc(o)}">${esc(o)}</option>`).join("")}</select></div>
            <div class="field"><label>客户难度</label><select id="rp-diff">${diffOpts.map((o) => `<option value="${esc(o)}" ${o === "挑剔" ? "selected" : ""}>${esc(o)}</option>`).join("")}</select></div>
            <label class="row" style="gap:6px;margin-top:18px;cursor:pointer">
              <input type="checkbox" id="rp-llm" ${llmOn ? "checked" : "disabled"}>
              <span>使用大模型</span>
            </label>
            <button class="btn btn-primary" id="rp-start" style="margin-top:18px">🎭 开始陪练</button>
            <button class="btn" id="rp-review" style="margin-top:18px" disabled>📊 结束并复盘</button>
          </div>
          <div id="rp-chat-wrap" style="display:none" class="mt-12">
            <div id="rp-chat" class="chat-log" style="max-height:340px;overflow-y:auto"></div>
            <div id="rp-done-hint" class="tag tag-green mt-8" style="display:none">本次对练已完成，可点击「结束并复盘」生成评分产物。</div>
            <div class="row mt-8">
              <input type="text" id="rp-input" style="flex:1" placeholder="输入你的回复，按 Enter 发送…">
              <button class="btn btn-primary" id="rp-send">发送</button>
            </div>
          </div>
        </div>
        <div id="rp-result"></div>
      </div>
    `;

    const custInp = container.querySelector("#rp-cust");
    const chatBox = container.querySelector("#rp-chat");
    const chatWrap = container.querySelector("#rp-chat-wrap");
    const inp = container.querySelector("#rp-input");
    const sendBtn = container.querySelector("#rp-send");
    const reviewBtn = container.querySelector("#rp-review");
    const doneHint = container.querySelector("#rp-done-hint");
    const resBox = container.querySelector("#rp-result");

    function drawChat() {
      const cName = custInp.value.trim() || "客户";
      chatBox.innerHTML = rpHistory.map((m) => `
        <div class="bubble-row ${m.role === "me" ? "me" : ""}">
          <div class="bubble-meta">${esc(m.role === "me" ? "我" : cName)}</div>
          <div class="bubble">${esc(m.content)}</div>
          ${m.feedback ? `<div class="rp-feedback">${esc(m.feedback)}</div>` : ""}
        </div>`).join("");
      chatBox.scrollTop = chatBox.scrollHeight;
    }

    container.querySelector("#rp-start").addEventListener("click", async () => {
      const customer = custInp.value.trim();
      if (!customer) { toast("请输入陪练客户名", "error"); custInp.focus(); return; }
      setCurrentCustomer(customer);
      const scenario = container.querySelector("#rp-sc").value;
      const difficulty = container.querySelector("#rp-diff").value;
      const use_llm = container.querySelector("#rp-llm").checked;
      const r = await api("/api/pipeline/roleplay", {
        method: "POST", body: { customer, scenario, difficulty, history: [], action: "start", use_llm },
      });
      await refreshSidebar();
      renderTopbar();
      rpHistory = [{ role: "customer", content: r.reply }];
      rpStarted = true;
      chatWrap.style.display = "";
      doneHint.style.display = "none";
      reviewBtn.disabled = false;
      resBox.innerHTML = "";
      drawChat();
      inp.focus();
    });

    const sendReply = async () => {
      if (!rpStarted) return;
      const txt = inp.value.trim();
      if (!txt) return;
      const customer = custInp.value.trim() || "客户";
      inp.value = "";
      const meEntry = { role: "me", content: txt };
      rpHistory.push(meEntry);
      drawChat();
      sendBtn.disabled = true;
      try {
        const scenario = container.querySelector("#rp-sc").value;
        const difficulty = container.querySelector("#rp-diff").value;
        const use_llm = container.querySelector("#rp-llm").checked;
        const r = await api("/api/pipeline/roleplay", {
          method: "POST", body: { customer, scenario, difficulty, history: rpHistory, action: "reply", use_llm },
        });
        meEntry.feedback = r.feedback;
        rpHistory.push({ role: "customer", content: r.reply });
        drawChat();
        if (r.done) doneHint.style.display = "";
      } finally {
        sendBtn.disabled = false;
        inp.focus();
      }
    };
    sendBtn.addEventListener("click", sendReply);
    inp.addEventListener("keydown", (e) => { if (e.key === "Enter") sendReply(); });

    reviewBtn.addEventListener("click", async () => {
      const customer = custInp.value.trim() || "客户";
      const scenario = container.querySelector("#rp-sc").value;
      const difficulty = container.querySelector("#rp-diff").value;
      const use_llm = container.querySelector("#rp-llm").checked;
      reviewBtn.disabled = true;
      try {
        const res = await api("/api/pipeline/roleplay", {
          method: "POST", body: { customer, scenario, difficulty, history: rpHistory, action: "review", use_llm },
        });
        renderStageResult(res, resBox, { customer });
        upsertArtifact({
          id: `run-${res.run_id || Date.now()}`,
          kind: "stage",
          title: res.title || "陪练复盘",
          subtitle: res.created_at || "",
          data: res,
        }, true);
      } finally {
        reviewBtn.disabled = false;
      }
    });
  }

  // ======================= 习惯与蒸馏视图 =======================
  async function renderHabitsTab(container) {
    const ins = await api("/api/insights");
    const t = ins.totals;
    const llmOn = state.status && state.status.llm && state.status.llm.enabled;
    const sName = (id) => (stageMap[id] && stageMap[id].name) || id;

    const maxSk = Math.max(1, ...Object.values(ins.skill_counts || {}));
    const skBars = skills.map((sk) => {
      const cnt = (ins.skill_counts || {})[sk.id] || 0;
      return `<div class="bar-row"><div class="bar-lbl">${esc(sk.icon)} ${esc(sk.display_name)}</div><div class="bar-wrap"><div class="bar-fill" style="width:${Math.round(cnt * 100 / maxSk)}%"></div></div><div class="bar-num">${cnt} 次</div></div>`;
    }).join("");

    const srcEntries = Object.entries(ins.sources || {}).sort((a, b) => b[1] - a[1]);
    const maxSrc = Math.max(1, ...srcEntries.map((x) => x[1]));
    const srcBars = srcEntries.length
      ? srcEntries.map(([k, v]) => `<div class="bar-row"><div class="bar-lbl">${esc(SOURCE_LABELS[k] || k)}</div><div class="bar-wrap"><div class="bar-fill high" style="width:${Math.round(v * 100 / maxSrc)}%"></div></div><div class="bar-num">${v} 次</div></div>`).join("")
      : `<div class="muted">暂无调用记录</div>`;

    const maxH = Math.max(1, ...Object.values(ins.hours || {}));
    const hourHtml = Array.from({ length: 24 }, (_, h) => {
      const cnt = (ins.hours || {})[String(h)] || 0;
      const pct = cnt ? Math.max(8, Math.round(cnt * 100 / maxH)) : 3;
      return `<div class="hour-col" title="${h}:00 (${cnt}次)"><div class="hour-bar" style="height:${pct}%;opacity:${cnt ? 0.9 : 0.15}"></div><div class="hour-lbl">${h % 3 === 0 ? h : ""}</div></div>`;
    }).join("");

    const cpHtml = ins.common_path
      ? ins.common_path.path.map((sid) => `<span class="tag tag-green">${esc(sName(sid))}</span>`).join(" → ") + ` <span class="muted">（${ins.common_path.count} 个赢单）</span>`
      : `<span class="muted">暂无赢单路径</span>`;

    const tagsRows = skills.map((sk) => {
      const arr = (ins.stage_tags || {})[sk.id] || [];
      return arr.length ? `<tr><td>${esc(sk.display_name)}</td><td>${arr.map(([tg, n]) => `<span class="tag" style="margin-right:4px">${esc(tg)} (${n})</span>`).join("")}</td></tr>` : "";
    }).filter(Boolean).join("");

    container.innerHTML = `
      <div class="ag-page-scroll">
        <div class="stat-grid">
          <div class="stat-card"><div class="stat-val">${t.runs}</div><div class="stat-lbl">Skill 调用总次数</div></div>
          <div class="stat-card"><div class="stat-val">${t.customers_active}</div><div class="stat-lbl">活跃客户数</div></div>
          <div class="stat-card"><div class="stat-val">${t.won} / ${t.lost}</div><div class="stat-lbl">赢单 / 丢单</div></div>
          <div class="stat-card"><div class="stat-val">${Math.round(t.llm_rate * 100)}%</div><div class="stat-lbl">大模型使用率</div></div>
          <div class="stat-card"><div class="stat-val">${ins.avg_won_days != null ? ins.avg_won_days + "天" : "-"}</div><div class="stat-lbl">平均赢单周期</div></div>
        </div>

        <div class="card">
          <h3 class="card-title mb-8">🧠 蒸馏为 Skill（把你的成交思路与习惯导出为可复用 Skill）</h3>
          <div class="row">
            <div class="field" style="flex:1;min-width:180px"><label>Skill 名称</label><input type="text" id="ds-name" value="我的销售方法论"></div>
            <div class="field" style="flex:1;min-width:180px"><label>Skill 标识（小写字母/数字/连字符）</label><input type="text" id="ds-slug" value="my-sales-playbook"></div>
            <label class="row" style="gap:6px;margin-top:18px;cursor:pointer">
              <input type="checkbox" id="ds-llm" ${llmOn ? "" : "disabled"}>
              <span>用大模型提炼核心思维</span>
            </label>
          </div>
          <div class="row mt-12">
            <button class="btn" id="ds-preview">👁 预览 SKILL.md</button>
            <button class="btn btn-primary" id="ds-export">📦 导出 Skill（.zip）</button>
          </div>
          <div id="ds-out" class="mt-12"></div>
        </div>

        <div class="grid-2">
          <div class="card"><h3 class="card-title mb-8">Skill 调用次数</h3>${skBars}</div>
          <div class="card"><h3 class="card-title mb-8">调用方式习惯</h3>${srcBars}</div>
        </div>

        <div class="grid-2">
          <div class="card">
            <h3 class="card-title mb-8">常见环节流转</h3>
            ${(ins.transitions || []).length ? `<table><thead><tr><th>从</th><th>到</th><th>次数</th></tr></thead><tbody>
              ${ins.transitions.map((x) => `<tr><td>${esc(sName(x.from))}</td><td>${esc(sName(x.to))}</td><td>${x.count}</td></tr>`).join("")}
            </tbody></table>` : `<div class="muted">暂无流转记录</div>`}
          </div>
          <div class="card">
            <h3 class="card-title mb-8">成交路径</h3>
            <div class="mb-8"><strong>高频路径：</strong>${cpHtml}</div>
            ${(ins.won_paths || []).length ? `<table><thead><tr><th>客户</th><th>路径</th><th>天数</th></tr></thead><tbody>
              ${ins.won_paths.map((w) => `<tr><td>${esc(w.customer)}</td><td>${esc(w.path.map(sName).join(" → ") || "-")}</td><td>${w.days}</td></tr>`).join("")}
            </tbody></table>` : `<div class="muted">暂无赢单记录</div>`}
          </div>
        </div>

        <div class="grid-2">
          <div class="card">
            <h3 class="card-title mb-8">各环节常用参数/标签</h3>
            ${tagsRows ? `<table><thead><tr><th>环节</th><th>高频标签</th></tr></thead><tbody>${tagsRows}</tbody></table>` : `<div class="muted">暂无数据</div>`}
          </div>
          <div class="card">
            <h3 class="card-title mb-8">最常复制的话术</h3>
            ${(ins.top_scripts || []).length ? `<table><thead><tr><th>环节</th><th>话术</th><th>次数</th></tr></thead><tbody>
              ${ins.top_scripts.map((s) => `<tr><td>${esc(sName(s.skill) || "-")}</td><td>${esc(s.text.slice(0, 80))}</td><td>${s.count}</td></tr>`).join("")}
            </tbody></table>` : `<div class="muted">点击结果中的「复制」按钮后会自动统计</div>`}
          </div>
        </div>

        <div class="card">
          <h3 class="card-title mb-8">活跃时段（24 小时分布）</h3>
          <div class="hour-bars">${hourHtml}</div>
        </div>
      </div>
    `;

    container.querySelector("#ds-preview").addEventListener("click", async () => {
      const name = container.querySelector("#ds-name").value.trim() || "我的销售方法论";
      const slug = container.querySelector("#ds-slug").value.trim() || "my-sales-playbook";
      const use_llm = container.querySelector("#ds-llm").checked;
      const r = await api("/api/distill", { method: "POST", body: { name, slug, use_llm } });
      const expUrl = `/api/distill/export?name=${encodeURIComponent(name)}&slug=${encodeURIComponent(slug)}&use_llm=${use_llm ? "1" : "0"}`;
      container.querySelector("#ds-out").innerHTML = `
        <div class="muted mb-8">压缩包包含文件：${r.files.map((f) => `<code>${esc(f)}</code>`).join(" · ")}</div>
        <pre class="md-pre">${esc(r.skill_md)}</pre>
      `;
      upsertArtifact({
        id: `distill-${r.slug}`,
        kind: "markdown",
        title: `🧠 ${name}（${r.slug}/SKILL.md）`,
        subtitle: "蒸馏生成的销售方法论 Skill",
        data: { content: r.skill_md, files: r.files, exportUrl: expUrl },
      }, true);
    });

    container.querySelector("#ds-export").addEventListener("click", () => {
      const name = container.querySelector("#ds-name").value.trim() || "我的销售方法论";
      const slug = container.querySelector("#ds-slug").value.trim() || "my-sales-playbook";
      const use_llm = container.querySelector("#ds-llm").checked ? "1" : "0";
      download(`/api/distill/export?name=${encodeURIComponent(name)}&slug=${encodeURIComponent(slug)}&use_llm=${use_llm}`);
    });
  }

  // ======================= 模式/子页面切换 =======================
  async function switchTab(t, extra = {}) {
    curTab = t;
    state.activeSubTab = t;
    syncUrl(extra.urlParams || {});
    renderTopbar();
    // 刷新左栏高亮状态
    await refreshSidebar();

    el.innerHTML = `<div class="ag-page-scroll"><div class="muted">加载中…</div></div>`;
    if (t === "analyze") {
      await viewAnalyze(el, state.currentCustomer);
    } else if (t === "customers") {
      if (extra.detailName) await viewCustomerDetail(el, new URLSearchParams({ name: extra.detailName }));
      else await viewCustomers(el);
    } else if (t === "tickets") {
      await viewTickets(el);
    } else if (t === "roleplay") {
      renderRoleplayTab(el);
    } else if (t === "habits") {
      await renderHabitsTab(el);
    } else {
      await renderChatTab(el, { skill: extra.skill, runId: extra.runId });
    }
  }

  await switchTab(curTab, {
    detailName: curTab === "customers" ? params.get("name") : null,
    skill: initSkill,
    runId: initRun,
    urlParams: curTab === "customers" && params.get("name") ? { name: params.get("name") } : {},
  });
}
