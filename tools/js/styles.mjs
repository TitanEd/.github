// Runs Stylelint. Input: {"root": "...", "files": [...], "styles": {more rules}}. Prints the problems as JSON.
import fs from 'node:fs';
import path from 'node:path';

import scss from 'postcss-scss';
import stylelint from 'stylelint';

const { root, files, styles } = JSON.parse(fs.readFileSync(0, 'utf8'));

const rules = {
  'annotation-no-unknown': true,
  'block-no-empty': true,
  'color-no-invalid-hex': true,
  'custom-property-no-missing-var-function': true,
  'declaration-block-no-duplicate-custom-properties': true,
  'declaration-block-no-duplicate-properties': [true, { ignore: ['consecutive-duplicates-with-different-values'] }],
  'declaration-block-no-shorthand-property-overrides': true,
  'font-family-no-duplicate-names': true,
  'function-calc-no-unspaced-operator': true,
  'keyframe-block-no-duplicate-selectors': true,
  'keyframe-declaration-no-important': true,
  'media-feature-name-no-unknown': true,
  'media-query-no-invalid': true,
  'named-grid-areas-no-invalid': true,
  'no-duplicate-at-import-rules': true,
  'no-duplicate-selectors': true,
  'no-invalid-position-at-import-rule': true,
  'property-no-unknown': true,
  'selector-pseudo-class-no-unknown': true,
  'selector-pseudo-element-no-unknown': true,
  'selector-type-no-unknown': [true, { ignore: ['custom-elements'] }],
  'string-no-newline': true,
  'unit-no-unknown': true,
};
// Sass functions and variables look like mistakes to these.
const forSass = {
  ...rules, 'annotation-no-unknown': null, 'media-query-no-invalid': null, 'no-invalid-position-at-import-rule': null,
  'function-calc-no-unspaced-operator': null, 'declaration-block-no-shorthand-property-overrides': null,
};

const problems = [];
for (const file of files) {
  const sass = file.endsWith('.scss');
  const { results } = await stylelint.lint({
    code: fs.readFileSync(path.join(root, file), 'utf8'),
    config: { rules: { ...(sass ? forSass : rules), ...styles }, ...(sass ? { customSyntax: scss } : {}) },
  });
  results.flatMap((result) => result.warnings)
    .filter((warning) => warning.rule !== 'CssSyntaxError')
    .forEach(({ line, rule, text }) => problems.push({ file, line, rule, message: text.replace(/ \([\w-]+\)$/, '') }));
}
process.stdout.write(JSON.stringify(problems));
