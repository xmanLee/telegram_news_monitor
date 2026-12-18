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

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text != null) node.textContent = text;
  return node;
}

function formatTime(ts) {
  return new Date(ts * 1000).toLocaleString("zh-CN", { hour12: false });
}

function age(ts) {
  const minutes = Math.max(0, Math.round((Date.now() / 1000 - ts) / 60));
  if (minutes < 1) return "刚刚";
  if (minutes < 60) return `${minutes} 分钟前`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `${hours} 小时前`;
  return `${Math.round(hours / 24)} 天前`;
}

function canOpen(item) {
  if (item.username) return true;
  return item.chat_type === "private" && Boolean(item.sender_id || item.chat_id);
}

function kindLabel(type) {
  if (type === "private") return "私聊";
  if (type === "group") return "群组";
  return "频道";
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
    tags.append(el("span", "tag music", `超过 ${minutes} 分钟`));
  }
  const callAfter = vip ? vip.facetime_after_seconds : (latestStatus.facetime_after_seconds || 900);
  if (mode === "attention" && latestStatus.facetime_enabled && ageSeconds >= callAfter) {
    tags.append(el("span", "tag call", "将拨打 FaceTime"));
  }
  if (mode === "attention" && item.remind_count > 0) {
    tags.append(el("span", "tag", `已提醒 ${item.remind_count} 次`));
  }
  if (tags.childNodes.length) top.append(tags);
  if (mode === "snoozed" && item.snooze_until) {
    top.append(el("span", "tag", `到 ${formatTime(item.snooze_until)}`));
  }
  node.append(top);
  node.append(el("p", "preview", item.preview || "[空消息]"));

  const actions = el("div", "actions");
  if (canOpen(item)) {
    const open = el("button", "link", "在 Telegram Lite 中打开");
    open.addEventListener("click", () => act("/api/messages/open", item));
    actions.append(open);
  }
  if (mode === "handled") {
    const reopen = el("button", "", "重新标为待处理");
    reopen.addEventListener("click", () => act("/api/messages/reopen", item));
    actions.append(reopen);
  } else {
    const done = el("button", "primary", "已处理");
    done.addEventListener("click", () => act("/api/messages/handle", item));
    actions.append(done);
    for (const minutes of [15, 60]) {
      const snooze = el("button", "", minutes === 15 ? "15 分钟后再说" : "1 小时后再说");
      snooze.addEventListener("click", () => act("/api/messages/snooze", item, { minutes }));
      actions.append(snooze);
    }
    const person = item.sender_name || item.chat_title;
    if (person && !vip) {
      const addVip = el("button", "", "设为 VIP");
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
  fill(attentionEl, inbox.attention, "attention", "没有待处理消息。");
  fill(snoozedEl, inbox.snoozed, "snoozed", "没有被推迟的消息。");
  fill(handledEl, inbox.handled, "handled", "还没有处理记录。");
  document.querySelector("#attention-count").textContent = String(inbox.attention.length);
  document.querySelector("#snoozed-count").textContent = String(inbox.snoozed.length);
  const pending = inbox.attention.length;
  document.title = pending ? `(${pending}) Telegram 待处理` : "Telegram 待处理";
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
    alertNote.textContent = "保存失败";
    console.error(error);
    syncAlertButton();
  }
});

function renderVips(vips) {
  const key = JSON.stringify(vips);
  const editing = vipList.contains(document.activeElement);
  if (editing || key === lastVips) return;
  lastVips = key;
  vipList.replaceChildren();
  if (!vips.length) {
    vipList.append(el("p", "empty", "还没有 VIP。填上面的名字和秒数即可添加。"));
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
  name.setAttribute("aria-label", "VIP 名字");
  const music = document.createElement("input");
  music.type = "number";
  music.min = "1";
  music.max = "86400";
  music.value = vip.music_after_seconds;
  music.setAttribute("aria-label", "音乐秒数");
  const facetime = document.createElement("input");
  facetime.type = "number";
  facetime.min = "1";
  facetime.max = "86400";
  facetime.value = vip.facetime_after_seconds;
  facetime.setAttribute("aria-label", "FaceTime 秒数");
  const save = el("button", "", "保存");
  save.type = "button";
  const remove = el("button", "danger", "删除");
  remove.type = "button";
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
  row.append(name, el("span", "", "音乐"), music, el("span", "", "秒"), el("span", "", "FaceTime"), facetime, el("span", "", "秒"), save, remove, note);
  return row;
}

function setVipFolded(folded) {
  vipBody.classList.toggle("hidden", folded);
  vipToggle.textContent = folded ? "展开" : "折叠";
  vipToggle.setAttribute("aria-expanded", String(!folded));
  localStorage.setItem("vip-folded", folded ? "1" : "0");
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
    if (typeof parsed.detail === "string") return parsed.detail;
  } catch (ignored) {
    // 接口有时直接返回文本。
  }
  return text || "保存失败";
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
    facetimeButton.textContent = `语音通话 ${status.facetime_label}`;
  }
}

