// The list of jobs and the page that adds one.
import { act, app, button, busy, change, confirmDialog, errorNote, get, MARKS, session, setError } from "./app.js";
import { day, daysLeft, daysText, h, plural } from "./dom.js";
import { filePicker } from "./files.js";
import { claudeWarning, gmailSteps } from "./settings.js";

const WORK = { details: "Reading the details", questions: "Writing questions", research: "Looking up the company", resume: "Comparing the resume" };

/** Next interview first, then jobs without a date, then past interviews. */
function byInterview(jobs) {
  const place = (job) => {
    if (!job.interview_date) return 10_000;
    const days = daysLeft(job.interview_date);
    return days >= 0 ? days : 20_000 - days;
  };
  return jobs.toSorted((a, b) => place(a) - place(b));
}

function progress(job) {
  if (!job.questions) return h("p", { class: "soft" }, "No questions yet");
  const answered = job.yes + job.partly + job.no;
  const parts = Object.keys(MARKS).filter((mark) => job[mark]);
  const bar = h("div", { class: "bar", "aria-hidden": "true" }, [...parts, "rest"].map((mark) => {
    const piece = h("span", { class: `fill-${mark}` });
    piece.style.flexGrow = mark === "rest" ? job.questions - answered : job[mark];
    return piece;
  }));
  return h("div", null, bar,
    h("p", { class: "soft" }, `${answered} of ${plural(job.questions, "question")} answered`),
    answered > 0 && h("p", { class: "counts" }, parts.map((mark) => h("span", { class: `mark-${mark}` },
      h("span", { "aria-hidden": "true" }, MARKS[mark][0]), ` ${job[mark]} `, h("span", { class: "unseen" }, MARKS[mark][1])))));
}

async function remove(job) {
  const yes = await confirmDialog({
    title: `Delete “${job.title}”?`,
    text: `This deletes the job description, its details, ${job.questions ? `${plural(job.questions, "question")} with marks and practice answers, ` : ""}`
      + "the company findings and the resume comparison. Your resume stays. This can't be undone.",
    yes: "Delete the job",
  });
  if (!yes) return;
  await act(`delete-${job.id}`, async () => {
    await change("DELETE", `/api/jobs/${job.id}`);
    session.forget(job.id);
    app.jobs = await get("/api/jobs");
  });
}

function row(job) {
  const where = [job.role && job.company, job.location].filter(Boolean).join(", ");
  return h("li", { class: "job" },
    h("div", null,
      h("h2", null, h("a", { id: `job-${job.id}`, href: `#/jobs/${job.id}/${job.questions ? "questions" : "details"}` },
        job.role || job.title)),
      where && h("p", null, where),
      job.running.length > 0 && h("p", { class: "working" }, job.running.map((kind) => WORK[kind]).join(", "))),
    h("div", { class: "when" }, job.interview_date
      ? [h("p", null, `Interview ${daysText(job.interview_date)}`), h("p", { class: "soft" }, day(job.interview_date))]
      : h("p", { class: "soft" }, "No interview date")),
    progress(job),
    h("div", { class: "end" }, button("Delete", {
      id: `delete-${job.id}`, kind: "quiet", wait: "Deleting", "aria-label": `Delete ${job.title}`, does: () => remove(job),
    }), errorNote(`delete-${job.id}`)));
}

export function jobsPage() {
  const jobs = app.jobs;
  return h("div", { class: "page" },
    h("div", { class: "head" }, h("h1", { tabindex: "-1" }, "Jobs"),
      h("a", { class: "button main", id: "add", href: "#/add" }, "Add a job")),
    claudeWarning(),
    jobs.length
      ? h("ul", { class: "jobs plain" }, byInterview(jobs).map(row))
      : h("p", { class: "prose" }, "Add a job description. You then get its details to check, interview questions with answers, practice with marking, "
        + "what is known about the company's interviews, and a comparison with your resume."),
    h("p", { class: "soft" }, "Saved on this computer. The texts are sent to Claude, which reads them and writes the questions."));
}

// Adding

/** Opens the new job, or only reports it when the user has gone to another screen meanwhile. */
async function addJob(work) {
  const from = app.route;
  let view;
  try {
    view = await work();
  } catch (error) {
    if (app.route !== from) app.notify(`The job was not added. ${error.message}`, "#/add", "Add a job");
    throw error;
  }
  const link = `#/jobs/${view.job.id}/details`;
  if (app.route === from) app.goTo(link);
  else {
    app.notify(`“${view.title}” was added.`, link, "Open it");
    app.catchUp();
  }
}

