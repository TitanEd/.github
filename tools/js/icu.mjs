// Reads messages of React apps ("{count, plural, one {…} other {…}} by <b>{name}</b>") and lists what each one needs.
// Input: [text, ...]. Output for each: {"error": "..."} or {"values": [...], "tags": [...]}.
import fs from 'node:fs';

import { parse, TYPE } from '@formatjs/icu-messageformat-parser';

const collect = (parts, values, tags) => parts.forEach((part) => {
  if (part.type === TYPE.tag) {
    tags.add(part.value);
    collect(part.children, values, tags);
  } else if (part.type !== TYPE.literal && part.type !== TYPE.pound) {
    values.add(part.value);
    Object.values(part.options ?? {}).forEach((option) => collect(option.value, values, tags));
  }
});

process.stdout.write(JSON.stringify(JSON.parse(fs.readFileSync(0, 'utf8')).map((text) => {
  try {
    const [values, tags] = [new Set(), new Set()];
    collect(parse(text), values, tags);
    return { values: [...values].sort(), tags: [...tags].sort() };
  } catch (error) {
    return { error: String(error.message).split('\n')[0] };
  }
})));
