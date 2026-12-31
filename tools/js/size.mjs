// Counts the ways through every function of our scripts. Input: {"root": "...", "files": [...]}.
import fs from 'node:fs';
import path from 'node:path';

import { ESLint } from 'eslint';

const { root, files } = JSON.parse(fs.readFileSync(0, 'utf8'));
const engine = (sourceType) => new ESLint({
  cwd: root,
  overrideConfigFile: true,
  allowInlineConfig: false,
  overrideConfig: [{
    files: ['**/*.{js,jsx,mjs}'],
    languageOptions: { ecmaVersion: 'latest', sourceType, parserOptions: { ecmaFeatures: { jsx: true } } },
    rules: { complexity: ['error', 0] },
  }],
});
const engines = { module: engine('module'), script: engine('script') };

const sizes = [];
for (const file of files) {
  const text = fs.readFileSync(path.join(root, file), 'utf8');
  const kind = /^\s*(import\s[\w{*'"]|export\s)/m.test(text) ? 'module' : 'script';
  const [result] = await engines[kind].lintText(text, { filePath: path.join(root, file) });
  result.messages.filter((message) => message.ruleId === 'complexity').forEach(({ line, message }) => {
    const [, what, branches] = message.match(/^(.*?) has a complexity of (\d+)/);
    const name = what.match(/'(.+)'/)?.[1] ?? `${what.toLowerCase()} of ${path.basename(file)}`;
    sizes.push({ file, line, name, branches: Number(branches) });
  });
}
process.stdout.write(JSON.stringify(sizes));
