// The photograph at the top of a page: the sentence on it, the heat lens under the pointer, the scan when the page opens, and glowing embers.
import { h, fill, group, onScreen } from "./ui.js";
import { photo, PHOTOS } from "./photos.js";

const motion = document.documentElement.dataset.motion; // set in theme.js: full, gentle or off
export const gentle = motion !== "full"; // nothing moves by itself: on computers without a graphics card the processor has to draw every single step
const remember = (choice) => { try { localStorage.setItem("qs-motion", choice); } catch { /* not remembered when storage is blocked */ } };
/** Remembers how much may move and opens the page again. */
export const setMotion = (choice) => { remember(choice); location.reload(); };
const OUT = "cubic-bezier(.16, 1, .3, 1)";

const WORDS = ["No", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine"];
/** 3 becomes "Three" at the start of a sentence, larger numbers stay figures. */
export const word = (n, small = false) => { const w = WORDS[n] ?? group(n); return small ? w.toLowerCase() : w; };

/** Says something in large type on the photo. Parts are plain text or { text, href, tone }. Nothing moves when it still says the same. */
export function say(...parts) {
  const el = document.querySelector(".say"), list = parts.flat().filter(Boolean), key = JSON.stringify(list);
  if (!el || el.dataset.key === key) return;
  el.dataset.key = key;
  const words = [], split = (text) => String(text).split(/(\s+)/).map((t) => { if (!t.trim()) return t; const w = h("span", { class: "w" }, t); words.push(w); return w; });
  el.classList.toggle("long", list.map((p) => p.text ?? p).join("").length > 58);
  fill(el, list.map((p) => (typeof p === "string" ? split(p) : p.href ? h("a", { href: p.href, style: p.tone ? { "--c": `var(--${p.tone})` } : {} }, split(p.text)) : split(p.text))));
  if (!gentle) words.forEach((w, i) => w.animate([{ transform: "translateY(.55em)", opacity: 0 }, { transform: "none", opacity: 1 }], { duration: 560, delay: i * 30, easing: OUT, fill: "backwards" }));
}

/** Counts up to a figure once. The text is complete at once for everyone who does not want motion. */
export function rise(el, value, format) {
  if (gentle || !Number.isFinite(value) || document.hidden) { el.textContent = format(value); return el; }
  const start = performance.now(), run = (now) => {
    const t = Math.min(1, (now - start) / 900), v = value * (1 - (1 - t) ** 4);
    el.textContent = format(t < 1 ? v : value);
    if (t < 1) requestAnimationFrame(run);
  };
  requestAnimationFrame(run);
  return el;
}

/** Sizes the heat picture exactly like the photo, so that both lie on top of each other. */
function heat(scene) {
  const img = h("img", { alt: "", src: photo(scene.dataset.photo, "-heat"), decoding: "async" });
  const fit = () => { img.style.width = `${scene.clientWidth}px`; img.style.height = `${scene.clientHeight}px`; };
  new ResizeObserver(fit).observe(scene);
  fit();
  return img;
}

/** A band of heat runs once over the photo. */
export function sweep(scene) {
  if (gentle || document.documentElement.classList.contains("calm")) return;
  const img = heat(scene), band = h("div", { class: "sweep", "aria-hidden": "true" }, img), run = () => {
    const W = scene.clientWidth, w = band.clientWidth, time = { duration: 1500, easing: "cubic-bezier(.45, 0, .35, 1)", fill: "both" };
    img.animate([{ transform: `translateX(${w}px)` }, { transform: `translateX(${-W}px)` }], time);
    band.animate([{ transform: `translateX(${-w}px)` }, { transform: `translateX(${W}px)` }], time).finished.then(() => band.remove(), () => band.remove());
  };
  scene.append(band);
  (img.complete ? Promise.resolve() : img.decode()).then(run, () => band.remove());
}

/** The round heat lens that follows a mouse over the photo. It hides over text and controls. */
function lens(scene) {
  if (gentle || !matchMedia("(hover: hover) and (pointer: fine)").matches) return;
  let glass, img, x = 0, y = 0, tx = 0, ty = 0, on = false, frame = 0;
  const step = () => {
    x += (tx - x) * 0.24; y += (ty - y) * 0.24;
    if (Math.abs(tx - x) + Math.abs(ty - y) < 0.6) { x = tx; y = ty; }
    glass.style.transform = `translate(${x - 150}px, ${y - 150}px)`;
    img.style.transform = `translate(${150 - x}px, ${150 - y}px)`;
    frame = x === tx && y === ty ? 0 : requestAnimationFrame(step);
  };
  scene.addEventListener("pointermove", (e) => {
    if (!glass) { img = heat(scene); glass = h("div", { class: "lens", "aria-hidden": "true" }, img); scene.append(glass); scene.addEventListener("photochange", () => { img.src = photo(scene.dataset.photo, "-heat"); }); }
    const box = scene.getBoundingClientRect(), free = !e.target.closest("a, button, input, select, label, form, .solid, .say .w");
    tx = e.clientX - box.left; ty = e.clientY - box.top;
    if (!on) { x = tx; y = ty; }
    on = true;
    glass.classList.toggle("on", free);
    frame ||= requestAnimationFrame(step);
  }, { passive: true });
  scene.addEventListener("pointerleave", () => { on = false; glass?.classList.remove("on"); });
}

/** Embers rise from a part of the photo, given in per cent of the scene. */
export function embers(scene, { x = 40, y = 70, w = 30, h: tall = 20, n = 14, dx = 60, dy = -240 } = {}) {
  if (gentle) return;
  const some = (from, to) => from + Math.random() * (to - from);
  scene.append(h("div", { class: "embers", "aria-hidden": "true" }, Array.from({ length: n }, () => h("i", { style: { left: `${some(x, x + w)}%`, top: `${some(y, y + tall)}%`, "--d": `${some(2, 5).toFixed(1)}px`, "--t": `${some(5, 11).toFixed(1)}s`, "--w": `${some(-10, 0).toFixed(1)}s`, "--x": `${some(-dx, dx).toFixed(0)}px`, "--y": `${some(dy * 0.5, dy).toFixed(0)}px` } }))));
}

const credit = (name) => { const [what, who, licence, url] = PHOTOS[name]; return h("a", { class: "credit", href: url, target: "_blank", rel: "noopener", title: `${what}. A symbol photo: it does not show the plant whose data is on this page.` }, `Photo: ${who}, ${licence}`); };

/** Changes the photo of the scene, for example with the phase of a batch. */
export function changePhoto(scene, name) {
  if (scene.dataset.photo === name) return;
  scene.dataset.photo = name;
  const next = h("img", { class: "photo", alt: "", src: photo(name) });
  scene.querySelector(".credit").replaceWith(credit(name));
  scene.dispatchEvent(new Event("photochange"));
  next.decode().catch(() => {}).then(() => {
    if (scene.dataset.photo !== name) return; // the photo changed again in the meantime
    const old = scene.querySelectorAll(".photo"), clear = () => old.forEach((x) => x.remove());
    old[old.length - 1].after(next);
    if (gentle) { clear(); return; }
    next.animate([{ opacity: 0 }, { opacity: 1 }], { duration: 700, easing: "ease-out" }).finished.then(clear, clear);
    sweep(scene);
  });
}

/** Darkens the photo where text stands on it. The styles say how much along the height and the width. With two CSS gradients the browser calculates every pixel of
 *  the window twice, and that takes longer than the photo itself. A small picture of them, stretched over the scene, looks the same and costs a quarter. */
function shade(scene) {
  const N = 64, tile = h("canvas", { width: N, height: N }), c = tile.getContext("2d", { willReadFrequently: true }), box = h("div", { class: "shade", "aria-hidden": "true" });
  const draw = () => {
    const css = getComputedStyle(scene);
    c.clearRect(0, 0, N, N);
    for (const [name, ...ends] of [["--shade-up", 0, N, 0, 0], ["--shade-side", 0, 0, N, 0]]) {
      const g = c.fillStyle = c.createLinearGradient(...ends);
      for (const stop of css.getPropertyValue(name).split(",")) { const [much, at] = stop.trim().split(" "); g.addColorStop(parseFloat(at) / 100, `rgba(12, 11, 14, ${much})`); }
      c.fillRect(0, 0, N, N);
    }
    box.style.backgroundImage = `url(${tile.toDataURL()})`;
  };
  for (const width of [760, 1000]) matchMedia(`(max-width: ${width}px)`).addEventListener("change", draw); // narrow screens have strengths of their own
  draw();
  return box;
}

/** Prepares the scene of the page. */
export function openScene(scene) {
  scene.querySelector(".photo").after(shade(scene));
  scene.append(credit(scene.dataset.photo));
  let chosen = null;
  try { chosen = localStorage.getItem("qs-motion"); } catch { /* storage blocked */ }
  if (gentle && !chosen) scene.append(h("div", { class: "offer" }, "Motion is reduced on this computer.", h("button", { type: "button", onclick: () => setMotion("full") }, "Turn on animations"), h("button", { type: "button", title: "The choice can be changed under Settings.", onclick: (e) => { remember("gentle"); e.currentTarget.parentElement.remove(); } }, "Keep it calm")));
  lens(scene);
  new IntersectionObserver(([e]) => scene.classList.toggle("asleep", !e.isIntersecting)).observe(scene); // nothing moves outside the window
  if (gentle) return;
  onScreen.then(() => { if (!document.hidden) setTimeout(() => sweep(scene), 350); });
  // Computers without a graphics card draw slowly. When the first two seconds run with few frames, the ornaments stop.
  let frames = 0, start = 0;
  const count = (now) => { start ||= now; frames += 1; if (now - start < 2200) requestAnimationFrame(count); else if (!document.hidden && frames < 26) document.documentElement.classList.add("calm"); };
  requestAnimationFrame(count);
}

/** Where a spot of the photo lies inside the scene, in pixels. The photo is cropped by the browser, so the spot moves with the size of the window. */
export function spot(scene, x, y) {
  const img = scene.querySelector(".photo"), W = scene.clientWidth, H = scene.clientHeight, w = img.naturalWidth || 1920, t = img.naturalHeight || 1280, k = Math.max(W / w, H / t);
  const [fx, fy] = getComputedStyle(img).objectPosition.split(" ").map((v) => parseFloat(v) / 100);
  return [(W - w * k) * fx + x * w * k, (H - t * k) * fy + y * t * k];
}
