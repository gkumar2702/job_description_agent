// What was found about the company and its interviews.
import { act, app, button, changeJob, errorNote, jobLink, jobPath, running } from "./app.js";
import { day, external, h, plural } from "./dom.js";
import { icon } from "./icons.js";

const KINDS = { process: "Interview process", questions: "About the questions", team: "The team", company: "The company" };

export const searchCompany = () => act("research", () => changeJob("POST", `${jobPath()}/research`));

const searchButton = (label, kind) => [button([icon("search"), label], { id: "research", kind, wait: "Starting", off: running("research"), does: searchCompany }), errorNote("research")];

function finding(f) {
  return h("li", null, h("p", null, f.text),
    h("p", { class: "source" }, external(f.url, f.title || f.site || f.url), " ", h("span", { class: "soft" }, [f.site, f.published || "Date not stated"].filter(Boolean).join(" · "))));
}

export function companyTab() {
  const { job, research } = app.view;
  const company = job.details.company.value;
  const title = h("h1", { tabindex: "-1" }, "Company");
  if (!company) {
    return [title, h("section", { class: "card empty" }, icon("building"), h("h2", null, "The company is not known"),
      h("p", null, "The job description doesn't name it. Enter it in the details to search for its interviews."),
      h("a", { class: "button main", id: "to-details", href: jobLink("details") }, "Open the details"))];
  }
  const what = "Claude searches the web for the interview process, questions that were asked, the team and recent news. Each finding has a link to its source. Only the company name and the role are sent to the search.";
  if (!research) {
    return [title, h("section", { class: "card empty" }, icon("building"), h("h2", null, `How ${company} interviews`), h("p", null, what),
      h("p", { class: "soft" }, "Questions that you write after the search use what it found."), searchButton("Search", "main"))];
  }
  const searched = research.company || company;
  const changed = searched.trim().toLowerCase() !== company.trim().toLowerCase();
  const groups = Object.entries(KINDS).map(([kind, name]) => [name, research.findings.filter((f) => f.kind === kind)]).filter(([, group]) => group.length);
  return [title,
    changed && h("p", { class: "note" }, `These findings are for ${searched}. The company is now ${company}. Search again to replace them.`),
    h("div", { class: "columns wide-first" },
      h("div", { class: "stack" }, !groups.length && h("p", { class: "card" }, "Nothing with a source was found."),
        groups.map(([name, group]) => h("section", { class: "card" }, h("h2", null, name, h("span", { class: "tally" }, group.length)), h("ul", { class: "plain lines" }, group.map(finding))))),
      h("section", { class: "card" }, h("h2", null, "About this search"),
        h("p", null, `${plural(research.findings.length, "finding")} for ${searched}, searched on ${day(research.created_at)}.`),
        research.note && h("p", { class: "note" }, research.note),
        h("p", { class: "soft" }, "Read the linked pages before you rely on a finding."),
        research.searches.length > 0 && [h("h3", { class: "caption" }, "Searches"), h("ul", { class: "bullets" }, research.searches.map((s) => h("li", null, s)))],
        h("div", null, searchButton("Search again", changed ? "main" : ""))))];
}
