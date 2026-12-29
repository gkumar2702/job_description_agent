// Practice: one question at a time, marked by Claude.
import { act, actionTime, app, busy, button, changeJob, errorNote, fold, isOpen, jobLink, markLabel, MARKS, NOT_ANSWERED, roundName, session, setOpen } from "./app.js";
import { code, day, h, plural } from "./dom.js";
import { inline, markdown } from "./markdown.js";
import { answerPart, covers, questionHead } from "./questions.js";

// One practice session: `queue` is the order it started with, `at` the open question,
// `shown` the attempt whose result is on the page for each question.
const key = () => `practice-${app.view.job.id}`;
const load = () => session.get(key(), { round: "", queue: [], at: "", shown: {} });
const save = (run) => session.set(key(), run);
const exists = (id) => app.view.questions.some((q) => q.id === id);

function newQueue(round) {
  const rounds = new Map(app.view.questions.map((q) => [q.id, q.round]));
  return app.view.practice_order.filter((id) => !round || rounds.get(id) === round);
}

const open = (id) => app.goTo(id ? `${jobLink("practice")}/${id}` : jobLink("practice"));

function start(round) {
  const queue = newQueue(round);
  save({ round, queue, at: queue[0], shown: {} });
  open(queue[0]);
}

function next(id) {
  const run = load();
  const following = run.queue.slice(run.queue.indexOf(id) + 1).find(exists) ?? "";
  save({ ...run, at: following, ended: !following });
  open(following);
}

// Overview

function summary() {
  const { questions } = app.view;
  const count = (round, mark) => questions.filter((q) => q.round === round && q.mark === mark).length;
  const rounds = Object.keys(app.state.rounds).filter((r) => questions.some((q) => q.round === r));
  const marks = [...Object.keys(MARKS), ""];
  // The roles keep it a table for screen readers when the phone layout changes `display`.
  return h("table", { class: "summary", role: "table" }, h("caption", null, "Marks by round"),
    h("thead", { role: "rowgroup" }, h("tr", { role: "row" }, h("th", { scope: "col", role: "columnheader" }, "Round"),
      marks.map((m) => h("th", { scope: "col", role: "columnheader" }, m ? markLabel(m) : NOT_ANSWERED)))),
    h("tbody", { role: "rowgroup" }, rounds.map((r) => h("tr", { role: "row" }, h("th", { scope: "row", role: "rowheader" }, roundName(r)),
      marks.map((m) => h("td", { role: "cell" }, count(r, m),
        h("span", { class: `phone mark-${m || "none"}`, "aria-hidden": "true" }, ` ${m ? MARKS[m][1] : NOT_ANSWERED}`)))))));
}

function overview() {
  const run = load();
  const { questions } = app.view;
  const rounds = Object.keys(app.state.rounds).filter((r) => questions.some((q) => q.round === r));
  const going = run.at && exists(run.at);
  return [
    h("h2", null, "Practice"),
    run.ended && h("p", { role: "status" }, "That was the last question of this practice."),
    h("p", { class: "prose" }, "You answer one question at a time and Claude marks it. Weak questions come first, then new ones, then the ones you know."),
    going && h("div", null, h("a", { class: "button main", id: "practice-go-on", href: `${jobLink("practice")}/${run.at}` },
      `Continue with question ${run.queue.indexOf(run.at) + 1} of ${run.queue.length}`)),
    h("div", { class: "fields" },
      h("div", null, h("label", { for: "practice-round" }, "Round"),
        h("select", { id: "practice-round", value: rounds.includes(run.round) ? run.round : "", onchange: (e) => { run.round = e.target.value; save(run); } },
          h("option", { value: "" }, "All rounds"), rounds.map((r) => h("option", { value: r }, roundName(r))))),
      button(going || run.ended ? "Start again" : "Start practice", {
        id: "practice-start", kind: going ? "" : "main", does: () => start(document.getElementById("practice-round").value),
      })),
    summary(),
  ];
}

// One question

const insert = (field, text) => {
  // execCommand keeps undo working. The other way is for browsers without it.
  if (!document.execCommand("insertText", false, text)) {
    field.setRangeText(text, field.selectionStart, field.selectionEnd, "end");
    field.dispatchEvent(new Event("input"));
  }
};

/** Tab indents code. After Escape, Tab moves on as usual, and so does Shift+Tab at any time. */
function codeKeys(e) {
  const field = e.target;
  if (e.key === "Escape") field.dataset.leave = "yes";
  else if (e.key === "Tab" && !e.shiftKey && !field.dataset.leave && !field.readOnly) {
    e.preventDefault();
    insert(field, "    ");
  } else if (e.key === "Enter" && !e.metaKey && !e.ctrlKey && !e.isComposing) {
    const before = field.value.slice(0, field.selectionStart);
    const indent = /^[ \t]*/.exec(before.slice(before.lastIndexOf("\n") + 1))[0];
    if (indent) {
      e.preventDefault();
      insert(field, `\n${indent}`);
    }
  } else if (e.key !== "Shift" && e.key !== "Tab") delete field.dataset.leave;
}

function submit(q) {
  const draft = `draft-answer-${q.id}`;
  const answer = session.get(draft, "");
  const place = key(); // another job can be open when the answer is marked
  act(`grade-${q.id}`, async () => {
    const { attempt } = await changeJob("POST", `/api/questions/${q.id}/answer`, { answer });
    session.remove(draft);
    const run = session.get(place);
    if (run) session.set(place, { ...run, shown: { ...run.shown, [q.id]: attempt.id } });
    return () => {
      if (app.route.question !== q.id) return;
      const heading = document.getElementById("result");
      heading?.focus({ preventScroll: true });
      heading?.scrollIntoView({ block: "start" });
    };
  });
}

