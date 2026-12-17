// Window motion for the Assistant panel, in the manner of GNOME's "Magic Lamp" and "Wobbly Windows" effects:
//  - genie(): the window is sucked into (or pours out of) the Assistant button, narrowing to a neck as it goes;
//  - wobble(): a dragged window trails behind the pointer like jelly and settles with a few springy swings.
// Both are decoration. They run on the compositor-friendly properties only (transform, clip-path, opacity), never touch
// the panel's own state, and do nothing when the person asked their system for reduced motion.
(() => {
const calm = () => matchMedia("(prefers-reduced-motion: reduce)").matches;
const clamp = (v, a, b) => Math.min(Math.max(v, a), b);
const smooth = t => t * t * (3 - 2 * t);
const inOut = t => t < .5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2;

// The look of the genie at progress p (0 = the window as it is, 1 = gone into the button), for a window of w x h whose
// target (the button's centre) sits at (tx, ty) in the window's own pixels. Pure, so it can be tested without a browser.
function genieFrame(p, w, h, tx, ty, rows = 14) {
  const fx = clamp(tx / w, 0, 1), fy = clamp(ty / h, 0, 1);
  const scale = [1 - .94 * smooth(clamp(p * 1.05, 0, 1)), 1 - .985 * Math.pow(smooth(p), .8)];
  const pts = [], back = [];
  for (let j = 0; j <= rows; j++) {
    const v = j / rows;
    // rows nearest the button narrow first, so a neck forms there and the rest is drawn down into it
    const delay = Math.abs(v - fy) * .55;
    const pinch = smooth(clamp((p - delay * .6) / (1 - .6 * .55), 0, 1));
    const half = .5 * (1 - .96 * pinch), centre = .5 + (fx - .5) * pinch;
    pts.push(`${((centre - half) * 100).toFixed(2)}% ${(v * 100).toFixed(2)}%`);
    back.unshift(`${((centre + half) * 100).toFixed(2)}% ${(v * 100).toFixed(2)}%`);
  }
  return {scale, clip: `polygon(${pts.concat(back).join(",")})`, opacity: p > .86 ? clamp(1 - (p - .86) / .14, 0, 1) : 1};
}

let running = null;
// Play the genie on `el` towards/away from `target`. dir "out": into the button; "in": out of it. Returns a promise that
// settles when it ends (or at once when there is nothing to animate). Starting another one cancels the first.
function genie(el, target, dir, ms = 420) {
  stop();
  if (calm() || !el.animate || !el.offsetWidth) return Promise.resolve(false);
  const r = el.getBoundingClientRect(), t = target?.getBoundingClientRect();
  const tx = (t && t.width ? t.left + t.width / 2 : innerWidth - 40) - r.left;
  const ty = (t && t.height ? t.top + t.height / 2 : innerHeight - 40) - r.top;
  const frames = [], n = 26;
  for (let i = 0; i <= n; i++) {
    const f = genieFrame(inOut(dir === "out" ? i / n : 1 - i / n), r.width, r.height, tx, ty);
    frames.push({offset: i / n, transform: `scale(${f.scale[0].toFixed(4)}, ${f.scale[1].toFixed(4)})`, clipPath: f.clip, opacity: f.opacity});
  }
  el.style.transformOrigin = `${tx}px ${ty}px`;
  if (dir === "out") el.inert = true;   // going: nothing to click; coming: the caller is about to focus the input
  const a = el.animate(frames, {duration: ms, easing: "linear", fill: "both"});
  running = a;
  const finish = ok => { el.style.transformOrigin = ""; el.inert = false; a.cancel(); if (running === a) running = null; return ok; };
  return a.finished.then(() => finish(true), () => finish(false));
}
function stop() { if (running) { try { running.cancel(); } catch {} running = null; } }

// Wobbly dragging. `grab` is where inside the window it was picked up. Call at(x, y) with the window's top-left every time
// it moves, and release() when it is let go. The far parts lag behind the grab point on a damped spring.
function wobble(el, grabX, grabY) {
  if (calm()) return {at() {}, release() {}};
  let lx = 0, ly = 0, vx = 0, vy = 0, x = null, y = null, held = true, raf = 0;
  const K = .12, C = .13, GAIN = .75, MAX = 70;
  const frame = () => {
    raf = 0;
    const w = el.offsetWidth || 1, h = el.offsetHeight || 1;
    vx += -K * lx - C * vx; vy += -K * ly - C * vy;
    lx = clamp(lx + vx, -MAX, MAX); ly = clamp(ly + vy, -MAX, MAX);
    const still = Math.abs(lx) + Math.abs(ly) + Math.abs(vx) + Math.abs(vy) < .08;
    if (still && !held) { el.style.transform = ""; el.style.transformOrigin = ""; return; }
    el.style.transformOrigin = `${grabX}px ${grabY}px`;
    el.style.transform = `matrix(${1 + lx / w}, ${ly / w}, ${lx / h}, ${1 + ly / h}, 0, 0)`;
    raf = requestAnimationFrame(frame);
  };
  return {
    at(nx, ny) {
      if (x !== null) { lx -= (nx - x) * GAIN; ly -= (ny - y) * GAIN; }
      x = nx; y = ny;
      if (!raf) raf = requestAnimationFrame(frame);
    },
    release() { held = false; if (!raf) raf = requestAnimationFrame(frame); },
  };
}

(window.NC = window.NC || {}).assistantMotion = {genie, genieFrame, stop, wobble};
})();
