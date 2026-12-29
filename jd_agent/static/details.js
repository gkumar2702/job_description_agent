// The facts, requirements and original text of a job.
import { act, app, busy, button, changeJob, clearError, confirmDialog, errorNote, fold, get, jobPath, running, session } from "./app.js";
import { day, daysText, h } from "./dom.js";

const FACTS = { company: "Company", role: "Role", location: "Location", work_mode: "Work mode", experience: "Experience", salary: "Salary" };
const KINDS = { must: "Must have", nice: "Nice to have", duty: "What you would do" };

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
      h("dd", { class: "end" }, button("Edit", {
        id: `edit-${name}`, kind: "quiet", "aria-label": `Edit ${label.toLowerCase()}`,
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

function interview() {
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
    return h("section", null,
      h("div", { class: "head" }, h("h2", null, "Requirements"), button("Edit requirements", {
        id: "edit-requirements",
        does: () => {
          session.set(key, { version: job.requirements_version, list: list.map(({ id, text, kind }) => ({ id, text, kind })) });
          app.refresh();
          focusOn("req-0")();
        },
      })),
      !list.length && h("p", { class: "soft" }, "No requirements were found in the text."),
      Object.entries(KINDS).map(([kind, name]) => {
        const group = list.filter((r) => r.kind === kind);
        return group.length > 0 && [h("h3", null, name), h("ul", { class: "plain lines" }, group.map((r) => h("li", null, h("p", null, r.text),
          r.quote ? h("p", { class: "from" }, h("span", { class: "unseen" }, "From the text: "), h("q", null, r.quote))
            : h("p", { class: "soft" }, "Entered by you"))))];
      }));
  }
  const { version, list: draft } = saved;
  const store = () => session.set(key, saved);
  const keep = (change) => (e) => { change(e); store(); };
  const stop = () => { session.remove(key); clearError("save-requirements"); };
  return h("section", null, h("h2", null, "Requirements"),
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
        Object.entries(KINDS).map(([kind, name]) => h("option", { value: kind }, name))),
      button("Remove", {
        id: `req-remove-${n}`, kind: "quiet", "aria-label": `Remove requirement ${n + 1}`,
        does: () => { draft.splice(n, 1); store(); app.refresh(); focusOn(draft.length ? `req-${Math.max(0, n - 1)}` : "req-add")(); },
      })))),
    h("div", null, button("Add a requirement", {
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

function original() {
  const { source, details } = app.view.job;
  return h("section", null, fold(`original-${app.view.job.id}`, "Original text", [
    (source.title || source.sender) && h("p", { class: "soft" }, [source.title, source.sender].filter(Boolean).join(", ")),
    h("div", { class: "original" }, marked(source.text, details ? allQuotes(details) : [])),
  ]));
}

async function readAgain() {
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
  const again = (label, kind) => [button(label, { id: "read-again", kind, wait: "Starting", does: readAgain }), errorNote("read-again")];
  if (!job.details) {
    return [h("h2", null, "Details"),
      running("details") ? h("p", null, "Claude is reading the job description. The details appear here.")
        : h("div", { class: "stack" }, h("p", null, "The details have not been read."), h("div", null, again("Read the details", "main"))),
      h("dl", { class: "facts" }, interview()), original()];
  }
  return [
    h("h2", null, "Details"),
    allQuotes(job.details).length > 0 && h("p", { class: "soft" }, h("mark", null, "Yellow"), ": the words in the job description this came from."),
    job.details.warnings.length > 0 && h("div", { class: "note" }, h("h3", null, "Check these"),
      h("ul", null, job.details.warnings.map((w) => h("li", null, w)))),
    h("dl", { class: "facts" }, interview(), Object.entries(FACTS).map(([name, label]) => fact(name, label))),
    requirements(), original(),
    h("section", null, questions.length
      ? h("p", { class: "soft" }, "The details can't be read again, because the questions refer to them. You can edit each one.")
      : idle && h("div", null, again("Read the details again", ""))),
  ];
}
