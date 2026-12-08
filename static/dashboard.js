// The paired dashboard's one script. Tabs change without it: the styles follow the # in the address.
// It sends the forms and reads the page again behind the scenes, so nothing waits for a page to load.
"use strict";

const REFRESH_MS = 4000;
// The page last read behind the scenes, as Patrick named it: asking with it returns nothing when nothing changed.
let pageVersion = "";
// Counts what was asked of Patrick: an answer that arrives after a newer question is dropped.
let asked = 0;

// Makes the element `from` the same as `to`, touching only what differs: a picture that stays keeps playing,
// and words being typed stay.
function morph(from, to) {
  if (from.isEqualNode(to)) return;
  for (const { name } of [...from.attributes]) if (!to.hasAttribute(name)) from.removeAttribute(name);
  for (const { name, value } of to.attributes) if (from.getAttribute(name) !== value) from.setAttribute(name, value);
  const old = [...from.childNodes];
  const next = [...to.childNodes];
  if (old.length !== next.length) {
    from.replaceChildren(...next);
    return;
  }
  old.forEach((node, place) => {
    const other = next[place];
    if (node.nodeType === 1 && other.nodeType === 1 && node.tagName === other.tagName) morph(node, other);
    else if (!node.isEqualNode(other)) node.replaceWith(other);
  });
}

// Asks Patrick for the dashboard; returns the page, or null when there is nothing new to show.
async function read(address, options = {}) {
  const answer = await fetch(address, options);
  if (answer.status === 304) return null;
  if (!answer.ok) throw new Error(`Patrick answered ${answer.status}`);
  const page = new DOMParser().parseFromString(await answer.text(), "text/html");
  if (!page.querySelector(".app")) {
    // No dashboard in the answer: this phone is no longer paired, or Patrick lost its Wi-Fi. Show that page.
    location.replace("/");
    return null;
  }
  page.version = answer.headers.get("ETag") || "";
  return page;
}

// Brings the tabs up to date. After a form or a link, also the message and the dialog the page carries.
function show(page, afterAction) {
  morph(document.querySelector(".topbar"), page.querySelector(".topbar"));
  for (const tab of document.querySelectorAll(".tab")) morph(tab, page.getElementById(tab.id));
  if (!afterAction) return;
  closeOver();
  const app = document.querySelector(".app");
  const snackbar = page.querySelector(".snackbar");
  const scrim = page.querySelector(".scrim");
  if (snackbar) app.append(snackbar);
  if (scrim) {
    app.inert = true;
    document.body.append(scrim);
    scrim.querySelector("[autofocus]")?.focus();
  }
}

// Takes away the message and the dialog.
function closeOver() {
  for (const element of document.querySelectorAll(".snackbar, .scrim")) element.remove();
  document.querySelector(".app").inert = false;
}

function say(problem) {
  closeOver();
  const snackbar = document.createElement("div");
  snackbar.className = "snackbar";
  snackbar.setAttribute("role", "alert");
  snackbar.append(Object.assign(document.createElement("p"), { textContent: problem }));
  document.querySelector(".app").append(snackbar);
}

// A form or a link that asks Patrick something: shows the page it answers with.
async function act(address, options, button) {
  const mine = ++asked;
  button?.setAttribute("aria-busy", "true");
  try {
    const page = await read(address, options);
    if (page && mine === asked) show(page, true);
    return page;
  } catch {
    say("Patrick doesn't answer.");
    return null;
  } finally {
    button?.removeAttribute("aria-busy");
  }
}

document.addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.target;
  const page = await act(form.action, { method: "POST", body: new URLSearchParams(new FormData(form)) }, event.submitter);
  // What was typed has been shown: the field is free for the next words.
  if (page && document.querySelector('.snackbar[role="status"]')) form.reset();
});

document.addEventListener("click", (event) => {
  const link = event.target.closest("a[href]");
  if (!link || link.origin !== location.origin || event.metaKey || event.ctrlKey || event.shiftKey) return;
  if (link.closest(".snackbar, .scrim")) {
    // Dismiss and Cancel: nothing to ask Patrick.
    event.preventDefault();
    closeOver();
  } else if (link.search) {
    // Delete and Forget ask first: the dialog comes with the page.
    event.preventDefault();
    act(link.href, {});
  }
});

// Reads the page again while it is looked at, so what the voice or another phone changed shows up.
async function refresh() {
  if (document.hidden || document.querySelector(".scrim")) return;
  const mine = ++asked;
  try {
    const page = await read("/?refresh=1", pageVersion ? { headers: { "If-None-Match": pageVersion } } : {});
    if (!page || mine !== asked) return;
    pageVersion = page.version;
    show(page, false);
  } catch {
    // Patrick is away for a moment: the next round tries again.
  }
}

// Tells screen readers and the title which tab shows.
function markTab() {
  const tab = document.querySelector(".tab:target") || document.querySelector(".tab");
  for (const link of document.querySelectorAll(".navigation a")) {
    if (link.hash === `#${tab.id}`) {
      link.setAttribute("aria-current", "page");
      document.title = tab.id === "screen" ? "Patrick" : `${link.textContent.trim()} · Patrick`;
    } else {
      link.removeAttribute("aria-current");
    }
  }
}

