// Practice: one question at a time, marked by Claude.
import { act, actionTime, app, busy, button, change, changeJob, errorNote, fold, isOpen, jobLink, keep, markIcon, markLabel, MARKS, roundName, sendKept, session, setOpen } from "./app.js";
import { day, h, plural } from "./dom.js";
import { icon } from "./icons.js";
import { inline, markdown } from "./markdown.js";
import { bar, figures, tally } from "./progress.js";
import { answerPart, askedAs, covers, earlier, given, outcome, questionHead, runResult, setup } from "./question.js";

// One practice session: `queue` is the order it started with, `at` the open question,
// `shown` the attempt whose result is on the page for each question.
const EMPTY = { round: "", which: "", size: 0, queue: [], at: "", shown: {} };
const key = () => `practice-${app.view.job.id}`;
const load = () => ({ ...EMPTY, ...(session.get(key()) ?? app.view.practice) });
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
function save(run, id = app.view.job.id) {
  if (same(session.get(`practice-${id}`), run)) return;
  session.set(`practice-${id}`, run);
  keep(`/api/jobs/${id}/practice`, run);
  sendKept();
}
/** The answer that was begun for a question. */
const draftOf = (q) => session.get(`draft-answer-${q.id}`) ?? app.view.drafts[q.id] ?? "";
const exists = (id) => app.view.questions.some((q) => q.id === id);

const WHICH = { "": ["All", () => true], weak: ["Weak", (q) => q.mark === "no" || q.mark === "partly"], new: ["New", (q) => !q.mark], todo: ["Weak and new", (q) => q.mark !== "yes"] };
const SIZES = [5, 10, 20];

function newQueue(round, which = "") {
  const fits = new Set(app.view.questions.filter((q) => q.answer && (!round || q.round === round) && WHICH[which][1](q)).map((q) => q.id));
  const ids = app.view.practice_order.filter((id) => fits.has(id));
  if (which !== "todo") return ids;
  // In turn, so that a short practice has both.
  const fresh = new Set(app.view.questions.filter((q) => !q.mark).map((q) => q.id));
  const [weak, unseen] = [ids.filter((id) => !fresh.has(id)), ids.filter((id) => fresh.has(id))];
  return ids.flatMap((_, n) => [weak[n], unseen[n]]).filter(Boolean);
}

const open = (id) => app.goTo(id ? `${jobLink("practice")}/${id}` : jobLink("practice"));

export function startPractice({ round = "", which = "", size = 0, queue = newQueue(round, which) } = {}) {
  if (!queue.length) return;
  save({ ...EMPTY, round, which, size, queue: size ? queue.slice(0, size) : queue, at: queue[0] });
  open(queue[0]);
}

function next(id) {
  const run = load();
  const following = run.queue.slice(run.queue.indexOf(id) + 1).find(exists) ?? "";
  save({ ...run, at: following, ended: !following });
  open(following);
}

/** The session that was left open, for a link that continues it. */
export function unfinished() {
  const run = load();
  const begun = run.queue.indexOf(run.at) > 0 || Object.keys(run.shown).length > 0; // not when a question was only looked at
  return begun && exists(run.at) && { id: run.at, number: run.queue.indexOf(run.at) + 1, total: run.queue.length };
}

const attemptOf = (run, id) => app.view.attempts.find((a) => a.id === run.shown[id]);

// Start page

