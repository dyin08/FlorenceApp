/* The shared visit page: tap a line to see the clause excerpts behind it. */
(() => {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const el = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text != null) n.textContent = text; return n; };
  function close() { $("sheet").hidden = true; $("scrim").hidden = true; }
  function show(node) {
    let src = [];
    try { src = JSON.parse(node.dataset.src || "[]"); } catch (e) { src = []; }
    $("sheet-title").textContent = "Where this came from";
    const body = $("sheet-body");
    body.replaceChildren();
    const ul = el("ul", "sources");
    for (const s of src) {
      const li = el("li");
      li.appendChild(el("q", "", s.text));
      if (s.at) li.appendChild(el("span", "src-at", s.at));
      ul.appendChild(li);
    }
    body.appendChild(ul);
    body.appendChild(el("p", "muted", "Only the part of each text behind this line is shown."));
    $("sheet").hidden = false;
    $("scrim").hidden = false;
    $("sheet-close").focus();
  }
  document.addEventListener("click", (e) => { const n = e.target.closest(".has-src"); if (n) show(n); });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") close();
    if (e.key !== "Enter" && e.key !== " ") return;
    const n = e.target.closest && e.target.closest(".has-src");
    if (n) { e.preventDefault(); show(n); }
  });
  $("sheet-close").addEventListener("click", close);
  $("scrim").addEventListener("click", close);
})();
