/** 前端入口与三栏式路由控制。 */
import {
  api, closeHudModal, esc, initShellControls, loadStatus,
  refreshSidebar, registerPaneRenderer, renderThreadsList, showAuthGate, state, toast,
} from "./core.mjs";
import { renderArtifactPane, viewHud, viewSettings } from "./views.mjs";
import { viewPipeline } from "./workbench.mjs";

const TITLES = {
  pipeline: "销售工作台",
  hud: "👓 智能眼镜",
  settings: "⚙ 设置",
};

registerPaneRenderer(renderArtifactPane);
initShellControls();

async function route() {
  closeHudModal();
  if (state.activeHud) {
    state.activeHud.stop(true);
    state.activeHud = null;
  }
  const raw = (location.hash || "#/pipeline").slice(1);
  const [pathPart, qsPart] = raw.split("?");
  const name = (pathPart || "/pipeline").replace(/^\/+/, "") || "pipeline";
  const params = new URLSearchParams(qsPart || "");

  // 旧路由兼容重定向
  if (name === "kb") { location.replace("#/settings?tab=kb"); return; }
  if (name === "analyze") { location.replace("#/pipeline?tab=analyze"); return; }
  if (name === "customers") { location.replace("#/pipeline?tab=customers"); return; }
  if (name === "customer") {
    const nm = params.get("name") || "";
    location.replace(`#/pipeline?tab=customers&name=${encodeURIComponent(nm)}`);
    return;
  }
  if (name === "tickets") { location.replace("#/pipeline?tab=tickets"); return; }

  const activeRoute = TITLES[name] ? name : "pipeline";
  state.activeView = activeRoute;

  if (activeRoute !== "pipeline") {
    document.querySelectorAll("#nav [data-dock]").forEach((a) => {
      a.classList.toggle("active", a.dataset.dock === activeRoute);
    });
    renderThreadsList();
    const ctxEl = document.getElementById("ag-topbar-context");
    const modesEl = document.getElementById("ag-topbar-modes");
    if (ctxEl) {
      ctxEl.innerHTML = `
        <span class="page-title">${TITLES[activeRoute]}</span>
        <a class="btn btn-sm" href="#/pipeline?tab=chat">← 返回会话工作区</a>
      `;
    }
    if (modesEl) modesEl.innerHTML = "";
  }

  const view = document.getElementById("view");
  view.innerHTML = `<div class="ag-page-scroll"><div class="muted">加载中…</div></div>`;
  try {
    if (activeRoute === "hud") await viewHud(view);
    else if (activeRoute === "settings") await viewSettings(view, params);
    else await viewPipeline(view, params);
  } catch (e) {
    view.innerHTML = `<div class="ag-page-scroll"><div class="card"><div class="tag tag-red">加载失败</div><div class="mt-8">${esc(e.message)}</div></div></div>`;
  }
}

document.getElementById("hud-modal-close")?.addEventListener("click", closeHudModal);
document.getElementById("hud-modal-x")?.addEventListener("click", closeHudModal);
window.addEventListener("hashchange", route);

async function bootApp() {
  const gate = document.getElementById("auth-gate");
  const pwInput = document.getElementById("auth-pw");
  const pwBtn = document.getElementById("auth-submit");
  const errEl = document.getElementById("auth-err");
  const logoutBtn = document.getElementById("ag-logout-btn");

  const startWorkspace = async () => {
    gate?.classList.add("hidden");
    await Promise.all([loadStatus(), refreshSidebar()]).catch(() => {});
    await route();
  };

  const doLogin = async () => {
    const pw = (pwInput?.value || "").trim();
    if (!pw) {
      if (errEl) { errEl.textContent = "请输入访问密码"; errEl.classList.remove("hidden"); }
      return;
    }
    if (pwBtn) pwBtn.disabled = true;
    try {
      await api("/api/auth/login", { method: "POST", body: { password: pw }, silent: true });
      if (pwInput) pwInput.value = "";
      if (errEl) errEl.classList.add("hidden");
      logoutBtn?.classList.remove("hidden");
      toast("登录成功", "ok");
      await startWorkspace();
    } catch (e) {
      if (errEl) { errEl.textContent = e.message || "访问密码错误"; errEl.classList.remove("hidden"); }
    } finally {
      if (pwBtn) pwBtn.disabled = false;
    }
  };

  pwBtn?.addEventListener("click", doLogin);
  pwInput?.addEventListener("keydown", (e) => { if (e.key === "Enter") doLogin(); });
  logoutBtn?.addEventListener("click", async () => {
    await api("/api/auth/logout", { method: "POST", silent: true }).catch(() => {});
    logoutBtn.classList.add("hidden");
    showAuthGate();
  });

  try {
    const authSt = await api("/api/auth/status", { silent: true });
    if (authSt.required) {
      if (!authSt.authenticated) {
        showAuthGate();
        return;
      }
      logoutBtn?.classList.remove("hidden");
    }
  } catch {}
  await startWorkspace();
}

bootApp();
