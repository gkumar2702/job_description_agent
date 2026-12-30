// Writing questions, and the list of questions beside the one that is being read.
import { act, app, busy, button, changeJob, clearError, confirmDialog, errorNote, isOpen, jobLink, jobPath, markIcon, MARKS, NOT_ANSWERED, roundName, running, session, setError, setOpen } from "./app.js";
import { h, plural } from "./dom.js";
import { icon } from "./icons.js";
import { inline, markdown } from "./markdown.js";
import { inOrder, tally } from "./progress.js";
import { answerPart, askedAs, covers, earlier, LEVELS, questionHead, setup } from "./question.js";

// Writing

export const WRITING_TIME = "This takes about 1.5 minutes for 10 questions, 3 minutes for 30 and up to 5 minutes for 50.";

/** The questions that were not there when writing began. None after the message about them was used or hidden. */
export function newQuestions() {
  const before = session.get(`before-${app.view.job.id}`);
  return before ? inOrder(app.view.questions.filter((q) => !before.includes(q.id))) : [];
}

export const forgetNew = () => session.remove(`before-${app.view.job.id}`);

function writeForm() {
  const { job, questions, attempts, research } = app.view;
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
      text: `When the new questions are ready, the present ones are deleted with their marks and ${plural(attempts.length, "practice answer")}. Questions you were asked in an interview stay. This can't be undone.`,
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
  return h("form", { class: "card write", onsubmit: submit },
    h("fieldset", { class: "tiles" }, h("legend", null, "Interview rounds"), Object.entries(app.state.rounds).map(([id, name]) => h("label", null,
      h("input", {
        type: "checkbox", id: `round-${id}`, checked: form.rounds.includes(id),
        onchange: keep((box) => { form.rounds = Object.keys(app.state.rounds).filter((r) => (r === id ? box.checked : form.rounds.includes(r))); }),
      }), h("span", null, name, job.details.rounds.includes(id) && h("small", null, "Suggested for this job"))))),
    h("div", { class: "row wide-gap" },
      h("fieldset", { class: "segments" }, h("legend", null, "Number of questions"), [10, 20, 30, 50].map((n) => h("label", null,
        h("input", { type: "radio", name: "count", id: `count-${n}`, checked: form.count === n, onchange: keep(() => { form.count = n; }) }), n))),
      questions.length > 0 && h("fieldset", { class: "segments" }, h("legend", null, "Questions you have"),
        [[false, "Keep and add"], [true, "Replace"]].map(([value, name]) => h("label", null,
          h("input", { type: "radio", name: "replace", id: `replace-${value}`, checked: form.replace === value, onchange: keep(() => { form.replace = value; }) }), name)))),
    errorNote("write"),
    h("div", { class: "row" },
      h("button", { class: "button main", id: "write", "aria-describedby": "write-time", "aria-disabled": busy("write") || running("questions") ? "true" : null },
        busy("write") ? "Starting" : "Write questions"),
      h("p", { class: "soft grow", id: "write-time" }, WRITING_TIME, " ",
        research ? "What the company search found is used." : ["You can ", h("a", { id: "to-company", href: jobLink("company") }, "search the company"), " first. The questions then use what it finds."])));
}

