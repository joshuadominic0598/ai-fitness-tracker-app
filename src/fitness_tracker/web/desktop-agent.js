/* Desktop-only external agent handoff. The normal browser coach is unchanged. */
"use strict";
pages.coach = "Your agent";
const desktopAgentName = () => ({ codex: "Codex", claude: "Claude", custom: "your agent" }[state?.desktop?.provider] || "Codex");

function desktopAgentForm(kind = "any") {
  const choices = { any: "Food, workouts & mixed logs", meal: "Food & nutrition", workout: "Gym workout", home_workout: "Home workout", cardio: "Cardio", creatine: "Creatine", supplement: "Supplements", sleep: "Sleep", analysis: "Analyze my journal" };
  return `<form id="desktop-handoff-form"><div class="form-grid"><div class="field"><label for="desktop-date">Date</label><input id="desktop-date" name="date" type="date" min="1900-01-01" max="2050-12-31" required value="${esc(journalDate || state.today)}"></div><div class="field"><label for="desktop-kind">What would you like help with?</label><select id="desktop-kind" name="kind">${Object.entries(choices).map(([value, label]) => `<option value="${value}" ${kind === value ? "selected" : ""}>${label}</option>`).join("")}</select></div></div><div class="field"><label for="desktop-notes">Your notes <span class="muted">· optional</span></label><textarea id="desktop-notes" name="notes" maxlength="12000" rows="5" placeholder="What did you eat or train? Include portions, sets and reps. You can also type directly in your agent chat."></textarea></div><p class="small muted">Opens ${esc(desktopAgentName())} and copies your dated request. Paste it into an existing chat, or continue with the prefilled message in a new Codex chat. You choose when to send.</p><div class="actions"><button type="submit" class="btn">${icon("coach")} Open ${esc(desktopAgentName())}</button>${button("Agent settings", "desktop-settings", "secondary")}</div><p id="desktop-agent-status" class="small muted" role="status"></p></form>`;
}

function desktopAgentSettings() {
  const config = state.desktop || {};
  const mcp = { mcpServers: { "blaze-journal": { command: config.python, args: [config.bridge, "--data-dir", config.data_dir, "mcp"] } } };
  return `<section class="card desktop-agent-settings"><div class="eyebrow">BRING YOUR OWN AGENT</div><h2>Your agent, your journal.</h2><p>Choose a local coding agent with journal access, or connect a desktop agent using the journal tools below.</p><form id="desktop-settings-form"><div class="field"><label for="desktop-provider">Agent</label><select id="desktop-provider" name="provider">${[["codex", "OpenAI · Codex"], ["claude", "Claude"], ["custom", "Other agent"]].map(([value, label]) => `<option value="${value}" ${config.provider === value ? "selected" : ""}>${label}</option>`).join("")}</select></div><div class="field"><label for="desktop-target">Existing chat / app link <span class="muted">· optional</span></label><input id="desktop-target" name="target" type="text" maxlength="2000" value="${esc(config.target || "")}" placeholder="codex://threads/… or https://claude.ai/chat/…"><p class="small muted">For Codex, copy the chat deep link from its menu. Leave blank to start a new Codex chat with the request already filled in.</p></div><button type="submit" class="btn secondary">Save agent settings</button><p id="desktop-settings-status" class="small muted" role="status"></p></form><details class="section-space"><summary>Connect journal tools to Claude or another MCP agent</summary><p class="small muted">Add this local stdio server in your agent’s MCP settings, then enable it. It supplies read, exercise search and validated save tools. Journal access must be enabled in that agent before it can log anything.</p><pre class="desktop-config-code">${esc(JSON.stringify(mcp, null, 2))}</pre>${button("Copy journal connection", "desktop-copy-mcp", "secondary")}<p class="small muted">Your records stay on this Mac. Anything you send to your chosen agent follows that provider’s privacy settings.</p></details></section>`;
}

