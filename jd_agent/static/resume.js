// The resume (one for all jobs) and its comparison with a job.
import { act, app, busy, button, change, changeJob, confirmDialog, errorNote, get, isOpen, jobLink, jobPath, running, setOpen } from "./app.js";
import { day, h } from "./dom.js";
import { filePicker } from "./files.js";
import { icon } from "./icons.js";
import { gaps, NEEDS } from "./progress.js";

const STATUS = { missing: ["Missing", "no"], partly: ["Partly shown", "partly"], shown: ["Shown", "yes"] };

export const statusLabel = (status) => h("span", { class: `label mark-${STATUS[status][1]}` }, icon(STATUS[status][1]), STATUS[status][0]);

export const compareResume = () => act("compare", () => changeJob("POST", `${jobPath()}/resume`));

let readText = null; // the text that was read from the resume, loaded when it is asked for

/** A new or deleted resume makes the comparisons out of date, so the open job is read again. */
async function changeResume(method, body) {
  app.state = await change(method, "/api/resume", body);
  readText = null;
  setOpen("resume-new", false);
  if (app.view) app.setView(await get(jobPath()));
}

async function remove() {
  const yes = await confirmDialog({
    title: "Delete your resume?",
    text: "This deletes the resume from this app and its comparisons with all jobs. The file on your disk stays.",
    yes: "Delete the resume",
  });
  if (yes) act("resume-delete", () => changeResume("DELETE"));
}

const showText = () => (readText === null
  ? act("resume-text", async () => { readText = (await get("/api/resume")).text; })
  : (readText = null, app.refresh()));

export function resumeBox() {
  const saved = app.state.resume;
  const picking = !saved || isOpen("resume-new");
  return h("div", { class: "stack" },
    saved && h("div", { class: "file" }, icon("file"), h("div", null, h("strong", null, saved.name),
      h("p", { class: "soft" }, `Added ${day(saved.added_at)}, ${saved.characters.toLocaleString("en-GB")} characters of text`))),
    saved && h("div", { class: "row" },
      button(picking ? "Keep this one" : "Replace", { id: "resume-swap", "aria-expanded": String(picking), does: () => { setOpen("resume-new", !picking); app.refresh(); } }),
      button(readText === null ? "Show the text" : "Hide the text", { id: "resume-text", wait: "Loading", "aria-expanded": String(readText !== null), does: showText }),
      button("Delete", { id: "resume-delete", kind: "quiet", wait: "Deleting", "aria-label": "Delete the resume", does: remove })),
    errorNote("resume-delete"), errorNote("resume-text"),
    saved && readText !== null && h("div", { class: "original boxed", tabindex: "0", role: "group", "aria-label": "Text of the resume" }, readText),
    picking && filePicker({
      id: "resume-file", label: "Resume as a PDF, Word (.docx) or text file", types: ".pdf,.docx,.txt,.md",
      send: (body) => changeResume("PUT", body),
    }),
    h("p", { class: "soft" }, "One resume is used for all jobs. It is stored on this computer. Its text is sent to Claude when you compare it with a job. ",
      saved && "A new resume deletes the comparisons made with the old one."));
}

function table(match, requirements) {
  const known = new Map(requirements.map((r) => [r.id, r]));
  const order = Object.keys(STATUS);
  const rows = match.matches.filter((m) => known.has(m.requirement_id)).sort((a, b) => order.indexOf(a.status) - order.indexOf(b.status));
  // The roles keep it a table for screen readers when the phone layout changes `display`.
  return h("table", { class: "match", role: "table" }, h("caption", { class: "unseen" }, "Requirements and what the resume shows"),
    h("thead", { role: "rowgroup" }, h("tr", { role: "row" },
      ["Requirement", "Resume", "What the resume says", "Likely question"].map((t) => h("th", { scope: "col", role: "columnheader" }, t)))),
    h("tbody", { role: "rowgroup" }, rows.map((m) => {
      const { text, kind } = known.get(m.requirement_id);
      return h("tr", { role: "row" },
        h("th", { scope: "row", role: "rowheader" }, text, h("p", { class: "soft" }, NEEDS[kind])),
        h("td", { role: "cell" }, statusLabel(m.status)),
        h("td", { role: "cell" }, m.quote && h("p", null, h("q", null, m.quote)), m.comment && h("p", null, m.comment)),
        h("td", { role: "cell" }, m.question && [h("span", { class: "phone" }, "Likely question: "), m.question]));
    })));
}

function comparison() {
  const { job, match } = app.view;
  const compare = (label, kind) => [button(label, { id: "compare", kind, wait: "Starting", off: running("resume") || busy("resume-file"), does: compareResume }), errorNote("compare")];
  if (!job.details.requirements.length) {
    return h("section", { class: "card empty" }, icon("resume"), h("h2", null, "This job has no requirements"), h("p", null, "Add them in the details to compare your resume with them."),
      h("a", { class: "button main", id: "to-details", href: jobLink("details") }, "Open the details"));
  }
  if (!match) {
    return h("section", { class: "card empty" }, icon("resume"), h("h2", null, app.state.resume ? "Not compared with this job yet" : "Add your resume to compare it"),
      h("p", null, "For each requirement Claude says whether your resume shows it, partly shows it or doesn't mention it. It quotes the line it found and gives a likely question about each gap."),
      app.state.resume && compare("Compare with this job", "main"));
  }
  const { shown, partly, missing } = gaps(app.view);
  const line = h("div", { class: "bar", "aria-hidden": "true" }, [["yes", shown], ["partly", partly], ["no", missing]].filter(([, n]) => n).map(([mark, n]) => {
    const piece = h("span", { class: `fill-${mark}` });
    piece.style.flexGrow = n;
    return piece;
  }));
  return [h("section", { class: "card" },
    h("div", { class: "head" }, h("h2", null, "Compared with this job"), h("p", { class: "soft grow" }, day(match.created_at)), compare("Compare again", "")),
    match.summary && h("p", { class: "prose" }, match.summary), line,
    h("p", { class: "figures" }, [["yes", shown, "shown"], ["partly", partly, "partly shown"], ["no", missing, "missing"]].map(([mark, n, name]) =>
      h("span", null, h("i", { class: `fill-${mark}` }), h("strong", null, n), ` ${name}`)))),
  h("section", { class: "card flush" }, table(match, job.details.requirements))];
}

export function resumeTab() {
  return [
    h("h1", { tabindex: "-1" }, "Resume"),
    app.state.resume && comparison(),
    h("section", { class: "card" }, h("h2", null, "Your resume"), resumeBox()),
    !app.state.resume && comparison(),
  ];
}
