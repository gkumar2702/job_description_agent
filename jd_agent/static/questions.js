// Writing questions, and the list of questions with their answers.
import { act, app, busy, button, changeJob, clearError, confirmDialog, errorNote, isOpen, jobLink, jobPath, MARKS, NOT_ANSWERED, roundName, running, session, setError, setOpen } from "./app.js";
import { code, h, plural } from "./dom.js";
import { inline, markdown } from "./markdown.js";

const LEVELS = { easy: "Easy", medium: "Medium", hard: "Hard" };

// Writing

export const WRITING_TIME = "This takes about 1.5 minutes for 10 questions, 3 minutes for 30 and up to 5 minutes for 50.";

/** The questions that were not there when writing began. None after the message about them was used or hidden. */
export function newQuestions() {
  const before = session.get(`before-${app.view.job.id}`);
  return before ? app.view.questions.filter((q) => !before.includes(q.id)) : [];
}

export const forgetNew = () => session.remove(`before-${app.view.job.id}`);

function writeForm() {
  const { job, questions, attempts } = app.view;
  const key = `write-${job.id}`;
  const form = { rounds: job.details.rounds, count: 30, replace: false, ...session.get(key) };
  const keep = (change) => (e) => {
    change(e.target);
    session.set(key, form);
    if (!errorNote("write")) return;
    clearError("write");
    app.refresh();
  };
  const submit = async (e) => {
    e.preventDefault();
    if (busy("write") || running("questions")) return;
    if (!form.rounds.length) return setError("write", "Choose at least one round.");
    const replace = form.replace && questions.length > 0;
    if (replace && !await confirmDialog({
      title: `Replace ${plural(questions.length, "question")}?`,
      text: `When the new questions are ready, the present ones are deleted with their marks and ${plural(attempts.length, "practice answer")}. This can't be undone.`,
      yes: "Replace them",
    })) return;
    act("write", async () => {
      await changeJob("POST", `${jobPath()}/questions`, { rounds: form.rounds, count: form.count, replace });
      session.set(`before-${job.id}`, questions.map((q) => q.id)); // to tell which ones are new
      session.remove(key);
      setOpen(key, false);
      return () => document.getElementById("step-questions")?.focus();
    });
  };
  return h("form", { class: "stack write", onsubmit: submit },
    h("fieldset", { class: "choices" }, h("legend", null, "Rounds"), Object.entries(app.state.rounds).map(([id, name]) => h("label", null,
      h("input", {
        type: "checkbox", id: `round-${id}`, checked: form.rounds.includes(id),
        onchange: keep((box) => { form.rounds = Object.keys(app.state.rounds).filter((r) => (r === id ? box.checked : form.rounds.includes(r))); }),
      }), name, job.details.rounds.includes(id) && h("span", { class: "soft" }, " suggested")))),
    h("fieldset", { class: "choices" }, h("legend", null, "Number of questions"), [10, 20, 30, 50].map((n) => h("label", null,
      h("input", { type: "radio", name: "count", id: `count-${n}`, checked: form.count === n, onchange: keep(() => { form.count = n; }) }), n))),
    questions.length > 0 && h("fieldset", { class: "choices" }, h("legend", null, "Questions you have"),
      [[false, "Keep them and add new ones"], [true, "Replace them"]].map(([value, name]) => h("label", null,
        h("input", { type: "radio", name: "replace", id: `replace-${value}`, checked: form.replace === value, onchange: keep(() => { form.replace = value; }) }), name))),
    errorNote("write"),
    h("p", { class: "soft", id: "write-time" }, WRITING_TIME),
    h("div", null, h("button", { class: "button main", id: "write", "aria-describedby": "write-time", "aria-disabled": busy("write") || running("questions") ? "true" : null },
      busy("write") ? "Starting" : "Write questions")));
}

// Parts that practice also uses

/** Answer, points and code with its real output. */
export function answerPart(q) {
  return h("div", { class: "answer" },
    markdown(q.answer),
    q.code && [
      code(q.code, "Solution"),
      q.output && [h("p", { class: "caption" }, "Output"), code(q.output, "Output")],
    ],
    q.tested === "tested" && h("p", { class: "mark-yes" }, "Tested: this code was run."),
    q.tested === "not_tested" && h("p", { class: "mark-partly" }, `Not tested: ${q.test_note || "no reason was given"}`),
    q.points.length > 0 && [h("p", { class: "caption" }, "What an interviewer looks for"), h("ul", null, q.points.map((p) => h("li", null, inline(p))))]);
}

export function questionHead(q) {
  return h("p", { class: "soft" }, [roundName(q.round), q.topic, LEVELS[q.difficulty]].filter(Boolean).join(" · "));
}

export function covers(q) {
  const known = new Map(app.view.job.details?.requirements.map((r) => [r.id, r.text]));
  const texts = q.requirement_ids.map((id) => known.get(id)).filter(Boolean);
  return texts.length > 0 && h("p", { class: "soft" }, `Requirement: ${texts.join("; ")}`);
}

// The list

/** Shows and hides one part of a question. */
function toggle(q, part, label) {
  const key = `${q.id}-${part}`;
  const open = isOpen(key);
  return button(open ? `Hide ${label}` : `Show ${label}`, {
    id: `show-${key}`, "aria-expanded": String(open), "aria-controls": key, does: () => { setOpen(key, !open); app.refresh(); },
  });
}

const part = (q, name, content) => h("div", { id: `${q.id}-${name}`, hidden: !isOpen(`${q.id}-${name}`) }, isOpen(`${q.id}-${name}`) && content());

