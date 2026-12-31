// Lists the texts of React code that have an id for translators. Input: {"root": "...", "files": [...]}.
import fs from 'node:fs';
import path from 'node:path';

import { parse } from '@babel/parser';

const { root, files } = JSON.parse(fs.readFileSync(0, 'utf8'));
const found = [];

// The value of 'a', `a` and 'a' + 'b'; undefined for everything that is only known when the page runs.
const literal = (node) => {
  switch (node?.type) {
    case 'StringLiteral': return node.value;
    case 'JSXExpressionContainer': return literal(node.expression);
    case 'TemplateLiteral': return node.expressions.length ? undefined : node.quasis[0].value.cooked;
    case 'BinaryExpression': {
      const [left, right] = [literal(node.left), literal(node.right)];
      return node.operator === '+' && left !== undefined && right !== undefined ? left + right : undefined;
    }
    default: return undefined;
  }
};
const nameOf = (part) => part.key?.name ?? part.key?.value ?? part.name?.name;

const look = (file, node) => {
  if (!node || typeof node !== 'object') { return; }
  if (Array.isArray(node)) { node.forEach((child) => look(file, child)); return; }
  const parts = { ObjectExpression: node.properties, JSXOpeningElement: node.attributes }[node.type];
  if (parts) {
    const [id, text] = ['id', 'defaultMessage'].map((name) => literal(parts.find((part) => nameOf(part) === name)?.value));
    if (id && text) { found.push({ file, line: node.loc.start.line, id, text }); }
  }
  Object.entries(node).forEach(([name, child]) => { if (name !== 'loc') { look(file, child); } });
};

files.forEach((file) => {
  const plugins = /\.tsx?$/.test(file) ? ['typescript', ...(file.endsWith('x') ? ['jsx'] : [])] : ['jsx'];
  try {
    look(file, parse(fs.readFileSync(path.join(root, file), 'utf8'), { sourceType: 'unambiguous', plugins }).program);
  } catch { /* The syntax check reports files that cannot be read. */ }
});
process.stdout.write(JSON.stringify(found));