function finished(run) {
  const rows = run.queue.map((id) => [app.view.questions.find((q) => q.id === id), attemptOf(run, id)]).filter(([q]) => q);
  const marked = rows.filter(([, attempt]) => attempt);
  const counts = tally(marked.map(([, attempt]) => attempt));
  const weak = marked.filter(([, attempt]) => attempt.mark !== "yes").map(([q]) => q.id);
  return h("section", { class: "card" },
    h("h2", { role: "status" }, "Practice finished"),
    h("p", null, `${marked.length} of ${plural(rows.length, "question")} answered${rows.length > marked.length ? `, ${rows.length - marked.length} skipped` : ""}.`),
    marked.length > 0 && [bar(counts), figures(counts),
      h("ul", { class: "plain lines" }, marked.map(([q, attempt]) => h("li", { class: "result-row" }, markIcon(attempt.mark),
        h("a", { id: `again-${q.id}`, href: `${jobLink("practice")}/${q.id}` }, inline(q.question)), h("span", { class: "soft" }, `${attempt.score} of 100`))))],
    h("div", { class: "row" },
      weak.length > 0 && button(`Practise ${plural(weak.length, "weak question")} again`, { id: "practice-weak", kind: "main", does: () => startPractice({ queue: weak }) }),
      button("Close this summary", { id: "practice-close", kind: weak.length ? "quiet" : "", does: () => { save({ ...EMPTY, round: run.round, size: run.size }); app.refresh(); } })));
}

