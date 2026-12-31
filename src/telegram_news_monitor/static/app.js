const attentionEl = document.querySelector("#attention");
const snoozedEl = document.querySelector("#snoozed");
const handledEl = document.querySelector("#handled");
const statusEl = document.querySelector("#status");
const facetimeButton = document.querySelector("#facetime");
const callNote = document.querySelector("#call-note");
const musicAfterInput = document.querySelector("#music-after");
const facetimeAfterInput = document.querySelector("#facetime-after");
const alertNote = document.querySelector("#alert-note");
const alertForm = document.querySelector("#alert-form");
const setupEl = document.querySelector("#setup");
const vipForm = document.querySelector("#vip-form");
const vipNameInput = document.querySelector("#vip-name");
const vipMusicInput = document.querySelector("#vip-music");
const vipFacetimeInput = document.querySelector("#vip-facetime");
const vipNote = document.querySelector("#vip-note");
const vipList = document.querySelector("#vips");
const vipBody = document.querySelector("#vip-body");
const vipToggle = document.querySelector("#vip-toggle");
const vipNames = document.querySelector("#vip-names");
const vipOnlyInput = document.querySelector("#vip-only");
const chatGraceInput = document.querySelector("#chat-grace");
const chatGraceSeconds = document.querySelector("#chat-grace-seconds");
const vipHint = document.querySelector("#vip-hint");
const LANGS = ["zh", "en", "th", "vi"];
const THEMES = ["blue", "teal", "violet", "rose", "amber"];
const LANG_LABEL = { zh: "中", en: "EN", th: "ไทย", vi: "Việt" };
const THEME_KEY = { blue: "themeBlue", teal: "themeTeal", violet: "themeViolet", rose: "themeRose", amber: "themeAmber" };
const SWATCH = { blue: "#1d6fe8", teal: "#0f9f78", violet: "#7c3aed", rose: "#e11d48", amber: "#d97706" };
const LOCALES = { zh: "zh-CN", en: "en-GB", th: "th-TH", vi: "vi-VN" };
let lang = LANGS.includes(localStorage.getItem("ui-lang")) ? localStorage.getItem("ui-lang") : "zh";
let theme = THEMES.includes(localStorage.getItem("ui-theme")) ? localStorage.getItem("ui-theme") : "blue";
let mode = localStorage.getItem("ui-mode") === "night" ? "night" : "day";

function t(key, vars) {
  const pack = I18N[lang] || I18N.zh;
  let text = pack[key] ?? I18N.zh[key] ?? key;
  if (vars) {
    for (const [name, value] of Object.entries(vars)) {
      text = text.split(`{${name}}`).join(String(value));
    }
  }
  return text;
}

function applyChrome() {
  document.documentElement.lang = LOCALES[lang] || "zh-CN";
  document.documentElement.dataset.theme = theme;
  document.documentElement.dataset.mode = mode;
  document.querySelectorAll("[data-i18n]").forEach((node) => {
    node.textContent = t(node.dataset.i18n);
  });
  document.querySelectorAll("[data-i18n-placeholder]").forEach((node) => {
    node.placeholder = t(node.dataset.i18nPlaceholder);
  });
  document.querySelectorAll("[data-i18n-aria]").forEach((node) => {
    node.setAttribute("aria-label", t(node.dataset.i18nAria));
  });
  document.querySelectorAll("#modes button").forEach((node) => {
    node.classList.toggle("on", node.dataset.mode === mode);
  });
  const langValue = document.querySelector("#lang-value");
  if (langValue) langValue.textContent = LANG_LABEL[lang] || LANG_LABEL.zh;
  document.querySelectorAll("#langs [data-lang]").forEach((node) => {
    const on = node.dataset.lang === lang;
    node.classList.toggle("on", on);
    node.setAttribute("aria-selected", String(on));
  });
  const themeValue = document.querySelector("#theme-value");
  if (themeValue) themeValue.textContent = t(THEME_KEY[theme] || "themeBlue");
  const themeDot = document.querySelector("#theme-dot");
  if (themeDot) themeDot.style.setProperty("--swatch", SWATCH[theme] || SWATCH.blue);
  document.querySelectorAll("#themes [data-theme]").forEach((node) => {
    const on = node.dataset.theme === theme;
    node.classList.toggle("on", on);
    node.setAttribute("aria-selected", String(on));
  });
  if (vipBody) {
    const folded = vipBody.classList.contains("hidden");
    vipToggle.textContent = folded ? t("expand") : t("fold");
  }
  if (vipHint && vipOnlyInput) {
    vipHint.textContent = vipOnlyInput.checked ? t("vipHintOnly") : t("vipHint");
  }
}

