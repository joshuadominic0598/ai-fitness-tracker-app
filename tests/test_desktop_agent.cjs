const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

const listeners = {};
const controls = {
  "#desktop-agent-status": { textContent: "" },
  "#desktop-settings-status": { textContent: "" },
};
const calls = [], native = [];
const context = {
  pages: { coach: "AI coach" }, state: { today: "2026-12-10", desktop: { provider: "codex", target: "codex://threads/example" } },
  journalDate: "2026-12-09", catalog: [],
  esc: s => String(s ?? ""), icon: () => "", button: () => "", head: () => "",
  coach() {}, connectionSettings() {}, settings: () => "Qwen setup",
  fitChatViewport() {}, resizeChatComposer() {}, syncChatThread() {}, ensureChatPolling() {},
  openAiLogChooser() {}, openAiLog() {}, openCoachLogDate() {},
  render() {}, closeModal() {}, modal: (...args) => calls.push(["modal", ...args]),
  toast: text => calls.push(["toast", text]),
  $: selector => controls[selector] || null,
  api: async (endpoint, body) => {
    calls.push([endpoint, body]);
    if (endpoint === "desktop-handoff") return { url: "codex://threads/example", prompt: `Log food for ${body.date}: ${body.notes}` };
  },
  refresh: async () => {},
  FormData: class { constructor(form) { return Object.entries(form.values); } },
  document: { addEventListener: (kind, callback, capture) => { (listeners[kind] ||= []).push({ callback, capture }); }, querySelector: () => null, activeElement: null },
  window: { addEventListener() {}, webkit: { messageHandlers: { blaze: { postMessage: value => native.push(value) } } } },
  location: {},
};
vm.createContext(context);
vm.runInContext(fs.readFileSync(require.resolve("../src/fitness_tracker/web/desktop-agent.js"), "utf8"), context);
(async () => {
  assert.equal(context.pages.coach, "Your agent");
  assert.match(context.coach(), /desktop-handoff-form/);
  assert.doesNotMatch(context.coach(), /chat-input|chat-form/);
  context.openAiLogChooser();
  assert.match(calls.at(-1)[3], /value="2026-12-09"/);
  assert.equal(native.length, 0, "Opening/cancelling the dialog must not launch or send anything");
  const submit = { disabled: false };
  const form = { id: "desktop-handoff-form", values: { date: "2026-12-08", kind: "meal", notes: "Two eggs" }, querySelector: () => submit };
  let prevented = false;
  await listeners.submit[0].callback({ target: form, preventDefault() { prevented = true; } });
  assert.ok(prevented);
  assert.equal(submit.disabled, false);
  assert.equal(native[0].action, "openAgent");
  assert.match(native[0].prompt, /2026-12-08: Two eggs/);
  assert.equal(native[0].url, "codex://threads/example");
  assert.equal(calls.filter(([name]) => ["entry", "chat", "approve"].includes(name)).length, 0);
  assert.match(controls["#desktop-agent-status"].textContent, /Paste/);
  console.log("Desktop handoff: selected date and notes preserved; no built-in chat or implicit save/send.");
})().catch(error => { console.error(error); process.exitCode = 1; });
