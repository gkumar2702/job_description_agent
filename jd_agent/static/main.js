// Routes, painting and polling.
import { act, announce, app, ApiError, button, busy, changeCount, changeJob, clearErrors, elapsed, elapsedText, errorNote, file, get, jobPath, session } from "./app.js";
import { companyTab } from "./company.js";
import { detailsTab } from "./details.js";
import { daysText, h, plural } from "./dom.js";
import { addPage, jobsPage } from "./jobs.js";
import { practiceTab } from "./practice.js";
import { clearFilter, forgetNew, newQuestions, questionsTab, WRITING_TIME } from "./questions.js";
import { resumeTab } from "./resume.js";
import { settingsPage } from "./settings.js";

const TABS = { details: ["Details", detailsTab], questions: ["Questions", questionsTab], practice: ["Practice", practiceTab], company: ["Company", companyTab], resume: ["Resume", resumeTab] };
const TASKS = {
  details: ["Reading the details", "The details are ready."], questions: ["Writing questions", "The questions are ready."],
  research: ["Looking up the company", "The company search is finished."], resume: ["Comparing the resume", "The resume comparison is ready."],
};
const TASK_TAB = { details: "details", questions: "questions", research: "company", resume: "resume" };
const POLL_MS = 1500;
const main = document.getElementById("main");

function parse(hash) {
  const [page, id, tab, question] = hash.replace(/^#\/?/, "").split("/");
  if (page === "jobs" && id) return { page: "job", id, tab: TABS[tab] ? tab : "details", question };
  if (page === "add") return { page: "add", way: id };
  return { page: page === "settings" ? "settings" : "jobs" };
}

// The page of one job has three parts. Each is painted again only when its data changed,
// so a poll doesn't touch the field someone is typing in.

function side() {
  const { job, title, questions, tasks } = app.view;
  const save = (kind) => act("export", async () => {
    const { blob, name } = await file(`${jobPath()}/export.${kind}`);
    const link = h("a", { href: URL.createObjectURL(blob), download: name });
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 10_000);
  });
  return [
    h("p", null, h("a", { href: "#/", id: "back" }, "All jobs")),
    h("h1", { tabindex: "-1" }, title),
    job.interview_date && h("p", null, `Interview ${daysText(job.interview_date)}`),
    h("nav", { class: "tabs", "aria-label": "This job" }, Object.entries(TABS).map(([tab, [name]]) => {
      const works = tasks.some((t) => t.state === "running" && TASK_TAB[t.kind] === tab);
      return h("a", { id: `tab-${tab}`, href: `#/jobs/${job.id}/${tab}`, "aria-current": app.route.tab === tab ? "page" : null }, name,
        tab === "questions" && questions.length > 0 && h("span", { class: "tally" }, ` ${questions.length}`),
        works && h("span", { class: "dot" }, h("span", { class: "unseen" }, " (working)")));
    })),
    job.details && h("div", { class: "export" }, h("p", { class: "soft", id: "export-label" }, "Export as"),
      h("div", { class: "row", role: "group", "aria-labelledby": "export-label" },
        button("Markdown", { id: "export-md", action: "export", does: () => save("md") }),
        button("PDF", { id: "export-pdf", action: "export", does: () => save("pdf") })),
      busy("export") && h("p", { class: "soft", role: "status" }, "Preparing the file"), errorNote("export")),
  ];
}