facetimeButton.addEventListener("click", async () => {
  facetimeButton.disabled = true;
  facetimeButton.textContent = "正在拨打语音…";
  try {
    await post("/api/facetime", {});
    facetimeButton.textContent = "已发起通话";
    callNote.textContent = "";
  } catch (error) {
    facetimeButton.textContent = "拨打失败";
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
  statusEl.textContent = "等待登录";
  setupEl.classList.remove("hidden");
  setupEl.replaceChildren();
  const form = document.createElement("form");
  form.className = "login";
  const input = document.createElement("input");
  const button = el("button", "primary", "");
  button.type = "submit";
  if (status.telegram === "need_phone") {
    setupEl.append(el("p", "", "填写登录 Telegram 的手机号。验证码会发到 Telegram 官方对话。"));
    input.placeholder = "+8613800138000";
    input.autocomplete = "tel";
    button.textContent = "发送验证码";
  } else if (status.telegram === "need_code") {
    const hint = status.phone_hint ? `已发给 ${status.phone_hint}。` : "";
    setupEl.append(el("p", "", `${hint}打开 Telegram，查看官方账号发来的登录码，填在这里。`));
    input.placeholder = "验证码";
    input.autocomplete = "one-time-code";
    input.inputMode = "numeric";
    button.textContent = "登录";
  } else {
    setupEl.append(el("p", "", "这个账号开了两步验证。请填写你的云密码。"));
    input.placeholder = "两步验证密码";
    input.type = "password";
    input.autocomplete = "current-password";
    button.textContent = "确认";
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
    statusEl.textContent = `监听中 · ${status.me_name || "已登录"}`;
    setupEl.classList.add("hidden");
    setupEl.replaceChildren();
    return;
  }
  if (status.telegram === "connecting") {
    statusEl.textContent = "正在登录 Telegram…";
    return;
  }
  if (status.telegram === "need_phone" || status.telegram === "need_code" || status.telegram === "need_password") {
    renderLogin(status);
    return;
  }
  if (status.telegram === "error") {
    statusEl.classList.add("error");
    statusEl.textContent = "Telegram 连接失败";
    setupEl.classList.remove("hidden");
    setupEl.append(el("p", "", status.error || "请查看终端里的登录提示。"));
    setupEl.append(el("p", "", "这份登录已经失效。重新登录会清掉本机旧登录，然后用手机号再登一次。"));
    const retry = el("button", "primary", "重新登录");
    retry.type = "button";
    retry.addEventListener("click", async () => {
      retry.disabled = true;
      retry.textContent = "正在准备登录…";
      try {
        await post("/api/login/retry", {});
        lastPaint = "";
        await refresh();
      } catch (error) {
        retry.disabled = false;
        retry.textContent = "重新登录";
        console.error(error);
      }
    });
    setupEl.append(retry);
    return;
  }
  statusEl.textContent = "尚未连接 Telegram";
  setupEl.classList.remove("hidden");
  setupEl.append(
    el("p", "", "收件箱已经可以打开。要开始监听你自己收到的消息，还需要本机的 Telegram 应用凭证。"),
  );
  const list = document.createElement("ol");
  list.append(el("li", "", "用你的手机号打开 my.telegram.org，创建一个应用，记下 api_id 和 api_hash。"));
  list.append(el("li", "", "把项目里的 .env.example 复制为 .env，填入这两项。"));
  list.append(el("li", "", "重新运行程序。第一次在这个页面填写手机号和验证码，之后会记住本机登录。"));
  setupEl.append(list);
  const link = el("a", "", "打开 my.telegram.org");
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
  statusEl.textContent = "本地页面加载失败";
});
setInterval(() => {
  refresh().catch((error) => console.error(error));
}, 4000);
