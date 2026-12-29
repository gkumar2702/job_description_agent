// The facts, requirements and original text of a job.
import { act, app, busy, button, changeJob, clearError, confirmDialog, errorNote, get, jobPath, running, session } from "./app.js";
import { day, daysText, h } from "./dom.js";
import { icon } from "./icons.js";
import { NEEDS } from "./progress.js";

const FACTS = { company: "Company", role: "Role", location: "Location", work_mode: "Work mode", experience: "Experience", salary: "Salary" };

const focusOn = (id) => () => document.getElementById(id)?.focus();

/** One line with a value, and a form in its place while it is edited. */
function line({ name, label, value, shown, type = "text", save }) {
  const key = `draft-${name}-${app.view.job.id}`;
  const draft = session.get(key);
  const action = `save-${name}`;
  const stop = () => {
    session.remove(key);
    clearError(action);
    app.refresh();
    focusOn(`edit-${name}`)();
  };
  if (draft === null) {
    return h("div", { class: "fact" }, h("dt", null, label), h("dd", null, shown),
      h("dd", { class: "end" }, button(value ? "Edit" : "Add", {
        id: `edit-${name}`, kind: "quiet", "aria-label": `${value ? "Edit" : "Add"} ${label.toLowerCase()}`,
        does: () => { session.set(key, value); app.refresh(); focusOn(`field-${name}`)(); },
      })));
  }
  return h("div", { class: "fact editing" }, h("dt", null, h("label", { for: `field-${name}` }, label)),
    h("dd", null, h("form", {
      class: "row",
      onkeydown: (e) => { if (e.key === "Escape") stop(); },
      onsubmit: (e) => {
        e.preventDefault();
        act(action, async () => {
          await save(session.get(key, "").trim());
          session.remove(key);
          return focusOn(`edit-${name}`);
        });
      },
    },
    h("input", { type, id: `field-${name}`, maxlength: type === "text" ? "300" : null, value: draft, oninput: (e) => session.set(key, e.target.value) }),
    h("button", { class: "button main", id: action, "aria-disabled": busy(action) ? "true" : null }, busy(action) ? "Saving" : "Save"),
    button("Cancel", { id: `stop-${name}`, does: stop })), errorNote(action)));
}

function fact(name, label) {
  const { value, quote, by } = app.view.job.details[name];
  return line({
    name, label, value,
    shown: [
      h("p", { class: value ? "value" : "soft" }, value || "Not stated"),
      by === "you" && h("p", { class: "soft" }, "Entered by you"),
      by !== "you" && quote && h("p", { class: "from" }, h("span", { class: "unseen" }, "From the text: "), h("q", null, quote)),
    ],
    save: (text) => changeJob("PATCH", jobPath(), { facts: { [name]: text } }),
  });
}

export function interview() {
  const date = app.view.job.interview_date;
  return line({
    name: "interview", label: "Interview date", value: date ?? "", type: "date",
    shown: date ? h("p", { class: "value" }, `${day(date)}, ${daysText(date)}`) : h("p", { class: "soft" }, "Not set"),
    save: (text) => changeJob("PATCH", jobPath(), { interview_date: text || null }),
  });
}

// Requirements are saved as one list, so they are also edited as one.

function requirements() {
  const { job, match } = app.view;
  const key = `draft-requirements-${job.id}`;
  const saved = session.get(key);
  const list = job.details.requirements;
  if (!saved) {
    return h("section", { class: "card" },
      h("div", { class: "head" }, h("h2", null, "Requirements", list.length > 0 && h("span", { class: "tally" }, list.length)), button([icon("pencil"), "Edit requirements"], {
        id: "edit-requirements",
        does: () => {
          session.set(key, { version: job.requirements_version, list: list.map(({ id, text, kind }) => ({ id, text, kind })) });
          app.refresh();
          focusOn("req-0")();
        },
      })),
      !list.length && h("p", { class: "soft" }, "No requirements were found in the text."),
      Object.entries(NEEDS).map(([kind, name]) => {
        const group = list.filter((r) => r.kind === kind);
        return group.length > 0 && [h("h3", { class: "caption" }, name), h("ul", { class: "plain lines" }, group.map((r) => h("li", null, h("p", null, r.text),
          r.quote ? h("p", { class: "from" }, h("span", { class: "unseen" }, "From the text: "), h("q", null, r.quote))
            : h("p", { class: "soft" }, "Entered by you"))))];
      }));
  }
  const { version, list: draft } = saved;
  const store = () => session.set(key, saved);
  const keep = (change) => (e) => { change(e); store(); };
  const stop = () => { session.remove(key); clearError("save-requirements"); };
  return h("section", { class: "card" }, h("h2", null, "Requirements"),
    h("form", {
      class: "stack",
      onsubmit: (e) => {
        e.preventDefault();
        act("save-requirements", async () => {
          try {
            await changeJob("PATCH", jobPath(), { requirements: draft.filter((r) => r.text.trim()), requirements_version: version });
          } catch (error) {
            if (error.status === 409) app.setView(await get(jobPath())); // to show what changed meanwhile
            throw error;
          }
          stop();
          return focusOn("edit-requirements");
        });
      },
    },
    version !== job.requirements_version && h("p", { class: "note" },
      "The requirements were changed in another tab after you began. Copy what you want to keep, then choose Cancel and edit them again."),
    h("p", { class: "soft" }, "Empty lines are left out.", match && " A change deletes the comparison with your resume."),
    h("ol", { class: "plain lines" }, draft.map((r, n) => h("li", { class: "requirement" },
      h("textarea", { id: `req-${n}`, rows: "2", maxlength: "500", "aria-label": `Requirement ${n + 1}`, value: r.text, oninput: keep((e) => { r.text = e.target.value; }) }),
      h("select", { id: `req-kind-${n}`, "aria-label": `Kind of requirement ${n + 1}`, value: r.kind, onchange: keep((e) => { r.kind = e.target.value; }) },
        Object.entries(NEEDS).map(([kind, name]) => h("option", { value: kind }, name))),
      button(icon("trash"), {
        id: `req-remove-${n}`, kind: "quiet icon-only", "aria-label": `Remove requirement ${n + 1}`,
        does: () => { draft.splice(n, 1); store(); app.refresh(); focusOn(draft.length ? `req-${Math.max(0, n - 1)}` : "req-add")(); },
      })))),
    h("div", null, button([icon("add"), "Add a requirement"], {
      id: "req-add", off: draft.length >= 60,
      does: () => { draft.push({ id: "", text: "", kind: "must" }); store(); app.refresh(); focusOn(`req-${draft.length - 1}`)(); },
    })),
    errorNote("save-requirements"),
    h("div", { class: "row" },
      h("button", { class: "button main", id: "save-requirements", "aria-disabled": busy("save-requirements") ? "true" : null }, busy("save-requirements") ? "Saving" : "Save requirements"),
      button("Cancel", { id: "stop-requirements", does: () => { stop(); app.refresh(); focusOn("edit-requirements")(); } }))));
}

