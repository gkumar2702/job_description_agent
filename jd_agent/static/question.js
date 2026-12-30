// How one question, its answer and its marking are shown. The question list and practice both use this.
import { app, fold, markLabel, roundName } from "./app.js";
import { code } from "./code.js";
import { day, h } from "./dom.js";
import { icon } from "./icons.js";
import { inline, markdown } from "./markdown.js";

export const LEVELS = { easy: "Easy", medium: "Medium", hard: "Hard" };

const caption = (text) => h("h3", { class: "caption" }, text);

export function questionHead(q) {
  return h("p", { class: "tags" }, h("span", { class: "tag strong" }, roundName(q.round)), h("span", { class: "tag" }, q.topic), h("span", { class: "tag" }, LEVELS[q.difficulty]),
    q.tested === "tested" && h("span", { class: "tag good" }, icon("check"), "Code tested"),
    q.tested === "not_tested" && h("span", { class: "tag fair" }, "Code not tested"));
}

export function covers(q) {
  const known = new Map(app.view.job.details?.requirements.map((r) => [r.id, r.text]));
  const texts = q.requirement_ids.map((id) => known.get(id)).filter(Boolean);
  return texts.length > 0 && h("p", { class: "soft" }, `${texts.length === 1 ? "Requirement" : "Requirements"}: ${texts.join("; ")}`);
}

/** What the user remembers of a question that was really asked. */
export const askedAs = (q) => q.asked && h("p", { class: "soft" }, h("span", { class: "tag strong" }, "Asked in an interview"), q.asked !== q.question && [" As you noted it: ", h("q", null, q.asked)]);

export const setup = (q) => q.setup && code(q.setup, q.language === "python" ? "Given code" : "Given data", q.language);

const pointList = (q) => q.points.length > 0 && h("section", null, caption("What an interviewer looks for"),
  h("ul", { class: "checks" }, q.points.map((p) => h("li", null, icon("check"), h("span", null, inline(p))))));

/** Answer, code with its real output, and points. */
export function answerPart(q) {
  return h("div", { class: "answer" },
    q.answer ? markdown(q.answer) : h("p", { class: "soft" }, "There is no answer yet."),
    q.code && [
      code(q.code, "Solution", q.language),
      q.output && code(q.output, "Output"),
      q.check && fold(`check-${q.id}`, "Checks that were run on the solution", code(q.check, "Checks", q.language)),
    ],
    q.tested === "tested" && h("p", { class: "label mark-yes" }, icon("yes"), "Tested: this code was run."),
    q.tested === "not_tested" && h("p", { class: "label mark-partly" }, icon("partly"), `Not tested: ${q.test_note || "no reason was given"}`),
    pointList(q));
}

// Marked answers

const group = (title, items, kind, sign = kind) => items.length > 0 && h("section", { class: "points" }, h("h4", null, title),
  h("ul", null, items.map((p) => h("li", null, icon(sign, `mark-${kind}`), h("span", null, inline(p))))));

const VERDICTS = { right: ["yes", "Correct for the given data"], order: ["partly", "Right rows, other order"], wrong: ["no", "Different result"] };

/** What happened when the user's code was run. */
export function runResult(run) {
  const [kind, title] = VERDICTS[run.verdict] ?? { passed: ["yes", "It ran"], failed: ["no", "It did not run to the end"], not_run: ["partly", "It could not be run"] }[run.state];
  return h("div", { class: "run" }, h("p", { class: `label mark-${kind}` }, icon(kind), title),
    run.note && h("p", null, run.note), run.warning && h("p", { class: "note" }, run.warning), run.error && h("p", { class: "run-error" }, run.error),
    run.output ? code(run.output, "Your output") : run.state === "passed" && h("p", { class: "soft" }, "It printed nothing."));
}

export function outcome(attempt) {
  return h("div", { class: "outcome" },
    h("p", { class: "score" }, h("strong", null, attempt.score), h("span", { class: "soft" }, " of 100"), markLabel(attempt.mark)),
    attempt.feedback && markdown(attempt.feedback),
    attempt.run && runResult(attempt.run),
    group("You covered", attempt.covered, "yes"), group("Missing", attempt.missing, "partly", "none"), group("Mistakes", attempt.mistakes, "no"));
}

export const given = (q, attempt) => (q.language ? code(attempt.answer, "Your answer", q.language) : h("p", { class: "given" }, attempt.answer));

export function earlier(q, attempts, title = "Earlier answers") {
  return attempts.length > 0 && fold(`earlier-${q.id}`, `${title} (${attempts.length})`,
    h("ol", { class: "plain lines" }, attempts.toReversed().map((a) => h("li", { class: "stack" }, h("p", { class: "soft" }, day(a.created_at)), outcome(a), given(q, a)))));
}
