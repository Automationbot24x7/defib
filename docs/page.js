import { strip } from "./ecg.js";

const LIVE = "https://raw.githubusercontent.com/Automationbot24x7/defib/live/state.json";
const $ = id => document.getElementById(id);
const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
const number = n => n.toLocaleString("en-US");

function tag(name, text, cls) {
  const e = document.createElement(name);
  if (text !== undefined) e.textContent = text;
  if (cls) e.className = cls;
  return e;
}

async function json(url) {
  const r = await fetch(url, { cache: "no-cache" });
  if (!r.ok) throw new Error(r.status);
  return r.json();
}

// ---- the ward ---------------------------------------------------------------------
const beds = [];
const cure = c => c.history.filter(v => v.verdict === "paid").sort((a, b) => b.tests - a.tests)[0];  // the recipe that did most

function bed(c, now) {
  const box = tag("article", undefined, "bed"), head = tag("header"), title = tag("h4", c.name + " ");
  title.append(tag("span", c.version));
  head.append(title, tag("span", `${c.alive} of ${c.tests}`, "count"));
  const canvas = tag("canvas"), won = cure(c), note = tag("p");
  if (won) {
    note.className = "rx";
    note.append(won.recipe, tag("small", `${won.tests} tests by miner ${won.hotkey.slice(0, 6)}, round ${won.round}`));
  } else {
    note.className = "ill";
    note.append(c.complaint || "No pulse.", tag("small", `Worth ${c.price.toFixed(2)} rounds of miner pay` + (c.admitted ? `, admitted in round ${c.admitted}` : "")));
  }
  canvas.setAttribute("role", "img");
  canvas.setAttribute("aria-label", `${c.alive} of ${c.tests} tests alive`);
  box.append(head, canvas, note);
  beds.push({ canvas, patient: { id: c.id, share: c.alive / c.tests, woke: c.alive ? -1e6 : null }, seen: false, drawn: false });
  return box;
}

const watcher = new IntersectionObserver(list => {
  for (const e of list) beds.find(b => b.canvas === e.target).seen = e.isIntersecting;
}, { rootMargin: "100px" });

function fill(id, cases) {
  const list = $(id), more = $(id + "-more");
  list.replaceChildren(...cases.map(bed));
  more.textContent = `Show all ${cases.length}`;
  more.hidden = cases.length <= 12;
  more.onclick = () => { list.classList.add("all"); more.hidden = true; };
}

function show(state) {
  const up = state.cases.filter(cure).sort((a, b) => b.alive / b.tests - a.alive / a.tests);
  const waiting = state.cases.filter(c => !up.includes(c)).sort((a, b) => b.price - a.price || a.alive / a.tests - b.alive / b.tests);
  fill("up", up);
  $("up-title").hidden = !up.length;
  fill("waiting", waiting);
  beds.forEach(b => watcher.observe(b.canvas));
  const sum = key => state.cases.reduce((n, c) => n + c[key], 0);
  const all = state.totals || { patients: state.cases.length, tests: sum("tests"), first_aid: sum("baseline"), alive: sum("alive") };
  $("n-patients").textContent = number(all.patients);
  $("n-tests").textContent = number(all.tests);
  $("n-aid").textContent = number(all.first_aid);
  $("n-now").textContent = number(all.alive);
  const draw = state.draw || {};
  $("draw").hidden = !draw.round;
  if (draw.round) $("draw").textContent = `The randomness that closed round ${draw.round} drew `
    + (draw.drawn.length ? `${draw.drawn.join(", ")}. ` : "nobody: all beds are taken. ")
    + (draw.admitted.length ? `Dead on arrival and admitted: ${draw.admitted.join(", ")}.` : "No new patient among them.");
  const age = Math.max(0, Math.round((Date.now() / 1000 - state.time) / 60));
  $("status").textContent = `Subnet ${state.netuid}, round ${state.round}, block ${number(state.block)}, `
    + (age < 90 ? `${age} ${age === 1 ? "minute" : "minutes"} ago.` : `${Math.round(age / 60)} hours ago.`);
  $("tasks").replaceChildren(...(state.tasks || []).slice(-6).reverse().map(t => {
    const box = tag("article", undefined, "task");
    box.append(tag("code", t.removed), tag("span", t.patient));
    const p = tag("p");
    p.append("Function removed. ", tag("b", number(t.notice)), ` ${t.notice === 1 ? "test notices" : "tests notice"} and must pass again. `,
      tag("b", number(t.keep)), " must keep passing.");
    box.append(p);
    return box;
  }));
  const shows = up.filter(c => c.alive / c.tests > .6 && c.baseline === 0);
  if (shows.length) reel = shows.map(c => ({ ...c, recipe: cure(c).recipe }));
}

// ---- the monitor at the top: a real case, from flat line to heartbeat ---------------
let reel = [{ id: "google-cloud-os-login-0.3.0", name: "google-cloud-os-login", version: "0.3.0", released: "2020-05-13",
  tests: 12, alive: 12, complaint: "ModuleNotFoundError: No module named 'mock'", recipe: "3.8 | 2021-05-13 | mock" }];
const TYPE = 1.6, SHOCK = 3.6, LENGTH = 11;
let turn = -1;

function hero(t) {
  const n = Math.floor(t / LENGTH), at = t - n * LENGTH, c = reel[n % reel.length];
  if (n !== turn) {
    turn = n;
    $("h-name").textContent = `${c.name} ${c.version}`;
    $("h-born").textContent = `released ${c.released}`;
    $("h-of").textContent = ` of ${c.tests} tests alive`;
  }
  const typed = Math.round(c.recipe.length * Math.min(1, Math.max(0, (at - TYPE) / 1.4)));
  $("h-recipe").textContent = c.recipe.slice(0, typed) + (at > TYPE && typed < c.recipe.length ? "▌" : "");
  $("h-says").textContent = at < SHOCK ? c.complaint || "" : "";
  $("h-count").textContent = Math.round(c.alive * Math.min(1, Math.max(0, (at - SHOCK - .5) / 1.6)));
  strip($("hero"), at, { id: c.id, woke: SHOCK, share: c.alive / c.tests }, { speed: 190, line: 3.2, square: 14, pen: .9 });
}

const start = performance.now();
function frame(now) {
  const t = still ? 9 : (now - start) / 1000;
  hero(t);
  for (const b of beds) {
    const lives = b.patient.woke !== null;
    if (b.seen && (lives || !b.drawn)) {
      strip(b.canvas, t + 40, b.patient, { moving: lives });
      b.drawn = true;
    }
  }
  if (!still) requestAnimationFrame(frame);
  else setTimeout(() => requestAnimationFrame(frame), 500);
}
addEventListener("resize", () => beds.forEach(b => b.drawn = false));

json("attacks.json").then(({ attacks }) => $("attack-list").replaceChildren(...attacks.map(a => {
  const row = tag("div");
  row.append(tag("b", a.attack), tag("span", a.how), tag("span", a.why));
  return row;
}))).catch(() => {});
json(LIVE).catch(() => json("state.json")).then(show).catch(() => $("status").textContent = "The live feed is out of reach right now.");
requestAnimationFrame(frame);