addEventListener("hashchange", () => {
  // A message belongs to the tab it came up on.
  closeOver();
  markTab();
});
document.addEventListener("visibilitychange", refresh);
setInterval(refresh, REFRESH_MS);
markTab();
// The entrance has played: from here a tab only fades in.
setTimeout(() => document.body.classList.remove("arriving"), 1200);

// Draw. The canvas is Patrick's lights, one dot each. Every change sends them all; while one picture is on
// its way the next waits, and takes whatever was drawn meanwhile.
const canvas = document.querySelector("#draw canvas");
const pen = canvas.getContext("2d", { willReadFrequently: true });
// The light the finger was last on, while it is down.
let fingerAt = null;
let sending = false;
let drawn = false;
let changed = false;

async function sendDrawing() {
  drawn = changed = true;
  if (sending) return;
  sending = true;
  while (changed) {
    changed = false;
    // The canvas keeps red, green, blue and opacity for each light; Patrick takes the three colors.
    const lights = pen.getImageData(0, 0, canvas.width, canvas.height).data;
    const pixels = new Uint8Array((lights.length / 4) * 3);
    for (let light = 0; light < lights.length / 4; light++) pixels.set(lights.subarray(light * 4, light * 4 + 3), light * 3);
    try {
      await fetch("/draw", { method: "POST", body: pixels });
    } catch {
      break;
    }
  }
  sending = false;
}

function lightUnder(event) {
  const box = canvas.getBoundingClientRect();
  return [Math.floor(((event.clientX - box.left) / box.width) * canvas.width), Math.floor(((event.clientY - box.top) / box.height) * canvas.height)];
}

// Colors every light from one to the other, so a fast finger leaves no gaps.
function drawLine([x, y], [toX, toY]) {
  const steps = Math.max(Math.abs(toX - x), Math.abs(toY - y)) || 1;
  pen.fillStyle = document.querySelector("#draw [name=color]:checked").value;
  for (let step = 0; step <= steps; step++) pen.fillRect(Math.round(x + ((toX - x) * step) / steps), Math.round(y + ((toY - y) * step) / steps), 1, 1);
  sendDrawing();
}

function wipe() {
  pen.fillStyle = "#000000";
  pen.fillRect(0, 0, canvas.width, canvas.height);
}

// A photo fills the screen, cut to its shape. It shrinks by halves: in one step it would come out speckled.
async function drawPhoto(file) {
  let picture;
  try {
    picture = await createImageBitmap(file);
  } catch {
    say("That photo can't be read.");
    return;
  }
  let width = Math.min(picture.width, picture.height * (canvas.width / canvas.height));
  let height = width * (canvas.height / canvas.width);
  let [left, top] = [(picture.width - width) / 2, (picture.height - height) / 2];
  while (width > canvas.width * 2) {
    const half = Object.assign(document.createElement("canvas"), { width: Math.ceil(width / 2), height: Math.ceil(height / 2) });
    half.getContext("2d").drawImage(picture, left, top, width, height, 0, 0, half.width, half.height);
    [picture, left, top, width, height] = [half, 0, 0, half.width, half.height];
  }
  pen.drawImage(picture, left, top, width, height, 0, 0, canvas.width, canvas.height);
  sendDrawing();
}

canvas.addEventListener("pointerdown", (event) => {
  canvas.setPointerCapture(event.pointerId);
  fingerAt = lightUnder(event);
  drawLine(fingerAt, fingerAt);
});
canvas.addEventListener("pointermove", (event) => {
  if (!fingerAt) return;
  // A fast finger passes several places between two pictures of the page: all of them count.
  const places = event.getCoalescedEvents?.() ?? [];
  for (const place of places.length ? places : [event]) {
    const light = lightUnder(place);
    drawLine(fingerAt, light);
    fingerAt = light;
  }
});
for (const lifted of ["pointerup", "pointercancel"]) canvas.addEventListener(lifted, () => (fingerAt = null));
document.addEventListener("click", (event) => {
  if (!event.target.closest("[data-clear]")) return;
  wipe();
  sendDrawing();
});
document.addEventListener("change", (event) => {
  if (!event.target.matches('#draw input[type="file"]') || !event.target.files[0]) return;
  drawPhoto(event.target.files[0]);
  // The same photo can be picked again.
  event.target.value = "";
});

// The canvas starts from what was drawn before, unless a finger was faster.
wipe();
fetch("/drawing")
  .then(async (answer) => {
    if (answer.status !== 200) return;
    const pixels = new Uint8Array(await answer.arrayBuffer());
    const picture = pen.createImageData(canvas.width, canvas.height);
    picture.data.fill(255);
    for (let light = 0; light < pixels.length / 3; light++) picture.data.set(pixels.subarray(light * 3, light * 3 + 3), light * 4);
    if (!drawn) pen.putImageData(picture, 0, 0);
  })
  .catch(() => {});