function overview() {
  const run = load();
  const { questions, attempts } = app.view;
  const going = unfinished();
  const rounds = Object.keys(app.state.rounds).filter((r) => questions.some((q) => q.round === r));
  const round = rounds.includes(run.round) ? run.round : "";
  const inRound = (r) => questions.filter((q) => !r || q.round === r);
  const which = newQueue(round, run.which).length ? run.which : "";
  const total = newQueue(round, which).length;
  const size = run.size < total ? run.size : 0;
  const choose = (change) => () => { save({ ...run, ...change }); app.refresh(); };
  const recent = attempts.toReversed().slice(0, 8);
  const asked = new Map(questions.map((q) => [q.id, q]));
  return [
    h("h1", { tabindex: "-1" }, "Practice"),
    h("p", { class: "lead" }, "You answer one question at a time. Claude marks it against the points an interviewer looks for. Weak questions come first, then new ones, then the ones you know."),
    run.ended && finished(run),
    going && h("section", { class: "card next" }, h("div", { class: "grow" }, h("h2", null, "Practice is not finished"), h("p", null, `You are at question ${going.number} of ${going.total}.`)),
      h("a", { class: "button main", id: "practice-go-on", href: `${jobLink("practice")}/${going.id}` }, "Continue", icon("next"))),
    h("div", { class: "columns" },
      h("section", { class: "card" }, h("h2", null, "Choose what to practise"),
        h("fieldset", { class: "options" }, h("legend", null, "Round"), ["", ...rounds].map((r) => {
          const counts = tally(inRound(r));
          return h("label", null, h("input", { type: "radio", name: "round", id: `practice-round-${r || "all"}`, checked: r === round, onchange: choose({ round: r }) }),
            h("span", { class: "grow" }, r ? roundName(r) : "All rounds"), bar(counts), h("span", { class: "soft figure" }, `${counts.answered} of ${counts.all} answered`));
        })),
        h("fieldset", { class: "segments" }, h("legend", null, "Questions"), Object.entries(WHICH).map(([id, [name]]) => {
          const count = newQueue(round, id).length;
          return h("label", null, h("input", { type: "radio", name: "which", id: `practice-which-${id || "all"}`, checked: id === which, disabled: !count, onchange: choose({ which: id }) }), `${name} ${count}`);
        })),
        total > SIZES[0] && h("fieldset", { class: "segments" }, h("legend", null, "How many"), [...SIZES.filter((n) => n < total), 0].map((n) =>
          h("label", null, h("input", { type: "radio", name: "size", id: `practice-size-${n || "all"}`, checked: n === size, onchange: choose({ size: n }) }), n || `All ${total}`))),
        h("div", null, button(`Start with ${plural(size || total, "question")}`, { id: "practice-start", kind: going ? "" : "main", does: () => startPractice({ round, which, size }) }))),
      h("section", { class: "card" }, h("h2", null, "Your last answers"),
        recent.length ? h("ul", { class: "plain lines" }, recent.map((a) => h("li", { class: "result-row" }, markIcon(a.mark), h("span", { class: "unseen" }, MARKS[a.mark]),
          h("a", { id: `last-${a.id}`, href: `${jobLink("questions")}/${a.question_id}` }, inline(asked.get(a.question_id)?.question ?? "")),
          h("span", { class: "soft" }, `${a.score} of 100, ${day(a.created_at)}`))))
          : h("p", { class: "soft" }, "Your marked answers appear here."))),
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
  const answer = draftOf(q);
  const job = app.view.job.id; // another one can be open when the answer is marked
  act(`grade-${q.id}`, async () => {
    await sendKept(); // a draft that arrives after the answer would come back
    const { attempt } = await changeJob("POST", `/api/questions/${q.id}/answer`, { answer });
    session.remove(draft);
    const run = session.get(`practice-${job}`);
    if (run) save({ ...run, shown: { ...run.shown, [q.id]: attempt.id } }, job);
    return () => {
      if (app.route.question !== q.id) return;
      const heading = document.getElementById("result");
      heading?.focus({ preventScroll: true });
      heading?.scrollIntoView({ block: "start" });
    };
  });
}

const runs = new Map(); // question id -> the answer that was run last and its result

function runCode(q) {
  const answer = draftOf(q);
  act(`run-${q.id}`, async () => {
    runs.delete(q.id);
    runs.set(q.id, { answer, result: await change("POST", `/api/questions/${q.id}/run`, { answer }) });
    return () => document.getElementById("run-result")?.scrollIntoView({ block: "nearest" });
  });
}

function lastRun(q) {
  const run = runs.get(q.id);
  return run && h("section", { id: "run-result", "aria-label": "Result of your code", role: "status" },
    h("p", { class: "soft", id: "run-old", hidden: run.answer === draftOf(q) }, "You changed the code after this run."), runResult(run.result));
}

function answerForm(q) {
  const marking = busy(`grade-${q.id}`);
  const draft = `draft-answer-${q.id}`;
  const isCode = Boolean(q.language);
  const send = h("button", { class: "button main", id: "submit", "aria-disabled": marking || !draftOf(q).trim() ? "true" : null },
    marking ? "Marking" : "Submit answer");
  return h("form", {
    class: "card",
    onsubmit: (e) => {
      e.preventDefault();
      if (send.getAttribute("aria-disabled") !== "true") submit(q);
    },
  },
  h("h2", null, h("label", { for: "answer" }, "Your answer")),
  h("textarea", {
    id: "answer", rows: isCode ? "12" : "8", maxlength: "20000", class: isCode ? "code" : null, readonly: marking,
    spellcheck: isCode ? "false" : null, autocapitalize: isCode ? "off" : null, "aria-describedby": "answer-help", value: draftOf(q),
    oninput: (e) => {
      session.set(draft, e.target.value);
      keep(`/api/questions/${q.id}/draft`, { answer: e.target.value });
      const old = document.getElementById("run-old");
      if (old) old.hidden = runs.get(q.id).answer === e.target.value;
      if (e.target.value.trim()) send.removeAttribute("aria-disabled");
      else send.setAttribute("aria-disabled", "true");
    },
    onkeydown: (e) => {
      if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) {
        e.preventDefault();
        if (!isCode || e.shiftKey) e.target.form.requestSubmit();
        else if (!e.repeat) document.getElementById("run")?.click();
      } else if (isCode) codeKeys(e);
    },
  }),
  h("p", { class: "soft", id: "answer-help" }, isCode && ["Run uses the given data and compares your result with the model answer. To add an explanation, write it as a comment, or put the code between two lines with ```. ",
    "Tab indents. Press Escape, then Tab, to leave the field. ", "⌘ or Ctrl + Enter runs the code, with Shift it submits the answer."], !isCode && "⌘ or Ctrl + Enter submits."),
  marking && [h("p", { role: "status" }, "Claude is marking your answer."), actionTime(`grade-${q.id}`)],
  errorNote(`grade-${q.id}`),
  h("div", { class: "row" }, isCode && !marking && button([icon("play"), "Run"], { id: "run", action: `run-${q.id}`, wait: "Running", does: () => runCode(q) }), send, !marking && button("Skip", { id: "skip-question", does: () => next(q.id) })),
  errorNote(`run-${q.id}`), isCode && lastRun(q));
}