function paste() {
  const draft = session.get("draft-add", { title: "", text: "" });
  const keep = (field) => (e) => {
    draft[field] = e.target.value;
    session.set("draft-add", draft);
  };
  return h("form", {
    class: "stack",
    onsubmit: (e) => {
      e.preventDefault();
      act("add-text", async () => {
        const sent = { text: draft.text, title: draft.title };
        await addJob(async () => {
          const view = await change("POST", "/api/jobs/text", sent);
          if (session.get("draft-add")?.text === sent.text) session.remove("draft-add"); // a text begun meanwhile stays
          return view;
        });
      });
    },
  },
  h("label", { for: "add-body" }, "Job description"),
  h("textarea", { id: "add-body", rows: "14", maxlength: "200000", value: draft.text, oninput: keep("text") }),
  h("label", { for: "add-title" }, "Name for the list ", h("span", { class: "soft" }, "(optional, used until the role is known)")),
  h("input", { id: "add-title", maxlength: "300", value: draft.title, oninput: keep("title") }),
  errorNote("add-text"),
  h("div", null, h("button", { class: "button main", id: "add-text", "aria-disabled": busy("add-text") ? "true" : null },
    busy("add-text") ? "Adding" : "Add this job")));
}

const mail = { list: null, search: "", days: 30 };

function loadMail() {
  act("mail", async () => {
    let days;
    while (days !== mail.days) { // another period can be chosen while the list loads
      days = mail.days;
      mail.list = await get(`/api/gmail?days=${days}`);
    }
  });
}

function mailList() {
  const words = mail.search.toLowerCase();
  const shown = mail.list.filter((m) => `${m.subject} ${m.sender} ${m.snippet}`.toLowerCase().includes(words));
  if (!shown.length) return h("p", { role: "status" }, mail.list.length ? "No email matches this search." : `No job emails in the last ${mail.days} days.`);
  return h("ul", { class: "plain lines" }, shown.map((m) => h("li", { class: "mail" },
    h("div", null, h("h3", null, m.subject || "No subject"), h("p", { class: "soft" }, `${m.sender}, ${day(m.date)}`),
      h("p", { class: "snippet" }, m.snippet), errorNote(`mail-${m.id}`)),
    button("Add", {
      id: `mail-${m.id}`, action: "mail-add", wait: "Add", "aria-label": `Add ${m.subject}`,
      does: () => act("mail-add", async () => {
        try {
          await addJob(() => change("POST", "/api/jobs/gmail", { id: m.id }));
        } catch (error) {
          setError(`mail-${m.id}`, error.message);
        }
      }),
    }))));
}

function fromGmail() {
  if (!app.state.gmail.signed_in) return gmailSteps();
  if (!mail.list && !busy("mail") && !errorNote("mail")) queueMicrotask(loadMail);
  const list = h("div", null, mail.list && mailList());
  return h("div", { class: "stack" },
    h("div", { class: "fields" },
      h("div", null, h("label", { for: "mail-search" }, "Search these emails"),
        h("input", { type: "search", id: "mail-search", value: mail.search, oninput: (e) => {
          mail.search = e.target.value;
          if (mail.list) list.replaceChildren(mailList());
        } })),
      h("div", null, h("label", { for: "mail-days" }, "From the last"),
        h("select", { id: "mail-days", value: String(mail.days), onchange: (e) => { mail.days = Number(e.target.value); mail.list = null; loadMail(); } },
          [7, 30, 90, 365].map((n) => h("option", { value: String(n) }, n === 365 ? "year" : `${n} days`)))),
      button("Load again", { id: "mail", wait: "Loading", does: loadMail })),
    busy("mail") && h("p", { role: "status" }, "Reading the list from Gmail"),
    errorNote("mail"), list);
}

const WAYS = { paste: "Paste text", file: "Choose a file", gmail: "From Gmail" };

export function addPage() {
  const way = WAYS[app.route.way] ? app.route.way : "paste";
  return h("div", { class: "page narrow" },
    h("p", null, h("a", { href: "#/", id: "back" }, "All jobs")),
    h("h1", { tabindex: "-1" }, "Add a job"),
    claudeWarning(),
    h("p", null, "Saved on this computer. The text is sent to Claude to read it."),
    h("nav", { class: "tabs", "aria-label": "Where the job description is" }, Object.entries(WAYS).map(([key, name]) =>
      h("a", { id: `way-${key}`, href: `#/add/${key}`, "aria-current": key === way ? "page" : null }, name))),
    way === "paste" && paste(),
    way === "file" && filePicker({
      id: "add-file", label: "PDF, Word (.docx), text or email (.eml) file", types: ".pdf,.docx,.txt,.md,.eml",
      send: (body) => addJob(() => change("POST", "/api/jobs/file", body)),
    }),
    way === "gmail" && fromGmail());
}
