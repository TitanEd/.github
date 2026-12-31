// Lists the text people read on a page. Input: {"pages": [{"file": "...", "text": "..."}]}.
import fs from 'node:fs';

import { parseFragment } from 'parse5';

const HIDDEN = new Set(['script', 'style', 'code', 'pre', 'template', 'noscript', 'svg']);
const SPOKEN = new Set(['placeholder', 'title', 'alt', 'aria-label']);

const found = [];
const add = (file, line, value) => {
  const text = value.replace(/\s+/g, ' ').trim();
  if (text) { found.push({ file, line, text }); }
};
const walk = (file, node) => {
  if (HIDDEN.has(node.tagName)) { return; }
  if (node.nodeName === '#text') {
    const before = node.value.match(/^\s*/)[0].split('\n').length - 1;
    add(file, node.sourceCodeLocation.startLine + before, node.value);
  }
  (node.attrs ?? []).filter(({ name }) => SPOKEN.has(name)).forEach(({ name, value }) => {
    add(file, node.sourceCodeLocation?.attrs?.[name]?.startLine ?? 1, value);
  });
  (node.childNodes ?? []).forEach((child) => walk(file, child));
};
JSON.parse(fs.readFileSync(0, 'utf8')).pages.forEach(({ file, text }) => {
  walk(file, parseFragment(text, { sourceCodeLocationInfo: true }));
});
process.stdout.write(JSON.stringify(found));
