// What all screens share: the data, requests, running actions, drafts and small parts of the page.
import { h } from "./dom.js";
import { icon } from "./icons.js";

export const app = {
  state: null, // GET /api/state
  jobs: null, // GET /api/jobs
  view: null, // GET /api/jobs/{id}
  route: { page: "jobs" },
  refresh() {}, // main.js sets these
  goTo() {},
  setView() {},
  offline() {},
  notify() {}, // a message with a link, for work that ended after the user went elsewhere
  catchUp() {}, // reads the data again without disturbing open fields
};

// Requests

export class ApiError extends Error {
  constructor(message, status = 0) {
    super(message);
    this.status = status;
  }
}

const FIELDS = { rounds: "Rounds", count: "Number", on: "Date", time: "Time", notes: "Notes", questions: "Questions", text: "Text", answer: "Answer", title: "Title", file: "File" };

function reason(detail, status) {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail.map((d) => {
      const field = d.loc?.filter((part) => typeof part === "string").at(-1) ?? "";
      return `${FIELDS[field] ?? field.replaceAll("_", " ")}: ${d.msg.replace(/^Value error, /, "").replace(/\.$/, "")}.`;
    }).join(" ");
  }
  return status >= 500 ? "Something went wrong in the app. The terminal shows the details." : `The app refused this (${status}).`;
}

async function send(method, path, body) {
  const options = { method };
  if (body instanceof FormData) options.body = body;
  else if (body !== undefined) {
    options.body = JSON.stringify(body);
    options.headers = { "Content-Type": "application/json" };
  }
  let response;
  try {
    response = await fetch(path, options);
  } catch {
    app.offline(true);
    throw new ApiError("The app isn't running.");
  }
  app.offline(false);
  if (response.ok) return response;
  const data = await response.json().catch(() => ({}));
  throw new ApiError(reason(data.detail, response.status), response.status);
}

export async function get(path) {
  return (await send("GET", path)).json();
}

export async function file(path) {
  const response = await send("GET", path);
  const name = /filename\*=UTF-8''([^;]+)/.exec(response.headers.get("Content-Disposition") ?? "");
  return { blob: await response.blob(), name: name ? decodeURIComponent(name[1]) : "job" };
}

let changes = 0;

/** Goes up when a change starts and ends. An answer to an older GET is then out of date. */
export function changeCount() {
  return changes;
}

export async function change(method, path, body) {
  changes += 1;
  try {
    const response = await send(method, path, body);
    return response.status === 204 ? null : await response.json();
  } finally {
    changes += 1;
  }
}

// What the user is in the middle of. The tab keeps it at once, and the app shortly after, so that it is still there
// when the tab was closed. It changes nothing that is on the page, so it is not a `change`.

const unsent = new Map(); // path -> the newest body
let keepTimer;

export function keep(path, body) {
  unsent.set(path, body);
  clearTimeout(keepTimer);
  keepTimer = setTimeout(sendKept, 800);
}

/** Without waiting any longer. What can't be sent is tried again with the next change. */
export function sendKept(leaving = false) {
  clearTimeout(keepTimer);
  const all = [...unsent];
  unsent.clear();
  return Promise.all(all.map(([path, body]) =>
    fetch(path, { method: "PUT", body: JSON.stringify(body), headers: { "Content-Type": "application/json" }, keepalive: leaving })
      .catch(() => { if (!unsent.has(path)) unsent.set(path, body); })));
}

window.addEventListener("pagehide", () => sendKept(true));

/** A change that returns the whole job. */
export async function changeJob(method, path, body) {
  const view = await change(method, path, body);
  app.setView(view);
  return view;
}

// Actions. Their state is kept by name, so a repaint keeps the error and the disabled button.

const actions = new Map();

export const busy = (name) => actions.get(name)?.busy ?? false;

export function elapsedText(since) {
  const seconds = Math.max(0, Math.floor((Date.now() - since) / 1000));
  return `Running for ${seconds < 60 ? "" : `${Math.floor(seconds / 60)} min `}${seconds % 60} s`;
}

/** How long something has been running. main.js updates it every second. */
export const elapsed = (since) => h("p", { class: "soft elapsed", "data-since": since }, elapsedText(since));

export const actionTime = (name) => elapsed(actions.get(name).since);

