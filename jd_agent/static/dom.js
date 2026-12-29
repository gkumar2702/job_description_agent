// Builds nodes. Text always becomes a text node, so data can't add markup.

const PROPERTIES = new Set(["value", "checked", "selected", "open"]);

export function h(tag, props, ...children) {
  const node = document.createElement(tag);
  const later = [];
  for (const [name, value] of Object.entries(props ?? {})) {
    if (value === undefined || value === null || value === false) continue;
    if (name.startsWith("on")) node.addEventListener(name.slice(2), value);
    else if (PROPERTIES.has(name)) later.push([name, value]);
    else node.setAttribute(name, value === true ? "" : value);
  }
  node.append(...children.flat(Infinity).filter((c) => c !== undefined && c !== null && c !== false && c !== ""));
  for (const [name, value] of later) node[name] = value; // a select needs its options first
  return node;
}

/** A link to another website, or plain text when the address isn't http(s). */
export function external(url, text) {
  let parsed;
  try {
    parsed = new URL(url);
  } catch {
    return h("span", null, text);
  }
  if (parsed.protocol !== "https:" && parsed.protocol !== "http:") return h("span", null, text);
  return h("a", { href: parsed.href, target: "_blank", rel: "noopener noreferrer" }, text,
    h("span", { class: "unseen" }, " (opens in a new tab)"));
}

export function code(text, label = "Code") {
  return h("pre", { tabindex: "0", role: "group", "aria-label": label }, h("code", null, text));
}

export function plural(count, one, many = `${one}s`) {
  return `${count} ${count === 1 ? one : many}`;
}

export function day(value) {
  const date = new Date(/^\d{4}-\d{2}-\d{2}$/.test(value) ? `${value}T00:00` : value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });
}

/** Days from today to a date such as 2026-01-31. */
export function daysLeft(iso) {
  const [year, month, date] = iso.split("-").map(Number);
  const now = new Date();
  return Math.round((Date.UTC(year, month - 1, date) - Date.UTC(now.getFullYear(), now.getMonth(), now.getDate())) / 86400000);
}

export function daysText(iso) {
  const days = daysLeft(iso);
  if (days === 0) return "today";
  if (days === 1) return "tomorrow";
  if (days === -1) return "yesterday";
  return days > 0 ? `in ${days} days` : `${-days} days ago`;
}