applyChrome();

function closeMenus() {
  document.querySelectorAll(".menu").forEach((menu) => {
    const list = menu.querySelector(".menu-list");
    const button = menu.querySelector(".menu-btn");
    if (list) list.hidden = true;
    if (button) button.setAttribute("aria-expanded", "false");
  });
}

document.querySelectorAll(".menu-btn").forEach((button) => {
  button.addEventListener("click", (event) => {
    event.stopPropagation();
    const list = button.parentElement.querySelector(".menu-list");
    const willOpen = list.hidden;
    closeMenus();
    list.hidden = !willOpen;
    button.setAttribute("aria-expanded", String(willOpen));
  });
});

document.addEventListener("click", closeMenus);
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") closeMenus();
});

document.querySelector("#themes").addEventListener("click", (event) => {
  const button = event.target.closest("#themes [data-theme]");
  if (!button) return;
  theme = button.dataset.theme;
  localStorage.setItem("ui-theme", theme);
  applyChrome();
  closeMenus();
});

document.querySelector("#modes").addEventListener("click", (event) => {
  const button = event.target.closest("#modes [data-mode]");
  if (!button) return;
  mode = button.dataset.mode;
  localStorage.setItem("ui-mode", mode);
  applyChrome();
});

document.querySelector("#langs").addEventListener("click", (event) => {
  const button = event.target.closest("#langs [data-lang]");
  if (!button) return;
  closeMenus();
  if (button.dataset.lang === lang) return;
  lang = button.dataset.lang;
  localStorage.setItem("ui-lang", lang);
  applyChrome();
  lastVips = "";
  lastPaint = "";
  refresh().catch((error) => console.error(error));
});

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text != null) node.textContent = text;
  return node;
}

function iconButton(className, label, paths) {
  const button = el("button", `icon ${className}`.trim());
  button.type = "button";
  button.setAttribute("aria-label", label);
  button.title = label;
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("aria-hidden", "true");
  for (const d of paths) {
    const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
    path.setAttribute("d", d);
    svg.append(path);
  }
  button.append(svg);
  return button;
}

function formatTime(ts) {
  return new Date(ts * 1000).toLocaleString(LOCALES[lang] || "zh-CN", { hour12: false });
}

function age(ts) {
  const minutes = Math.max(0, Math.round((Date.now() / 1000 - ts) / 60));
  if (minutes < 1) return t("justNow");
  if (minutes < 60) return t("minutesAgo", { n: minutes });
  const hours = Math.round(minutes / 60);
  if (hours < 24) return t("hoursAgo", { n: hours });
  return t("daysAgo", { n: Math.round(hours / 24) });
}

function canOpen(item) {
  if (item.username) return true;
  return item.chat_type === "private" && Boolean(item.sender_id || item.chat_id);
}

function kindLabel(type) {
  if (type === "private") return t("private");
  if (type === "group") return t("group");
  return t("channel");
}

function vipKey(value) {
  return String(value || "").trim().replace(/^@/, "").toLowerCase();
}

function findVip(item, vips) {
  const keys = new Set(
    [item.sender_name, item.chat_title, item.username].map(vipKey).filter(Boolean),
  );
  return (vips || []).find((vip) => keys.has(vipKey(vip.name))) || null;
}

async function post(url, body) {
  const response = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!response.ok) throw new Error(await response.text());
}

