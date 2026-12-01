// How replies' Markdown is rendered: GFM tables, sanitized inline HTML, and maths with KaTeX. Shared
// by the chat (Chat.jsx) and the PDF renderer (pdf/render.mjs, run by the backend under Node), so a
// PDF looks like the reply in the chat. Plain JS, no JSX or CSS imports, so Node can load it.
import rehypeKatex from "rehype-katex";
import rehypeRaw from "rehype-raw";
import rehypeSanitize, { defaultSchema } from "rehype-sanitize";
import remarkGfm from "remark-gfm";
import remarkMath from "remark-math";

// GFM adds tables, strikethrough and task lists. Models also emit inline HTML such as <br> in
// table cells: rehype-raw parses it and rehype-sanitize (GitHub's allowlist) strips anything unsafe.
// Maths: remark-math finds $$…$$ and KaTeX renders it, after sanitizing (so KaTeX's own markup is
// kept). The sanitizer must keep remark-math's classes, or KaTeX never sees the maths. Single $ isn't
// maths, so prices like "$299 a month" stay text; mathDelimiters turns the \(…\) and \[…\] that
// models write into $$.
const sanitizeSchema = {
  ...defaultSchema,
  attributes: {
    ...defaultSchema.attributes,
    code: [["className", /^language-./, "math-inline", "math-display"]],
  },
};
export const remarkPlugins = [remarkGfm, [remarkMath, { singleDollarTextMath: false }]];
export const rehypePlugins = [rehypeRaw, [rehypeSanitize, sanitizeSchema], [rehypeKatex, { throwOnError: false }]];

// \(x\) becomes $$x$$ (inline); \[x\] becomes a $$ block when it's on lines of its own, else inline
// (inside a table row, a block would break the table). Code spans and fenced code are left alone.
export function mathDelimiters(text) {
  if (!text.includes("\\(") && !text.includes("\\[")) return text;
  return text
    .split(/(```[\s\S]*?(?:```|$)|`[^`\n]*`)/)
    .map((piece, i) => {
      if (i % 2 === 1) return piece; // code
      return piece
        .replace(/^[ \t]*\\\[([\s\S]+?)\\\][ \t]*$/gm, (_, m) => `\n$$\n${m.trim()}\n$$\n`)
        .replace(/\\\[([\s\S]+?)\\\]/g, (_, m) => `$$${m.replace(/\s*\n\s*/g, " ").trim()}$$`)
        .replace(/\\\((.+?)\\\)/g, (_, m) => `$$${m.trim()}$$`);
    })
    .join("");
}

// Columns whose cells are all short ("#", "12", "Yes") shrink to fit instead of taking the
// minimum width every other column gets: the table says which ones with classes like "narrow-1"
const NARROW_CHARS = 6;
const MAX_NARROW_COLUMN = 8; // App.css and pdf/print.css have rules for columns 1 to 8

function hastText(node) {
  if (node.type === "text") return node.value;
  return (node.children ?? []).map(hastText).join("");
}

export function narrowColumns(table) {
  const rows = [];
  const visit = (node) => {
    if (node.tagName === "tr") rows.push(node.children.filter((c) => c.tagName === "th" || c.tagName === "td"));
    else (node.children ?? []).forEach(visit);
  };
  visit(table);
  const columns = Math.max(0, ...rows.map((r) => r.length));
  const narrow = [];
  for (let col = 0; col < Math.min(columns, MAX_NARROW_COLUMN); col++) {
    const cells = rows.map((r) => r[col]).filter(Boolean);
    if (cells.length && cells.every((cell) => hastText(cell).trim().length <= NARROW_CHARS)) narrow.push(`narrow-${col + 1}`);
  }
  return narrow.join(" ");
}