function work() {
  const hidden = session.get("hidden-tasks", []);
  return app.view.tasks.map((t) => {
    const [name] = TASKS[t.kind];
    if (t.state === "running") {
      return h("div", { class: "work" },
        h("p", { id: `step-${t.kind}`, class: "step", tabindex: "-1" }), h("progress", { id: `bar-${t.kind}`, "aria-label": name }),
        elapsed(Date.parse(t.started_at)), t.kind === "questions" && h("p", { class: "soft" }, WRITING_TIME),
        button("Cancel", { id: `cancel-${t.kind}`, wait: "Stopping", "aria-label": `Cancel: ${name}`,
          does: () => act(`cancel-${t.kind}`, () => changeJob("POST", `${jobPath()}/cancel/${t.kind}`)) }),
        errorNote(`cancel-${t.kind}`));
    }
    const hide = () => { session.set("hidden-tasks", [...hidden, t.id]); paint(); };
    const here = TASK_TAB[t.kind] === app.route.tab && !hidden.includes(t.id);
    if (t.state === "done") {
      const fresh = t.kind === "questions" ? newQuestions() : [];
      const remark = (here || fresh.length > 0) && t.message; // it stays after the new questions were looked at
      return (fresh.length > 0 || remark) && h("div", { class: "work ended" },
        fresh.length > 0 && h("p", { class: "step", tabindex: "-1" }, `${plural(fresh.length, "new question")} ${fresh.length === 1 ? "is" : "are"} ready.`),
        remark && h("p", { class: "step", tabindex: "-1", id: `remark-${t.kind}` }, remark),
        h("div", { class: "row" },
          fresh.length > 0 && button("Go to the first new one", { id: "go-new", does: () => { forgetNew(); app.showQuestion(fresh[0].id); } }),
          button("Hide", { id: `hide-${t.kind}`, kind: "quiet", "aria-label": "Hide this message", does: () => { if (fresh.length) forgetNew(); hide(); } })));
    }
    if (!here) return null;
    return h("div", { class: "work ended" },
      h("p", { class: `step ${t.state === "failed" ? "error" : ""}`, tabindex: "-1" }, t.state === "failed" ? `${name} did not work. ${t.message}` : `${name} was cancelled.`),
      button("Hide", { id: `hide-${t.kind}`, kind: "quiet", "aria-label": "Hide this message",
        does: hide }));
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
  if (tab !== "details" && !app.view.job.details) {
    return [h("h2", null, TABS[tab][0]), h("p", null, "This needs the details of the job. ", h("a", { id: "to-details", href: `#/jobs/${app.view.job.id}/details` }, "Open the details"), ".")];
  }
  return TABS[tab][1]();
}

const PARTS = {
  side: [side, (v) => [v.job.interview_date, v.title, !v.job.details, v.questions.length]],
  work: [work, (v) => [v.questions.length]],
  panel: [panel, (v) => {
    const common = [v.job, app.state?.resume];
    return { details: [common, v.questions.length > 0], questions: [common, v.questions, v.attempts.length], practice: [common, v.questions, v.attempts],
      company: [common, v.research], resume: [common, v.match] }[app.route.tab];
  }],
};

function signature(name) {
  // Work that belongs to another tab doesn't change the panel.
  const tasks = app.view.tasks.filter((t) => name !== "panel" || app.route.tab === "details" || TASK_TAB[t.kind] === app.route.tab);
  return JSON.stringify([app.route, tasks.map((t) => [t.id, t.state]), PARTS[name][1](app.view)]);
}

// Painting

/** Where the focus goes when its element is gone: to the message or heading of the same part of the page. */
function nearest(part) {
  return part?.querySelector(".step, h2") ?? main.querySelector(".panel h2") ?? main.querySelector("h1");
}

/** Runs `work` and then puts the focus, the cursor and the scroll position back. */
function keepPlace(work) {
  const active = document.activeElement;
  const inside = main.contains(active) && active !== main;
  const { id, scrollTop } = active;
  const part = active.closest("[data-part]");
  const [from, to] = inside && "selectionStart" in active ? [active.selectionStart, active.selectionEnd] : [];
  const y = window.scrollY;
  work();
  if (inside && !main.contains(active)) {
    const now = id && document.getElementById(id);
    (now || nearest(part))?.focus({ preventScroll: true });
    if (now) {
      if (typeof from === "number") now.setSelectionRange(from, to);
      now.scrollTop = scrollTop;
    }
  }
  window.scrollTo({ top: y, behavior: "instant" });
}

function nodes(content) {
  return h("div", null, content).childNodes;
}

function paintJob(all) {
  let box = main.querySelector(".one-job");
  if (box?.dataset.job !== app.view.job.id) {
    box = h("div", { class: "one-job", "data-job": app.view.job.id },
      h("div", { class: "side", "data-part": "side" }), h("div", { class: "content" }, h("div", { "data-part": "work" }), h("div", { class: "panel", "data-part": "panel" })));
    main.replaceChildren(box);
  }
  for (const [name, [build]] of Object.entries(PARTS)) {
    const part = box.querySelector(`[data-part=${name}]`);
    const now = signature(name);
    if (!all && part.signature === now) continue;
    part.signature = now;
    part.replaceChildren(...nodes(build()));
    for (const heading of part.querySelectorAll("h2")) heading.tabIndex = -1;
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
  const place = page === "job" ? ready() && `${TABS[tab][0]}: ${app.view.title}` : { add: "Add a job", settings: "Settings", jobs: "Jobs" }[page];
  document.title = place ? `${place} | JD Agent` : "JD Agent";
  for (const name of ["jobs", "settings"]) {
    const on = name === "settings" ? page === "settings" : page !== "settings";
    const link = document.getElementById(`nav-${name}`);
    if (on) link.setAttribute("aria-current", page === name ? "page" : "true");
    else link.removeAttribute("aria-current");
  }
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
  if (works && !document.hidden) timer = setTimeout(poll, POLL_MS);
}

async function poll() {
  const [asked, count] = [app.route, changeCount()];
  try {
    const data = await get(asked.page === "job" ? `/api/jobs/${asked.id}` : "/api/jobs");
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
  if (route === app.route && (route.page === "job" || route.page === "jobs")) await poll();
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

let wanted = ""; // the question to go to when the Questions tab is shown

app.showQuestion = (id) => {
  clearFilter();
  wanted = id;
  if (app.route.tab !== "questions") return app.goTo(`#/jobs/${app.view.job.id}/questions`);
  paint();
  showWanted();
};

function showWanted() {
  const question = document.getElementById(`question-${wanted}`);
  wanted = "";
  question?.focus({ preventScroll: true });
  question?.scrollIntoView({ block: "start", behavior: "instant" });
}

/** Loads what the page needs. What is already there stays on the page meanwhile. */
async function load() {
  const route = app.route;
  failure = "";
  try {
    const [state, data] = await Promise.all([get("/api/state"),
      route.page === "job" ? get(`/api/jobs/${route.id}`) : route.page === "jobs" ? get("/api/jobs") : null]);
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

async function go() {
  const before = app.route;
  const first = shownHash === null;
  const back = !first && !clicked;
  clicked = false;
  shownHash = location.hash;
  app.route = parse(location.hash);
  clearErrors();
  if (document.getElementById("notice-link")?.getAttribute("href") === shownHash) closeNotice();
  const { page, id, tab, question } = app.route;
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
  const changedTab = sameJob && before.tab !== tab;
  window.scrollTo({ top: first || back || changedTab ? places[shownHash] ?? 0 : 0, behavior: "instant" });
  if (first) return;
  if (wanted) return showWanted();
  const target = sameJob ? (question ? "#practice-title" : ".panel h2") : "h1";
  const heading = main.querySelector(target);
  if (!changedTab || back) heading?.focus({ preventScroll: true });
  if (question && !back) heading?.scrollIntoView({ block: "start", behavior: "instant" }); // on a phone the job's name is above it
}

window.addEventListener("hashchange", go);
go();