function card(item, mode) {
  const node = el("article", "card");
  const top = el("div", "card-top");
  const identity = el("div");
  const title = item.chat_type === "private" ? item.sender_name : `${item.chat_title} · ${item.sender_name}`;
  identity.append(el("div", "who", title));
  identity.append(el("div", "meta", `${kindLabel(item.chat_type)} · ${age(item.received_at)} · ${formatTime(item.received_at)}`));
  top.append(identity);
  const tags = el("div", "tags");
  const vip = findVip(item, latestStatus.vips);
  if (vip) tags.append(el("span", "tag vip", "VIP"));
  const musicAfter = vip ? vip.music_after_seconds : (latestStatus.private_music_after_seconds || 600);
  const ageSeconds = Date.now() / 1000 - item.received_at;
  if (mode === "attention" && item.chat_type === "private" && ageSeconds >= musicAfter) {
    const minutes = Math.round(musicAfter / 60);
    tags.append(el("span", "tag music", t("overMinutes", { n: minutes })));
  }
  const callAfter = vip ? vip.facetime_after_seconds : (latestStatus.facetime_after_seconds || 900);
  if (mode === "attention" && latestStatus.facetime_enabled && ageSeconds >= callAfter) {
    tags.append(el("span", "tag call", t("willCall")));
  }
  if (mode === "attention" && item.remind_count > 0) {
    tags.append(el("span", "tag", t("reminded", { n: item.remind_count })));
  }
  if (tags.childNodes.length) top.append(tags);
  if (mode === "snoozed" && item.snooze_until) {
    top.append(el("span", "tag", t("until", { time: formatTime(item.snooze_until) })));
  }
  node.append(top);
  node.append(el("p", "preview", item.preview || t("emptyMessage")));
  if (mode !== "handled") node.append(replyForm(item));

  const actions = el("div", "actions");
  if (canOpen(item)) {
    const open = el("button", "link", t("openLite"));
    open.addEventListener("click", () => act("/api/messages/open", item));
    actions.append(open);
  }
  if (mode === "handled") {
    const reopen = el("button", "", t("reopen"));
    reopen.addEventListener("click", () => act("/api/messages/reopen", item));
    actions.append(reopen);
  } else {
    const done = el("button", "primary", t("markHandled"));
    done.addEventListener("click", () => act("/api/messages/handle", item));
    actions.append(done);
    for (const minutes of [15, 60]) {
      const snooze = el("button", "", minutes === 15 ? t("later15") : t("later60"));
      snooze.addEventListener("click", () => act("/api/messages/snooze", item, { minutes }));
      actions.append(snooze);
    }
    const person = item.sender_name || item.chat_title;
    if (person && !vip) {
      const addVip = el("button", "", t("makeVip"));
      addVip.addEventListener("click", () => fillVipName(person));
      actions.append(addVip);
    }
  }
  node.append(actions);
  return node;
}

async function act(url, item, extra = {}) {
  await post(url, { chat_id: item.chat_id, message_id: item.message_id, ...extra });
  await refresh();
}

function replyKey(item) {
  return `${item.chat_id}:${item.message_id}`;
}

function replyForm(item) {
  const key = replyKey(item);
  const form = el("form", "reply");
  const input = document.createElement("input");
  input.className = "reply-input";
  input.type = "text";
  input.maxLength = 4000;
  input.placeholder = t("replyPlaceholder");
  input.setAttribute("aria-label", t("reply"));
  input.dataset.key = key;
  input.value = replyDrafts.get(key) || "";
  input.autocomplete = "off";
  const send = el("button", "primary", t("reply"));
  send.type = "submit";
  const note = el("p", "reply-note", "");
  input.addEventListener("input", () => {
    replyDrafts.set(key, input.value);
    note.textContent = "";
  });
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const text = input.value.trim();
    if (!text) {
      note.textContent = t("replyEmpty");
      return;
    }
    send.disabled = true;
    input.disabled = true;
    send.textContent = t("replySending");
    try {
      await post("/api/messages/reply", {
        chat_id: item.chat_id,
        message_id: item.message_id,
        text,
      });
      replyDrafts.delete(key);
      lastPaint = "";
      await refresh();
    } catch (error) {
      note.textContent = errorMessage(error);
      send.disabled = false;
      input.disabled = false;
      send.textContent = t("reply");
      input.focus();
    }
  });
  form.append(input, send, note);
  return form;
}

