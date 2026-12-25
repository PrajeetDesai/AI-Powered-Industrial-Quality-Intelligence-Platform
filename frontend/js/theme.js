// First script of every page. It runs before the first paint, so the page never flashes in the wrong theme.
(() => {
  const saved = (key) => { try { return localStorage.getItem(key); } catch { return null; } }; // storage blocked: use the default
  document.documentElement.dataset.theme = saved("qs-look") || "dark";
  // Motion: "full", "gentle" (nothing moves by itself) or "off". Without a choice the system decides. Windows servers ask every browser for less motion, so the page offers to turn it on.
  const motion = document.documentElement.dataset.motion = saved("qs-motion") || (matchMedia("(prefers-reduced-motion: reduce)").matches ? "gentle" : "full");
  if (motion !== "full") return;
  // From page to page the picture moves along the process line: to the right for a later station, to the left for an earlier one.
  document.head.append(Object.assign(document.createElement("style"), { textContent: "@view-transition { navigation: auto; }" }));
  const order = ["index", "batch-monitoring", "live-prediction", "batch-analysis", "actual-vs-predicted", "anomalies", "feature-importance", "model-performance", "reports", "data-management", "settings"];
  const place = (url) => Math.max(0, order.indexOf(new URL(url).pathname.replace(/^\/pages\/|\.html$/g, "")));
  addEventListener("pagereveal", (e) => {
    const from = window.navigation?.activation?.from?.url;
    e.viewTransition?.types.add(from && place(from) > place(location.href) ? "back" : "forward");
  });
  // The browser drops the animation when a page takes long to open or changes twice in a row. The page itself is fine then, so nothing is reported.
  addEventListener("unhandledrejection", (e) => { if (e.reason instanceof DOMException && /transition/i.test(e.reason.message)) { e.preventDefault(); e.stopImmediatePropagation(); } });
})();

// Without one of its scripts or styles a page would stay half empty, for example when the server is just starting.
// It then loads again by itself, at most three times in a row, and after that says so.
(() => {
  const KEY = "qs-retries";
  let tries = 3; // storage blocked: attempts cannot be counted, so none is made
  try { tries = Number(sessionStorage.getItem(KEY)); } catch { /* see above */ }
  let incomplete = false;
  const arrived = (style) => { try { return style.sheet.cssRules.length > 0; } catch { return false; } }; // a missing one has no readable rules
  const forget = () => { try { sessionStorage.removeItem(KEY); } catch { /* nothing was stored */ } };
  const failed = () => {
    if (incomplete) return;
    incomplete = true;
    if (tries < 3) {
      sessionStorage.setItem(KEY, tries + 1);
      setTimeout(() => location.reload(), 500 * 3 ** tries);
      return;
    }
    const bar = document.createElement("div"), again = document.createElement("button");
    bar.setAttribute("role", "alert");
    bar.style.cssText = "position:fixed;inset:0 0 auto;z-index:99;padding:10px 24px;background:#c62d2e;color:#fff;font:600 13px system-ui,sans-serif";
    again.style.cssText = "margin-left:12px;padding:4px 10px;font:inherit;cursor:pointer";
    again.textContent = "Load again";
    again.onclick = () => { forget(); location.reload(); };
    bar.append("This page did not load completely.", again);
    document.documentElement.append(bar);
  };
  addEventListener("error", (e) => { if (e.target.tagName === "SCRIPT") failed(); }, true);
  addEventListener("load", () => {
    if (![...document.querySelectorAll('link[rel="stylesheet"]')].every(arrived)) failed();
    if (!incomplete) forget();
  });
})();
