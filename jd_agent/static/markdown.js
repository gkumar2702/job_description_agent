// A small Markdown renderer for answers. It creates nodes and never parses HTML.
// It knows paragraphs, headings, lists, bold, italic, inline code and fenced code. Everything else stays text.
import { code } from "./code.js";
import { h } from "./dom.js";

const FENCE = /^\s*(`{3,}|~{3,})\s*(\w*)/;
const ITEM = /^(\s*)(?:([-*+])|(\d{1,9})[.)])\s+(.*)$/;
const HEADING = /^#{1,6}\s+(.*?)\s*#*$/;
// Python's 2**3 and SQL's COUNT(*) must stay as they are.
const INLINE = /(`+)(.+?)\1(?!`)|(?<!\w)\*\*(?=\S)(.+?)(?<=\S)\*\*(?!\w)|(?<![\w*(])\*(?=[\w"'])([^*]*[^\s*])\*(?!\w)/s;

export function inline(text) {
  const nodes = [];
  let rest = text;
  for (let found = INLINE.exec(rest); found; found = INLINE.exec(rest)) {
    nodes.push(rest.slice(0, found.index));
    if (found[2] !== undefined) nodes.push(h("code", null, found[2].trim() || found[2]));
    else if (found[3] !== undefined) nodes.push(h("strong", null, inline(found[3])));
    else nodes.push(h("em", null, inline(found[4])));
    rest = rest.slice(found.index + found[0].length);
  }
  nodes.push(rest);
  return nodes;
}

/** Reads list lines from `start`. Returns the list and the index after it. */
function list(lines, start) {
  const first = ITEM.exec(lines[start]);
  const indent = first[1].length;
  const ordered = first[3] !== undefined;
  const node = h(ordered ? "ol" : "ul", { start: ordered && first[3] !== "1" ? first[3] : null });
  let at = start;
  while (at < lines.length) {
    const item = ITEM.exec(lines[at]);
    if (!item || item[1].length < indent || (item[1].length < indent + 2 && (item[3] !== undefined) !== ordered)) break;
    if (item[1].length >= indent + 2 && node.lastChild) {
      const [inner, next] = list(lines, at);
      node.lastChild.append(inner);
      at = next;
      continue;
    }
    const words = [item[4]];
    at += 1;
    while (at < lines.length && lines[at].trim() && !ITEM.test(lines[at]) && !FENCE.test(lines[at]) && !HEADING.test(lines[at])) {
      words.push(lines[at].trim());
      at += 1;
    }
    node.append(h("li", null, inline(words.join(" "))));
    let next = at; // blank lines between items don't end the list
    while (next < lines.length && !lines[next].trim()) next += 1;
    if (next > at && next < lines.length && ITEM.test(lines[next])) at = next;
  }
  return [node, at];
}

export function markdown(text) {
  const lines = String(text).replaceAll("\r\n", "\n").split("\n");
  const box = h("div", { class: "prose" });
  let at = 0;
  while (at < lines.length) {
    const line = lines[at];
    const fence = FENCE.exec(line);
    if (!line.trim()) {
      at += 1;
    } else if (fence) {
      const indent = line.search(/\S/);
      const body = [];
      for (at += 1; at < lines.length && !lines[at].trim().startsWith(fence[1]); at += 1) {
        body.push(lines[at].slice(Math.min(indent, Math.max(0, lines[at].search(/\S/)))));
      }
      at += 1;
      box.append(code(body.join("\n"), "Code", fence[2].toLowerCase()));
    } else if (HEADING.test(line)) {
      box.append(h("p", { class: "subhead" }, inline(HEADING.exec(line)[1])));
      at += 1;
    } else if (ITEM.test(line)) {
      const [node, next] = list(lines, at);
      box.append(node);
      at = next;
    } else {
      const words = [];
      while (at < lines.length && lines[at].trim() && !ITEM.test(lines[at]) && !FENCE.test(lines[at]) && !HEADING.test(lines[at])) {
        words.push(lines[at].trim());
        at += 1;
      }
      box.append(h("p", null, inline(words.join(" "))));
    }
  }
  return box;
}