function markButtons(q, filter) {
  const action = `mark-${q.id}`;
  return h("div", { class: "marks", role: "group", "aria-label": "How well did you know it?" }, Object.entries(MARKS).map(([mark, [sign, text]]) => {
    const on = q.mark === mark;
    return button([h("span", { "aria-hidden": "true" }, sign), ` ${text}`], {
      id: `${action}-${mark}`, action, kind: `mark ${on ? `on-${mark}` : ""}`, "aria-pressed": String(on),
      does: () => {
        filter.keep.push(q.id); // it stays in view although the filter may no longer fit
        session.set(filterKey(), filter);
        act(action, () => changeJob("PUT", `/api/questions/${q.id}/mark`, { mark: on ? "" : mark }));
      },
    });
  }));
}

async function remove(q) {
  const count = app.view.attempts.filter((a) => a.question_id === q.id).length;
  const yes = await confirmDialog({
    title: "Delete this question?",
    text: `This deletes the question, its answer and its mark${count ? `, and ${plural(count, "practice answer")}` : ""}. This can't be undone.`,
    yes: "Delete the question",
  });
  if (!yes) return;
  act(`drop-${q.id}`, async () => {
    await changeJob("DELETE", `/api/questions/${q.id}`);
    session.forget(q.id);
  });
}

function item(q, number, filter) {
  return h("li", { class: "question" },
    h("span", { class: "number", "aria-hidden": "true" }, number),
    h("article", { id: `question-${q.id}`, tabindex: "-1", "aria-label": `Question ${number}` },
      questionHead(q),
      h("div", { class: "ask" }, markdown(q.question)),
      covers(q),
      h("div", { class: "row" },
        q.setup && toggle(q, "setup", "setup code"), q.hint && toggle(q, "hint", "hint"), toggle(q, "answer", "answer")),
      part(q, "setup", () => code(q.setup, "Setup code")),
      part(q, "hint", () => h("div", { class: "hint" }, markdown(q.hint))),
      part(q, "answer", () => answerPart(q)),
      h("div", { class: "foot" }, markButtons(q, filter),
        h("div", { class: "row" },
          h("a", { class: "button quiet", id: `practise-${q.id}`, href: `${jobLink("practice")}/${q.id}` }, "Practise"),
          button("Delete", { id: `drop-${q.id}`, kind: "quiet", wait: "Deleting", "aria-label": `Delete question ${number}`, does: () => remove(q) }))),
      errorNote(`mark-${q.id}`), errorNote(`drop-${q.id}`)));
}

const NO_FILTER = { round: "", level: "", mark: "", text: "", keep: [] };
const filterKey = () => `filter-${app.view.job.id}`;
export const clearFilter = () => session.remove(filterKey());

function matches(q, filter) {
  return filter.keep.includes(q.id) || ((!filter.round || q.round === filter.round) && (!filter.level || q.difficulty === filter.level)
    && (!filter.mark || (q.mark || "none") === filter.mark)
    && `${q.question} ${q.topic}`.toLowerCase().includes(filter.text.trim().toLowerCase()));
}

function list(filter) {
  const all = app.view.questions;
  const shown = all.filter((q) => matches(q, filter));
  return [
    h("p", { class: "soft", role: "status", id: "count", tabindex: "-1" }, shown.length === all.length ? plural(all.length, "question") : `${shown.length} of ${plural(all.length, "question")}`),
    shown.length ? h("ol", { class: "plain questions" }, shown.map((q) => item(q, all.indexOf(q) + 1, filter)))
      : button("Clear the filters", { id: "clear", does: () => { clearFilter(); app.refresh(); document.getElementById("count").focus(); } }),
  ];
}

function filterable() {
  const filter = { ...NO_FILTER, ...session.get(filterKey()) };
  const box = h("div", null, list(filter));
  const set = (field) => (e) => {
    filter[field] = e.target.value;
    filter.keep = [];
    session.set(filterKey(), filter);
    box.replaceChildren(...list(filter).filter(Boolean));
  };
  const choice = (field, label, options) => h("div", null, h("label", { for: `filter-${field}` }, label),
    h("select", { id: `filter-${field}`, value: filter[field], onchange: set(field) }, h("option", { value: "" }, "All"),
      options.map(([value, name]) => h("option", { value }, name))));
  const present = Object.entries(app.state.rounds).filter(([id]) => app.view.questions.some((q) => q.round === id));
  return [
    h("div", { class: "fields", role: "search", "aria-label": "Filter the questions" },
      choice("round", "Round", present), choice("level", "Difficulty", Object.entries(LEVELS)),
      choice("mark", "Mark", [["none", NOT_ANSWERED], ...Object.entries(MARKS).map(([id, [sign, text]]) => [id, `${sign} ${text}`])]),
      h("div", null, h("label", { for: "filter-text" }, "Search"), h("input", { type: "search", id: "filter-text", value: filter.text, oninput: set("text") }))),
    box,
  ];
}

export function questionsTab() {
  const { job, questions } = app.view;
  const working = running("questions");
  if (!questions.length) {
    return [h("h2", null, "Questions"), working ? h("p", null, "The questions appear here when all of them are written and checked.") : writeForm()];
  }
  const key = `write-${job.id}`;
  const open = isOpen(key) && !working;
  return [
    h("div", { class: "head" }, h("h2", null, "Questions"), !working && button(open ? "Close" : "Write more questions", {
      id: "write-more", "aria-expanded": String(open), does: () => { setOpen(key, !open); app.refresh(); },
    })),
    open && writeForm(), filterable(),
  ];
}
