// The vessel on the live page, drawn on a canvas: the level is the progress of the batch, the colour shows how close the forecast is to a limit,
// and the agitator turns with the measured speed. It draws at most 25 pictures a second and rests while nobody can see it. In calm mode it only draws new values.
import { gentle } from "./scene.js";
import { heat } from "./visuals.js";

const TAU = Math.PI * 2;

export class Vessel {
  constructor(canvas) {
    Object.assign(this, { canvas, ctx: canvas.getContext("2d"), aim: { level: 0, warm: 0.2, rpm: 0 }, now: null, angle: 0, last: 0, marks: [], seen: true });
    this.bubbles = Array.from({ length: 16 }, () => ({ x: Math.random(), y: Math.random(), r: 1.2 + Math.random() * 3.2, v: 0.05 + Math.random() * 0.1 }));
    new ResizeObserver(() => { this.size(); this.paint(0); }).observe(canvas);
    new IntersectionObserver(([e]) => { this.seen = e.isIntersecting; this.wake(); }).observe(canvas);
    document.addEventListener("visibilitychange", () => this.wake());
    this.size();
  }

  size() {
    const { canvas } = this, k = Math.min(1.5, devicePixelRatio || 1);
    canvas.width = Math.round(canvas.clientWidth * k); canvas.height = Math.round(canvas.clientHeight * k);
    this.ctx.setTransform(k, 0, 0, k, 0, 0);
  }

  /** level: 0 to 1, warm: a place on the heat scale, rpm: revolutions per minute, marks: [{ at, name, now }] where the phases begin */
  set(aim) {
    Object.assign(this.aim, aim);
    if (aim.marks) this.marks = aim.marks;
    if (!this.now || gentle) this.now = { ...this.aim, level: gentle ? this.aim.level : 0 };
    this.paint(0);
    this.wake();
  }

  wake() {
    if (gentle || this.running || !this.now || !this.seen || document.hidden) return;
    this.running = true;
    const step = (t) => {
      if (!this.seen || document.hidden || !this.canvas.isConnected) { this.running = false; return; }
      requestAnimationFrame(step);
      if (t - this.last < 39) return;
      const s = Math.min(0.1, (t - this.last) / 1000);
      this.last = t;
      for (const k of ["level", "warm", "rpm"]) this.now[k] += ((this.aim[k] ?? 0) - this.now[k]) * Math.min(1, s * 1.7);
      this.angle = (this.angle + (this.now.rpm / 60) * TAU * s) % TAU;
      this.paint(t / 1000, s);
    };
    requestAnimationFrame(step);
  }

  /** The outline: a cylinder with rounded ends. */
  shape(x, y, w, h, bend) {
    const c = this.ctx;
    c.beginPath();
    c.moveTo(x, y + bend); c.bezierCurveTo(x, y + bend * 0.2, x + w * 0.24, y, x + w / 2, y); c.bezierCurveTo(x + w * 0.76, y, x + w, y + bend * 0.2, x + w, y + bend);
    c.lineTo(x + w, y + h - bend * 1.25); c.bezierCurveTo(x + w, y + h - bend * 0.25, x + w * 0.76, y + h, x + w / 2, y + h); c.bezierCurveTo(x + w * 0.24, y + h, x, y + h - bend * 0.25, x, y + h - bend * 1.25);
    c.closePath();
  }

