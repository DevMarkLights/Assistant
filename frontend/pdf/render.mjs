// Turns a reply's Markdown into a printable HTML page, for PDFs (backend app/services/pdf.py runs it
// with Node, then prints the page with headless Chromium). It uses the chat's own rendering
// (src/markdown.js: tables, sanitized HTML, KaTeX maths), so the PDF matches the chat.
//   stdin:  {"title": "...", "subtitle": "...", "markdown": "..."}
//   stdout: the HTML page. KaTeX's stylesheet and fonts are linked as file:// URLs from node_modules.
import fs from "node:fs";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import ReactMarkdown from "react-markdown";
import { mathDelimiters, narrowColumns, rehypePlugins, remarkPlugins } from "../src/markdown.js";

const input = JSON.parse(fs.readFileSync(0, "utf8"));
const katexCss = import.meta.resolve("katex/dist/katex.min.css");
const printCss = fs.readFileSync(new URL("./print.css", import.meta.url), "utf8");

const escape = (text) =>
  String(text ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);

const components = {
  table: ({ node, ...props }) => createElement("table", { ...props, className: narrowColumns(node) || undefined }),
  // No images: printing must not fetch anything (pdf.py also gives Chromium no network)
  img: ({ alt }) => (alt ? createElement("span", { className: "img-alt" }, `[${alt}]`) : null),
};
const body = renderToStaticMarkup(
  createElement(ReactMarkdown, { remarkPlugins, rehypePlugins, components }, mathDelimiters(input.markdown ?? "")),
);

process.stdout.write(`<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>${escape(input.title)}</title>
<link rel="stylesheet" href="${katexCss}">
<style>${printCss}</style>
</head>
<body>
<header class="doc-header">
  <h1 class="doc-title">${escape(input.title)}</h1>
  ${input.subtitle ? `<p class="doc-subtitle">${escape(input.subtitle)}</p>` : ""}
</header>
<main class="doc">${body}</main>
</body>
</html>
`);
