/** 核心状态、左栏会话线程管理、右侧产物面板控制与智能眼镜 HUD 类。 */
export const state = {
  status: null,
  stages: null,
  skills: null,
  customers: [],
  openTicketCount: 0,
  currentCustomer: localStorage.getItem("tob_wb_customer") || "",
  activeView: "pipeline", // "pipeline" | "hud" | "settings"
  activeSubTab: "chat",   // "chat" | "analyze" | "roleplay" | "customers" | "tickets" | "habits"
  threadFilter: "all",
  threadSearch: "",
  activeHud: null,
  modalHud: null,
  // 右侧可开合产物面板状态
  paneOpen: false,
  paneTab: "doc", // "doc" | "profile" | "journey"
  artifacts: [],  // [{id, kind: "stage"|"sales"|"friend"|"markdown", title, subtitle, data, created_at, actions}]
  activeArtifactId: null,
  paneCallbacks: {
    onSelectStage: null,
    onCustomersChanged: null,
  },
};

let _paneRenderer = null;
export function registerPaneRenderer(fn) {
  _paneRenderer = fn;
}

export const DEMO_TIPS = [
  "🤝熟人：挖痛点，给方案",
  "💰客户在问价→先确认用量和交期，再报阶梯价，不要一开口就报底价",
  "✅XRA0805C475K500 库存30,000 ¥0.12",
  "📖DC偏压：电容加上电压后实际容量会变小",
];

export const CALIBRATE_SAMPLE =
  "芯容电子主营多层陶瓷电容和钽电容，车规系列通过AEC-Q200认证，" +
  "主流规格常备安全库存，四周内交付，FAE团队二十四小时响应客户需求。";

export const LIVE_SAMPLE =
  "王工：你们这个车规电容，跟村田比稳定性怎么样？\n" +
  "我：我们 XRA 系列全部过了 AEC-Q200，已经在两家做 OBC 的客户批量用了。\n" +
  "王工：我们主要担心 DC偏压 下掉容的问题，之前换过一家国产的，掉得很厉害。\n" +
  "我：理解，我们每个料号都有 DC Bias 曲线，今天就可以发您。\n" +
  "王工：那 0805 4.7uF 50V X7R 的，一个月10k，什么价格？交期多久？\n" +
  "我：这颗我们有现货，我回去马上给您出阶梯报价。\n" +
  "王工：行，这事我还得跟采购和领导开会讨论一下。";

export function esc(s) {
  return String(s == null ? "" : s)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

export function shortTime(ts) {
  if (!ts) return "";
  const s = String(ts);
  return s.length >= 16 ? s.slice(5, 16) : s;
}

export function toast(msg, type = "") {
  const wrap = document.getElementById("toast-wrap");
  if (!wrap) return;
  const el = document.createElement("div");
  el.className = "toast" + (type ? " " + type : "");
  el.textContent = msg;
  wrap.appendChild(el);
  setTimeout(() => el.remove(), 3500);
}

export function showAuthGate() {
  const gate = document.getElementById("auth-gate");
  if (gate) {
    gate.classList.remove("hidden");
    setTimeout(() => document.getElementById("auth-pw")?.focus(), 50);
  }
}

export async function api(path, opts = {}) {
  const init = { method: opts.method || "GET", headers: {} };
  if (opts.raw !== undefined) {
    init.body = opts.raw;
  } else if (opts.body !== undefined) {
    init.headers["Content-Type"] = "application/json";
    init.body = JSON.stringify(opts.body);
  }
  const resp = await fetch(path, init);
  const data = await resp.json().catch(() => ({}));
  if (resp.status === 401 && path !== "/api/auth/login") {
    showAuthGate();
  }
  if (!resp.ok) {
    const err = data.error || `请求失败（HTTP ${resp.status}）`;
    if (!opts.silent) toast(err, "error");
    throw new Error(err);
  }
  return data;
}

export function logEvent(kind, payload = {}) {
  api("/api/events", {
    method: "POST",
    body: Object.assign({ kind }, payload),
    silent: true,
  }).catch(() => {});
}

export async function download(url) {
  try {
    const resp = await fetch(url);
    if (!resp.ok) {
      const d = await resp.json().catch(() => ({}));
      toast(d.error || `导出失败（HTTP ${resp.status}）`, "error");
      return;
    }
    const cd = resp.headers.get("Content-Disposition") || "";
    let fname = "export.docx";
    const m = cd.match(/filename\*=UTF-8''([^;]+)/i);
    if (m) fname = decodeURIComponent(m[1]);
    const blob = await resp.blob();
    const a = document.createElement("a");
    const href = URL.createObjectURL(blob);
    a.href = href;
    a.download = fname;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(href), 2000);
    toast(`已开始下载：${fname}`, "ok");
  } catch (e) {
    toast("导出失败：" + e.message, "error");
  }
}