/** Questions that the user was really asked. */
function ownForm() {
  const { job } = app.view;
  const key = `own-${job.id}`;
  const form = { text: "", round: job.interviews.findLast((i) => i.result && i.round)?.round ?? "sql", ...session.get(key) };
  const keep = (name) => (e) => { form[name] = e.target.value; session.set(key, form); };
  return h("form", {
    class: "card stack",
    onsubmit: (e) => {
      e.preventDefault();
      const list = form.text.split("\n").map((line) => line.trim()).filter(Boolean);
      if (!list.length) return setError("own", "Write at least one question.");
      act("own", async () => {
        await changeJob("POST", `${jobPath()}/questions/own`, { round: form.round, questions: list });
        session.remove(key);
        setOpen(key, false);
        return () => document.getElementById("step-questions")?.focus();
      });
    },
  },
  h("h2", null, "Questions you were asked"),
  h("p", { class: "soft", id: "own-help" }, "One question per line, in your own words. They are saved at once. Claude then completes them, for example with sample data, and writes the answers."),
  h("div", null, h("label", { for: "own-text" }, "Questions"), h("textarea", { id: "own-text", rows: "6", maxlength: "20000", "aria-describedby": "own-help", value: form.text, oninput: keep("text") })),
  h("div", null, h("label", { for: "own-round" }, "Round"), h("select", { id: "own-round", value: form.round, onchange: keep("round") },
    Object.entries(app.state.rounds).map(([id, name]) => h("option", { value: id }, name)))),
  errorNote("own"),
  h("div", { class: "row" }, h("button", { class: "button main", id: "own", "aria-disabled": busy("own") ? "true" : null }, busy("own") ? "Saving" : "Save the questions"),
    button("Cancel", { id: "own-cancel", does: () => { setOpen(key, false); clearError("own"); app.refresh(); } })));
}

/** Questions whose answer could not be written, for example at the usage limit. */
function unanswered() {
  const open = app.view.questions.filter((q) => !q.answer).length;
  return open > 0 && !running("questions") && h("div", { class: "note" }, h("p", null, `${plural(open, "question")} you were asked ${open === 1 ? "has" : "have"} no answer yet.`),
    h("div", null, button(open === 1 ? "Write the answer" : "Write the answers", { id: "write-answers", kind: "small", wait: "Starting", does: () => act("write-answers", async () => { await changeJob("POST", `${jobPath()}/questions/answers`); }) })), errorNote("write-answers"));
}

// The question that is being read

/** Shows and hides one part of a question. */
function toggle(q, part, label) {
  const key = `${q.id}-${part}`;
  const open = isOpen(key);
  return button(open ? `Hide ${label}` : `Show ${label}`, {
    id: `show-${key}`, "aria-expanded": String(open), "aria-controls": key, does: () => { setOpen(key, !open); app.refresh(); },
  });
}

const part = (q, name, content) => h("div", { id: `${q.id}-${name}`, hidden: !isOpen(`${q.id}-${name}`) }, isOpen(`${q.id}-${name}`) && content());

function markButtons(q) {
  const action = `mark-${q.id}`;
  return h("div", { class: "marks", role: "group", "aria-label": "How well did you know it?" }, Object.entries(MARKS).map(([mark, text]) => {
    const on = q.mark === mark;
    return button([icon(mark), text], {
      id: `${action}-${mark}`, action, kind: `mark ${on ? `on-${mark}` : ""}`, wait: [icon(mark), text], "aria-pressed": String(on),
      does: () => {
        const filter = readFilter();
        session.set(filterKey(), { ...filter, keep: [...filter.keep, q.id] }); // it stays in the list although the filter may no longer fit
        act(action, () => changeJob("PUT", `/api/questions/${q.id}/mark`, { mark: on ? "" : mark }));
      },
    });
  }));
}

async function remove(q, after) {
  const count = app.view.attempts.filter((a) => a.question_id === q.id).length;
  const yes = await confirmDialog({
    title: "Delete this question?",
    text: `This deletes the question, its answer and its mark${count ? `, and ${plural(count, "practice answer")}` : ""}. This can't be undone.`,
    yes: "Delete the question",
  });
  if (!yes) return;
  act(`drop-${q.id}`, async () => {
    const here = app.route;
    await changeJob("DELETE", `/api/questions/${q.id}`);
    session.forget(q.id);
    if (app.route === here && here.question) app.goTo(link(after));
  });
}

const link = (q) => (q ? `${jobLink("questions")}/${q.id}` : jobLink("questions"));

