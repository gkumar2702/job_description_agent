// Settings and the state of the things this app needs.
import { act, app, button, errorNote, get } from "./app.js";
import { external, h } from "./dom.js";
import { icon } from "./icons.js";
import { inline } from "./markdown.js";
import { resumeBox } from "./resume.js";

const check = () => act("check", async () => { app.state = await get("/api/state"); });
const checkButton = () => [button("Check again", { id: "check", wait: "Checking", does: check }), errorNote("check")];

/** Shown wherever Claude is needed first. */
export function claudeWarning() {
  return !app.state.claude_found && h("p", { class: "note" }, h("span", null,
    "The claude command was not found. The app needs it to read job descriptions and write questions. ",
    h("a", { id: "to-claude", href: "#/settings" }, "How to install it")));
}

/** A message of the app, with its web addresses as links and its commands as code. */
function message(text) {
  return text.split(/(https:\/\/[^\s,]*[^\s,.])/).map((part, n) => (n % 2 ? external(part, part) : inline(part)));
}

/** Why Gmail can't be used yet, and what to do. */
export function gmailSteps() {
  return h("div", { class: "stack prose" },
    h("p", null, message(app.state.gmail.problem || "You are not signed in to Gmail.")),
    h("ul", null,
      h("li", null, "To sign in, run ", h("code", null, "jd-agent gmail-login"), " in the terminal. The sign-in opens in the browser."),
      h("li", null, "If Google refuses your account, add your address as a test user of your Google Cloud project."),
      h("li", null, "Then come back and choose “Check again”.")),
    h("p", { class: "soft" }, "The app only reads email. It never sends, changes or deletes any."),
    h("div", null, checkButton()));
}

function appearance() {
  const now = document.documentElement.dataset.theme ?? "system";
  const choose = (theme) => {
    if (theme === "system") delete document.documentElement.dataset.theme;
    else document.documentElement.dataset.theme = theme;
    try {
      localStorage.setItem("theme", theme);
    } catch {
      // Storage is blocked: the choice lasts until the page is closed.
    }
  };
  return h("fieldset", { class: "segments" }, h("legend", null, "Colours"),
    [["system", "Same as the system"], ["light", "Light"], ["dark", "Dark"]].map(([value, name]) => h("label", null,
      h("input", { type: "radio", name: "theme", id: `theme-${value}`, checked: now === value, onchange: () => choose(value) }), name)));
}

/** What the app needs, in short, for the side of every page. */
export function setupState() {
  const { claude_found: found, gmail, resume } = app.state;
  return [["Claude", found, found ? "Ready" : "Not found"], ["Gmail", gmail.signed_in, gmail.signed_in ? "Signed in" : "Not signed in"], ["Resume", resume, resume ? "Added" : "Not added"]];
}

const state = (good, text) => h("span", { class: `label ${good ? "mark-yes" : "mark-partly"}` }, icon(good ? "yes" : "warning"), text);

export function settingsPage() {
  const { claude_found: found, model, version } = app.state;
  const [claude, gmail, resume] = setupState();
  const section = (name, [, good, text] = [], ...content) => h("section", { class: "card" }, h("div", { class: "head" }, h("h2", null, name), text && state(good, text)), content);
  return h("div", { class: "page" },
    h("h1", { tabindex: "-1" }, "Settings"),
    h("div", { class: "columns" }, h("div", { class: "stack" }, section("Claude", claude, found
      ? h("p", null, "The claude command was found. Model: ", h("code", null, model), ". The calls count towards the usage limit of your Claude plan.")
      : h("div", { class: "stack" },
        h("p", null, "The claude command was not found. Without it, the app can't read job descriptions or write questions."),
        h("p", null, "Install ", external("https://claude.com/claude-code", "Claude Code"), ", run ", h("code", null, "claude"),
          " once to sign in, then start this app again."))),
    section("Gmail", gmail, gmail[1]
      ? h("div", { class: "stack" }, h("p", null, "The app can only read email. It never sends, changes or deletes any."),
        h("p", null, "To sign out, run ", h("code", null, "jd-agent gmail-logout"), " in the terminal."))
      : gmailSteps())),
    h("div", { class: "stack" }, section("Resume", resume, resumeBox()), section("Appearance", undefined, appearance()))),
    h("p", { class: "soft" }, `JD Agent ${version}`));
}
