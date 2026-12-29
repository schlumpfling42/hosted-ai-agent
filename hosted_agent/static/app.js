import { el, markdown } from "./markdown.js";

const $ = (id) => document.getElementById(id);
const state = { config: null, chat: null, attached: [], source: null, runId: null };

async function api(path, { method = "GET", body, raw } = {}) {
  const response = await fetch(path, {
    method,
    headers: body ? { "Content-Type": "application/json" } : {},
    body: raw ?? (body && JSON.stringify(body)),
  });
  if (response.status === 401) {
    showWelcome();
    throw new Error("Please sign in");
  }
  if (!response.ok) {
    const { detail } = await response.json().catch(() => ({}));
    throw new Error(typeof detail === "string" ? detail : `The request failed (${response.status})`);
  }
  return response.status === 204 ? null : response.json();
}

let toastTimer;
function toast(message) {
  $("toast").textContent = message;
  $("toast").hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => ($("toast").hidden = true), 7000);
}

// Runs an action from an event, and shows its error.
const act = (action) => async (event) => {
  event?.preventDefault?.();
  try {
    await action(event);
  } catch (error) {
    toast(error.message);
  }
};

const button = (text, action) => el("button", { type: "button", textContent: text, onclick: act(action) });
const size = (n) => (n < 1e6 ? `${Math.max(1, Math.round(n / 1e3))} KB` : `${(n / 1e6).toFixed(1)} MB`);
const when = (date) => new Date(date).toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
const download = (file, text) =>
  el("a", { className: "button", href: `/api/files/${file.id}/content`, download: file.name, textContent: text });

function showWelcome(error) {
  $("app").hidden = true;
  $("welcome").hidden = false;
  if (error) $("welcome-error").textContent = error;
}

// --- Messages ---

const box = $("messages");
const nearBottom = () => box.scrollHeight - box.scrollTop - box.clientHeight < 80;
const toBottom = () => (box.scrollTop = box.scrollHeight);

function add(node) {
  const stick = nearBottom();
  box.append(node);
  if (stick) toBottom();
  return node;
}

function showUser(blocks) {
  const node = el("div", { className: "user" });
  for (const block of blocks) {
    if (block.type === "file") node.append(el("div", { className: "hint", textContent: `📎 ${block.name}` }));
    if (block.type === "text") node.append(block.text);
  }
  add(node);
}

const calls = new Map();
function showCall(call) {
  const name = call.name.replace(/_[0-9a-f]{6}__/, ": ").replaceAll("_", " ");
  const input = el("pre", { textContent: JSON.stringify(call.input, null, 2) });
  calls.set(call.id, { name, node: add(el("details", {}, el("summary", { textContent: `${name} …` }), input)) });
}

function showResult(result) {
  const call = calls.get(result.id);
  if (call) {
    call.node.firstChild.textContent = `${call.name} ${result.is_error ? "(failed)" : "✓"}`;
    call.node.classList.toggle("failed", result.is_error);
    call.node.append(el("pre", { textContent: result.text }));
  }
  const files = (result.files ?? []).map((f) => download(f, `⬇ ${f.name} (${size(f.size)})`));
  if (files.length) add(el("div", { className: "files" }, ...files));
}

function setRunning(running) {
  $("send").hidden = running;
  $("stop").hidden = !running;
  $("delete-chat").hidden = running || !state.chat;
}

