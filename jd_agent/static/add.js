// The page that adds a job.
import { act, app, busy, button, change, errorNote, get, session, setError } from "./app.js";
import { day, h } from "./dom.js";
import { filePicker } from "./files.js";
import { icon } from "./icons.js";
import { claudeWarning, gmailSteps } from "./settings.js";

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
  into = "";
  const link = `#/jobs/${view.job.id}`;
  if (app.route === from) app.goTo(link);
  else {
    app.notify(`“${view.title}” was added.`, link, "Open it");
    app.catchUp();
  }
}

/** The job that a text is added to. Empty for a new job. */
let into = "";
const target = () => (into && app.jobs?.some((job) => job.id === into) ? `?into=${into}` : "");

function about() {
  const jobs = (app.jobs ?? []).filter((job) => !job.view.job.closed);
  return jobs.length > 0 && h("div", null, h("label", { for: "add-into" }, "This text is about"),
    h("select", { id: "add-into", value: target() && into, onchange: (e) => { into = e.target.value; app.refresh(); } },
      h("option", { value: "" }, "A new job"), jobs.map((job) => h("option", { value: job.id }, job.title))),
    target() && h("p", { class: "soft" }, "It is kept with that job, and Claude looks for an interview date in it."));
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
          const view = await change("POST", `/api/jobs/text${target()}`, sent);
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
  return h("div", { class: "stack" }, mail.list.length >= 40 && h("p", { class: "soft" }, "Only the newest 40 emails are listed."), h("ul", { class: "plain lines" }, shown.map((m) => h("li", { class: "mail" },
    h("div", { class: "grow" }, h("h3", null, m.subject || "No subject"), h("p", { class: "soft" }, `${m.sender}, ${day(m.date)}`),
      h("p", { class: "snippet" }, m.snippet), errorNote(`mail-${m.id}`)),
    button("Add", {
      id: `mail-${m.id}`, action: "mail-add", wait: "Adding", "aria-label": `Add ${m.subject}`,
      does: () => act("mail-add", async () => {
        try {
          await addJob(() => change("POST", `/api/jobs/gmail${target()}`, { id: m.id }));
        } catch (error) {
          setError(`mail-${m.id}`, error.message);
        }
      }),
    })))));
}

function fromGmail() {
  if (app.state.gmail.connected === false) return gmailSteps();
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
    busy("mail") && h("p", { role: "status" }, "Reading the list from Gmail. This can take 10 seconds."),
    errorNote("mail"), list);
}

export const WAYS = { paste: ["Paste text", "paste"], file: ["Choose a file", "file"], gmail: ["From Gmail", "mail"] };

const AFTER = [
  "Claude reads the company, role, location, work mode, experience, salary and requirements. This usually takes less than a minute.",
  "You check them. Each one shows the words it came from, and you can correct it.",
  "You then search the company, write questions, compare your resume and practise.",
];

export function addPage() {
  const way = WAYS[app.route.way] ? app.route.way : "paste";
  return h("div", { class: "page" },
    h("h1", { tabindex: "-1" }, "Add a job"),
    claudeWarning(),
    h("div", { class: "columns wide-first" },
      h("section", { class: "card", "aria-label": "Job description" },
        h("nav", { class: "segments", "aria-label": "Where the job description is" }, Object.entries(WAYS).map(([key, [name, sign]]) =>
          h("a", { id: `way-${key}`, href: `#/add/${key}`, "aria-current": key === way ? "page" : null }, icon(sign), name))),
        about(),
        way === "paste" && paste(),
        way === "file" && filePicker({
          id: "add-file", label: "PDF, Word (.docx), text or email (.eml) file", types: ".pdf,.docx,.txt,.md,.eml",
          send: (body) => addJob(() => change("POST", `/api/jobs/file${target()}`, body)),
        }),
        way === "gmail" && fromGmail()),
      h("section", { class: "card" }, h("h2", null, "What happens next"), h("ol", { class: "numbered" }, AFTER.map((text) => h("li", null, text))),
        h("p", { class: "soft" }, "The job is saved on this computer. Its text is sent to Claude to read it."))));
}