export async function loadStatus() {
  state.status = await api("/api/status");
  const badge = document.getElementById("engine-badge");
  if (badge) {
    const llm = state.status.llm;
    if (llm && llm.enabled) {
      badge.textContent = `🤖 ${llm.provider}/${llm.model}`;
      badge.classList.add("llm");
    } else {
      badge.textContent = "⚙ 规则引擎";
      badge.classList.remove("llm");
    }
  }
  return state.status;
}

export async function loadStages() {
  if (!state.stages) state.stages = await api("/api/pipeline/stages");
  return state.stages;
}

export async function loadSkills() {
  if (!state.skills) state.skills = await api("/api/skills");
  return state.skills;
}

export function setCurrentCustomer(name) {
  const v = String(name || "").trim();
  state.currentCustomer = v;
  if (v) localStorage.setItem("tob_wb_customer", v);
  else localStorage.removeItem("tob_wb_customer");
  renderThreadsList();
}

// ======================= 左栏客户会话列表 =======================
export async function refreshSidebar() {
  const [customers, tickets] = await Promise.all([
    api("/api/customers", { silent: true }).catch(() => []),
    api("/api/tickets?all=0", { silent: true }).catch(() => []),
  ]);
  state.customers = customers;
  state.openTicketCount = tickets.length;
  const badge = document.getElementById("ag-ticket-badge");
  if (badge) {
    badge.textContent = String(tickets.length);
    badge.classList.toggle("hidden", tickets.length === 0);
  }
  renderThreadsList();
  return customers;
}

export function renderThreadsList() {
  const box = document.getElementById("ag-threads");
  if (!box) return;
  const inThreadMode = state.activeView === "pipeline" && ["chat", "analyze", "roleplay"].includes(state.activeSubTab);
  const kw = state.threadSearch.trim().toLowerCase();
  const flt = state.threadFilter;

  const filtered = (state.customers || []).filter((c) => {
    const ds = c.deal_status || "跟进中";
    if (flt !== "all" && ds !== flt) return false;
    if (!kw) return true;
    const hay = `${c.name} ${c.sales_stage || ""} ${c.sales_step || ""} ${c.friend_stage || ""} ${ds}`.toLowerCase();
    return hay.includes(kw);
  });

  const poolActive = inThreadMode && state.currentCustomer === "";
  const poolHtml = `
    <a class="ag-thread-item ${poolActive ? "active" : ""}" href="#/pipeline?tab=chat&customer=" data-thread="">
      <span class="ag-thread-dot pool"></span>
      <div class="ag-thread-body">
        <div class="ag-thread-top">
          <span class="ag-thread-name">🔎 公共线索池</span>
          <span class="ag-mini-tag">线索筛选</span>
        </div>
        <div class="ag-thread-sub">未指定客户 · 行业 ICP 与潜在名单打分</div>
      </div>
    </a>
  `;

  const itemsHtml = filtered.length
    ? filtered.map((c) => {
        const ds = c.deal_status || "跟进中";
        const dotCls = ds === "赢单" ? "won" : ds === "丢单" ? "lost" : "";
        const isActive = inThreadMode && state.currentCustomer === c.name;
        const dealPill = ds === "赢单"
          ? '<span class="ag-mini-tag won">🏆 赢单</span>'
          : ds === "丢单"
          ? '<span class="ag-mini-tag lost">丢单</span>'
          : "";
        return `
          <a class="ag-thread-item ${isActive ? "active" : ""}" href="#/pipeline?tab=chat&customer=${encodeURIComponent(c.name)}" data-thread="${esc(c.name)}">
            <span class="ag-thread-dot ${dotCls}"></span>
            <div class="ag-thread-body">
              <div class="ag-thread-top">
                <span class="ag-thread-name">${esc(c.name)}</span>
                <span class="ag-thread-time">${esc(shortTime(c.updated_at))}</span>
              </div>
              <div class="ag-thread-sub">
                ${dealPill}
                <span class="ag-mini-tag">${esc(c.sales_stage || "陌生人")}</span>
                ${c.sales_step ? `<span>${esc(c.sales_step)}</span>` : ""}
                ${c.friend_stage ? `<span>· 友:${esc(c.friend_stage)}</span>` : ""}
              </div>
            </div>
          </a>`;
      }).join("")
    : `<div class="muted" style="padding:12px 10px;text-align:center">没有匹配的客户会话</div>`;

  box.innerHTML = `
    ${poolHtml}
    <div class="ag-thread-sec">客户会话（${filtered.length}/${(state.customers || []).length}）</div>
    ${itemsHtml}
  `;
}