function reader(q, shown) {
  const all = inOrder(app.view.questions);
  const at = shown.indexOf(q);
  const before = shown[at - 1];
  const after = shown[at + 1];
  const step = (to, id, name, sign) => h("a", { class: "button", id, href: to && link(to), "aria-disabled": to ? null : "true", role: to ? null : "link" },
    id === "before" && icon(sign), name, id === "after" && icon(sign));
  return h("article", { class: "card reader", id: "reader", "aria-labelledby": "reader-title" },
    h("a", { class: "button quiet narrow-only", id: "to-list", href: jobLink("questions") }, icon("back"), "All questions"),
    h("div", { class: "head" }, h("h2", { id: "reader-title", tabindex: "-1" }, `Question ${all.indexOf(q) + 1}`), questionHead(q)),
    h("div", { class: "ask" }, markdown(q.question)), askedAs(q), covers(q), setup(q),
    h("div", { class: "row" }, toggle(q, "answer", "answer"), q.hint && toggle(q, "hint", "hint"),
      h("a", { class: "button", id: `practise-${q.id}`, href: `${jobLink("practice")}/${q.id}` }, icon("practice"), "Practise this question")),
    part(q, "hint", () => h("div", { class: "hint" }, markdown(q.hint))),
    part(q, "answer", () => answerPart(q)),
    h("div", { class: "rate" }, h("h3", { class: "caption" }, "How well did you know it?"), markButtons(q), errorNote(`mark-${q.id}`)),
    earlier(q, app.view.attempts.filter((a) => a.question_id === q.id), "Your practice answers"),
    h("div", { class: "foot" }, h("div", { class: "row" }, step(before, "before", "Previous", "back"), step(after, "after", "Next", "next")),
      button([icon("trash"), "Delete"], { id: `drop-${q.id}`, kind: "quiet", wait: "Deleting", "aria-label": "Delete this question", does: () => remove(q, after ?? before) })),
    errorNote(`drop-${q.id}`));
}

// The list and its filters

const NO_FILTER = { round: "", level: "", mark: "", text: "", keep: [] };
const filterKey = () => `filter-${app.view.job.id}`;
const readFilter = () => ({ ...NO_FILTER, ...session.get(filterKey()) });
export const setFilter = (filter) => session.set(filterKey(), { ...NO_FILTER, ...filter });

const TESTS = {
  round: (q, f) => !f.round || q.round === f.round,
  level: (q, f) => !f.level || q.difficulty === f.level,
  mark: (q, f) => !f.mark || (q.mark || "none") === f.mark,
  text: (q, f) => `${q.question} ${q.topic}`.toLowerCase().includes(f.text.trim().toLowerCase()),
};
const fits = (q, filter, except) => Object.entries(TESTS).every(([name, test]) => name === except || test(q, filter));