coach = function () {
  return head("YOUR FITNESS COMPANION", "Log with your agent.", "Keep your journal here. Talk through meals, training and progress with the agent you choose.") + `<section class="card desktop-agent-card">${desktopAgentForm()}</section>`;
};
connectionSettings = desktopAgentSettings;
const browserSettings = settings;
settings = function () {
  return browserSettings()
    .replace("Personal goals, your local Qwen coach, and control over your data.", "Personal goals, your preferred agent, and control over your data.")
    .replace("Your logs and conversations are stored on your computer. Qwen runs locally through Ollama, with no account or API key.", "Your journal is stored on this Mac. Your chosen agent handles conversations in its own app.");
};
// This page contains no built-in chat composer, model polling or voice recording.
fitChatViewport = () => {};
resizeChatComposer = () => {};
syncChatThread = () => {};
ensureChatPolling = () => {};
openAiLogChooser = function () {
  modal("Log using AI", "Choose a date, then continue with your agent.", desktopAgentForm());
};
openAiLog = async function (kind = "any") {
  const dateInput = $("#entry-date");
  if (dateInput?.value) journalDate = dateInput.value;
  modal(kind === "meal" ? "Log food with your agent" : "Log with your agent", "Your agent can use the same local journal.", desktopAgentForm(kind));
};
openCoachLogDate = kind => openAiLog(kind);

function desktopOpen(payload) {
  if (window.webkit?.messageHandlers?.blaze) {
    window.webkit.messageHandlers.blaze.postMessage({ action: "openAgent", ...payload });
    return Promise.resolve();
  }
  return navigator.clipboard.writeText(payload.prompt).then(() => window.open(payload.url, "_blank", "noopener"));
}

document.addEventListener("submit", async event => {
  if (!["desktop-handoff-form", "desktop-settings-form"].includes(event.target.id)) return;
  event.preventDefault();
  const form = event.target;
  const submit = form.querySelector('[type="submit"]');
  submit.disabled = true;
  try {
    const values = Object.fromEntries(new FormData(form));
    if (form.id === "desktop-settings-form") {
      await api("desktop-settings", values);
      await refresh(false);
      $("#desktop-settings-status").textContent = "Agent settings saved.";
    } else {
      const payload = await api("desktop-handoff", values);
      await desktopOpen(payload);
      $("#desktop-agent-status").textContent = "Request copied. Paste it in your agent chat and send when ready.";
    }
  } catch (error) {
    toast(error.message);
  } finally {
    submit.disabled = false;
  }
});
document.addEventListener("click", event => {
  if (event.target.closest('[data-action="export"]') && window.webkit?.messageHandlers?.blaze) {
    event.preventDefault();
    event.stopImmediatePropagation();
    window.webkit.messageHandlers.blaze.postMessage({ action: "export" });
  }
}, true);
document.addEventListener("click", event => {
  const action = event.target.closest("[data-action]")?.dataset.action;
  if (action === "desktop-settings") {
    closeModal();
    location.hash = "settings";
    render();
  }
  if (action === "desktop-copy-mcp") {
    const config = document.querySelector(".desktop-config-code")?.textContent || "";
    if (window.webkit?.messageHandlers?.blaze) window.webkit.messageHandlers.blaze.postMessage({ action: "copy", text: config });
    else navigator.clipboard.writeText(config).catch(error => toast(error.message));
    toast("Journal connection copied");
  }
});
let desktopRefreshing = false;
async function desktopRefresh() {
  if (desktopRefreshing || !state || document.querySelector("dialog[open]") || document.activeElement?.matches("input,textarea,select")) return;
  desktopRefreshing = true;
  try { await refresh(); } catch (error) { toast(error.message); }
  finally { desktopRefreshing = false; }
}
window.addEventListener("focus", desktopRefresh);
window.addEventListener("blaze-refresh", desktopRefresh);
document.addEventListener("visibilitychange", () => { if (!document.hidden) desktopRefresh(); });
if (typeof state !== "undefined" && state && catalog.length) render();
