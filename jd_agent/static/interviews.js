// The interview rounds of a job, and the later emails about it.
import { act, app, busy, button, change, changeJob, clearError, confirmDialog, errorNote, fold, jobLink, jobPath, roundName, session, setOpen } from "./app.js";
import { day, daysLeft, daysText, h } from "./dom.js";
import { icon } from "./icons.js";

const RESULTS = { "": "No result yet", waiting: "Waiting for the result", passed: "Passed", rejected: "Rejected" };
const SIGNS = { "": "none", waiting: "partly", passed: "yes", rejected: "no" };
const EMPTY = { id: "", round: "", on: "", time: "", result: "", notes: "" };

export const interviewName = (interview) => (interview.round ? roundName(interview.round) : "Interview");
export const nextInterview = (job) => job.interviews.find((i) => i.id === job.next_interview);
const when = ({ on, time }) => (on ? [day(on), time].filter(Boolean).join(", ") : "No date yet");
const focusOn = (id) => document.getElementById(id)?.focus();
const formKey = () => `draft-interview-${app.view.job.id}`;

function edit(interview) {
  session.set(formKey(), Object.fromEntries(Object.keys(EMPTY).map((name) => [name, interview[name] ?? ""])));
  clearError("interview");
  app.refresh();
  focusOn("interview-round");
}

function form(draft) {
  const keep = (name) => (e) => { draft[name] = e.target.value; session.set(formKey(), draft); };
  const back = draft.id ? `edit-${draft.id}` : "add-interview";
  const close = () => { session.remove(formKey()); clearError("interview"); };
  const field = (name, label, input) => h("div", null, h("label", { for: `interview-${name}` }, label), input);
  return h("form", {
    class: "stack interview-form",
    onkeydown: (e) => { if (e.key === "Escape") { close(); app.refresh(); focusOn(back); } },
    onsubmit: (e) => {
      e.preventDefault();
      act("interview", async () => {
        const { id, ...body } = draft;
        await changeJob(id ? "PATCH" : "POST", `${jobPath()}/interviews${id ? `/${id}` : ""}`, { ...body, on: body.on || null, notes: body.notes.trim() });
        close();
        return () => focusOn(back);
      });
    },
  },
  h("div", { class: "fields" },
    field("round", "Round", h("select", { id: "interview-round", value: draft.round, onchange: keep("round") },
      [["", "Not known"], ...Object.entries(app.state.rounds)].map(([id, name]) => h("option", { value: id }, name)))),
    field("on", "Date", h("input", { type: "date", id: "interview-on", value: draft.on, oninput: keep("on") })),
    field("time", "Time", h("input", { type: "time", id: "interview-time", value: draft.time, oninput: keep("time") })),
    field("result", "Result", h("select", { id: "interview-result", value: draft.result, onchange: keep("result") },
      Object.entries(RESULTS).map(([id, name]) => h("option", { value: id }, name))))),
  field("notes", "Notes", h("textarea", { id: "interview-notes", rows: "3", maxlength: "5000", value: draft.notes, oninput: keep("notes") })),
  errorNote("interview"),
  h("div", { class: "row" },
    h("button", { class: "button main", id: "interview", "aria-disabled": busy("interview") ? "true" : null }, busy("interview") ? "Saving" : "Save"),
    button("Cancel", { id: "interview-cancel", does: () => { close(); app.refresh(); focusOn(back); } }),
    draft.id && button("Delete", { id: "interview-delete", kind: "quiet", does: async () => {
      const yes = await confirmDialog({ title: "Delete this interview?", text: "This deletes its date, result and notes. The questions of the job stay.", yes: "Delete the interview" });
      if (yes) act("interview", async () => { await changeJob("DELETE", `${jobPath()}/interviews/${draft.id}`); close(); return () => focusOn("add-interview"); });
    } })));
}

/** Passed, waiting or rejected, in one click. */
export function resultButtons(interview, where = "") {
  const action = `result-${interview.id}`;
  return [h("div", { class: "row", role: "group", "aria-label": `Result of ${interviewName(interview)}` }, ["passed", "waiting", "rejected"].map((result) =>
    button([icon(SIGNS[result]), result === "waiting" ? "Waiting" : RESULTS[result]], { id: `${action}-${result}${where}`, action, kind: "small",
      does: () => act(action, async () => { await changeJob("PATCH", `${jobPath()}/interviews/${interview.id}`, { result }); }) }))), errorNote(action)];
}

