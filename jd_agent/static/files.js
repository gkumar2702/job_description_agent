// Choosing or dropping a file, for job descriptions and the resume.
import { act, busy, errorNote, setError } from "./app.js";
import { h } from "./dom.js";
import { icon } from "./icons.js";

const MAX_BYTES = 10 * 1024 * 1024;

export function filePicker({ id, label, types, send }) {
  const take = (chosen) => {
    if (!chosen || busy(id)) return;
    if (chosen.size > MAX_BYTES) return setError(id, "The file is larger than 10 MB.");
    const body = new FormData();
    body.append("file", chosen);
    act(id, () => send(body));
  };
  const zone = h("div", {
    class: "drop",
    ondragover: () => zone.classList.add("over"),
    ondragleave: () => zone.classList.remove("over"),
    ondrop: (e) => { zone.classList.remove("over"); take(e.dataTransfer.files[0]); },
  },
  icon("file"), h("label", { for: id }, label),
  h("input", { type: "file", id, accept: types, "aria-describedby": `${id}-help`, onclick: (e) => { if (busy(id)) e.preventDefault(); },
    onchange: (e) => take(e.target.files[0]) }),
  h("p", { class: "soft", id: `${id}-help`, role: "status" }, busy(id) ? "Reading the file" : "Or drop the file here. At most 10 MB."),
  errorNote(id));
  return zone;
}
