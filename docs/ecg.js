// Heart-monitor paper. Everything is a pure function of time, so the page and the video draw the same.

export const INK = "#17181c", RED = "#c8102e", BLUE = "#1f3fa8";

// One heartbeat: P wave, QRS spike, T wave. p runs from 0 to 1.
const bump = (p, at, width, height) => height * Math.exp(-(((p - at) / width) ** 2));
const beat = p => bump(p, .18, .025, .12) - bump(p, .255, .010, .10) + bump(p, .28, .012, 1)
  - bump(p, .305, .012, .24) + bump(p, .48, .045, .26);

export const hash = (text, n = 0) => {
  let h = 2166136261 ^ n;
  for (const c of String(text)) h = Math.imul(h ^ c.charCodeAt(0), 16777619);
  h ^= h >>> 15; h = Math.imul(h, 2246822507); h ^= h >>> 13;
  return (h >>> 0) / 4294967296;
};

// Height of the line at time t. `woke` is when the shock came (null: never), `share` how many tests are alive.
export function pulse(t, { id = "", woke = -1e9, share = 1 } = {}) {
  const drift = .012 * Math.sin(t * 1.7 + hash(id) * 6) + .006 * Math.sin(t * 7.3);
  if (woke === null || t < woke) return drift;
  const since = t - woke;
  if (since < .5) { // the shock itself: up, down, silence
    return since < .06 ? 1.25 * since / .06 : since < .16 ? 1.25 - 2.3 * (since - .06) / .1 : -1.05 * Math.exp(-(since - .16) * 16);
  }
  const rate = 1.05 + hash(id, 1) * .5; // beats a second
  const at = (since - .5) * rate, n = Math.floor(at);
  const strength = (.4 + .6 * share) * Math.min(1, .55 + n * .15);
  const missed = share < .6 && hash(id, n + 7) > .45 + share; // a weak patient skips beats
  return drift + (missed ? 0 : strength * beat(at - n));
}

// The strip: paper that moves left under a pen that stands still.
export function strip(canvas, t, patient, { speed = 90, moving = true, line = 2.2, pen = .94, square = 11, low = .3 } = {}) {
  const dpr = Math.min(2, window.devicePixelRatio || 1), w = canvas.clientWidth, h = canvas.clientHeight;
  if (!w || !h) return;
  if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(h * dpr)) {
    canvas.width = Math.round(w * dpr); canvas.height = Math.round(h * dpr);
  }
  const g = canvas.getContext("2d");
  g.setTransform(dpr, 0, 0, dpr, 0, 0);
  g.clearRect(0, 0, w, h);
  const shift = moving ? (t * speed) % (square * 5) : 0;
  for (const [step, alpha] of [[square, .16], [square * 5, .34]]) {
    g.strokeStyle = `rgba(214,84,70,${alpha})`; g.lineWidth = 1; g.beginPath();
    for (let x = -shift % step; x < w; x += step) { g.moveTo(Math.round(x) + .5, 0); g.lineTo(Math.round(x) + .5, h); }
    for (let y = 0; y < h; y += step) { g.moveTo(0, Math.round(y) + .5); g.lineTo(w, Math.round(y) + .5); }
    g.stroke();
  }
  const base = h * (1 - low), up = h * (.92 - low), end = w * pen;
  const dead = patient.woke === null || t < patient.woke;
  g.lineWidth = line; g.lineJoin = "round"; g.lineCap = "round";
  g.strokeStyle = dead ? RED : INK;
  g.beginPath();
  for (let x = 0; x <= end; x += 1) {
    const y = base - up * pulse(t - (end - x) / speed, patient);
    x ? g.lineTo(x, y) : g.moveTo(x, y);
  }
  g.stroke();
  const y = base - up * pulse(t, patient);
  g.fillStyle = dead ? RED : INK;
  g.beginPath(); g.arc(end, y, line * 1.9, 0, 7); g.fill();
}
