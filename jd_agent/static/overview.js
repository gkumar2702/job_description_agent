// The first screen of a job: what is known, what is done, what is weak and what to do next.
import { app, button, busy, errorNote, jobLink, markIcon, MARKS, roundName, running, setOpen } from "./app.js";
import { searchCompany } from "./company.js";
import { original, readDetails } from "./details.js";
import { h, plural } from "./dom.js";
import { icon } from "./icons.js";
import { interviewsCard, messagesCard, nextInterview, resultButtons, sameJob } from "./interviews.js";
import { inline } from "./markdown.js";
import { startPractice, unfinished } from "./practice.js";
import { bar, countdown, figures, inOrder, NEEDS, nextStep, PARTS, parts, stateIcon, tally } from "./progress.js";
import { setFilter } from "./questions.js";
import { compareResume, statusLabel } from "./resume.js";

const RUN = {
  details: ["read-again", readDetails], research: ["research", searchCompany], resume: ["compare", compareResume],
  practice: ["start", () => startPractice()], weak: ["start", () => startPractice({ which: "weak" })], new: ["start", () => startPractice({ which: "new" })],
  todo: ["start", (step) => startPractice({ which: "todo", round: step.round })],
};
const LABELS = { details: "Read the details", research: "Search the company", resume: "Compare now", practice: "Start practice", weak: "Start", new: "Start", todo: "Start" };

function next() {
  const step = nextStep(app.view);
  const open = step.part === "practice" && unfinished();
  if (step.result) {
    return h("section", { class: "card next", "aria-labelledby": "next-title" },
      h("div", { class: "grow" }, h("p", { class: "caption" }, "Next step"), h("h2", { id: "next-title" }, step.title), h("p", null, step.why)), h("div", null, resultButtons(step.result, "-next")));
  }
  const { title, why, label, part, run } = open ? { ...step, title: "Continue your practice", why: `You are at question ${open.number} of ${open.total}.` } : step;
  const [action, does] = RUN[run] ?? [];
  const working = !run && !label && running(part === "company" ? "research" : part);
  return h("section", { class: "card next", "aria-labelledby": "next-title" },
    h("div", { class: "grow" }, h("p", { class: "caption" }, working ? "In progress" : "Next step"), h("h2", { id: "next-title" }, title), h("p", null, why), action && errorNote(action)),
    open ? h("a", { class: "button main", id: "next-step", href: `${jobLink("practice")}/${open.id}` }, "Continue", icon("next"))
      : run ? button([LABELS[run], icon("next")], { id: "next-step", action, kind: "main", wait: "Starting", does: () => does(step) })
        : !working && h("a", { class: "button main", id: "next-step", href: jobLink(part) }, label ?? `Open ${PARTS[part][0].toLowerCase()}`, icon("next")));
}

function cards() {
  return h("ul", { class: "plain parts" }, Object.entries(parts(app.view)).map(([part, { state, figure }]) => {
    const [name, sign] = PARTS[part];
    return h("li", null, h("a", { class: "part", id: `part-${part}`, href: jobLink(part) },
      h("span", { class: "part-head" }, icon(sign), h("strong", null, name)),
      h("span", { class: "part-state" }, part !== "export" && stateIcon(state), h("span", { class: "soft" }, figure))));
  }));
}

function rounds() {
  const { job, questions } = app.view;
  const shown = Object.keys(app.state.rounds).filter((r) => job.details.rounds.includes(r) || questions.some((q) => q.round === r));
  if (!shown.length) return null;
  const all = tally(questions);
  const coming = nextInterview(job)?.round;
  return h("section", { class: "card" }, h("h2", null, "Readiness by interview round"),
    questions.length > 0 && figures(all),
    h("ul", { class: "plain lines" }, shown.map((r) => {
      const counts = tally(questions.filter((q) => q.round === r));
      return h("li", { class: "round-row" }, h("span", { class: "name" }, roundName(r), r === coming && h("span", { class: "tag strong" }, "Next")),
        counts.all ? [bar(counts), h("span", { class: "soft figure" }, `${counts.yes} of ${counts.all} known`),
          button("Practise", { id: `round-${r}`, action: "start", kind: "small", "aria-label": `Practise ${roundName(r)}`, does: () => startPractice({ round: r }) })]
          : [h("span", { class: "soft grow" }, "Suggested for this job, no questions yet"),
            h("a", { class: "button small", id: `round-${r}`, href: jobLink("questions"), onclick: () => setOpen(`write-${job.id}`, true), "aria-label": `Write questions for ${roundName(r)}` }, "Write")]);
    })));
}

