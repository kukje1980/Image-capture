// -- the mouse: what a click and a double click are (0.13.95) ------------------------------------------------------
// A double click on ``e`` is one only when both its presses came down on it: ▶ clicked quickly up to the last photo,
// or a cell's ✕ clicked twice, goes away under the mouse, and the next click came down on the photo there — as the
// second of a double click, which left the page for another. ``first``: where the run of quick presses began
let first = null, prev = null, last = null;                // (each {on, x, y, t}; first: the element)
document.addEventListener("pointerdown", e => {
  if (!last || e.timeStamp - last.t > 500 || Math.hypot(e.clientX - last.x, e.clientY - last.y) > 8) first = e.target;
  prev = last;
  last = {on: e.target, x: e.clientX, y: e.clientY, t: e.timeStamp};
}, true);
export const doubleOn = e => !!(prev && e.contains(prev.on) && e.contains(last.on) && e.contains(first));
export const DOUBLE_MS = 250;                              // two clicks closer than this on one pin: a double click

// A list drawn anew while the button is down on it loses the click (it ends on a row that is gone): what a change
// on another computer draws waits until the button is let go — 3 s at most
let down = false, waiting = [];
const letGo = () => { down = false; const w = waiting; waiting = []; for (const f of w) f(); };
document.addEventListener("pointerdown", e => { if (e.isTrusted) down = true; }, true);
for (const up of ["pointerup", "pointercancel"]) document.addEventListener(up, () => setTimeout(letGo, 0), true);   // (after its click)
document.addEventListener("pointermove", e => { if (down && !e.buttons) letGo(); }, true);     // (let go outside the page)
export const released = () => down ? new Promise(r => { waiting.push(r); setTimeout(r, 3000); }) : Promise.resolve();