function follow(runId) {
  state.runId = runId;
  setRunning(true);
  const source = (state.source = new EventSource(`/api/runs/${runId}/events`));
  let text = "";
  let bubble = null;
  let thinking = null;
  let scheduled = false;

  const draw = () => {
    scheduled = false;
    if (!bubble) return;
    const stick = nearBottom();
    bubble.replaceChildren(markdown(text));
    if (stick) toBottom();
  };
  const finishText = () => {
    draw();
    text = "";
    bubble = null;
  };

  const handlers = {
    thinking() {
      thinking ??= add(el("div", { className: "notice", textContent: "Thinking…" }));
    },
    text(event) {
      text += event.text;
      bubble ??= add(el("div", { className: "assistant" }));
      if (!scheduled) requestAnimationFrame(draw);
      scheduled = true;
    },
    tool_start(event) {
      finishText();
      showCall(event);
    },
    tool_end: showResult,
    connector(event) {
      const note = el("div", { className: "notice", textContent: `${event.label} was left out. ${event.message} ` });
      const connector = { id: event.connector_id, label: event.label };
      if (event.kind === "sign_in") note.append(button("Sign in", () => signIn(connector)));
      add(note);
    },
    done(event) {
      finishText();
      if (event.error) add(el("div", { className: "error", textContent: event.error }));
      if (event.status === "stopped") add(el("div", { className: "notice", textContent: "Stopped." }));
      endRun();
      loadChats().catch(() => {});
    },
  };
  source.onmessage = ({ data }) => {
    const event = JSON.parse(data);
    if (event.type !== "thinking") {
      thinking?.remove();
      thinking = null;
    }
    handlers[event.type]?.(event);
  };
  source.onerror = () => {
    // The browser reconnects by itself, unless the server answered that the run is gone.
    if (source.readyState === EventSource.CLOSED && state.source === source) {
      endRun();
      openChat(state.chat.id).catch((error) => toast(error.message));
    }
  };
}

function endRun() {
  state.source?.close();
  state.source = state.runId = null;
  setRunning(false);
}

// --- Chats ---

async function loadChats() {
  const chats = await api("/api/conversations");
  const items = chats.map((chat) => {
    const item = button(chat.title, () => openChat(chat.id));
    if (chat.id === state.chat?.id) {
      item.setAttribute("aria-current", "true");
      $("title").textContent = chat.title;
    }
    return el("li", {}, item);
  });
  $("chats").replaceChildren(...items);
}

function reset(chat) {
  endRun();
  state.chat = chat;
  calls.clear();
  box.replaceChildren();
  $("title").textContent = chat?.title ?? "New chat";
  $("model").value = chat?.model_id ?? state.config.default_model;
  $("app").classList.remove("open");
  history.replaceState(null, "", chat ? `/#chat=${chat.id}` : "/");
  setRunning(false);
}

function newChat() {
  reset(null);
  $("text").focus();
  loadChats().catch(() => {});
}

async function openChat(id) {
  const chat = await api(`/api/conversations/${id}`);
  reset(chat);
  // A run in progress replays its events from the start, so show only what came before it.
  const lastUser = chat.messages.findLastIndex((m) => m.role === "user");
  for (const message of chat.run_id ? chat.messages.slice(0, lastUser + 1) : chat.messages) {
    if (message.role === "user") {
      showUser(message.blocks);
      continue;
    }
    for (const block of message.blocks) {
      if (block.type === "text") add(el("div", { className: "assistant" }, markdown(block.text)));
      if (block.type === "tool_call") showCall(block);
      if (block.type === "tool_result") showResult(block);
    }
  }
  toBottom();
  if (chat.run_id) follow(chat.run_id);
  await loadChats();
}

async function send() {
  const text = $("text").value;
  if (state.runId || $("send").disabled || (!text.trim() && !state.attached.length)) return;
  if (state.attached.some((f) => !f.id)) throw new Error("Wait for the upload to finish");
  $("send").disabled = true;
  try {
    state.chat ??= await api("/api/conversations", { method: "POST", body: { model_id: $("model").value } });
    const files = state.attached;
    const { run_id } = await api(`/api/conversations/${state.chat.id}/messages`, {
      method: "POST",
      body: { text, file_ids: files.map((f) => f.id) },
    });
    showUser([...files.map((f) => ({ type: "file", name: f.name })), { type: "text", text }]);
    toBottom();
    $("text").value = "";
    resize();
    state.attached = [];
    drawAttached();
    history.replaceState(null, "", `/#chat=${state.chat.id}`);
    follow(run_id);
    await loadChats();
  } finally {
    $("send").disabled = false;
  }
}

