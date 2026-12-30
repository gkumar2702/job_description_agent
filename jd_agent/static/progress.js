// What is done for a job and what comes next. Every figure is counted from the job's own data.
import { app, MARKS, NOT_ANSWERED, running } from "./app.js";
import { day, daysLeft, daysText, h, plural } from "./dom.js";
import { icon } from "./icons.js";
import { interviewName, nextInterview } from "./interviews.js";

export const PARTS = {
  overview: ["Overview", "overview"], details: ["Details", "details"], company: ["Company", "building"], questions: ["Questions", "questions"],
  resume: ["Resume", "resume"], practice: ["Practice", "practice"], export: ["Export", "download"],
};
export const TASK_PART = { details: "details", questions: "questions", research: "company", resume: "resume", message: "overview" };
export const NEEDS = { must: "Must have", nice: "Nice to have", duty: "Duty" }; // kinds of requirements
const FACTS = ["company", "role", "location", "work_mode", "experience", "salary"];

export function tally(questions) {
  const counts = { yes: 0, partly: 0, no: 0, "": 0 };
  for (const q of questions) counts[q.mark] += 1;
  return { ...counts, weak: counts.no + counts.partly, answered: questions.length - counts[""], all: questions.length };
}

/** In the order of the interview rounds, as the exported guide has them. */
export function inOrder(questions) {
  const rounds = Object.keys(app.state.rounds);
  return questions.toSorted((a, b) => rounds.indexOf(a.round) - rounds.indexOf(b.round)); // equal rounds keep their order
}

/** A bar of marks. The figures beside it say the same. */
export function bar(counts) {
  return h("div", { class: "bar", "aria-hidden": "true" }, [...Object.keys(MARKS), ""].filter((mark) => counts[mark]).map((mark) => {
    const piece = h("span", { class: `fill-${mark || "none"}` });
    piece.style.flexGrow = counts[mark];
    return piece;
  }));
}

/** The figures of a bar, for example "4 Knew it". */
export function figures(counts) {
  return h("p", { class: "figures" }, [...Object.keys(MARKS), ""].filter((mark) => counts[mark]).map((mark) =>
    h("span", null, h("i", { class: `fill-${mark || "none"}` }), h("strong", null, counts[mark]), ` ${MARKS[mark] ?? NOT_ANSWERED}`)));
}

/** The next interview as days left. */
export function countdown(job) {
  const next = nextInterview(job);
  if (!next?.on) {
    return h("p", { class: "count-tile none" }, h("span", null, job.closed ? "Closed" : !next && job.interviews.some((i) => i.result === "waiting") ? "Waiting for the result" : "No interview date"));
  }
  const date = next.on;
  const days = daysLeft(date);
  const many = Math.abs(days);
  return h("p", { class: `count-tile ${days < 0 ? "past" : days <= 3 ? "soon" : ""}` },
    h("span", null, days < 0 ? "Interview was" : days ? "Interview in" : "Interview"), " ",
    h("strong", null, days ? many : "Today", days !== 0 && h("span", null, ` ${many === 1 ? "day" : "days"}${days < 0 ? " ago" : ""}`)), " ", h("small", null, day(date)), (next.time || next.round) && [" ", h("small", null, [next.time, next.round && interviewName(next)].filter(Boolean).join(" · "))]);
}

export function gaps(view) {
  const known = new Map(view.job.details?.requirements.map((r) => [r.id, r]));
  const matches = (view.match?.matches ?? []).filter((m) => known.has(m.requirement_id));
  const count = (status) => matches.filter((m) => m.status === status).length;
  return { shown: count("shown"), partly: count("partly"), missing: count("missing") };
}

/** Requirements that no question refers to. */
function uncovered(view) {
  const covered = new Set(view.questions.flatMap((q) => q.requirement_ids));
  return view.job.details?.requirements.filter((r) => !covered.has(r.id)) ?? [];
}

/** Each part of the app for one job: its state, the figure, a brief figure for the list of jobs and a short one for the navigation. */
export function parts(view) {
  const { job, questions, research, match, tasks } = view;
  const { details } = job;
  const counts = tally(questions);
  const state = (kind, done) => {
    const last = tasks.find((t) => t.kind === kind)?.state;
    if (last === "running") return "running";
    return done ? "done" : last === "failed" ? "failed" : "todo";
  };
  const facts = details ? FACTS.filter((name) => details[name].value).length : 0;
  const gap = gaps(view);
  const none = (text) => (details ? text : "Needs the details");
  return {
    details: { state: state("details", details), short: "", brief: details ? plural(details.requirements.length, "requirement") : "Not read",
      figure: details ? `${facts} of ${FACTS.length} facts, ${plural(details.requirements.length, "requirement")}` : "Not read" },
    company: { state: state("research", research), short: research ? research.findings.length : "", brief: research ? plural(research.findings.length, "finding") : details ? "Not searched" : "",
      figure: research ? `${plural(research.findings.length, "finding")} with a source` : none(details?.company.value ? "Not searched" : "Company not known") },
    questions: { state: state("questions", counts.all), short: counts.all || "", brief: counts.all ? `${counts.all} written` : details ? "None yet" : "",
      figure: counts.all ? `${plural(counts.all, "question")} in ${plural(new Set(questions.map((q) => q.round)).size, "round")}` : none("None written") },
    resume: { state: state("resume", match), short: match && gap.missing ? `${gap.missing} missing` : "", brief: match ? `${gap.missing} missing` : details ? "Not compared" : "",
      figure: match ? `${gap.shown} shown, ${gap.partly} partly, ${gap.missing} missing` : none(app.state.resume ? "Not compared" : "No resume added") },
    practice: { state: !counts.answered ? "todo" : counts.answered < counts.all ? "started" : "done", short: counts.answered ? `${counts.answered}/${counts.all}` : "", brief: counts.all ? `${counts.answered} of ${counts.all} answered` : "",
      figure: counts.all ? `${counts.answered} of ${counts.all} answered` : "Needs questions" },
    export: { state: details ? "ready" : "todo", short: "", figure: details ? "Markdown or PDF" : none("") },
  };
}