// ======================= 右侧可开合产物面板控制 =======================
export function syncPaneChrome() {
  const pane = document.getElementById("artifact-pane");
  const toggleBtn = document.getElementById("ag-pane-toggle");
  const cntEl = document.getElementById("ag-pane-cnt");
  if (!pane) return;
  pane.classList.toggle("hidden", !state.paneOpen);
  if (toggleBtn) toggleBtn.classList.toggle("active", state.paneOpen);
  if (cntEl) {
    cntEl.textContent = String(state.artifacts.length);
    cntEl.classList.toggle("hidden", state.artifacts.length === 0);
  }
  document.querySelectorAll("#ag-ap-tabs [data-aptab]").forEach((b) => {
    b.classList.toggle("active", b.dataset.aptab === state.paneTab);
  });
  // 高亮对话流中当前选中的产物卡片
  document.querySelectorAll("[data-art-chip]").forEach((el) => {
    el.classList.toggle("active", state.paneOpen && state.paneTab === "doc" && el.dataset.artChip === state.activeArtifactId);
  });
}

export function upsertArtifact(art, autoOpen = true) {
  const idx = state.artifacts.findIndex((x) => x.id === art.id);
  if (idx >= 0) state.artifacts[idx] = art;
  else state.artifacts.unshift(art);
  state.activeArtifactId = art.id;
  if (autoOpen) {
    state.paneOpen = true;
    state.paneTab = "doc";
  }
  syncPaneChrome();
  if (state.paneOpen && _paneRenderer) _paneRenderer();
}

export function setArtifacts(list, keepOpen = false) {
  state.artifacts = list || [];
  state.activeArtifactId = state.artifacts.length ? state.artifacts[0].id : null;
  if (!keepOpen && !state.artifacts.length && state.paneTab === "doc") {
    // 切换客户时若无产物则不强行弹窗
  }
  syncPaneChrome();
  if (state.paneOpen && _paneRenderer) _paneRenderer();
}

export function openArtifactById(artId) {
  const found = state.artifacts.find((x) => x.id === artId);
  if (!found) return;
  state.activeArtifactId = found.id;
  state.paneTab = "doc";
  state.paneOpen = true;
  syncPaneChrome();
  if (_paneRenderer) _paneRenderer();
}

export function openPaneTab(tab = "doc") {
  state.paneTab = tab;
  state.paneOpen = true;
  syncPaneChrome();
  if (_paneRenderer) _paneRenderer();
}

export function closeArtifactPane() {
  state.paneOpen = false;
  syncPaneChrome();
}

export function refreshArtifactPane() {
  syncPaneChrome();
  if (state.paneOpen && _paneRenderer) _paneRenderer();
}

