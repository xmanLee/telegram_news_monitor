const attentionEl = document.querySelector("#attention");
const snoozedEl = document.querySelector("#snoozed");
const handledEl = document.querySelector("#handled");
const statusEl = document.querySelector("#status");
const facetimeButton = document.querySelector("#facetime");
const musicAfterInput = document.querySelector("#music-after");
const facetimeAfterInput = document.querySelector("#facetime-after");
const alertNote = document.querySelector("#alert-note");
const alertForm = document.querySelector("#alert-form");
const setupEl = document.querySelector("#setup");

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
  const musicAfter = latestStatus.private_music_after_seconds || 600;
  const ageSeconds = Date.now() / 1000 - item.received_at;
  if (mode === "attention" && item.chat_type === "private" && ageSeconds >= musicAfter) {
    const minutes = Math.round(musicAfter / 60);
    tags.append(el("span", "tag music", `超过 ${minutes} 分钟`));
  }
  const callAfter = latestStatus.facetime_after_seconds || 900;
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
let latestStatus = { private_music_after_seconds: 600, facetime_after_seconds: 900, facetime_enabled: false };

async function refresh() {
  const [status, inbox] = await Promise.all([
    fetch("/api/status").then((r) => r.json()),
    fetch("/api/inbox").then((r) => r.json()),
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
  } catch (error) {
    facetimeButton.textContent = "拨打失败";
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

refresh().catch((error) => {
  statusEl.classList.add("error");
  statusEl.textContent = "本地页面加载失败";
  console.error(error);
});
setInterval(() => {
  refresh().catch((error) => console.error(error));
}, 4000);
