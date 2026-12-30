// The list of jobs.
import { act, app, button, change, confirmDialog, errorNote, fold, markIcon, MARKS, session } from "./app.js";
import { day, daysLeft, h, plural } from "./dom.js";
import { icon } from "./icons.js";
import { inline } from "./markdown.js";
import { bar, countdown, figures, nextStep, PARTS, parts, stateIcon, tally } from "./progress.js";
import { claudeWarning } from "./settings.js";
import { WAYS } from "./add.js";

const CLOSED = "Closed";

/** Next interview first, then the ones without a result, then jobs without a date. */
function groups(jobs) {
  const days = (job) => daysLeft(job.interview_date);
  const dated = jobs.filter((job) => job.interview_date);
  const closed = (job) => job.view.job.closed;
  return [
    ["Interview date set", dated.filter((job) => days(job) >= 0).sort((a, b) => days(a) - days(b))],
    ["How did it go?", dated.filter((job) => days(job) < 0).sort((a, b) => days(b) - days(a))],
    ["No interview date", jobs.filter((job) => !job.interview_date && !closed(job))],
    [CLOSED, jobs.filter(closed)],
  ].filter(([, list]) => list.length);
}

async function remove(job) {
  const yes = await confirmDialog({
    title: `Delete “${job.title}”?`,
    text: `This deletes the job description, its details, ${job.view.questions.length ? `${plural(job.view.questions.length, "question")} with marks and practice answers, ` : ""}`
      + "the company search and the resume comparison. It can't be undone on this page. The daily backups keep a copy for a few days.",
    yes: "Delete the job",
  });
  if (!yes) return;
  await act(`delete-${job.id}`, async () => {
    await change("DELETE", `/api/jobs/${job.id}`);
    session.forget(job.id);
    app.jobs = app.jobs.filter((other) => other.id !== job.id);
  });
}

function card(job) {
  const { view } = job;
  const { questions, tasks } = view;
  const states = parts(view);
  const step = nextStep(view);
  const counts = tally(questions);
  const works = tasks.filter((t) => t.state === "running");
  return h("li", { class: "card job" },
    h("div", { class: "job-head" }, countdown(view.job),
      h("div", { class: "grow" },
        h("h3", null, h("a", { id: `job-${job.id}`, href: `#/jobs/${job.id}` }, job.role || job.title)),
        h("p", { class: "soft" }, [job.role && job.company, job.location, `added ${day(job.created_at)}`].filter(Boolean).join(" · ")),
        works.length ? works.map((t) => h("p", { class: "working label" }, icon("running"), `${t.message}${t.total ? `, ${t.done} of ${t.total}` : ""}`))
          : h("p", { class: "job-next" }, h("span", { class: "soft" }, "Next step: "), step.title)),
      h("div", { class: "row" }, h("a", { class: "button", id: `next-${job.id}`, href: `#/jobs/${job.id}`, "aria-label": `Open ${job.title}` }, "Open", icon("next")),
        button(icon("trash"), { id: `delete-${job.id}`, kind: "quiet icon-only", wait: "Deleting", "aria-label": `Delete ${job.title}`, title: "Delete this job", does: () => remove(job) }))),
    errorNote(`delete-${job.id}`),
    h("ul", { class: "plain steps" }, ["details", "company", "questions", "resume", "practice"].map((part) => {
      const { state, brief } = states[part];
      return h("li", null, h("a", { id: `${part}-${job.id}`, href: `#/jobs/${job.id}/${part}` }, h("span", { class: "label" }, stateIcon(state), PARTS[part][0]), h("span", { class: "soft" }, brief)));
    })),
    counts.answered > 0 && h("div", { class: "job-marks" }, bar(counts), figures(counts)));
}

const HELP = { paste: "Copy it from any website", file: "PDF, Word, text or saved email", gmail: "Pick one of your job emails" };

const ways = () => h("ul", { class: "plain ways" }, Object.entries(WAYS).map(([way, [name, sign]]) =>
  h("li", null, h("a", { id: `add-${way}`, href: `#/add/${way}` }, icon(sign), h("span", null, h("strong", null, name), h("span", { class: "soft" }, HELP[way])), icon("next", "end")))));

/** The weakest questions of all jobs that still have their interview ahead. */
function weakest(jobs) {
  const order = { no: 0, partly: 1 };
  const list = groups(jobs).filter(([name]) => name !== CLOSED).flatMap(([, group]) => group)
    .flatMap((job) => job.view.questions.filter((q) => q.mark in order).map((q) => ({ q, job }))).sort((a, b) => order[a.q.mark] - order[b.q.mark]);
  return list.length > 0 && h("section", { class: "card" }, h("h2", null, "Weak questions", h("span", { class: "tally" }, list.length)),
    h("ul", { class: "plain lines" }, list.slice(0, 5).map(({ q, job }) => h("li", { class: "result-row" }, markIcon(q.mark), h("span", { class: "unseen" }, MARKS[q.mark]),
      h("a", { id: `weak-${q.id}`, href: `#/jobs/${job.id}/practice/${q.id}` }, h("span", { class: "clamp" }, inline(q.question))), h("span", { class: "soft" }, job.company || job.title)))));
}

const DOES = [
  ["details", "Reads the job", "Company, role, location, salary and requirements, each with the words it came from."],
  ["company", "Searches the company", "How it interviews, what candidates were asked and recent news, with links."],
  ["questions", "Writes questions", "10 to 50 for the rounds you choose, with answers. Code in the answers is run and labelled."],
  ["practice", "Marks your answers", "You type an answer. Claude scores it and says what is missing or wrong."],
  ["resume", "Compares your resume", "Which requirements it shows and which it misses, with a likely question."],
  ["export", "Exports everything", "One guide as Markdown or PDF."],
];

function noJobs() {
  return h("div", { class: "page" },
    h("div", { class: "intro" },
      h("div", { class: "stack" }, h("h1", { tabindex: "-1" }, "Prepare for an interview from its job description"),
        h("p", { class: "lead" }, "Add a job description to begin. Everything is saved on this computer. The text is sent to Claude, which reads it and writes the questions."), claudeWarning()),
      h("section", { class: "card" }, h("h2", null, "Add your first job"), ways())),
    h("section", { class: "stack" }, h("h2", null, "What JD Agent does with it"),
      h("ol", { class: "plain does" }, DOES.map(([part, name, text]) => h("li", { class: "card" }, icon(PARTS[part][1]), h("h3", null, name), h("p", { class: "soft" }, text))))));
}

export function jobsPage() {
  const { jobs } = app;
  if (!jobs.length) return noJobs();
  const list = groups(jobs);
  return h("div", { class: "page" },
    h("div", { class: "head" }, h("h1", { tabindex: "-1" }, "Jobs", h("span", { class: "tally" }, jobs.length)),
      h("a", { class: "button main", id: "add", href: "#/add" }, icon("add"), "Add a job")),
    claudeWarning(),
    h("div", { class: "columns wide-first" },
      h("div", { class: "stack" }, list.map(([name, group]) => name === CLOSED ? fold("closed-jobs", `${CLOSED} (${group.length})`, h("ul", { class: "plain stack" }, group.map(card))) : h("section", { class: "stack" }, h("h2", { class: "caption" }, `${name} (${group.length})`), h("ul", { class: "plain stack" }, group.map(card))))),
      h("div", { class: "stack" }, weakest(jobs), h("section", { class: "card" }, h("h2", null, "Add another job"), ways()),
        h("p", { class: "soft" }, "Jobs are saved on this computer. The texts are sent to Claude, which reads them and writes the questions."))));
}