/** One mark for each question of the session. */
function track(run, q) {
  const place = run.queue.indexOf(q.id);
  return h("div", { class: "track", "aria-hidden": "true" }, run.queue.map((id, n) => {
    const attempt = attemptOf(run, id);
    return h("span", { class: `${attempt ? `fill-${attempt.mark}` : n < place ? "fill-skipped" : "fill-none"} ${id === q.id ? "now" : ""}` });
  }));
}

function result(q, attempt, run) {
  return [
    h("section", { class: "card" }, h("h2", { id: "result", tabindex: "-1" }, "Result"), outcome(attempt),
      h("div", { class: "row" },
        button([run.queue.at(-1) === q.id ? "Finish" : "Next question", icon("next")], { id: "next", kind: "main", does: () => next(q.id) }),
        button("Answer again", { id: "retry", does: () => {
          delete run.shown[q.id];
          save(run);
          app.refresh();
          document.getElementById("answer")?.focus();
        } })),
      fold(`given-${attempt.id}`, "Your answer", given(q, attempt))),
    h("section", { class: "card" }, h("h2", null, "Model answer"), answerPart(q)),
  ];
}

function one(q) {
  let run = load();
  if (!run.queue.includes(q.id)) run = { ...EMPTY, queue: [q.id, ...newQueue("").filter((id) => id !== q.id)] };
  if (run.at !== q.id || run.ended) run = { ...run, at: q.id, ended: false };
  save(run);
  const attempts = app.view.attempts.filter((a) => a.question_id === q.id);
  const shown = attemptOf(run, q.id);
  const answered = run.queue.filter((id) => attemptOf(run, id)).length;
  const hint = `${q.id}-practice-hint`;
  return [
    h("div", { class: "session" },
      h("div", { class: "head" }, h("h1", { id: "practice-title", tabindex: "-1" }, `Question ${run.queue.indexOf(q.id) + 1} of ${run.queue.length}`),
        h("p", { class: "soft grow" }, `${answered} answered in this practice`),
        h("a", { class: "button", id: "practice-stop", href: jobLink("practice") }, "Leave practice")),
      track(run, q)),
    h("div", { class: `desk ${shown ? "marked" : ""}` },
      h("section", { class: "card task", "aria-label": "Question" }, questionHead(q), h("div", { class: "ask" }, markdown(q.question)), askedAs(q), covers(q), setup(q),
        q.hint && !shown && (isOpen(hint) ? h("div", { class: "hint", id: "hint", tabindex: "-1" }, markdown(q.hint))
          : h("div", null, button("Show a hint", { id: "hint-button", does: () => { setOpen(hint, true); app.refresh(); document.getElementById("hint")?.focus(); } }))),
        q.mark && !shown && h("p", { class: "row soft" }, "Your present mark:", markLabel(q.mark)),
        earlier(q, attempts.filter((a) => a !== shown))),
      h("div", { class: "stack" }, shown ? result(q, shown, run) : answerForm(q))),
  ];
}

export function practiceTab() {
  const { questions } = app.view;
  if (!questions.length) {
    return [h("h1", { tabindex: "-1" }, "Practice"), h("section", { class: "card empty" }, icon("practice"), h("h2", null, "There are no questions to practise yet"),
      h("p", null, "Write questions for this job first. You then answer them one at a time, and Claude marks each answer."),
      h("a", { class: "button main", id: "to-questions", href: jobLink("questions") }, "Go to questions"))];
  }
  const id = app.route.question;
  if (!id) return overview();
  const q = questions.find((other) => other.id === id);
  return q ? one(q) : [h("h1", { tabindex: "-1" }, "Practice"), h("p", { class: "card" }, "This question doesn't exist any more. ",
    h("a", { id: "to-overview", href: jobLink("practice") }, `Practise the other ${plural(questions.length, "question")}`), ".")];
}
