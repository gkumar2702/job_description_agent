// The resume (one for all jobs) and its comparison with a job.
import { act, app, busy, button, change, changeJob, confirmDialog, errorNote, get, isOpen, jobPath, running, setOpen } from "./app.js";
import { day, h } from "./dom.js";
import { filePicker } from "./files.js";

const STATUS = { missing: ["✗", "Missing", "no"], partly: ["~", "Partly", "partly"], shown: ["✓", "Shown", "yes"] };

/** A new or deleted resume makes the comparisons out of date, so the open job is read again. */
async function changeResume(method, body) {
  app.state = await change(method, "/api/resume", body);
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

const resumeLine = (resume) => `${resume.name}, added ${day(resume.added_at)}, ${resume.characters.toLocaleString("en-GB")} characters of text`;

export function resumeBox() {
  const saved = app.state.resume;
  const picking = !saved || isOpen("resume-new");
  return h("div", { class: "stack" },
    saved && h("p", null, resumeLine(saved)),
    saved && h("div", { class: "row" },
      button(picking ? "Keep this one" : "Replace", { id: "resume-swap", "aria-expanded": String(picking), does: () => { setOpen("resume-new", !picking); app.refresh(); } }),
      button("Delete", { id: "resume-delete", kind: "quiet", wait: "Deleting", "aria-label": "Delete the resume", does: remove })),
    errorNote("resume-delete"),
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
  const count = (status) => rows.filter((m) => m.status === status).length;
  return [
    h("p", null, `${count("missing")} missing, ${count("partly")} partly shown, ${count("shown")} shown. Compared on ${day(match.created_at)}.`),
    // The roles keep it a table for screen readers when the phone layout changes `display`.
    h("table", { class: "match", role: "table" }, h("caption", { class: "unseen" }, "Requirements and what the resume shows"),
      h("thead", { role: "rowgroup" }, h("tr", { role: "row" },
        ["Requirement", "Resume", "What it says"].map((t) => h("th", { scope: "col", role: "columnheader" }, t)))),
      h("tbody", { role: "rowgroup" }, rows.map((m) => {
        const [sign, text, mark] = STATUS[m.status];
        return h("tr", { role: "row" },
          h("th", { scope: "row", role: "rowheader" }, known.get(m.requirement_id).text),
          h("td", { role: "cell", class: `mark-${mark}` }, h("span", { "aria-hidden": "true" }, `${sign} `), text),
          h("td", { role: "cell" }, m.quote && h("p", null, h("q", null, m.quote)), m.comment && h("p", null, m.comment),
            m.question && h("p", null, h("strong", null, "Likely question: "), m.question)));
      }))),
  ];
}

export function resumeTab() {
  const { job, match } = app.view;
  const working = running("resume");
  return [
    h("h2", null, "Your resume"), resumeBox(),
    app.state.resume && h("section", null, h("h2", null, "Compared with this job"),
      match?.summary && h("p", { class: "prose" }, match.summary),
      h("div", null, button(match ? "Compare again" : "Compare with this job", {
        id: "compare", kind: match ? "" : "main", wait: "Starting", off: working || busy("resume-file"),
        does: () => act("compare", () => changeJob("POST", `${jobPath()}/resume`)),
      })), errorNote("compare"),
      match && table(match, job.details.requirements)),
  ];
}
