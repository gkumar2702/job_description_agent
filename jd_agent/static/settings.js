// Settings and the state of the things this app needs.
import { act, app, button, errorNote, get } from "./app.js";
import { day, external, h } from "./dom.js";
import { icon } from "./icons.js";
import { inline } from "./markdown.js";
import { resumeBox } from "./resume.js";

const check = () => act("check", async () => { app.state = await get("/api/state?check=true"); });
const checkButton = (id) => [button("Check again", { id, action: "check", wait: "Checking", does: check }), errorNote("check")];

/** Shown wherever Claude is needed first. */
export function claudeWarning() {
  const { claude } = app.state;
  if (claude !== "missing" && claude !== "signed_out") return null;
  return h("p", { class: "note" }, h("span", null, claude === "missing" ? "The claude command was not found." : "Claude is not signed in on this computer.",
    " The app needs it to read job descriptions and write questions. ",
    h("a", { id: "to-claude", href: "#/settings" }, claude === "missing" ? "How to install it" : "How to sign in")));
}

/** A message of the app, with its web addresses as links and its commands as code. */
function message(text) {
  return text.split(/(https:\/\/[^\s,]*[^\s,.])/).map((part, n) => (n % 2 ? external(part, part) : inline(part)));
}

/** Why Gmail can't be used yet, and what to do. */
export function gmailSteps() {
  return h("div", { class: "stack prose" },
    h("p", null, message(app.state.gmail.problem)),
    h("p", { class: "soft" }, "You connect it once, on the Claude website. The app only searches and reads email. It never sends, changes or deletes any."),
    h("div", null, checkButton("check-gmail")));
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

const CLAUDE = { ready: "Signed in", signed_out: "Not signed in", missing: "Not found", unknown: "Installed" };

/** What the app needs, in short, for the side of every page. */
export function setupState() {
  const { claude, gmail, resume } = app.state;
  return [["Claude", claude === "ready" || claude === "unknown", CLAUDE[claude]], ["Gmail", gmail.connected !== false, gmail.connected ? "Connected" : gmail.connected === null ? "Checking" : "Not connected"], ["Resume", resume, resume ? "Added" : "Not added"]];
}

const state = (good, text) => h("span", { class: `label ${good ? "mark-yes" : "mark-partly"}` }, icon(good ? "yes" : "warning"), text);

export function settingsPage() {
  const { claude: status, model, version } = app.state;
  const [claude, gmail, resume] = setupState();
  const section = (name, [, good, text] = [], ...content) => h("section", { class: "card" }, h("div", { class: "head" }, h("h2", null, name), text && state(good, text)), content);
  return h("div", { class: "page" },
    h("h1", { tabindex: "-1" }, "Settings"),
    h("div", { class: "columns" }, h("div", { class: "stack" }, section("Claude", claude, claude[1]
      ? h("p", null, "Model: ", h("code", null, model), ". The calls count towards the usage limit of your Claude plan.",
        status === "unknown" && " The app could not check whether you are signed in.")
      : h("div", { class: "stack" },
        h("p", null, status === "missing" ? "The claude command was not found." : "Claude is not signed in on this computer.",
          " Without it, the app can't read job descriptions or write questions."),
        status === "missing" ? h("p", null, "Install ", external("https://claude.com/claude-code", "Claude Code"), ", run ", h("code", null, "claude"), " once to sign in, then choose “Check again”.")
          : h("p", null, "Run ", h("code", null, "claude"), " in the terminal, sign in, then choose “Check again”."),
        h("div", null, checkButton("check-claude")))),
    section("Gmail", gmail, gmail[1]
      ? h("div", { class: "stack" },
        app.state.gmail.way === "google" ? h("p", null, "Connected through your Google sign-in. To sign out, run ", h("code", null, "jd-agent gmail-logout"), " in the terminal.")
          : h("p", null, "Connected through your Claude account. Claude sees the emails that the app lists or opens. Each search uses a little of your Claude plan."),
        h("p", { class: "soft" }, "The app only searches and reads email. It never sends, changes or deletes any."))
      : gmailSteps())),
    h("div", { class: "stack" }, section("Resume", resume, resumeBox()), section("Backup", undefined, h("div", { class: "stack" },
      h("p", null, app.state.backup ? `Last backup: ${day(app.state.backup)}.` : "The first backup is made tomorrow, or when you next start the app."),
      h("p", { class: "soft" }, "The app copies your jobs, answers and resume once a day to ", h("code", null, "~/.jd-agent/backups"), " and keeps the last 7 copies. What you delete stays in these copies until they are replaced."))),
      section("Appearance", undefined, appearance()))),
    h("p", { class: "soft" }, `JD Agent ${version}`));
}
