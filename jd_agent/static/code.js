// Code blocks: a label, a copy button and simple colouring for SQL and Python.
import { announce } from "./app.js";
import { h } from "./dom.js";
import { icon } from "./icons.js";

const WORDS = {
  sql: new Set(("select from where group by order having join left right inner outer full cross on using as and or not in is null like between case when then else end "
    + "with recursive distinct union all except intersect insert into values create table view index primary key references update set delete limit offset over partition rows range "
    + "preceding following unbounded current row asc desc exists cast int integer text real date varchar").split(" ")),
  python: new Set(("def return if elif else for while in not and or is none true false import from as class with try except finally raise yield lambda pass break continue "
    + "assert del global nonlocal async await").split(" ")),
};
// Comment, text, number, word
const TOKENS = {
  sql: /(--[^\n]*|\/\*[\s\S]*?\*\/)|('(?:[^']|'')*')|(\b\d+(?:\.\d+)?\b)|([A-Za-z_]\w*)/g,
  python: /(#[^\n]*)|("""[\s\S]*?"""|'''[\s\S]*?'''|"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*')|(\b\d+(?:\.\d+)?\b)|([A-Za-z_]\w*)/g,
};
const NAMES = { sql: "SQL", python: "Python" };

function coloured(text, language) {
  if (!TOKENS[language]) return text;
  const nodes = [];
  let at = 0;
  for (const found of text.matchAll(TOKENS[language])) {
    const [all, comment, string, number, word] = found;
    const kind = comment ? "comment" : string ? "string" : number ? "number" : WORDS[language].has(word.toLowerCase()) ? "word" : "";
    if (!kind) continue;
    nodes.push(text.slice(at, found.index), h("span", { class: `code-${kind}` }, all));
    at = found.index + all.length;
  }
  return [...nodes, text.slice(at)];
}

export function code(text, label = "Code", language = "") {
  const copy = async (e) => {
    const name = e.currentTarget.lastChild;
    try {
      await navigator.clipboard.writeText(text);
      name.data = "Copied";
    } catch {
      name.data = "Copying is blocked";
    }
    announce(name.data);
    setTimeout(() => { name.data = "Copy"; }, 2000);
  };
  return h("div", { class: "code" },
    h("div", { class: "code-head" }, h("span", null, NAMES[language] ? `${label} (${NAMES[language]})` : label),
      h("button", { type: "button", class: "copy", "aria-label": `Copy: ${label}`, onclick: copy }, icon("copy"), "Copy")),
    h("pre", { class: language === "sql" ? "wraps" : null, tabindex: "0", role: "group", "aria-label": label }, h("code", null, coloured(text, language))));
}
