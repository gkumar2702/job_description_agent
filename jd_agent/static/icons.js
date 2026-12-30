// Line icons on a 24 × 24 grid. They are decoration: the text beside them says the same.
const PATHS = {
  add: "M12 5v14M5 12h14",
  back: "M15 6l-6 6 6 6",
  briefcase: "M4 8h16v11H4zM9 8V5h6v3M4 13h16",
  building: "M5 20V5h9v15M14 10h5v10M3 20h18M8 9h3M8 13h3M8 17h3",
  calendar: "M4 6h16v14H4zM4 10.5h16M8 3.5V7M16 3.5V7",
  check: "M5 12.5l4.5 4.5L19 7.5",
  copy: "M9 9h11v11H9zM5 15H4V4h11v1",
  details: "M6 3.5h12v17H6zM9 8h6M9 12h6M9 16h3",
  download: "M12 4v11M7.5 11l4.5 4.5L16.5 11M5 20h14",
  file: "M7 3.5h7l4 4v13H7zM14 3.5v4h4",
  mail: "M3.5 6h17v12.5h-17zM4 7l8 6 8-6",
  next: "M9 6l6 6-6 6",
  overview: "M4 4h7v9H4zM13 4h7v5h-7zM13 11h7v9h-7zM4 15h7v5H4z",
  paste: "M7 5H5v15.5h14V5h-2M8.5 3.5h7v3h-7zM9 12h6M9 16h4",
  pencil: "M5 19l1-4L16.5 4.5 19.5 7.5 9 18zM14 7l3 3",
  pin: "M12 21c4-5 6.5-8 6.5-11.5a6.5 6.5 0 1 0-13 0C5.5 13 8 16 12 21zM12 11.5a2 2 0 1 0 0-4 2 2 0 0 0 0 4z",
  play: "M8 5l11 7-11 7z",
  practice: "M12 3.5a3 3 0 0 0-3 3v5a3 3 0 0 0 6 0v-5a3 3 0 0 0-3-3zM5.5 11.5a6.5 6.5 0 0 0 13 0M12 18v3",
  questions: "M4 5h16v11.5h-9L7 20v-3.5H4zM10 9.2a2.1 2.1 0 1 1 2.9 2c-.6.3-.9.6-.9 1.2M12 14.3v.1",
  resume: "M5 3.5h14v17H5zM12 10.5a2 2 0 1 0 0-4 2 2 0 0 0 0 4zM8.5 16.5c.3-2.3 1.7-3.5 3.5-3.5s3.2 1.2 3.5 3.5",
  search: "M10.5 17a6.5 6.5 0 1 0 0-13 6.5 6.5 0 0 0 0 13zM15.5 15.5L20 20",
  settings: "M4 7h9M17 7h3M4 17h3M11 17h9M15 9.2a2.2 2.2 0 1 0 0-4.4 2.2 2.2 0 0 0 0 4.4zM9 19.2a2.2 2.2 0 1 0 0-4.4 2.2 2.2 0 0 0 0 4.4z",
  trash: "M5 7h14M10 7V4.5h4V7M7 7l1 13h8l1-13M10.5 11v5M13.5 11v5",
  warning: "M12 4l9 16H3zM12 10v4.5M12 17.2v.1",
  // Marks and states: each has its own shape, so colour is not needed to tell them apart.
  yes: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM8 12.3l2.7 2.7L16 9.5",
  partly: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM8 13c1.3-2 2.7-2 4-1s2.7 1 4-1",
  no: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM9 9l6 6M15 9l-6 6",
  none: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18z",
  running: "M12 3a9 9 0 1 0 9 9",
};
const empty = document.getElementById("icon"); // in index.html

export function icon(name, kind = "") {
  const svg = empty.cloneNode(true);
  svg.removeAttribute("id");
  svg.setAttribute("class", `icon ${name === "running" ? "spin" : ""} ${kind}`);
  svg.firstElementChild.setAttribute("d", PATHS[name]);
  return svg;
}