const STATES = { running: "Running", done: "Done", failed: "Did not work", todo: "Not started", started: "Started", ready: "Ready" };
const STATE_ICONS = { running: "running", done: "yes", failed: "warning", todo: "none", started: "partly", ready: "download" };

export function stateIcon(state) {
  return [icon(STATE_ICONS[state], `state-${state}`), h("span", { class: "unseen" }, `${STATES[state]}: `)];
}

/** The one step to recommend. `part` is where it is done, `run` an action that the overview can start directly. */
export function nextStep(view) {
  const { job, questions, research, match, tasks } = view;
  const { details } = job;
  const failed = (kind) => tasks.find((t) => t.kind === kind && t.state === "failed");
  if (running("details", view)) return { part: "details", title: "Claude is reading the job description", why: "This usually takes less than a minute." };
  if (!details) return { part: "details", run: "details", title: "Read the details", why: failed("details")?.message || "The job description has not been read yet." };
  const coming = nextInterview(job);
  if (job.closed) return { part: "questions", title: "This job is closed", why: "Add the questions you were asked while you remember them. They are good practice for the next company.", label: "Open the questions" };
  if (coming?.on && daysLeft(coming.on) < 0) {
    return { part: "overview", result: coming, title: `How did ${coming.round ? `the round “${interviewName(coming)}”` : "the interview"} go?`, why: `It was ${daysText(coming.on)}.` };
  }
  const company = details.company.value;
  if (!questions.length && !running("questions", view)) {
    if (company && !research && !running("research", view) && !failed("research")) {
      return { part: "company", run: "research", title: `Search how ${company} interviews`, why: "Questions written after the search use what it found." };
    }
    return { part: "questions", title: "Write interview questions", label: "Choose rounds and number",
      why: running("research", view) ? "The company search is still running. Questions written after it use what it found."
        : `Claude writes them from the ${plural(details.requirements.length, "requirement")} of this job and runs the code in the answers.` };
  }
  // Before the first practice, or after it when the interview is near.
  const compare = details.requirements.length > 0 && !match && !running("resume", view) && !failed("resume") && (app.state.resume
    ? { part: "resume", run: "resume", title: "Compare your resume", why: `Claude checks which of the ${plural(details.requirements.length, "requirement")} your resume shows.` }
    : { part: "resume", title: "Add your resume", why: "It is compared with the requirements of each job, to find what an interviewer may ask about." });
  if (!questions.length) return compare || { part: "questions", title: "Claude is writing the questions", why: "Practice can start when they are ready." };
  const counts = tally(questions);
  const soon = job.interview_date && daysLeft(job.interview_date) <= 3;
  if (compare && !counts.answered && !soon) return compare;
  if (coming?.round && !running("questions", view)) {
    const name = interviewName(coming);
    const own = tally(questions.filter((q) => q.round === coming.round));
    const time = coming.on ? daysText(coming.on) : "next";
    if (!own.all) return { part: "questions", title: `Write questions for ${name}`, why: `This round is ${time}, and it has no questions yet.`, label: "Open the questions" };
    if (own.weak || own[""]) {
      return { part: "practice", run: "todo", round: coming.round, title: `Practise ${name}: ${[own.weak && `${own.weak} weak`, own[""] && `${own[""]} new`].filter(Boolean).join(", ")}`,
        why: `This round is ${time}.${own.weak && own[""] ? " Weak questions and ones you have not answered come in turn." : ""}` };
    }
  }
  if (!counts.answered) {
    return { part: "practice", run: "practice", title: "Start practice", why: `You answer ${plural(counts.all, "question")} one at a time, and Claude marks each answer.` };
  }
  if (soon && counts.weak && counts[""]) {
    return { part: "practice", run: "todo", title: `Practise ${counts.weak} weak and ${plural(counts[""], "new question")}`,
      why: `The interview is ${daysText(job.interview_date)}. Weak questions and ones you have not answered come in turn.` };
  }
  if (counts.weak) {
    const rest = counts[""] ? `, and ${counts[""]} not answered yet` : "";
    return { part: "practice", run: "weak", title: `Practise ${plural(counts.weak, "weak question")}`, why: `${counts.no} marked “Didn't know” and ${counts.partly} “Partly”${rest}.` };
  }
  if (counts[""]) return { part: "practice", run: "new", title: `Answer ${plural(counts[""], "more question")}`, why: "You knew all the ones you have answered." };
  if (compare) return compare;
  const left = uncovered(view).length;
  if (left) return { part: "questions", title: "Write more questions", why: `${plural(left, "requirement")} ${left === 1 ? "has" : "have"} no question.` };
  return { part: "export", title: "Export the guide", why: "You marked every question “Knew it”.", label: "Open export" };
}