function captureReplyFocus() {
  document.querySelectorAll(".reply-input").forEach((input) => {
    if (input.dataset.key) replyDrafts.set(input.dataset.key, input.value);
  });
  const active = document.activeElement;
  if (!active || !active.classList.contains("reply-input") || !active.dataset.key) return null;
  return { key: active.dataset.key, start: active.selectionStart, end: active.selectionEnd };
}

function restoreReplyFocus(saved) {
  if (!saved || typeof CSS === "undefined" || !CSS.escape) return;
  const input = document.querySelector(`.reply-input[data-key="${CSS.escape(saved.key)}"]`);
  if (!input) return;
  input.focus();
  const end = input.value.length;
  input.setSelectionRange(
    Math.min(saved.start ?? end, end),
    Math.min(saved.end ?? end, end),
  );
}

function fill(container, items, mode, emptyText) {
  container.replaceChildren();
  if (!items.length) {
    container.append(el("p", "empty", emptyText));
    return;
  }
  for (const item of items) container.append(card(item, mode));
}

let lastPaint = "";
let latestStatus = { private_music_after_seconds: 600, facetime_after_seconds: 900, facetime_enabled: false, vips: [] };
let lastVips = "";
const replyDrafts = new Map();

async function refresh() {
  const [status, inbox] = await Promise.all([
    fetch("/api/status", { cache: "no-store" }).then((r) => r.json()),
    fetch("/api/inbox", { cache: "no-store" }).then((r) => r.json()),
  ]);
  const paintKey = JSON.stringify({
    status,
    inbox,
    minute: Math.floor(Date.now() / 60000),
  });
  if (paintKey === lastPaint) return;
  lastPaint = paintKey;
  latestStatus = status;
  renderStatus(status);
  renderFaceTime(status);
  renderAlertInputs(status);
  renderVips(status.vips || []);
  renderVipOnly(status);
  renderChatGrace(status);
  const replyFocus = captureReplyFocus();
  fill(attentionEl, inbox.attention, "attention", t("emptyAttention"));
  fill(snoozedEl, inbox.snoozed, "snoozed", t("emptySnooze"));
  fill(handledEl, inbox.handled, "handled", t("emptyHandled"));
  restoreReplyFocus(replyFocus);
  document.querySelector("#attention-count").textContent = String(inbox.attention.length);
  document.querySelector("#snoozed-count").textContent = String(inbox.snoozed.length);
  const pending = inbox.attention.length;
  document.title = pending ? `(${pending}) ${t("title")}` : t("title");
}

const alertButton = alertForm.querySelector("button");
let savedAlerts = null;

function alertsDirty() {
  if (!savedAlerts) return false;
  return Number(musicAfterInput.value) !== savedAlerts.music
    || Number(facetimeAfterInput.value) !== savedAlerts.facetime;
}

function syncAlertButton() {
  alertButton.disabled = !alertsDirty();
}

function renderAlertInputs(status) {
  const next = {
    music: status.private_music_after_seconds,
    facetime: status.facetime_after_seconds,
  };
  if (!savedAlerts) {
    savedAlerts = next;
    musicAfterInput.value = next.music;
    facetimeAfterInput.value = next.facetime;
    syncAlertButton();
    return;
  }
  const editing = document.activeElement === musicAfterInput || document.activeElement === facetimeAfterInput;
  if (!editing && !alertsDirty()) {
    savedAlerts = next;
    musicAfterInput.value = next.music;
    facetimeAfterInput.value = next.facetime;
  }
  syncAlertButton();
}

musicAfterInput.addEventListener("input", () => {
  alertNote.textContent = "";
  syncAlertButton();
});
facetimeAfterInput.addEventListener("input", () => {
  alertNote.textContent = "";
  syncAlertButton();
});

alertForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  alertButton.disabled = true;
  try {
    const saved = {
      music: Number(musicAfterInput.value),
      facetime: Number(facetimeAfterInput.value),
    };
    await post("/api/alerts", {
      music_after_seconds: saved.music,
      facetime_after_seconds: saved.facetime,
    });
    savedAlerts = saved;
    alertNote.textContent = "";
    lastPaint = "";
    await refresh();
  } catch (error) {
    alertNote.textContent = t("saveFailed");
    console.error(error);
    syncAlertButton();
  }
});

function renderChatGrace(status) {
  chatGraceInput.checked = Boolean(status.chat_grace);
  if (document.activeElement !== chatGraceSeconds && status.chat_grace_seconds) {
    chatGraceSeconds.value = status.chat_grace_seconds;
  }
}

async function saveChatGrace() {
  const seconds = Number(chatGraceSeconds.value);
  if (!Number.isInteger(seconds) || seconds < 1 || seconds > 86400) {
    alertNote.textContent = t("saveFailed");
    return;
  }
  alertNote.textContent = "";
  await post("/api/chat-grace", { enabled: chatGraceInput.checked, seconds });
}

chatGraceInput.addEventListener("change", async () => {
  try {
    await saveChatGrace();
  } catch (error) {
    chatGraceInput.checked = !chatGraceInput.checked;
    alertNote.textContent = errorMessage(error);
  }
});

chatGraceSeconds.addEventListener("change", async () => {
  try {
    await saveChatGrace();
  } catch (error) {
    alertNote.textContent = errorMessage(error);
  }
});

function renderVipOnly(status) {
  vipOnlyInput.checked = Boolean(status.vip_only);
  vipHint.textContent = vipOnlyInput.checked ? t("vipHintOnly") : t("vipHint");
}

vipOnlyInput.addEventListener("change", async () => {
  vipHint.textContent = vipOnlyInput.checked ? t("vipHintOnly") : t("vipHint");
  try {
    await post("/api/vip-only", { enabled: vipOnlyInput.checked });
    lastPaint = "";
    await refresh();
  } catch (error) {
    vipOnlyInput.checked = !vipOnlyInput.checked;
    vipHint.textContent = vipOnlyInput.checked ? t("vipHintOnly") : t("vipHint");
    vipNote.textContent = errorMessage(error);
  }
});

function renderVipNames(vips) {
  const names = (vips || []).map((vip) => vip.name).filter(Boolean);
  vipNames.replaceChildren(...names.map((name) => el("span", "vip-name", name)));
  const folded = vipBody.classList.contains("hidden");
  vipNames.classList.toggle("hidden", !folded || !names.length);
}

function renderVips(vips) {
  renderVipNames(vips);
  const key = JSON.stringify(vips);
  const editing = vipList.contains(document.activeElement);
  if (editing || key === lastVips) return;
  lastVips = key;
  vipList.replaceChildren();
  if (!vips.length) {
    vipList.append(el("p", "empty", t("emptyVips")));
    return;
  }
  for (const vip of vips) vipList.append(vipRow(vip));
}

