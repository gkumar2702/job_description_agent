// What was found about the company and its interviews.
import { act, app, button, changeJob, errorNote, jobLink, jobPath, running } from "./app.js";
import { day, external, h } from "./dom.js";

const KINDS = { process: "Interview process", questions: "About the questions", team: "The team", company: "The company" };

function finding(f) {
  return h("li", null, h("p", null, f.text),
    h("p", { class: "soft source" }, external(f.url, f.title || f.site || f.url), f.site && `, ${f.site}`, `, ${f.published || "date not stated"}`));
}

export function companyTab() {
  const { job, research } = app.view;
  const company = job.details.company.value;
  if (!company) {
    return [h("h2", null, "Company"), h("p", null, "The company is not known. ", h("a", { id: "to-details", href: jobLink("details") }, "Enter it in the details"), " to search for its interviews.")];
  }
  const searched = research?.company || company;
  const changed = searched.trim().toLowerCase() !== company.trim().toLowerCase();
  return [
    h("h2", null, "Company"),
    h("p", { class: "prose" }, "Claude searches the web for how this company interviews. Only the company name and the role are sent to the search."),
    changed && h("p", { class: "note" }, `These findings are for ${searched}. The company is now ${company}.`),
    h("div", null, button(research ? "Search again" : "Search", {
      id: "research", kind: research && !changed ? "" : "main", wait: "Starting", off: running("research"),
      does: () => act("research", () => changeJob("POST", `${jobPath()}/research`)),
    })), errorNote("research"),
    research && [
      h("h2", null, searched),
      h("p", { class: "soft" }, `Searched on ${day(research.created_at)}. Read the linked pages before you rely on a finding.`),
      research.note && h("p", { class: "note" }, research.note),
      !research.findings.length && h("p", null, "Nothing with a source was found."),
      Object.entries(KINDS).map(([kind, name]) => {
        const group = research.findings.filter((f) => f.kind === kind);
        return group.length > 0 && h("section", null, h("h3", null, name), h("ul", { class: "plain lines findings" }, group.map(finding)));
      }),
      research.searches.length > 0 && h("p", { class: "soft" }, `Searches: ${research.searches.join("; ")}`),
    ],
  ];
}
