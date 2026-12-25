// Read-only survey of one frame: option groups, question-text candidates, buttons.
() => {
  const clean = (s) => (s || "").replace(/\s+/g, " ").trim();
  const visible = (el) => el.getClientRects().length > 0 && getComputedStyle(el).visibility !== "hidden";
  const steady = (s) => !!s && !/\d/.test(s);   // digits usually mean a per-question id
  const count = (css) => { try { return document.querySelectorAll(css).length; } catch { return 0; } };
  const selector = (el) => {
    const parts = [];
    for (let n = el; n && n !== document.documentElement; n = n.parentElement) {
      if (steady(n.id)) { parts.unshift("#" + CSS.escape(n.id)); break; }
      const name = n.getAttribute("name");
      const byName = steady(name) ? `${n.tagName.toLowerCase()}[name="${CSS.escape(name)}"]` : "";
      if (byName && count(byName) === 1) { parts.unshift(byName); break; }
      if (n === document.body) { parts.unshift("body"); break; }
      const same = [...n.parentElement.children].filter((c) => c.tagName === n.tagName);
      parts.unshift(n.tagName.toLowerCase() + (same.length > 1 ? `:nth-of-type(${same.indexOf(n) + 1})` : ""));
    }
    return parts.join(" > ");
  };
  const ancestor = (els) => {
    let box = els[0].parentElement;
    while (box && !els.every((e) => box.contains(e))) box = box.parentElement;
    return box || document.body;
  };

  const groups = [];
  for (const type of ["radio", "checkbox"]) {
    const byName = new Map();
    for (const el of document.querySelectorAll(`input[type=${type}]`)) {
      if (!visible(el) && !(el.labels && [...el.labels].some(visible))) continue;
      byName.set(el.name, [...(byName.get(el.name) || []), el]);
    }
    for (const [name, els] of byName) {
      if (els.length < 2) continue;
      const css = steady(name) ? `input[type=${type}][name="${CSS.escape(name)}"]`
                               : `${selector(ancestor(els))} input[type=${type}]`;
      groups.push({ kind: type, css, els });
    }
  }
  for (const el of document.querySelectorAll("select")) {
    if (visible(el) && [...el.options].filter((o) => o.value.trim()).length > 1) {
      groups.push({ kind: "dropdown", css: selector(el), els: [el] });
    }
  }

  const leaves = [...document.body.querySelectorAll("*")].filter((el) =>
    visible(el) && !el.closest("nav,header,footer,script,style,button,a,select,label") &&
    ([...el.childNodes].some((n) => n.nodeType === 3 && clean(n.nodeValue)) || el.tagName === "TEXTAREA"));
  const questionsFor = (g) => {
    const first = g.els[0], found = new Map();
    const add = (el) => {
      const text = clean(el.tagName === "TEXTAREA" ? el.value : el.innerText);
      if (text && !found.has(selector(el))) found.set(selector(el), text.slice(0, 300));
    };
    const before = leaves.filter((el) => el.contains(first) ||
      el.compareDocumentPosition(first) & Node.DOCUMENT_POSITION_FOLLOWING);
    before.slice(-8).forEach(add);
    const form = first.closest("form,fieldset");
    if (form) add(form);
    // A question mark, reasonable length, and closeness to the options rank higher.
    return [...found].map(([css, text], i) => ({
      css, text, score: (/[?؟]/.test(text) ? 5 : 0) + Math.min(text.length, 100) / 25 + i / 4 - (form && css === selector(form) ? 4 : 0),
    })).sort((a, b) => b.score - a.score).slice(0, 6);
  };

  return {
    groups: groups.map((g) => ({
      kind: g.kind, css: g.css, count: g.els[0].tagName === "SELECT" ? g.els[0].options.length : g.els.length,
      questions: questionsFor(g),
    })),
    buttons: [...document.querySelectorAll("button, input[type=submit], input[type=button], a, [role=button]")]
      .filter(visible).map((el) => ({ text: clean(el.innerText || el.value || el.getAttribute("aria-label")), css: selector(el) }))
      .filter((b) => b.text),
    feedback: leaves.filter((el) => /\b(in)?correct\b|\bwrong\b|right answer|إجابة|صحيح|خاطئ|خطأ/i.test(el.innerText || ""))
      .map((el) => ({ css: selector(el), text: clean(el.innerText).slice(0, 200) })).slice(0, 6),
  };
}
