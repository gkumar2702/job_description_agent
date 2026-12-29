// Routes, painting and polling.
import { act, announce, app, ApiError, button, changeCount, changeJob, clearErrors, elapsed, elapsedText, errorNote, get, jobPath, session } from "./app.js";
import { addPage } from "./add.js";
import { companyTab } from "./company.js";
import { detailsTab } from "./details.js";
import { h, plural } from "./dom.js";
import { exportTab } from "./export.js";
import { icon } from "./icons.js";
import { jobsPage } from "./jobs.js";
import { overviewTab } from "./overview.js";
import { practiceTab } from "./practice.js";
import { PARTS, parts, stateIcon, TASK_PART } from "./progress.js";
import { forgetNew, newQuestions, questionsTab, setFilter, WRITING_TIME } from "./questions.js";
import { resumeTab } from "./resume.js";
import { settingsPage, setupState } from "./settings.js";

const TABS = { overview: overviewTab, details: detailsTab, company: companyTab, questions: questionsTab, resume: resumeTab, practice: practiceTab, export: exportTab };
const TASKS = {
  details: ["Reading the details", "The details are ready."], questions: ["Writing questions", "The questions are ready."],
  research: ["Looking up the company", "The company search is finished."], resume: ["Comparing the resume", "The resume comparison is ready."],
};
const POLL_MS = 1500;
const shell = document.getElementById("shell");
const main = document.getElementById("main");