export function initShellControls() {
  const sb = document.getElementById("ag-sidebar");
  const sbBackdrop = document.getElementById("ag-sidebar-backdrop");
  const syncMobileBackdrop = () => {
    const isMob = window.innerWidth <= 768;
    const isOpen = sb && !sb.classList.contains("collapsed");
    sbBackdrop?.classList.toggle("hidden", !(isMob && isOpen));
  };
  if (window.innerWidth <= 768) {
    sb?.classList.add("collapsed");
  }
  document.getElementById("ag-sidebar-toggle")?.addEventListener("click", () => {
    sb?.classList.toggle("collapsed");
    syncMobileBackdrop();
  });
  sbBackdrop?.addEventListener("click", () => {
    sb?.classList.add("collapsed");
    syncMobileBackdrop();
  });
  sb?.addEventListener("click", (e) => {
    if (window.innerWidth <= 768 && e.target.closest("a[href]")) {
      sb.classList.add("collapsed");
      syncMobileBackdrop();
    }
  });

  // 新建客户会话
  const newBtn = document.getElementById("ag-new-thread-btn");
  const newBox = document.getElementById("ag-new-thread-box");
  const newInput = document.getElementById("ag-new-thread-input");
  const closeNew = () => {
    newBox?.classList.add("hidden");
    if (newInput) newInput.value = "";
  };
  newBtn?.addEventListener("click", () => {
    newBox?.classList.toggle("hidden");
    if (!newBox?.classList.contains("hidden")) newInput?.focus();
  });
  document.getElementById("ag-new-cancel")?.addEventListener("click", closeNew);

  const createThread = async () => {
    const nm = (newInput?.value || "").trim();
    if (!nm) { toast("请输入客户名称", "error"); return; }
    await api("/api/customers/create", { method: "POST", body: { names: [nm] } });
    closeNew();
    setCurrentCustomer(nm);
    await refreshSidebar();
    location.hash = `#/pipeline?tab=chat&customer=${encodeURIComponent(nm)}`;
  };
  document.getElementById("ag-new-confirm")?.addEventListener("click", createThread);
  newInput?.addEventListener("keydown", (e) => {
    if (e.key === "Enter") { e.preventDefault(); createThread(); }
    if (e.key === "Escape") closeNew();
  });

  // 搜索与状态筛选
  document.getElementById("ag-thread-search")?.addEventListener("input", (e) => {
    state.threadSearch = e.target.value;
    renderThreadsList();
  });
  document.querySelectorAll("#ag-filter-bar [data-filter]").forEach((b) => {
    b.addEventListener("click", () => {
      state.threadFilter = b.dataset.filter;
      document.querySelectorAll("#ag-filter-bar [data-filter]").forEach((x) => x.classList.toggle("active", x === b));
      renderThreadsList();
    });
  });

  // 右侧产物面板开关与标签切换
  document.getElementById("ag-pane-toggle")?.addEventListener("click", () => {
    state.paneOpen = !state.paneOpen;
    syncPaneChrome();
    if (state.paneOpen && _paneRenderer) _paneRenderer();
  });
  document.getElementById("ag-ap-close")?.addEventListener("click", closeArtifactPane);
  document.querySelectorAll("#ag-ap-tabs [data-aptab]").forEach((b) => {
    b.addEventListener("click", () => openPaneTab(b.dataset.aptab));
  });
}

// ======================= 智能眼镜 HUD 类 =======================
export class Hud {
  constructor(container, opts = {}) {
    this.container = container;
    const hcfg = (state.status && state.status.hud) || {};
    this.widthCells = opts.width || hcfg.width || 32;
    this.mode = opts.mode || hcfg.mode || "fixed";
    this.fixedCps = Number(opts.fixedCps || hcfg.fixed_cps || 6);
    this.followCps = Number(opts.followCps || hcfg.follow_cps || hcfg.follow_cps_default || 5);
    this.cps = this.mode === "follow" ? this.followCps : this.fixedCps;
    this.startCps = this.cps;
    this.queue = [];
    this.idx = 0;
    this.running = false;
    this.paused = false;
    this.raf = null;
    this.title = opts.title || "AI 眼镜";
    this._renderShell();
  }

