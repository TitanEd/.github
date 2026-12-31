// Finds HTML the browser has to guess at. Input: {"pages": [{"file": "...", "text": "..."}]}.
import fs from 'node:fs';

import { parseFragment } from 'parse5';

// Slips inside a tag. Tags that are never closed are found in the finished page, not here: a template may open a
// tag that another template closes.
const texts = {
  'duplicate-attribute': 'The same attribute is there twice; the browser ignores the second.',
  'missing-attribute-value': 'An attribute has "=" but no value.',
  'missing-whitespace-between-attributes': 'A space is missing between two attributes.',
  'unexpected-character-in-attribute-name': 'A quote or "<" is in the name of an attribute; a quote is missing before it.',
  'unexpected-character-in-unquoted-attribute-value': 'An attribute value without quotes holds a quote, "<" or "=".',
  'unexpected-equals-sign-before-attribute-name': 'An attribute has no name before its "=".',
  'unexpected-question-mark-instead-of-tag-name': '"<?" is not HTML.',
  'invalid-first-character-of-tag-name': 'A lone "<": write &lt;.',
  'eof-in-tag': 'The page ends inside a tag.',
  'eof-in-comment': 'A comment is never closed.',
  'incorrectly-closed-comment': 'A comment ends with "--!>".',
  'end-tag-with-attributes': 'A closing tag has attributes.',
  'missing-end-tag-name': '"</>" has no name.',
};

const problems = [];
JSON.parse(fs.readFileSync(0, 'utf8')).pages.forEach(({ file, text }) => {
  parseFragment(text, {
    sourceCodeLocationInfo: true,
    onParseError: ({ code, startLine, startOffset }) => {
      // A value may bring its own space: <option${' selected' if chosen else ''}>.
      const isValue = text.slice(startOffset - 1, startOffset + 9).includes('tplvalue');
      if (texts[code] && !(isValue && code === 'missing-whitespace-between-attributes')) {
        problems.push({ file, line: startLine, rule: code, message: texts[code] });
      }
    },
  });
});
process.stdout.write(JSON.stringify(problems));