/** The text with the quoted words marked. Line breaks and spaces may differ from the quote. */
function marked(text, quotes) {
  const ranges = [];
  for (const quote of quotes) {
    const words = quote.trim().split(/\s+/).filter(Boolean).map((w) => w.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
    const found = words.length && new RegExp(words.join("\\s+"), "iu").exec(text);
    if (found) ranges.push([found.index, found.index + found[0].length]);
  }
  ranges.sort((a, b) => a[0] - b[0]);
  const nodes = [];
  let at = 0;
  for (const [start, end] of ranges) {
    if (end <= at) continue;
    nodes.push(text.slice(at, Math.max(at, start)), h("mark", null, text.slice(Math.max(at, start), end)));
    at = end;
  }
  return [...nodes, text.slice(at)];
}

const allQuotes = (details) => [...Object.keys(FACTS).map((name) => details[name]), ...details.requirements].map((d) => d.quote).filter(Boolean);

export function original() {
  const { source, details } = app.view.job;
  const quotes = details ? allQuotes(details) : [];
  const from = [source.title, source.sender].filter(Boolean).join(", ");
  return h("section", { class: "card source-text" }, h("h2", null, "Job description"),
    from && h("p", { class: "soft" }, from),
    quotes.length > 0 && h("p", { class: "soft" }, h("mark", null, "Yellow"), ": words that a detail or requirement came from."),
    h("div", { class: "original", id: "original", tabindex: "0", role: "group", "aria-label": "Text of the job description" }, marked(source.text, quotes)));
}

export async function readDetails() {
  const id = app.view.job.id;
  if (app.view.job.details) {
    const yes = await confirmDialog({
      title: "Read the details again?",
      text: "This replaces the requirements, also the ones you changed, and deletes the comparison with your resume. The facts you entered stay.",
      yes: "Read again",
    });
    if (!yes) return;
  }
  session.remove(`draft-requirements-${id}`);
  act("read-again", () => changeJob("POST", `/api/jobs/${id}/details`));
}

export function detailsTab() {
  const { job, questions, tasks } = app.view;
  const idle = !tasks.some((t) => t.state === "running");
  const again = (label, kind) => [button(label, { id: "read-again", kind, wait: "Starting", does: readDetails }), errorNote("read-again")];
  if (!job.details) {
    return [h("h1", { tabindex: "-1" }, "Details"),
      h("div", { class: "columns" },
        h("div", { class: "stack" },
          h("section", { class: "card" }, running("details") ? h("p", null, "Claude is reading the job description. The details appear here.")
            : [h("h2", null, "The details have not been read"), h("p", null, "Claude looks for the company, role, location, work mode, experience, salary and requirements."), h("div", null, again("Read the details", "main"))]),
          h("section", { class: "card" }, h("dl", { class: "facts" }, interview()))),
        original())];
  }
  return [
    h("h1", { tabindex: "-1" }, "Details"),
    job.details.warnings.length > 0 && h("div", { class: "note" }, h("h2", null, "Check these"),
      h("ul", { class: "bullets" }, job.details.warnings.map((w) => h("li", null, w)))),
    h("div", { class: "columns" },
      h("div", { class: "stack" },
        h("section", { class: "card" }, h("h2", null, "Facts"), h("dl", { class: "facts" }, interview(), Object.entries(FACTS).map(([name, label]) => fact(name, label)))),
        requirements(),
        questions.length
          ? h("p", { class: "soft" }, "The details can't be read again, because the questions refer to them. You can edit each one.")
          : idle && h("div", { class: "row" }, again("Read the details again", ""))),
      original()),
  ];
}
