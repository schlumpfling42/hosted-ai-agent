// Renders the Markdown that models write. It builds elements and never parses HTML, and it shows images as
// links, so nothing in a message can run code or call another site by itself.

export function el(tag, props = {}, ...children) {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children);
  return node;
}

const INLINE = new RegExp(
  [
    "`([^`]+)`",
    "\\*\\*(.+?)\\*\\*",
    "\\*([^*\\s](?:[^*]*[^*\\s])?)\\*",
    "!?\\[([^\\]]*)\\]\\((https?:\\/\\/[^\\s)]+)\\)",
    "(https?:\\/\\/[^\\s<>)\\]]*[^\\s<>)\\].,;:!?'\"])",
  ].join("|"),
);

function inline(text) {
  const nodes = [];
  for (let match; (match = INLINE.exec(text)); ) {
    if (match.index) nodes.push(text.slice(0, match.index));
    const [, code, bold, italic, label, href, bare] = match;
    if (code) nodes.push(el("code", { textContent: code }));
    else if (bold) nodes.push(el("strong", {}, ...inline(bold)));
    else if (italic) nodes.push(el("em", {}, ...inline(italic)));
    else {
      const url = href || bare;
      nodes.push(el("a", { href: url, target: "_blank", rel: "noopener noreferrer", textContent: label || url }));
    }
    text = text.slice(match.index + match[0].length);
  }
  if (text) nodes.push(text);
  return nodes;
}

const cells = (line) => line.trim().replace(/^\||\|$/g, "").split("|").map((c) => c.trim());
const LIST = /^(\s*)([-*+]|\d+[.)])\s+(.*)$/;

export function markdown(source) {
  const root = document.createDocumentFragment();
  const lines = source.split("\n");
  for (let i = 0; i < lines.length; ) {
    const line = lines[i];
    let match;
    if ((match = /^\s*(```+|~~~+)/.exec(line))) {
      const body = [];
      for (i++; i < lines.length && !lines[i].trim().startsWith(match[1]); i++) body.push(lines[i]);
      i++;
      root.append(el("pre", {}, el("code", { textContent: body.join("\n") })));
    } else if ((match = /^(#{1,6})\s+(.*)$/.exec(line))) {
      root.append(el(`h${Math.min(match[1].length, 3)}`, {}, ...inline(match[2])));
      i++;
    } else if (/^\s*([-*_])(\s*\1){2,}\s*$/.test(line)) {
      root.append(el("hr"));
      i++;
    } else if (line.includes("|") && /^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$/.test(lines[i + 1] ?? "")) {
      const row = (text, tag) => el("tr", {}, ...cells(text).map((c) => el(tag, {}, ...inline(c))));
      const table = el("table", {}, row(line, "th"));
      for (i += 2; i < lines.length && lines[i].includes("|"); i++) table.append(row(lines[i], "td"));
      root.append(el("div", { className: "table" }, table));
    } else if (LIST.test(line)) {
      const stack = [];
      for (; i < lines.length && lines[i].trim(); i++) {
        const item = LIST.exec(lines[i]);
        if (!item) {
          stack.at(-1).last.append(" ", ...inline(lines[i].trim()));
          continue;
        }
        const depth = item[1].length;
        while (stack.length > 1 && depth < stack.at(-1).depth) stack.pop();
        if (!stack.length || depth > stack.at(-1).depth + 1) {
          const ordered = /\d/.test(item[2]);
          const list = el(ordered ? "ol" : "ul", ordered ? { start: parseInt(item[2]) } : {});
          (stack.at(-1)?.last ?? root).append(list);
          stack.push({ depth, list });
        }
        const top = stack.at(-1);
        top.last = el("li", {}, ...inline(item[3]));
        top.list.append(top.last);
      }
    } else if (line.trim()) {
      const paragraph = el("p", {}, ...inline(line));
      const starts = (text) => /^\s*(```|~~~|#{1,6}\s)/.test(text) || LIST.test(text);
      for (i++; i < lines.length && lines[i].trim() && !starts(lines[i]); i++) {
        paragraph.append(el("br"), ...inline(lines[i]));
      }
      root.append(paragraph);
    } else i++;
  }
  return root;
}