function vipRow(vip) {
  const row = el("div", "vip-row");
  const name = document.createElement("input");
  name.type = "text";
  name.maxLength = 80;
  name.value = vip.name;
  name.setAttribute("aria-label", t("ariaVipName"));
  const music = document.createElement("input");
  music.type = "number";
  music.min = "1";
  music.max = "86400";
  music.value = vip.music_after_seconds;
  music.setAttribute("aria-label", t("ariaMusic"));
  const facetime = document.createElement("input");
  facetime.type = "number";
  facetime.min = "1";
  facetime.max = "86400";
  facetime.value = vip.facetime_after_seconds;
  facetime.setAttribute("aria-label", t("ariaCall"));
  const save = iconButton("", t("save"), ["M20 6 9 17l-5-5"]);
  const remove = iconButton("danger", t("delete"), [
    "M4 7h16",
    "M9 7V5h6v2",
    "M7 7l1 13h8l1-13",
  ]);
  const note = el("span", "alert-note", "");

  function dirty() {
    return name.value.trim() !== vip.name
      || Number(music.value) !== vip.music_after_seconds
      || Number(facetime.value) !== vip.facetime_after_seconds;
  }

  function sync() {
    save.disabled = !dirty();
    note.textContent = "";
  }

  name.addEventListener("input", sync);
  music.addEventListener("input", sync);
  facetime.addEventListener("input", sync);
  save.addEventListener("click", async () => {
    save.disabled = true;
    try {
      await post(`/api/vips/${vip.id}`, {
        name: name.value.trim(),
        music_after_seconds: Number(music.value),
        facetime_after_seconds: Number(facetime.value),
      });
      lastVips = "";
      lastPaint = "";
      await refresh();
    } catch (error) {
      note.textContent = errorMessage(error);
      sync();
    }
  });
  remove.addEventListener("click", async () => {
    remove.disabled = true;
    try {
      await request(`/api/vips/${vip.id}`, "DELETE");
      lastVips = "";
      lastPaint = "";
      await refresh();
    } catch (error) {
      note.textContent = errorMessage(error);
      remove.disabled = false;
    }
  });
  sync();
  row.append(name, el("span", "", t("sound")), music, el("span", "", t("seconds")), el("span", "", "FaceTime"), facetime, el("span", "", t("seconds")), save, remove, note);
  return row;
}

function setVipFolded(folded) {
  vipBody.classList.toggle("hidden", folded);
  vipToggle.textContent = folded ? t("expand") : t("fold");
  vipToggle.setAttribute("aria-expanded", String(!folded));
  localStorage.setItem("vip-folded", folded ? "1" : "0");
  vipNames.classList.toggle("hidden", !folded || !vipNames.childElementCount);
}

vipToggle.addEventListener("click", () => {
  setVipFolded(!vipBody.classList.contains("hidden"));
});
setVipFolded(localStorage.getItem("vip-folded") === "1");

function fillVipName(name) {
  setVipFolded(false);
  vipNameInput.value = name;
  vipNote.textContent = "";
  vipNameInput.focus();
  document.querySelector("#vip-board").scrollIntoView({ block: "nearest" });
}

vipForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const button = vipForm.querySelector("button");
  button.disabled = true;
  try {
    await post("/api/vips", {
      name: vipNameInput.value.trim(),
      music_after_seconds: Number(vipMusicInput.value),
      facetime_after_seconds: Number(vipFacetimeInput.value),
    });
    vipNameInput.value = "";
    vipNote.textContent = "";
    lastVips = "";
    lastPaint = "";
    await refresh();
  } catch (error) {
    vipNote.textContent = errorMessage(error);
  }
  button.disabled = false;
});

function errorMessage(error) {
  const text = String(error && error.message ? error.message : error);
  try {
    const parsed = JSON.parse(text);
    if (typeof parsed.detail === "string") {
      return parsed.detail === "Not Found" ? t("replyMissing") : parsed.detail;
    }
  } catch (ignored) {
    // 接口有时直接返回文本。
  }
  return text || t("saveFailed");
}

async function request(url, method, body) {
  const response = await fetch(url, {
    method,
    headers: body ? { "Content-Type": "application/json" } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  });
  if (!response.ok) throw new Error(await response.text());
}

function renderFaceTime(status) {
  if (!status.facetime_enabled) {
    facetimeButton.classList.add("hidden");
    return;
  }
  facetimeButton.classList.remove("hidden");
  if (!facetimeButton.disabled) {
    facetimeButton.textContent = t("voiceCall", { label: status.facetime_label });
  }
}

facetimeButton.addEventListener("click", async () => {
  facetimeButton.disabled = true;
  facetimeButton.textContent = t("calling");
  try {
    await post("/api/facetime", {});
    facetimeButton.textContent = t("called");
    callNote.textContent = "";
  } catch (error) {
    facetimeButton.textContent = t("callFailed");
    callNote.textContent = errorMessage(error);
    console.error(error);
  }
  setTimeout(() => {
    facetimeButton.disabled = false;
    lastPaint = "";
    refresh().catch((error) => console.error(error));
  }, 2500);
});