  _renderShell() {
    const emW = Math.max(10, Math.round(this.widthCells / 2));
    this.container.innerHTML = `
      <div class="hud-box">
        <div class="hud-lens">
          <div class="hud-viewport" style="width:${emW}em">
            <span class="hud-track">等待提示…</span>
          </div>
          <div class="hud-status">
            <span class="hud-pos">0/0</span>
            <span class="hud-info"></span>
          </div>
        </div>
        <div class="row hud-controls">
          <button class="btn btn-sm" data-act="pause">暂停</button>
          <button class="btn btn-sm" data-act="next">下一条</button>
          <button class="btn btn-sm" data-act="stop">停止</button>
          <button class="btn btn-sm" data-act="slower" ${this.mode !== "follow" ? 'style="display:none"' : ""}>- 慢一点</button>
          <button class="btn btn-sm" data-act="faster" ${this.mode !== "follow" ? 'style="display:none"' : ""}>+ 快一点</button>
        </div>
      </div>
    `;
    this.viewport = this.container.querySelector(".hud-viewport");
    this.track = this.container.querySelector(".hud-track");
    this.posEl = this.container.querySelector(".hud-pos");
    this.infoEl = this.container.querySelector(".hud-info");
    this.pauseBtn = this.container.querySelector('[data-act="pause"]');
    this.slowerBtn = this.container.querySelector('[data-act="slower"]');
    this.fasterBtn = this.container.querySelector('[data-act="faster"]');
    this.container.querySelectorAll("[data-act]").forEach((b) => {
      b.addEventListener("click", () => this._onAction(b.dataset.act));
    });
    this._updateStatus();
  }

  setMode(mode, fixedCps) {
    this.mode = mode;
    if (fixedCps !== undefined) this.fixedCps = Number(fixedCps);
    this.cps = this.mode === "follow" ? this.followCps : this.fixedCps;
    this.startCps = this.cps;
    const show = this.mode === "follow" ? "" : "none";
    this.slowerBtn.style.display = show;
    this.fasterBtn.style.display = show;
    this._updateStatus();
  }

  _updateStatus() {
    const mText = this.mode === "follow" ? "跟随读速" : "固定速度";
    const pText = this.paused ? " ⏸暂停" : "";
    this.posEl.textContent = `${Math.min(this.idx + 1, this.queue.length)}/${this.queue.length}`;
    this.infoEl.textContent = `${mText} · ${this.cps.toFixed(1)} 字/秒${pText}`;
    this.pauseBtn.textContent = this.paused ? "继续" : "暂停";
  }

  _onAction(act) {
    if (act === "pause") {
      this.paused = !this.paused;
      this._updateStatus();
    } else if (act === "next") {
      this._skipCurrent = true;
    } else if (act === "stop") {
      this.stop(true);
    } else if (act === "faster" && this.mode === "follow") {
      this.cps = Math.min(25, this.cps * 1.15);
      this.followCps = this.cps;
      this._updateStatus();
    } else if (act === "slower" && this.mode === "follow") {
      this.cps = Math.max(1.5, this.cps / 1.15);
      this.followCps = this.cps;
      this._updateStatus();
    }
  }

  play(tips, title) {
    this.stop(false);
    this.queue = (tips || []).filter(Boolean);
    if (title) this.title = title;
    this.idx = 0;
    this.paused = false;
    this.startCps = this.cps;
    if (!this.queue.length) {
      this.track.textContent = "暂无提示";
      this._updateStatus();
      return;
    }
    this.running = true;
    this._playIndex();
  }

  enqueue(tips) {
    const items = (tips || []).filter(Boolean);
    if (!items.length) return;
    this.queue.push(...items);
    this._updateStatus();
    if (!this.running) {
      this.running = true;
      this.startCps = this.cps;
      this._playIndex();
    }
  }