function parse(hash) {
  const [page, id, tab, question] = hash.replace(/^#\/?/, "").split("/");
  if (page === "jobs" && id) return { page: "job", id, tab: TABS[tab] ? tab : "overview", question };
  if (page === "add") return { page: "add", way: id };
  return { page: page === "settings" ? "settings" : "jobs" };
}

// The side of the page: the app, the open job and what the app needs

const APP_LINKS = { jobs: ["#/", "Jobs", "briefcase"], add: ["#/add", "Add a job", "add"], settings: ["#/settings", "Settings", "settings"] };

function paintSide() {
  const { page, tab } = app.route;
  const view = page === "job" && ready() ? app.view : null;
  const now = JSON.stringify([page, tab, view && [view.job.id, view.title, parts(view)], app.state && setupState()]);
  if (shell.signature === now) return;
  shell.signature = now;
  document.getElementById("app-nav").replaceChildren(...Object.entries(APP_LINKS).map(([name, [href, text, sign]]) =>
    h("a", { id: `nav-${name}`, href, "aria-current": page === name ? "page" : page === "job" && name === "jobs" ? "true" : null }, icon(sign), h("span", null, text))));
  const nav = document.getElementById("job-nav");
  nav.hidden = !view;
  nav.replaceChildren(...(view ? [h("p", { class: "job-name" }, view.title), ...navLinks(view, tab)] : []));
  document.getElementById("setup").replaceChildren(...(app.state ? setupState().map(([name, good, text]) =>
    h("a", { id: `setup-${name.toLowerCase()}`, href: "#/settings" }, h("span", { class: `dot ${good ? "good" : ""}` }), name, h("span", { class: "end" }, text))) : []));
}

function navLinks(view, open) {
  const all = parts(view);
  return Object.entries(PARTS).map(([part, [name, sign]]) => {
    const { state = "", short = "" } = all[part] ?? {};
    return h("a", { id: `tab-${part}`, href: `#/jobs/${view.job.id}/${part}`, "aria-current": open === part ? "page" : null },
      icon(sign), h("span", null, name), h("span", { class: "end" }, short, state === "done" && !short ? stateIcon(state) : ["running", "failed"].includes(state) && stateIcon(state)));
  });
}

// The page of one job has two parts. Each is painted again only when its data changed,
// so a poll doesn't touch the field someone is typing in.

function work() {
  const hidden = session.get("hidden-tasks", []);
  return app.view.tasks.map((t) => {
    const [name] = TASKS[t.kind];
    if (t.state === "running") {
      return h("div", { class: "work" }, icon("running"),
        h("div", { class: "grow" }, h("p", { id: `step-${t.kind}`, class: "step", tabindex: "-1" }), h("progress", { id: `bar-${t.kind}`, "aria-label": name }),
          elapsed(Date.parse(t.started_at)), t.kind === "questions" && h("p", { class: "soft" }, WRITING_TIME), errorNote(`cancel-${t.kind}`)),
        button("Cancel", { id: `cancel-${t.kind}`, wait: "Stopping", "aria-label": `Cancel: ${name}`,
          does: () => act(`cancel-${t.kind}`, () => changeJob("POST", `${jobPath()}/cancel/${t.kind}`)) }));
    }
    const hide = () => { session.set("hidden-tasks", [...hidden, t.id]); paint(); };
    const told = t.kind === "details" && !app.view.job.details; // the overview gives the reason in its next step
    const here = (app.route.tab === TASK_PART[t.kind] || (app.route.tab === "overview" && !told)) && !hidden.includes(t.id);
    const hideButton = (does) => button("Hide", { id: `hide-${t.kind}`, kind: "quiet", "aria-label": "Hide this message", does });
    if (t.state === "done") {
      const fresh = t.kind === "questions" ? newQuestions() : [];
      const remark = (here || fresh.length > 0) && t.message; // it stays after the new questions were looked at
      const first = () => {
        forgetNew();
        setFilter({});
        app.goTo(`#/jobs/${app.view.job.id}/questions/${fresh[0].id}`);
      };
      return (fresh.length > 0 || remark) && h("div", { class: "work" }, icon("yes", "mark-yes"),
        h("div", { class: "grow" },
          fresh.length > 0 && h("p", { class: "step", tabindex: "-1" }, `${plural(fresh.length, "new question")} ${fresh.length === 1 ? "is" : "are"} ready.`),
          remark && h("p", { class: "step", tabindex: "-1", id: `remark-${t.kind}` }, remark)),
        fresh.length > 0 && button("Go to the first new one", { id: "go-new", does: first }),
        hideButton(() => { if (fresh.length) forgetNew(); hide(); }));
    }
    return here && h("div", { class: `work ${t.state}` }, icon("warning", t.state === "failed" ? "mark-no" : ""),
      h("p", { class: "step grow", tabindex: "-1" }, t.state === "failed" ? `${name} did not work. ${t.message}` : `${name} was cancelled.`), hideButton(hide));
  });
}

/** Writes the present step and progress into the parts that are already on the page. */
function showSteps() {
  for (const t of app.view?.tasks ?? []) {
    const step = document.getElementById(`step-${t.kind}`);
    const bar = document.getElementById(`bar-${t.kind}`);
    if (t.state !== "running" || !step) continue;
    const text = `${t.message || TASKS[t.kind][0]}${t.total ? `, ${t.done} of ${t.total}` : ""}`;
    if (step.textContent !== text) step.textContent = text;
    bar.hidden = !t.total; // without a total, the time shows that the work goes on
    if (t.total) {
      bar.max = t.total;
      bar.value = t.done;
    }
  }
}

function panel() {
  const { tab } = app.route;
  if (!app.view.job.details && tab !== "details" && tab !== "overview") {
    return [h("h1", { tabindex: "-1" }, PARTS[tab][0]), h("section", { class: "card empty" }, icon(PARTS[tab][1]), h("h2", null, "This needs the details of the job"),
      h("p", null, "The company, role and requirements are read from the job description first."),
      h("a", { class: "button main", id: "to-details", href: `#/jobs/${app.view.job.id}/details` }, "Open the details"))];
  }
  return TABS[tab]();
}

const PIECES = {
  work: [work, (v) => [v.questions.length]],
  panel: [panel, (v) => {
    const common = [v.job, app.state?.resume];
    return { details: [common, v.questions.length > 0, Boolean(v.match)], questions: [common, v.questions, v.attempts.length, Boolean(v.research)], practice: [common, v.questions, v.attempts],
      company: [common, v.research], resume: [common, v.match] }[app.route.tab] ?? [common, v.questions, v.attempts.length, v.research, v.match];
  }],
};

function signature(name) {
  // Work that belongs to another part doesn't change the panel.
  const all = name !== "panel" || ["overview", "details", "export"].includes(app.route.tab);
  const tasks = app.view.tasks.filter((t) => all || TASK_PART[t.kind] === app.route.tab);
  return JSON.stringify([app.route, tasks.map((t) => [t.id, t.state]), PIECES[name][1](app.view)]);
}

// Painting

/** Where the focus goes when its element is gone: to the message or heading of the same part of the page. */
function nearest(part) {
  return part?.querySelector(".step, h1") ?? main.querySelector("h1");
}

/** Runs `work` and then puts the focus, the cursor and the scroll position back. */
function keepPlace(work) {
  const active = document.activeElement;
  const inside = shell.contains(active) && active !== main;
  const { id, scrollTop } = active;
  const part = active.closest("[data-part]");
  const [from, to] = inside && "selectionStart" in active ? [active.selectionStart, active.selectionEnd] : [];
  const y = window.scrollY;
  const lists = ["list", "original"].map((name) => [name, document.getElementById(name)?.scrollTop ?? 0]);
  work();
  for (const [name, top] of lists) if (top && document.getElementById(name)) document.getElementById(name).scrollTop = top;
  if (inside && !shell.contains(active)) {
    const now = id && document.getElementById(id);
    (now || nearest(part))?.focus({ preventScroll: true });
    if (now) {
      if (typeof from === "number") now.setSelectionRange(from, to);
      if (scrollTop) now.scrollTop = scrollTop;
    }
  }
  window.scrollTo({ top: y, behavior: "instant" });
}

function nodes(content) {
  return h("div", null, content).childNodes;
}

function paintJob(all) {
  let box = main.querySelector(".page[data-job]");
  if (box?.dataset.job !== app.view.job.id) {
    box = h("div", { class: "page", "data-job": app.view.job.id }, h("div", { class: "works", "data-part": "work" }), h("div", { class: "panel", "data-part": "panel" }));
    main.replaceChildren(box);
  }
  for (const [name, [build]] of Object.entries(PIECES)) {
    const part = box.querySelector(`[data-part=${name}]`);
    const now = signature(name);
    if (!all && part.signature === now) continue;
    part.signature = now;
    part.replaceChildren(...nodes(build()));
  }
  showSteps();
}

const simple = { jobs: jobsPage, add: addPage, settings: settingsPage };
let failure = ""; // why the present page has no data

function ready() {
  const { page, id } = app.route;
  if (!app.state) return false;
  if (page === "job") return app.view?.job.id === id;
  return page !== "jobs" || app.jobs !== null;
}

function paint(all = true) {
  keepPlace(() => {
    paintSide();
    if (ready()) {
      if (app.route.page === "job") paintJob(all);
      else main.replaceChildren(simple[app.route.page]());
    } else {
      main.replaceChildren(h("div", { class: "page" }, failure
        ? [h("h1", { tabindex: "-1" }, "This page can't be shown"), h("p", { role: "alert" }, failure), h("p", null, h("a", { href: "#/" }, "All jobs"))]
        : h("p", { class: "soft", role: "status" }, "Loading")));
    }
  });
  const { page, tab } = app.route;
  const place = page === "job" ? ready() && `${PARTS[tab][0]}: ${app.view.title}` : APP_LINKS[page][1];
  document.title = place ? `${place} | JD Agent` : "JD Agent";
}

app.refresh = () => { paint(); schedule(); };

app.setView = (view) => {
  if (app.route.page !== "job" || app.route.id !== view.job.id) return;
  const before = new Map(app.view?.job.id === view.job.id ? app.view.tasks.map((t) => [t.id, t.state]) : []);
  for (const t of view.tasks) {
    if (before.get(t.id) !== "running" || t.state === "running") continue;
    announce(t.state === "done" ? TASKS[t.kind][1] : `${TASKS[t.kind][0]}: ${t.message}`);
  }
  app.view = view;
  paint(false);
  schedule();
};

// Polling: only while something runs and the page is visible

let timer;

function schedule() {
  clearTimeout(timer);
  const { page } = app.route;
  const works = page === "job" ? ready() && app.view.tasks.some((t) => t.state === "running") : page === "jobs" && app.jobs?.some((j) => j.running.length);
  if (works && !document.hidden) timer = setTimeout(poll, POLL_MS, false);
}

/** The list, with the whole of each job for its figures. Only jobs that changed or work are read again, unless `all` is set. */
async function getJobs(all) {
  const rows = await get("/api/jobs");
  const before = new Map((all ? [] : app.jobs ?? []).map((job) => [job.id, job]));
  const views = await Promise.all(rows.map((row) => {
    const { view, ...old } = before.get(row.id) ?? {};
    if (view && !row.running.length && JSON.stringify(old) === JSON.stringify(row)) return view;
    return get(`/api/jobs/${row.id}`).catch((error) => {
      if (error.status === 404) return null; // deleted meanwhile
      throw error;
    });
  }));
  return rows.map((row, n) => ({ ...row, view: views[n] })).filter((job) => job.view);
}

async function poll(all = false) {
  const [asked, count] = [app.route, changeCount()];
  try {
    const data = await (asked.page === "job" ? get(`/api/jobs/${asked.id}`) : getJobs(all));
    const current = asked.page === app.route.page && asked.id === app.route.id && count === changeCount();
    if (current && asked.page === "job") app.setView(data);
    else if (current && JSON.stringify(data) !== JSON.stringify(app.jobs)) {
      app.jobs = data;
      paint();
    }
  } catch (error) {
    if (!(error instanceof ApiError)) throw error;
    if (error.status === 404) return load(); // deleted in another window
    if (error.status === 0) return; // the message about the closed app has a button to go on
  }
  schedule();
}

document.addEventListener("visibilitychange", () => {
  if (document.hidden) clearTimeout(timer);
  else if (!document.getElementById("offline").hidden) load();
  else app.catchUp();
});

// The data may have changed in another tab or in the terminal.
app.catchUp = async () => {
  clearTimeout(timer);
  const route = app.route;
  try {
    const state = await get("/api/state");
    if (route === app.route && JSON.stringify(state) !== JSON.stringify(app.state)) {
      app.state = state;
      paint(false);
    }
  } catch (error) {
    if (error instanceof ApiError) return;
    throw error;
  }
  if (route === app.route && (route.page === "job" || route.page === "jobs")) await poll(true);
};

setInterval(() => {
  if (document.hidden) return;
  for (const time of document.querySelectorAll("[data-since]")) time.textContent = elapsedText(Number(time.dataset.since));
}, 1000);

// The app was closed

app.offline = (yes) => {
  const box = document.getElementById("offline");
  if (box.hidden !== yes) return;
  box.hidden = !yes;
  box.replaceChildren(...(yes ? [
    h("p", null, "JD Agent isn't running. Start it in the terminal with ", h("code", null, "jd-agent start"), ". What you typed on this page is kept."),
    h("button", { type: "button", class: "button", id: "retry-app", onclick: load }, "Try again"),
  ] : []));
};

function closeNotice() {
  const box = document.getElementById("notice");
  box.hidden = true;
  box.replaceChildren();
}

app.notify = (text, href, label) => {
  const box = document.getElementById("notice");
  box.hidden = false;
  box.replaceChildren(h("p", null, text), h("a", { class: "button", id: "notice-link", href }, label),
    h("button", { type: "button", class: "button quiet", id: "notice-close", onclick: () => { closeNotice(); main.focus({ preventScroll: true }); } }, "Close"));
};

// Moving between pages

/** Loads what the page needs. What is already there stays on the page meanwhile. */
async function load() {
  const route = app.route;
  failure = "";
  try {
    const [state, data] = await Promise.all([get("/api/state"),
      route.page === "job" ? get(`/api/jobs/${route.id}`) : route.page === "jobs" ? getJobs(true) : null]);
    if (route !== app.route) return;
    app.state = state;
    if (route.page === "job") app.view = data;
    if (route.page === "jobs") app.jobs = data;
  } catch (error) {
    if (route !== app.route) return;
    if (!(error instanceof ApiError)) throw error;
    failure = error.message;
    if (error.status === 404) app.view = null;
  }
  paint();
  schedule();
}

const places = session.get("places", {});
let shownHash = null;
let clicked = false;

document.addEventListener("click", (e) => { clicked = Boolean(e.target.closest?.("a")); }, true);
document.addEventListener("scrollend", () => { if (shownHash === location.hash) places[shownHash] = window.scrollY; });
window.addEventListener("pagehide", () => { places[shownHash] = window.scrollY; session.set("places", places); });
document.getElementById("skip").addEventListener("click", (e) => { e.preventDefault(); clicked = false; main.focus(); });
for (const name of ["dragover", "drop"]) document.addEventListener(name, (e) => e.preventDefault()); // a missed drop must not leave the page
history.scrollRestoration = "manual";
app.goTo = (hash) => { clicked = true; location.hash = hash; };

const WIDE = window.matchMedia("(min-width: 75rem)"); // the list and the question are side by side, as in style.css

/** Another question of the list. On a wide window the list stays where it is. */
function showQuestion(before) {
  const { question } = app.route;
  const heading = document.getElementById("reader-title");
  const reader = document.getElementById("reader");
  if (WIDE.matches) {
    if (reader?.getBoundingClientRect().top < 0) reader.scrollIntoView({ block: "start", behavior: "instant" });
    const list = document.getElementById("list");
    const place = list.querySelector("[aria-current]")?.getBoundingClientRect();
    const box = list.getBoundingClientRect();
    if (place && (place.top < box.top + 40 || place.bottom > box.bottom)) list.scrollTop += place.top - box.top - box.height / 2;
    return;
  }
  window.scrollTo({ top: question ? 0 : places[shownHash] ?? 0, behavior: "instant" });
  (question ? heading : document.getElementById(`item-${before}`))?.focus({ preventScroll: true });
}

async function go() {
  const before = app.route;
  const first = shownHash === null;
  const back = !first && !clicked;
  clicked = false;
  if (!first) places[shownHash] = window.scrollY;
  shownHash = location.hash;
  app.route = parse(location.hash);
  clearErrors();
  if (document.getElementById("notice-link")?.getAttribute("href") === shownHash) closeNotice();
  const { page, id, tab } = app.route;
  const sameJob = page === "job" && before.page === "job" && before.id === id && ready();
  if (sameJob) {
    paint();
    schedule();
  } else {
    clearTimeout(timer);
    paint();
    await load();
    if (shownHash !== location.hash) return;
  }
  document.querySelector("#job-nav [aria-current]")?.scrollIntoView({ block: "nearest", inline: "center", behavior: "instant" });
  if (sameJob && tab === "questions" && before.tab === tab) return showQuestion(before.question);
  window.scrollTo({ top: first || back ? places[shownHash] ?? 0 : 0, behavior: "instant" });
  // After a click in the navigation the focus stays there. Otherwise it goes to the heading of the new screen.
  if (!first && !document.activeElement?.closest("nav")) main.querySelector("h1")?.focus({ preventScroll: true });
}

window.addEventListener("hashchange", go);
go();
