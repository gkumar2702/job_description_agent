// Downloads of everything that was made for a job.
import { act, app, button, busy, errorNote, file, jobLink, jobPath } from "./app.js";
import { h } from "./dom.js";
import { icon } from "./icons.js";
import { PARTS, parts, stateIcon } from "./progress.js";

const save = (kind) => act("export", async () => {
  const { blob, name } = await file(`${jobPath()}/export.${kind}`);
  const link = h("a", { href: URL.createObjectURL(blob), download: name });
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 10_000);
});

const FORMATS = {
  pdf: ["PDF", "To read or print. The questions, answers and code are laid out on A4 pages."],
  md: ["Markdown", "A text file for a notes app or GitHub, with links between the contents and the questions."],
};

export function exportTab() {
  const all = parts(app.view);
  return [
    h("h1", { tabindex: "-1" }, "Export"),
    h("p", { class: "lead" }, "One file with everything that was made for this job. Your marks and practice answers are not in it."),
    h("div", { class: "columns" },
      h("section", { class: "card" }, h("h2", null, "What the file contains"),
        h("ul", { class: "plain lines" }, ["details", "questions", "company", "resume"].map((part) => {
          const { state, figure } = all[part];
          return h("li", { class: "content-row" }, stateIcon(state), h("a", { id: `export-${part}`, href: jobLink(part) }, PARTS[part][0]), h("span", { class: "soft" }, figure));
        }))),
      h("section", { class: "card" }, h("h2", null, "Download"),
        Object.entries(FORMATS).map(([kind, [name, text]]) => h("div", { class: "format" }, icon("file"), h("div", { class: "grow" }, h("h3", null, name), h("p", { class: "soft" }, text)),
          button([icon("download"), "Download"], { id: `export-${kind}`, action: "export", kind: kind === "pdf" ? "main" : "", "aria-label": `Download as ${name}`, does: () => save(kind) }))),
        busy("export") && h("p", { class: "soft", role: "status" }, "Preparing the file"), errorNote("export"))),
  ];
}