function item(interview, next) {
  const { id, on, result, notes, round } = interview;
  const left = on && !result ? daysText(on) : "";
  const due = on && !result && daysLeft(on) <= 0;
  const askedAbove = id === next && app.route.tab === "overview" && daysLeft(on ?? "2100-01-01") < 0; // in the next step
  const asked = () => {
    setOpen(`own-${app.view.job.id}`, true);
    if (round) session.set(`own-${app.view.job.id}`, { text: "", ...session.get(`own-${app.view.job.id}`), round });
  };
  return h("li", { class: "interview" }, icon(SIGNS[result], `mark-${SIGNS[result]}`),
    h("div", { class: "grow" },
      h("p", { class: "row" }, h("strong", null, interviewName(interview)), id === next && !(on && daysLeft(on) < 0) && h("span", { class: "tag strong" }, "Next"),
        result && h("span", { class: "tag" }, RESULTS[result])),
      h("p", { class: "soft" }, [when(interview), left].filter(Boolean).join(" · ")),
      notes && h("p", { class: "given" }, notes),
      due && !askedAbove && [h("p", null, "How did it go?"), resultButtons(interview)],
      (due || result) && h("p", null, h("a", { id: `asked-${id}`, href: jobLink("questions"), onclick: asked }, "Add the questions you were asked"))),
    button("Edit", { id: `edit-${id}`, kind: "quiet", "aria-label": `Edit ${interviewName(interview)}`, does: () => edit(interview) }));
}

/** Interviews that were found in a later email, to take over or ignore. */
function suggestions() {
  return app.view.job.messages.flatMap((message) => message.found.map((found, number) => {
    const action = `found-${message.id}`;
    const decide = (take) => () => act(action, async () => { await changeJob("POST", `${jobPath()}/messages/${message.id}/found/${number}`, { take }); });
    return h("div", { class: "note" }, h("p", null, h("strong", null, `${interviewName(found)}, ${when(found)}${found.zone ? ` ${found.zone}` : ""}`), ` was found in “${message.source.title || "the text you added"}”.`),
      h("p", { class: "from" }, h("q", null, found.quote)),
      h("div", { class: "row" }, button("Add to interviews", { id: `${action}-${number}`, action, kind: "small main", does: decide(true) }),
        button("Ignore", { id: `${action}-${number}-no`, action, kind: "small", does: decide(false) })), errorNote(action));
  }));
}

export function interviewsCard() {
  const { job } = app.view;
  const draft = session.get(formKey());
  const passed = job.interviews.length > 0 && !job.closed && job.interviews.every((i) => i.result === "passed");
  return h("section", { class: "card", id: "interviews" },
    h("div", { class: "head" }, h("h2", null, "Interviews", job.interviews.length > 0 && h("span", { class: "tally" }, job.interviews.length)),
      !draft && button([icon("add"), "Add"], { id: "add-interview", kind: "small", "aria-label": "Add an interview", does: () => edit(EMPTY) })),
    suggestions(),
    !job.interviews.length && !draft && h("p", { class: "soft" }, "Add each round with its date. Practice then follows the round that comes next."),
    job.closed && h("p", { class: "soft" }, "This job is closed. Its questions and notes stay. To open it again, change the result."),
    passed && !draft && h("p", { class: "soft" }, "Add the next round when you know it."),
    job.interviews.length > 0 && h("ul", { class: "plain lines" }, job.interviews.map((i) => (draft?.id === i.id ? h("li", null, form(draft)) : item(i, job.next_interview)))),
    draft && !draft.id && form(draft));
}

/** The emails and texts that were added after the job description. */
export function messagesCard() {
  const { job } = app.view;
  if (!job.messages.length) return null;
  const remove = async (message) => {
    const yes = await confirmDialog({ title: "Delete this text?", text: "This removes the text from this job. An email in Gmail stays there.", yes: "Delete the text" });
    if (yes) act(`message-${message.id}`, async () => { await changeJob("DELETE", `${jobPath()}/messages/${message.id}`); });
  };
  return h("section", { class: "card" }, h("h2", null, "Later emails and texts", h("span", { class: "tally" }, job.messages.length)),
    job.messages.map((m) => fold(`message-${m.id}`, `${m.source.title || "Text without a title"}, added ${day(m.added_at)}`, [
      m.source.sender && h("p", { class: "soft" }, m.source.sender), h("p", { class: "given" }, m.source.text), errorNote(`message-${m.id}`),
      button("Delete", { id: `message-${m.id}-delete`, action: `message-${m.id}`, kind: "quiet", does: () => remove(m) })])));
}

/** A new job can be a second email about one that is already there. */
export function sameJob() {
  const { similar, job } = app.view;
  if (!similar?.length) return null;
  return h("div", { class: "note" }, h("p", null, h("strong", null, "Is this about a job you already have? "), "The text names the same company. Added to that job, it is kept there, and Claude looks for an interview date in it."),
    h("div", { class: "row" }, similar.map((other) => button(`Add it to “${other.title}”`, { id: `merge-${other.id}`, action: "merge", kind: "small main", wait: "Adding",
      does: () => act("merge", async () => {
        await change("POST", `/api/jobs/${job.id}/merge`, { into: other.id });
        session.forget(job.id);
        app.goTo(`#/jobs/${other.id}`);
      }) })),
    button("Keep it as a separate job", { id: "keep-separate", action: "merge", kind: "small", does: () => act("merge", async () => { await changeJob("PATCH", jobPath(), { separate: true }); }) })),
    errorNote("merge"));
}