function answerForm(q) {
  const marking = busy(`grade-${q.id}`);
  const draft = `draft-answer-${q.id}`;
  const isCode = Boolean(q.language);
  const send = h("button", { class: "button main", id: "submit", "aria-disabled": marking || !session.get(draft, "").trim() ? "true" : null },
    marking ? "Marking" : "Submit answer");
  return h("form", {
    class: "stack",
    onsubmit: (e) => {
      e.preventDefault();
      if (send.getAttribute("aria-disabled") !== "true") submit(q);
    },
  },
  h("label", { for: "answer" }, "Your answer"),
  h("textarea", {
    id: "answer", rows: isCode ? "12" : "8", maxlength: "20000", class: isCode ? "code" : null, readonly: marking,
    spellcheck: isCode ? "false" : null, autocapitalize: isCode ? "off" : null, "aria-describedby": "answer-help", value: session.get(draft, ""),
    oninput: (e) => {
      session.set(draft, e.target.value);
      if (e.target.value.trim()) send.removeAttribute("aria-disabled");
      else send.setAttribute("aria-disabled", "true");
    },
    onkeydown: (e) => {
      if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) {
        e.preventDefault();
        e.target.form.requestSubmit();
      } else if (isCode) codeKeys(e);
    },
  }),
  h("p", { class: "soft", id: "answer-help" }, isCode && "Tab indents. Press Escape, then Tab, to leave the field. ", "Command or Control and Enter submits."),
  marking && [h("p", { role: "status" }, "Claude is marking your answer."), actionTime(`grade-${q.id}`)],
  errorNote(`grade-${q.id}`),
  h("div", { class: "row" }, send, !marking && button("Skip", { id: "skip-question", does: () => next(q.id) })));
}

const points = (title, items, kind) => items.length > 0 && [h("h4", { class: `mark-${kind}` }, title), h("ul", null, items.map((p) => h("li", null, inline(p))))];

function outcome(attempt) {
  return [
    h("p", { class: "score" }, markLabel(attempt.mark), `, ${attempt.score} of 100`),
    attempt.feedback && markdown(attempt.feedback),
    points("You covered", attempt.covered, "yes"), points("Missing", attempt.missing, "partly"), points("Mistakes", attempt.mistakes, "no"),
  ];
}

const given = (q, attempt) => (q.language ? code(attempt.answer, "Your answer") : h("p", { class: "given" }, attempt.answer));

function result(q, attempt, run) {
  return [
    h("section", null, h("h3", { id: "result", tabindex: "-1" }, "Result"), outcome(attempt),
      fold(`given-${attempt.id}`, "Your answer", given(q, attempt))),
    h("section", null, h("h3", null, "Model answer"), answerPart(q)),
    h("div", { class: "row" },
      button("Next question", { id: "next", kind: "main", does: () => next(q.id) }),
      button("Answer again", { id: "retry", does: () => {
        delete run.shown[q.id];
        save(run);
        app.refresh();
        document.getElementById("answer")?.focus();
      } })),
  ];
}

function earlier(q, attempts) {
  return attempts.length > 0 && h("section", null, fold(`earlier-${q.id}`, `Earlier answers (${attempts.length})`,
    h("ol", { class: "plain lines" }, attempts.toReversed().map((a) => h("li", null, h("p", { class: "soft" }, day(a.created_at)), outcome(a), given(q, a))))));
}

function one(q) {
  let run = load();
  if (!run.queue.includes(q.id)) run = { round: "", queue: newQueue(""), at: q.id, shown: {} };
  if (run.at !== q.id || run.ended) run = { ...run, at: q.id, ended: false };
  save(run);
  const attempts = app.view.attempts.filter((a) => a.question_id === q.id);
  const shown = attempts.find((a) => a.id === run.shown[q.id]);
  const hint = `${q.id}-practice-hint`;
  return [
    h("div", { class: "head" }, h("h2", { id: "practice-title", tabindex: "-1" }, `Question ${run.queue.indexOf(q.id) + 1} of ${run.queue.length}`),
      h("a", { class: "button quiet", id: "practice-stop", href: jobLink("practice") }, "Overview")),
    questionHead(q), h("div", { class: "ask" }, markdown(q.question)), covers(q),
    q.setup && [h("p", { class: "caption" }, "Setup code"), code(q.setup, "Setup code")],
    q.hint && !shown && (isOpen(hint) ? h("div", { class: "hint", id: "hint", tabindex: "-1" }, markdown(q.hint))
      : h("div", null, button("Show a hint", { id: "hint-button", does: () => { setOpen(hint, true); app.refresh(); document.getElementById("hint")?.focus(); } }))),
    shown ? result(q, shown, run) : answerForm(q),
    earlier(q, attempts.filter((a) => a !== shown)),
  ];
}

export function practiceTab() {
  const { questions } = app.view;
  if (!questions.length) {
    return [h("h2", null, "Practice"), h("p", null, "There are no questions to practise yet. ", h("a", { id: "to-questions", href: jobLink("questions") }, "Write questions"), " first.")];
  }
  const id = app.route.question;
  if (!id) return overview();
  const q = questions.find((other) => other.id === id);
  return q ? one(q) : [h("h2", null, "Practice"), h("p", null, "This question doesn't exist any more. ",
    h("a", { id: "to-overview", href: jobLink("practice") }, `Practise the other ${plural(questions.length, "question")}`), ".")];
}