// --- Attachments ---

function drawAttached() {
  const items = state.attached.map((file) => {
    const remove = button(`${file.name} ${file.id ? "✕" : "…"}`, () => {
      state.attached = state.attached.filter((f) => f !== file);
      drawAttached();
    });
    remove.ariaLabel = `Remove ${file.name}`;
    return el("li", {}, remove);
  });
  $("attachments").replaceChildren(...items);
}

async function upload(files) {
  const one = async (file) => {
    const entry = { name: file.name };
    state.attached.push(entry);
    drawAttached();
    try {
      const path = `/api/files?filename=${encodeURIComponent(file.name)}`;
      Object.assign(entry, await api(path, { method: "POST", raw: file }));
    } catch (error) {
      state.attached = state.attached.filter((f) => f !== entry);
      toast(`${file.name}: ${error.message}`);
    }
    drawAttached();
  };
  await Promise.all([...files].map(one));
}

// --- Panels ---

function item(title, hint, ...controls) {
  return el("div", { className: "item" }, el("div", {}, title, el("div", { className: "hint", textContent: hint })), ...controls);
}

const panels = {
  async files() {
    const files = await api("/api/files");
    if (!files.length) return [el("p", { textContent: "Files that you upload or the agent creates appear here." })];
    return files.map((file) =>
      item(
        file.name,
        `${file.origin}, ${size(file.size)}, ${when(file.created_at)}`,
        download(file, "Download"),
        button("Use in chat", () => {
          if (!state.attached.some((f) => f.id === file.id)) state.attached.push(file);
          drawAttached();
          $("panel").close();
        }),
        button("Delete", async () => {
          await api(`/api/files/${file.id}`, { method: "DELETE" });
          await openPanel("files");
        }),
      ),
    );
  },

  async connectors() {
    const connectors = await api("/api/connectors");
    const status = { signed_in: "Signed in", expired: "Sign-in expired" };
    const change = (path, method) => async () => {
      await api(`/api/connectors/${path}`, { method });
      await openPanel("connectors");
    };
    const items = connectors.map((c) => {
      const toggle = el("input", { type: "checkbox", checked: c.enabled, ariaLabel: `Use ${c.label}` });
      toggle.onchange = act(() =>
        api(`/api/connectors/${c.id}`, { method: "PATCH", body: { enabled: toggle.checked } }),
      );
      const hint = [c.shared ? "Shared" : c.url, status[c.status]].filter(Boolean).join(", ");
      const row = item(c.label, hint);
      row.prepend(toggle);
      if (c.uses_oauth && c.status !== "signed_in") row.append(button("Sign in", () => signIn(c)));
      if (c.status === "signed_in") row.append(button("Sign out", change(`${c.id}/sign-out`, "POST")));
      if (!c.shared) row.append(button("Remove", change(c.id, "DELETE")));
      return row;
    });

    const label = el("input", { placeholder: "Name", ariaLabel: "Name", required: true, maxLength: 80 });
    const url = el("input", {
      placeholder: "https://example.com/mcp",
      ariaLabel: "Address",
      type: "url",
      required: true,
    });
    const warning = "The agent can use its tools without asking first, so add only servers that you trust.";
    const form = el(
      "form",
      { className: "form" },
      el("strong", { textContent: "Add an MCP server" }),
      label,
      url,
      el("p", { className: "hint", textContent: warning }),
      el("button", { textContent: "Add" }),
    );
    form.onsubmit = act(async () => {
      await api("/api/connectors", { method: "POST", body: { label: label.value, url: url.value } });
      await openPanel("connectors");
    });
    return [...items, form];
  },

  async account() {
    const [me, sessions] = await Promise.all([api("/api/me"), api("/api/login-sessions")]);
    const signOut = button("Sign out", async () => {
      await api("/auth/logout", { method: "POST" });
      location.assign("/");
    });
    const items = sessions.map((s) => {
      const row = item(s.user_agent || "Unknown browser", s.current ? "This browser" : `Last used ${when(s.last_seen_at)}`);
      const revoke = async () => {
        await api(`/api/login-sessions/${s.id}`, { method: "DELETE" });
        await openPanel("account");
      };
      row.append(s.current ? signOut : button("Sign out", revoke));
      return row;
    });
    return [el("p", { textContent: `Signed in as ${me.email}` }), ...items];
  },
};