export function clearError(name) {
  if (!busy(name)) actions.delete(name);
}

/** Old errors go when the page changes. An answer that could not be marked keeps its error. */
export function clearErrors() {
  for (const name of [...actions.keys()]) if (!name.startsWith("grade-")) clearError(name);
}

export async function act(name, work) {
  if (busy(name)) return;
  actions.set(name, { busy: true, since: Date.now() });
  app.refresh();
  let after;
  try {
    after = await work();
    actions.delete(name);
  } catch (error) {
    if (!(error instanceof ApiError)) console.error(error);
    actions.set(name, { error: error instanceof ApiError ? error.message : "Something went wrong on this page. Reload it." });
  }
  app.refresh();
  if (typeof after === "function") after();
}

export function setError(name, message) {
  actions.set(name, { error: message });
  app.refresh();
}

export function errorNote(name) {
  const message = actions.get(name)?.error;
  return message && h("p", { class: "error", role: "alert" }, message);
}

/** A button for an action. It stays focusable while the action runs, and does nothing then. */
export function button(label, { id, does, action = id, kind = "", wait = label, off = false, ...rest }) {
  const waiting = busy(action);
  return h("button", {
    type: "button", id, class: `button ${kind}`, "aria-disabled": waiting || off ? "true" : null,
    onclick: () => { if (!busy(action) && !off) does(); }, ...rest,
  }, waiting ? wait : label);
}

// Drafts and open parts survive a repaint, another tab and a reload.

export const session = {
  get(key, otherwise = null) {
    try {
      const saved = sessionStorage.getItem(key);
      return saved === null ? otherwise : JSON.parse(saved);
    } catch {
      return otherwise;
    }
  },
  set(key, value) {
    try {
      sessionStorage.setItem(key, JSON.stringify(value));
    } catch {
      // Storage is full or blocked. The page works without it.
    }
  },
  remove(key) {
    try {
      sessionStorage.removeItem(key);
    } catch {
      // As above.
    }
  },
  /** Everything kept for a job that is gone. */
  forget(...ids) {
    for (const key of Object.keys(sessionStorage)) if (ids.some((id) => key.includes(id))) session.remove(key);
  },
};

export const isOpen = (key) => session.get("open", []).includes(key);

export function setOpen(key, open) {
  const others = session.get("open", []).filter((k) => k !== key);
  session.set("open", open ? [...others, key] : others);
}

export function fold(id, summary, content) {
  return h("details", { id, open: isOpen(id), ontoggle: (e) => setOpen(id, e.target.open) },
    h("summary", { id: `${id}-s` }, icon("next"), summary), h("div", { class: "fold" }, content));
}

// Messages

export function announce(text) {
  document.getElementById("live").textContent = text;
}

export function confirmDialog({ title, text, yes }) {
  return new Promise((resolve) => {
    const close = (answer) => () => { dialog.returnValue = answer; dialog.close(); };
    const dialog = h("dialog", {
      "aria-labelledby": "ask-title", "aria-describedby": "ask-text",
      onclose: () => { dialog.remove(); resolve(dialog.returnValue === "yes"); },
    },
    h("h2", { id: "ask-title" }, title), h("p", { id: "ask-text" }, text),
    h("div", { class: "row" },
      h("button", { type: "button", class: "button danger", onclick: close("yes") }, yes),
      h("button", { type: "button", class: "button", autofocus: true, onclick: close("no") }, "Cancel")));
    document.body.append(dialog);
    dialog.showModal();
  });
}

// Marks

export const NOT_ANSWERED = "Not answered";
export const MARKS = { yes: "Knew it", partly: "Partly", no: "Didn't know" };

export const markIcon = (mark) => icon(mark || "none", `mark-${mark || "none"}`);

export function markLabel(mark) {
  return h("span", { class: `label mark-${mark || "none"}` }, markIcon(mark), MARKS[mark] ?? NOT_ANSWERED);
}

export const roundName = (id) => app.state?.rounds[id] ?? id;
export const jobPath = (view = app.view) => `/api/jobs/${view.job.id}`;
export const jobLink = (tab, view = app.view) => `#/jobs/${view.job.id}/${tab}`;
export const running = (kind, view = app.view) => view.tasks.some((t) => t.kind === kind && t.state === "running");
