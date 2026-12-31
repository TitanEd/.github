// Runs ESLint. Input: {"root": "...", "files": [...], "globals": [...]}. Prints the problems as JSON.
import fs from 'node:fs';
import path from 'node:path';

import { ESLint } from 'eslint';
import globals from 'globals';

const { root, files, globals: ours } = JSON.parse(fs.readFileSync(0, 'utf8'));

const rules = {
  'array-callback-return': 'error',
  'constructor-super': 'error',
  'for-direction': 'error',
  'getter-return': 'error',
  'no-alert': 'error',
  'no-async-promise-executor': 'error',
  'no-class-assign': 'error',
  'no-compare-neg-zero': 'error',
  'no-cond-assign': 'error',
  'no-console': ['error', { allow: ['warn', 'error'] }],
  'no-const-assign': 'error',
  'no-constant-binary-expression': 'error',
  'no-constant-condition': ['error', { checkLoops: false }],
  'no-debugger': 'error',
  'no-dupe-args': 'error',
  'no-dupe-class-members': 'error',
  'no-dupe-else-if': 'error',
  'no-dupe-keys': 'error',
  'no-duplicate-case': 'error',
  'no-empty': ['error', { allowEmptyCatch: true }],
  'no-eval': 'error',
  'no-ex-assign': 'error',
  'no-fallthrough': 'error',
  'no-func-assign': 'error',
  'no-implied-eval': 'error',
  'no-import-assign': 'error',
  'no-inner-declarations': 'error',
  'no-invalid-regexp': 'error',
  'no-irregular-whitespace': 'error',
  'no-loss-of-precision': 'error',
  'no-new-func': 'error',
  'no-obj-calls': 'error',
  'no-octal': 'error',
  'no-prototype-builtins': 'error',
  'no-redeclare': 'error',
  'no-regex-spaces': 'error',
  'no-script-url': 'error',
  'no-self-assign': 'error',
  'no-self-compare': 'error',
  'no-shadow-restricted-names': 'error',
  'no-sparse-arrays': 'error',
  'no-this-before-super': 'error',
  'no-undef': 'error',
  'no-unexpected-multiline': 'error',
  'no-unreachable': 'error',
  'no-unsafe-finally': 'error',
  'no-unsafe-negation': 'error',
  'no-unsafe-optional-chaining': 'error',
  'no-unused-expressions': ['error', { allowShortCircuit: true, allowTernary: true }],
  'no-unused-labels': 'error',
  'no-unused-vars': ['error', { args: 'none', caughtErrors: 'none', ignoreRestSiblings: true, varsIgnorePattern: '^React$' }],
  'no-useless-catch': 'error',
  'no-useless-escape': 'error',
  'no-with': 'error',
  'require-yield': 'error',
  'use-isnan': 'error',
  'valid-typeof': 'error',
};

const isModule = (text) => /^\s*(import\s[\w{*'"]|export\s)/m.test(text);
const isForNode = (text, file) => /^#!.*node/.test(text) || /\brequire\(['"]|module\.exports|from 'node:/.test(text)
  || /\.(mjs|cjs)$/.test(file);

const known = Object.fromEntries(ours.map((name) => [name, 'readonly']));
const engine = (sourceType, places, otherRules = {}) => new ESLint({
  cwd: root,
  overrideConfigFile: true,
  overrideConfig: [{
    files: ['**/*.{js,jsx,mjs,cjs}'],
    languageOptions: {
      ecmaVersion: 'latest',
      sourceType,
      globals: { ...Object.assign({}, ...places), ...known },
      parserOptions: { ecmaFeatures: { jsx: true } },
    },
    linterOptions: { reportUnusedDisableDirectives: 'off' },
    rules: { ...rules, ...otherRules },
  }],
});
const page = [globals.browser, globals.jquery];
const modules = [...page, { process: 'readonly', module: 'readonly' }];
const engines = {
  page: engine('script', page),
  module: engine('module', modules),
  test: engine('module', [...modules, globals.jest, globals.node]),
  node: engine('commonjs', [globals.node, globals.browser, globals.jest], { 'no-console': 'off' }),
  nodeModule: engine('module', [globals.node, globals.browser, globals.jest], { 'no-console': 'off' }),
};

const kindOf = (text, file) => {
  if (/\.test\.jsx?$|setupTest/.test(file)) { return 'test'; }
  if (isForNode(text, file)) { return isModule(text) ? 'nodeModule' : 'node'; }
  return isModule(text) ? 'module' : 'page';
};

const problems = [];
for (const file of files) {
  const text = fs.readFileSync(path.join(root, file), 'utf8');
  const kind = kindOf(text, file);
  const [result] = await engines[kind].lintText(text, { filePath: path.join(root, file) });
  result.messages
    // Syntax errors are the job of the syntax check; without a rule there is nothing we asked for.
    .filter((message) => message.ruleId && !/Definition for rule/.test(message.message))
    .forEach(({ line, ruleId, message }) => problems.push({ file, line, rule: ruleId, message: message.replace(/ Allowed unused.*/, '') }));
}
process.stdout.write(JSON.stringify(problems));