  paint(t, s = 0) {
    const { ctx: c, canvas, now, marks } = this, W = canvas.clientWidth, H = canvas.clientHeight;
    if (!now || !W) return;
    const w = Math.min(W - 128, H * 0.66), x = 14, y = 58, h = H - y - 10, bend = w * 0.2, mid = x + w / 2, level = Math.max(0.02, Math.min(1, now.level)), top = y + h - level * h * 0.93, hot = heat(now.warm), light = heat(Math.min(1, now.warm + 0.24)), dark = heat(Math.max(0, now.warm - 0.26));
    c.clearRect(0, 0, W, H);
    // jacket and glass
    this.shape(x - 11, y + 24, w + 22, h - 14, bend); c.fillStyle = "rgba(12,11,14,.55)"; c.fill(); c.lineWidth = 2; c.strokeStyle = "rgba(255,255,255,.34)"; c.stroke();
    this.shape(x, y, w, h, bend); c.save(); c.clip();
    let g = c.createLinearGradient(x, 0, x + w, 0); g.addColorStop(0, "rgba(255,255,255,.17)"); g.addColorStop(0.28, "rgba(12,11,14,.35)"); g.addColorStop(0.75, "rgba(12,11,14,.35)"); g.addColorStop(1, "rgba(255,255,255,.12)");
    c.fillStyle = g; c.fillRect(x, y, w, h);
    // the melt with a moving surface
    const swing = Math.min(7, 1.4 + now.rpm / 22), wave = (px, p) => top + Math.sin(px * 0.042 + t * 2.1 + p) * swing * 0.55 + Math.sin(px * 0.021 - t * 1.4 + p) * swing * 0.6;
    const body = (p, fill) => { c.beginPath(); c.moveTo(x, y + h); for (let px = 0; px <= w; px += 7) c.lineTo(x + px, wave(px, p)); c.lineTo(x + w, wave(w, p)); c.lineTo(x + w, y + h); c.closePath(); c.fillStyle = fill; c.fill(); };
    c.globalAlpha = 0.5; body(2.2, light); c.globalAlpha = 1;
    g = c.createLinearGradient(0, top, 0, y + h); g.addColorStop(0, light); g.addColorStop(0.32, hot); g.addColorStop(1, dark); body(0, g);
    g = c.createRadialGradient(mid, y + h * 0.78, 4, mid, y + h * 0.78, w * 0.62); g.addColorStop(0, "rgba(255,240,190,.4)"); g.addColorStop(1, "rgba(255,240,190,0)"); c.fillStyle = g; c.fillRect(x, top, w, y + h - top);
    for (const b of this.bubbles) { // they rise faster when the agitator turns faster
      b.y -= b.v * s * (1 + now.rpm / 70);
      if (b.y < 0) { b.y = 1; b.x = Math.random(); }
      const by = top + 8 + b.y * (y + h - top - 8), bx = x + w * (0.1 + 0.8 * b.x) + Math.sin(t * 1.6 + b.x * 9) * 5;
      if (by > top + 6) { c.beginPath(); c.arc(bx, by, b.r, 0, TAU); c.fillStyle = "rgba(255,246,214,.42)"; c.fill(); }
    }
    // shaft and blades
    c.strokeStyle = "rgba(235,232,228,.85)"; c.lineWidth = 6; c.beginPath(); c.moveTo(mid, y - 8); c.lineTo(mid, y + h * 0.86); c.stroke();
    for (const [at, k] of [[0.56, 0.62], [0.84, 0.74]]) {
      const by = y + h * at, reach = (w / 2) * k, a = Math.cos(this.angle + at * 3), b = Math.sin(this.angle + at * 3);
      for (const [v, z] of [[a, b], [-a, -b], [b, -a], [-b, a]]) { c.beginPath(); c.moveTo(mid, by - 6); c.lineTo(mid + reach * v, by - 6 + z * 7); c.lineTo(mid + reach * v, by + 8 + z * 7); c.lineTo(mid, by + 6); c.closePath(); c.fillStyle = z > 0 ? "rgba(247,244,240,.95)" : "rgba(190,184,180,.6)"; c.fill(); }
      c.fillStyle = "rgba(247,244,240,.95)"; c.fillRect(mid - 9, by - 10, 18, 22);
    }
    c.fillStyle = "rgba(255,255,255,.2)"; c.fillRect(x + w * 0.09, y + bend * 0.7, w * 0.05, h - bend * 2); c.fillStyle = "rgba(255,255,255,.09)"; c.fillRect(x + w * 0.17, y + bend * 0.7, w * 0.022, h - bend * 2);
    c.restore();
    this.shape(x, y, w, h, bend); c.lineWidth = 3; c.strokeStyle = "rgba(255,255,255,.8)"; c.stroke();
    // drive and nozzles
    c.fillStyle = "#d8d4d0"; c.fillRect(mid - 25, y - 14, 50, 13); c.fillStyle = "#8b8794"; c.fillRect(mid - 19, y - 48, 38, 34); c.fillStyle = "#6a6673"; for (let i = 0; i < 4; i += 1) c.fillRect(mid - 19, y - 43 + i * 8, 38, 2.5);
    // the scale: phases as heights beside the glass
    const at = (v) => y + h - v * h * 0.93, sx = x + w + 17;
    c.font = "600 13.5px Archivo, sans-serif"; c.textBaseline = "middle"; c.lineWidth = 1.5;
    marks.forEach((m, i) => { const from = at(m.at), to = at(marks[i + 1]?.at ?? 1); c.strokeStyle = "rgba(255,255,255,.5)"; c.beginPath(); c.moveTo(sx, from); c.lineTo(sx + 9, from); c.stroke(); c.fillStyle = m.now ? "#ffc46b" : "rgba(247,244,240,.8)"; if (from - to > 15) c.fillText(m.name, sx + 14, (from + to) / 2, W - sx - 16); });
    c.strokeStyle = "rgba(255,255,255,.5)"; c.beginPath(); c.moveTo(sx, at(0)); c.lineTo(sx, at(1)); c.moveTo(sx, at(1)); c.lineTo(sx + 9, at(1)); c.stroke();
    c.fillStyle = "#ffc46b"; c.beginPath(); c.moveTo(sx - 2, at(level)); c.lineTo(sx - 13, at(level) - 7); c.lineTo(sx - 13, at(level) + 7); c.closePath(); c.fill();
  }
}