function renderLogin(status) {
  statusEl.textContent = t("waitLogin");
  setupEl.classList.remove("hidden");
  setupEl.replaceChildren();
  const form = document.createElement("form");
  form.className = "login";
  const input = document.createElement("input");
  const button = el("button", "primary", "");
  button.type = "submit";
  if (status.telegram === "need_phone") {
    setupEl.append(el("p", "", t("needPhone")));
    input.placeholder = "+8613800138000";
    input.autocomplete = "tel";
    button.textContent = t("sendCode");
  } else if (status.telegram === "need_code") {
    const hint = status.phone_hint ? t("sentTo", { phone: status.phone_hint }) : "";
    setupEl.append(el("p", "", `${hint}${t("needCode")}`));
    input.placeholder = t("code");
    input.autocomplete = "one-time-code";
    input.inputMode = "numeric";
    button.textContent = t("login");
  } else {
    setupEl.append(el("p", "", t("needPassword")));
    input.placeholder = t("password");
    input.type = "password";
    input.autocomplete = "current-password";
    button.textContent = t("confirm");
  }
  if (status.error) setupEl.append(el("p", "warn", status.error));
  form.append(input, button);
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    button.disabled = true;
    const url = status.telegram === "need_phone"
      ? "/api/login/phone"
      : status.telegram === "need_code"
        ? "/api/login/code"
        : "/api/login/password";
    const body = status.telegram === "need_phone"
      ? { phone: input.value }
      : status.telegram === "need_code"
        ? { code: input.value }
        : { password: input.value };
    try {
      await submitLogin(url, body);
    } catch (error) {
      button.disabled = false;
      console.error(error);
    }
  });
  setupEl.append(form);
  input.focus();
}

async function submitLogin(url, body) {
  const response = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!response.ok) throw new Error(await response.text());
  lastPaint = "";
  await refresh();
}

function renderStatus(status) {
  statusEl.className = "status";
  setupEl.classList.add("hidden");
  setupEl.replaceChildren();
  if (status.telegram === "ready") {
    statusEl.classList.add("ready");
    statusEl.textContent = t("listening", { name: status.me_name || t("loggedIn") });
    setupEl.classList.add("hidden");
    setupEl.replaceChildren();
    return;
  }
  if (status.telegram === "connecting") {
    statusEl.textContent = t("connecting");
    return;
  }
  if (status.telegram === "need_phone" || status.telegram === "need_code" || status.telegram === "need_password") {
    renderLogin(status);
    return;
  }
  if (status.telegram === "error") {
    statusEl.classList.add("error");
    statusEl.textContent = t("connectFailed");
    setupEl.classList.remove("hidden");
    setupEl.append(el("p", "", status.error || t("seeTerminal")));
    setupEl.append(el("p", "", t("loginExpired")));
    const retry = el("button", "primary", t("relogin"));
    retry.type = "button";
    retry.addEventListener("click", async () => {
      retry.disabled = true;
      retry.textContent = t("preparing");
      try {
        await post("/api/login/retry", {});
        lastPaint = "";
        await refresh();
      } catch (error) {
        retry.disabled = false;
        retry.textContent = t("relogin");
        console.error(error);
      }
    });
    setupEl.append(retry);
    return;
  }
  statusEl.textContent = t("notConnected");
  setupEl.classList.remove("hidden");
  setupEl.append(el("p", "", t("needCreds")));
  const list = document.createElement("ol");
  list.append(el("li", "", t("step1")));
  list.append(el("li", "", t("step2")));
  list.append(el("li", "", t("step3")));
  setupEl.append(list);
  const link = el("a", "", t("openSite"));
  link.href = "https://my.telegram.org";
  link.target = "_blank";
  link.rel = "noreferrer";
  setupEl.append(link);
}

if (window.__BOOTSTRAP_STATUS__) {
  renderStatus(window.__BOOTSTRAP_STATUS__);
}

refresh().catch((error) => {
  console.error(error);
  if (statusEl.classList.contains("ready")) return;
  statusEl.classList.add("error");
  statusEl.textContent = t("pageFailed");
});
setInterval(() => {
  refresh().catch((error) => console.error(error));
}, 4000);
