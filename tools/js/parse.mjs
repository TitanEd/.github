// Reads scripts and style sheets and prints those that cannot be loaded. Input: {"root": "...", "files": [...]}.
import fs from 'node:fs';
import path from 'node:path';

import { parse as parseScript } from '@babel/parser';
import postcss from 'postcss';
import scss from 'postcss-scss';

const { root, files } = JSON.parse(fs.readFileSync(0, 'utf8'));
const problems = [];

const readers = {
  css: (text) => postcss.parse(text),
  scss: (text) => scss.parse(text),
};
const script = (plugins) => (text) => parseScript(text, { sourceType: 'unambiguous', plugins });
['js', 'jsx', 'mjs', 'cjs'].forEach((kind) => { readers[kind] = script(['jsx']); });
readers.ts = script(['typescript']);
readers.tsx = script(['typescript', 'jsx']);

files.forEach((file) => {
  try {
    readers[path.extname(file).slice(1)](fs.readFileSync(path.join(root, file), 'utf8'));
  } catch (error) {
    const line = error.line ?? error.loc?.line ?? 1;
    const kind = /css$/.test(file) ? 'style sheet' : 'script';
    problems.push({ file, line, message: `${kind}: ${(error.reason ?? error.message).split('\n')[0]}` });
  }
});
process.stdout.write(JSON.stringify(problems));