function item(q, number, open, fresh) {
  return h("li", null, h("a", { class: "item", id: `item-${q.id}`, href: link(q), "aria-current": open === q ? "true" : null },
    h("span", { class: "number" }, number),
    h("span", { class: "text" }, h("span", { class: "clamp" }, inline(q.question.replace(/```\w*|\s+/g, " "))), h("span", { class: "soft" }, [q.topic, LEVELS[q.difficulty]].join(" · "), fresh.has(q) && h("span", { class: "tag strong" }, "New"))),
    h("span", { class: "end" }, markIcon(q.mark), h("span", { class: "unseen" }, MARKS[q.mark] ?? NOT_ANSWERED))));
}

function browser() {
  const all = inOrder(app.view.questions);
  const filter = readFilter();
  const wanted = all.find((q) => q.id === app.route.question);
  const fresh = new Set(newQuestions());
  const chips = h("div", { class: "chips", role: "group", "aria-label": "Show questions by mark" });
  const list = h("div", { class: "list", id: "list" });
  const pane = h("div", { class: "pane" });
  const change = (field, value) => {
    filter[field] = value;
    filter.keep = [];
    session.set(filterKey(), filter);
    fill();
    if (!app.route.question) read();
  };
  const choice = (field, label, first, options) => {
    const names = [["", first], ...options];
    const select = h("select", { id: `filter-${field}`, "aria-label": label, value: filter[field], onchange: (e) => change(field, e.target.value) }, names.map(([value]) => h("option", { value })));
    select.value = filter[field];
    const count = () => names.forEach(([value, name], n) => {
      select.options[n].textContent = `${name} (${all.filter((q) => fits(q, { ...filter, [field]: value })).length})`;
    });
    return { select, count };
  };
  const present = Object.entries(app.state.rounds).filter(([id]) => all.some((q) => q.round === id));
  const round = choice("round", "Round", "All rounds", present);
  const level = choice("level", "Difficulty", "All difficulties", Object.entries(LEVELS));
  let shown;
  function fill() {
    shown = all.filter((q) => filter.keep.includes(q.id) || fits(q, filter));
    round.count();
    level.count();
    const counts = tally(all.filter((q) => fits(q, filter, "mark")));
    const focused = document.activeElement?.id;
    chips.replaceChildren(...[["", "All", counts.all], ["none", NOT_ANSWERED, counts[""]], ...Object.entries(MARKS).toReversed().map(([mark, name]) => [mark, name, counts[mark]])]
      .map(([mark, name, count]) => h("button", { type: "button", class: "chip", id: `chip-${mark || "all"}`, "aria-pressed": String(filter.mark === mark), onclick: () => change("mark", mark) },
        mark && markIcon(mark === "none" ? "" : mark), name, h("b", null, count))));
    const groups = present.map(([id]) => [id, shown.filter((q) => q.round === id)]).filter(([, group]) => group.length);
    const open = wanted ?? shown[0];
    list.replaceChildren(
      h("p", { class: "soft count", role: "status", id: "count", tabindex: "-1" }, shown.length === all.length ? plural(all.length, "question") : `${shown.length} of ${plural(all.length, "question")}`),
      ...groups.map(([id, group]) => h("section", null, h("h2", null, roundName(id), h("span", { class: "soft" }, group.length)),
        h("ol", { class: "plain" }, group.map((q) => item(q, all.indexOf(q) + 1, open, fresh))))),
      ...(shown.length ? [] : [h("p", null, "No question fits these filters."),
        button("Clear the filters", { id: "clear", does: () => { session.remove(filterKey()); app.refresh(); document.getElementById("count").focus(); } })]));
    if (focused?.startsWith("chip-")) document.getElementById(focused)?.focus();
  }
  function read() {
    const q = wanted ?? shown[0];
    pane.replaceChildren(q ? reader(q, shown) : "");
  }
  fill();
  read();
  return h("div", { class: `browser ${app.route.question ? "reading" : ""}` },
    h("div", { class: "filters", role: "search", "aria-label": "Filter the questions" },
      h("div", { class: "search" }, icon("search"), h("input", { type: "search", id: "filter-text", "aria-label": "Search the questions", placeholder: "Search", value: filter.text, oninput: (e) => change("text", e.target.value) })),
      round.select, level.select, chips),
    app.route.question && !wanted ? h("p", { class: "note" }, "This question doesn't exist any more. Choose another one from the list.") : null,
    list, pane);
}

export function questionsTab() {
  const { job, questions } = app.view;
  const working = running("questions");
  const key = `write-${job.id}`;
  const open = isOpen(key) && !working;
  const ownOpen = isOpen(`own-${job.id}`);
  const own = button("Add questions you were asked", { id: "add-own", "aria-expanded": String(ownOpen), does: () => { setOpen(`own-${job.id}`, !ownOpen); app.refresh(); document.getElementById("own-text")?.focus(); } });
  if (!questions.length) {
    return [h("div", { class: "head" }, h("h1", { tabindex: "-1" }, "Questions"), own), ownOpen && ownForm(),
      h("p", { class: "lead" }, "Claude writes interview questions from the requirements. Each has an answer, the points an interviewer looks for and often a hint. Code in the answers is run where possible, and the result is shown."),
      working ? h("p", { class: "card" }, "The questions appear here when all of them are written and checked.") : writeForm()];
  }
  return [
    h("div", { class: "head" }, h("h1", { tabindex: "-1" }, "Questions"), h("div", { class: "row" }, own, !working && button(open ? "Close" : [icon("add"), "Write more questions"], {
      id: "write-more", "aria-expanded": String(open), does: () => { setOpen(key, !open); app.refresh(); },
    }))),
    ownOpen && ownForm(), unanswered(), open && writeForm(), browser(),
  ];
}
