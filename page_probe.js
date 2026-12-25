// Runs inside each portal frame. Reads the page and records the answers the user
// submits. It never selects an option and never clicks anything.
({ cfg, ack }) => {
  const QUEUE = "__mcq_companion_queue";
  const clean = (s) => (s || "").replace(/[ \t\u00a0]+/g, " ").replace(/ *\n */g, "\n").replace(/\n{2,}/g, "\n").trim();
  const norm = (s) => clean(s).replace(/\s+/g, " ").toLowerCase();
  const visible = (el) => !!el && el.getClientRects().length > 0 && getComputedStyle(el).visibility !== "hidden";
  const all = (css, root = document) => { try { return css ? [...root.querySelectorAll(css)] : []; } catch { return []; } };
  const CLICKABLE = "button, input[type=submit], input[type=button], a, [role=button]";
  const labelOf = (el) => norm(el.innerText || el.value || el.getAttribute("aria-label"));
  const isControl = (el, css, text) => {
    try { if (css && !el.matches(css)) return false; } catch { return false; }
    return text ? labelOf(el).includes(norm(text)) : !!css;
  };
  const control = (css, text) => all(CLICKABLE).find((el) => visible(el) && isControl(el, css, text));

  // Text of `root` in reading order, stopping at `stop`.
  const BLOCK = /^(P|DIV|LI|TR|H[1-6]|SECTION|FIELDSET|LEGEND|PRE|UL|OL|TABLE|LABEL)$/;
  const SKIP = /^(SCRIPT|STYLE|NOSCRIPT|SELECT|BUTTON|TEMPLATE)$/;
  const textBefore = (root, stop) => {
    let out = "", done = false;
    const walk = (node) => {
      if (done) return;
      if (stop && node === stop) { done = true; return; }
      if (node.nodeType === 3) { out += node.nodeValue.replace(/\s+/g, " "); return; }
      if (node.nodeType !== 1 || SKIP.test(node.tagName)) {
        if (stop && node.contains && node.contains(stop)) done = true;
        return;
      }
      if (node.tagName === "BR") { out += "\n"; return; }
      if (node !== root && getComputedStyle(node).display === "none") return;
      if (node.tagName === "TEXTAREA") { out += "\n" + node.value + "\n"; return; }
      const block = BLOCK.test(node.tagName);
      if (block) out += "\n";
      for (const child of node.childNodes) walk(child);
      if (block && !done) out += "\n";
    };
    walk(root);
    return clean(out);
  };

  const optionText = (input) => {
    const label = (input.labels && input.labels[0]) || input.closest("label");
    if (label && clean(label.innerText)) return clean(label.innerText);
    let text = "";
    for (let n = input.nextSibling; n; n = n.nextSibling) {
      if (n.nodeType === 1 && (n.matches("input,select,button") || n.querySelector("input,select,button"))) break;
      if (n.nodeType === 1 && n.tagName === "BR" && clean(text)) break;
      text += n.nodeType === 3 ? n.nodeValue : n.nodeType === 1 ? " " + n.innerText : "";
    }
    if (clean(text)) return clean(text);
    for (let box = input.parentElement; box && box !== document.body; box = box.parentElement) {
      if (box.querySelectorAll("input[type=radio],input[type=checkbox]").length > 1) break;
      if (clean(box.innerText)) return clean(box.innerText);
    }
    return clean(input.getAttribute("aria-label") || "");
  };

  const extract = (c) => {
    const nodes = all(c.options).filter((el) => visible(el) || (el.labels && [...el.labels].some(visible)));
    if (!nodes.length) return null;
    let options, multiple = false;
    if (nodes[0].tagName === "SELECT") {
      multiple = nodes[0].multiple;
      options = [...nodes[0].options]
        .filter((o) => !o.disabled && o.value.trim() !== "" && clean(o.text))
        .map((o) => ({ text: clean(o.text), value: o.value, checked: o.selected }));
    } else {
      multiple = nodes[0].type === "checkbox";
      options = nodes.map((el) => ({ text: optionText(el), value: el.value, checked: el.checked }));
    }
    const root = all(c.question).find(visible);
    if (!root) return null;
    const first = nodes[0];
    const label = first.labels && first.labels[0];
    const stop = label && label.compareDocumentPosition(first) & Node.DOCUMENT_POSITION_FOLLOWING ? label : first;
    const text = textBefore(root, root.contains(stop) ? stop : null);
    return text && options.length > 1 ? { text, options, multiple } : null;
  };

  const readQueue = () => { try { return JSON.parse(sessionStorage.getItem(QUEUE)) || []; } catch { return []; } };
  const writeQueue = (q) => { try { sessionStorage.setItem(QUEUE, JSON.stringify(q.slice(-50))); } catch { /* storage blocked */ } };

  const installed = !!window.__mcqCompanion;
  window.__mcqCompanion = { cfg };
  if (!installed) {
    // Capture phase runs before the portal's own handlers and any navigation.
    // sessionStorage keeps the record across the page load that follows.
    document.addEventListener("click", (event) => {
      const c = window.__mcqCompanion.cfg;
      const el = event.target.closest && event.target.closest(CLICKABLE);
      if (!event.isTrusted || !el || !isControl(el, c.submit_css, c.submit_text)) return;
      const q = extract(c);
      if (!q || !q.options.some((o) => o.checked)) return;
      writeQueue([...readQueue(), { id: `${Date.now()}-${Math.random().toString(36).slice(2)}`, ...q }]);
    }, true);
  }
  if (ack.length) writeQueue(readQueue().filter((s) => !ack.includes(s.id)));

  const body = norm(document.body ? document.body.innerText : "");
  return {
    login: all(cfg.login_password).some(visible) && all(cfg.login_course).some(visible),
    expired: cfg.expired_text.some((t) => body.includes(norm(t))),
    question: extract(cfg),
    feedback: all(cfg.feedback).filter(visible).map((el) => clean(el.innerText)).filter(Boolean).join("\n"),
    hasNext: !!control(cfg.next_css, cfg.next_text),
    submissions: readQueue(),
  };
}
