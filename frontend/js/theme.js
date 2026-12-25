// First script of every page. It runs before the first paint, so the page never flashes in the wrong theme or jumps when the menu is folded.
(() => {
  const saved = (key) => { try { return localStorage.getItem(key); } catch { return null; } }; // storage blocked: use the defaults
  const root = document.documentElement, narrow = matchMedia("(max-width: 1280px)");
  const rail = () => { root.dataset.rail = narrow.matches ? saved("qs-rail-narrow") || "mini" : saved("qs-rail") || "full"; }; // tablets and small windows start with the folded menu
  root.dataset.theme = saved("qs-look") || "light";
  rail();
  narrow.addEventListener("change", rail);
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