  _playIndex() {
    if (!this.running) return;
    if (this.idx >= this.queue.length) {
      this.stop(true);
      return;
    }
    const text = this.queue[this.idx];
    this.track.textContent = text;
    this.track.style.transform = "translateX(0px)";
    this._skipCurrent = false;
    this._updateStatus();

    const boxW = this.viewport.clientWidth || 300;
    const spanW = this.track.scrollWidth || boxW;
    const len = Math.max(1, text.length);
    const avgCharPx = spanW / len;
    const firstChars = Math.max(1, boxW / Math.max(avgCharPx, 1));
    const overflow = spanW - boxW;

    let phase = overflow <= 2 ? "fit" : "dwell1";
    let elapsed = 0;
    let offset = 0;
    let lastTs = null;

    const step = (ts) => {
      if (!this.running) return;
      if (this._skipCurrent) {
        this.idx += 1;
        this._playIndex();
        return;
      }
      if (lastTs === null) lastTs = ts;
      const dt = Math.min(0.1, (ts - lastTs) / 1000);
      lastTs = ts;

      if (!this.paused) {
        if (phase === "fit") {
          elapsed += dt;
          if (elapsed >= Math.max(1.2, len / this.cps)) {
            this.idx += 1;
            this._playIndex();
            return;
          }
        } else if (phase === "dwell1") {
          elapsed += dt;
          if (elapsed >= firstChars / this.cps) {
            phase = "scroll";
            elapsed = 0;
          }
        } else if (phase === "scroll") {
          offset += this.cps * avgCharPx * dt;
          if (offset >= overflow) {
            offset = overflow;
            this.track.style.transform = `translateX(${-offset}px)`;
            phase = "dwell2";
            elapsed = 0;
          } else {
            this.track.style.transform = `translateX(${-offset}px)`;
          }
        } else if (phase === "dwell2") {
          elapsed += dt;
          if (elapsed >= Math.max(0.8, firstChars / this.cps / 2)) {
            this.idx += 1;
            this._playIndex();
            return;
          }
        }
      }
      this.raf = requestAnimationFrame(step);
    };
    this.raf = requestAnimationFrame(step);
  }

  stop(saveSpeed = true) {
    this.running = false;
    if (this.raf) {
      cancelAnimationFrame(this.raf);
      this.raf = null;
    }
    if (saveSpeed && this.mode === "follow" && Math.abs(this.cps - this.startCps) > 0.01) {
      const v = Number(this.cps.toFixed(2));
      this.startCps = v;
      if (state.status && state.status.hud) state.status.hud.follow_cps = v;
      api("/api/settings/hud", { method: "POST", body: { follow_cps: v } })
        .then(() => toast(`已记住你的阅读速度：${v.toFixed(1)} 字/秒`, "ok"))
        .catch(() => {});
    }
  }
}

export function openHudModal(tips, title) {
  const modal = document.getElementById("hud-modal");
  document.getElementById("hud-modal-title").textContent = "👓 " + (title || "智能眼镜预览");
  const body = document.getElementById("hud-modal-body");
  modal.classList.remove("hidden");
  if (state.modalHud) state.modalHud.stop(false);
  state.modalHud = new Hud(body, { title });
  state.modalHud.play(tips, title);
}

export function openTextModal(title, content) {
  // 在三栏式布局下优先作为右侧产物打开；若需弹窗也可直接展示
  upsertArtifact({
    id: `md-${title}`,
    kind: "markdown",
    title,
    subtitle: "Markdown 文档",
    data: { content },
  }, true);
}

export function closeHudModal() {
  if (state.modalHud) {
    state.modalHud.stop(true);
    state.modalHud = null;
  }
  document.getElementById("hud-modal")?.classList.add("hidden");
}

export async function pushToGlasses(tips, title) {
  const mode = (state.status && state.status.hud && state.status.hud.mode) || "fixed";
  const res = await api("/api/hud/push", { method: "POST", body: { tips, mode, title } });
  if (res.ok) toast("已推送到智能眼镜", "ok");
  else toast(res.error || "推送失败", "error");
}