/** Questions and resume side by side for every requirement. */
function requirements() {
  const { job, questions, match } = app.view;
  const list = job.details.requirements;
  const status = new Map(match?.matches.map((m) => [m.requirement_id, m.status]));
  const without = list.filter((r) => !questions.some((q) => q.requirement_ids.includes(r.id))).length;
  const missing = list.filter((r) => status.get(r.id) === "missing").length;
  return h("section", { class: "card" },
    h("div", { class: "head" }, h("h2", null, "Requirements"), h("a", { class: "button small", id: "to-requirements", href: jobLink("details") }, "Edit")),
    !list.length ? h("p", { class: "soft" }, "No requirements were found in the text. Add them in the details, because the questions are written from them.") : [
      (questions.length > 0 || match) && h("p", { class: "soft" }, [questions.length > 0 && (without ? `${without} without a question` : "All have a question"), match && `${missing} missing from your resume`].filter(Boolean).join(", "), "."),
      h("table", { class: "coverage", role: "table" }, h("caption", { class: "unseen" }, "Questions and resume for each requirement"),
        h("thead", { role: "rowgroup" }, h("tr", { role: "row" }, ["Requirement", "Questions", "Resume"].map((t) => h("th", { scope: "col", role: "columnheader" }, t)))),
        h("tbody", { role: "rowgroup" }, list.map((r) => {
          const asked = tally(questions.filter((q) => q.requirement_ids.includes(r.id)));
          return h("tr", { role: "row" }, h("th", { scope: "row", role: "rowheader" }, r.text, h("span", { class: "soft" }, NEEDS[r.kind])),
            h("td", { role: "cell" }, asked.all ? h("div", { class: "asked" }, h("span", null, plural(asked.all, "question")), bar(asked),
              h("span", { class: "unseen" }, Object.keys(MARKS).filter((m) => asked[m]).map((m) => `${asked[m]} ${MARKS[m]}`).join(", ")))
              : h("span", { class: "soft" }, questions.length ? "No question" : "None yet")),
            h("td", { role: "cell" }, status.has(r.id) ? statusLabel(status.get(r.id)) : h("span", { class: "soft" }, "Not compared")));
        })))]);
}

function weak() {
  const { questions } = app.view;
  const order = { no: 0, partly: 1 };
  const list = inOrder(questions).filter((q) => q.mark in order).sort((a, b) => order[a.mark] - order[b.mark]);
  if (!questions.length) return null;
  return h("section", { class: "card" }, h("h2", null, "Weak questions", list.length > 0 && h("span", { class: "tally" }, list.length)),
    list.length ? h("ul", { class: "plain lines" }, list.slice(0, 5).map((q) => h("li", { class: "result-row" }, markIcon(q.mark), h("span", { class: "unseen" }, MARKS[q.mark]),
      h("a", { id: `weak-${q.id}`, href: `${jobLink("practice")}/${q.id}` }, h("span", { class: "clamp" }, inline(q.question))), h("span", { class: "soft" }, `${roundName(q.round)} · ${q.topic}`))))
      : h("p", { class: "soft" }, "None. Questions that you mark “Partly” or “Didn't know” appear here."),
    list.length > 5 && h("p", null, h("a", { id: "all-weak", href: jobLink("questions"), onclick: () => setFilter({ mark: list.some((q) => q.mark === "no") ? "no" : "partly" }) }, "See them in the questions")));
}

const FACTS = { company: "building", location: "pin", work_mode: "briefcase", experience: "calendar", salary: "file" };
const NAMES = { company: "Company", location: "Location", work_mode: "Work mode", experience: "Experience", salary: "Salary" };

export function overviewTab() {
  const { job, title } = app.view;
  const { details } = job;
  const reading = running("details") || busy("read-again");
  const heading = h("h1", { tabindex: "-1" }, details?.role.value || title);
  if (!details) {
    return [h("div", { class: "hero" }, h("div", { class: "grow" }, heading), countdown(job)), sameJob(), !reading && next(), cards(),
      h("div", { class: "columns wide-first" }, original(), h("div", { class: "stack" }, interviewsCard(), messagesCard()))];
  }
  const facts = Object.entries(FACTS).filter(([name]) => details[name].value);
  const missing = Object.keys(FACTS).filter((name) => !details[name].value);
  return [
    h("div", { class: "hero" }, h("div", { class: "grow" }, heading,
      h("ul", { class: "plain keys" }, facts.map(([name, sign]) => h("li", null, icon(sign), h("span", { class: "unseen" }, `${NAMES[name]}: `), details[name].value)),
        missing.length > 0 && h("li", { class: "soft" }, `Not stated: ${missing.map((name) => NAMES[name].toLowerCase()).join(", ")}`))), countdown(job)),
    sameJob(),
    details.warnings.length > 0 && h("div", { class: "note" }, h("p", null, h("strong", null, "Check the details. "), details.warnings.join(" "), " ", h("a", { id: "to-warnings", href: jobLink("details") }, "Open the details"))),
    next(), cards(),
    h("div", { class: "columns wide-first" }, h("div", { class: "stack" }, rounds(), requirements()), h("div", { class: "stack" }, interviewsCard(), weak(), messagesCard())),
  ];
}