function showPanel(title, content) {
  $("panel-title").textContent = title;
  $("panel-body").replaceChildren(...content);
  if (!$("panel").open) $("panel").showModal();
}

async function openPanel(name) {
  showPanel(name[0].toUpperCase() + name.slice(1), await panels[name]());
}

// A link instead of a redirect, so that the person sees where they are about to sign in.
async function signIn(connector) {
  const { url } = await api(`/api/connectors/${connector.id}/sign-in`, { method: "POST" });
  const { host, protocol } = new URL(url);
  if (!["https:", "http:"].includes(protocol)) throw new Error("The server sent an invalid sign-in address");
  const text = `You are about to continue to ${host}. Go on only if you expect to sign in there.`;
  showPanel(`Sign in to ${connector.label}`, [
    el("p", { textContent: text }),
    el("a", { className: "button primary", href: url, textContent: `Continue to ${host}` }),
  ]);
}

// --- Start ---

function resize() {
  $("text").style.height = "auto";
  $("text").style.height = `${$("text").scrollHeight + 2}px`;
}

$("composer").onsubmit = act(send);
$("text").oninput = resize;
$("text").onkeydown = (event) => {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) act(send)(event);
};
$("text").onpaste = (event) => {
  if (event.clipboardData.files.length) act(() => upload(event.clipboardData.files))(event);
};
$("attach").onclick = () => $("picker").click();
$("picker").onchange = act(async () => {
  const files = [...$("picker").files];
  $("picker").value = "";
  await upload(files);
});
$("chat").ondragover = (event) => event.preventDefault();
$("chat").ondrop = act((event) => upload(event.dataTransfer.files));
$("stop").onclick = act(() => api(`/api/runs/${state.runId}/stop`, { method: "POST" }));
$("new-chat").onclick = newChat;
$("toggle").onclick = () => $("app").classList.toggle("open");
$("panel-close").onclick = () => $("panel").close();
$("model").onchange = act(async () => {
  if (!state.chat) return;
  const body = { model_id: $("model").value };
  await api(`/api/conversations/${state.chat.id}`, { method: "PATCH", body });
});
$("delete-chat").onclick = act(async () => {
  const confirm = "Really delete?";
  if ($("delete-chat").textContent !== confirm) {
    $("delete-chat").textContent = confirm;
    setTimeout(() => ($("delete-chat").textContent = "Delete"), 4000);
    return;
  }
  $("delete-chat").textContent = "Delete";
  await api(`/api/conversations/${state.chat.id}`, { method: "DELETE" });
  newChat();
});
for (const opener of document.querySelectorAll("[data-panel]")) {
  opener.onclick = act(() => openPanel(opener.dataset.panel));
}

const ERRORS = {
  not_allowed: "That Google account isn't allowed to use this service.",
  sign_in_failed: "The Google sign-in didn't finish. Please try again.",
  connector_failed: "The connector sign-in didn't finish. Please try again.",
};

async function start() {
  const error = ERRORS[new URLSearchParams(location.search).get("error")];
  const hash = location.hash.slice(1);
  try {
    state.config = await api("/api/config");
  } catch (problem) {
    return showWelcome(error ?? (problem.message === "Please sign in" ? "" : problem.message));
  }
  const options = state.config.models.map((m) => el("option", { value: m.id, textContent: m.label }));
  $("model").replaceChildren(...options);
  $("app").hidden = false;
  if (error) toast(error);
  if (hash.startsWith("chat=")) await openChat(hash.slice(5)).catch(newChat);
  else newChat();
  if (hash === "connectors") await openPanel("connectors");
}

start().catch((error) => toast(error.message));
