import assert from 'node:assert/strict';
import { test } from 'node:test';

import { mergeCitationItems } from './chatMarkdown.js';

test('joins a marker-only bullet to the preceding answer line', () => {
  const markdown = 'The angle of incidence equals the angle of reflection.\n- [1], [3]';
  assert.equal(mergeCitationItems(markdown), 'The angle of incidence equals the angle of reflection. [1], [3]');
});

test('joins successive citation items to the preceding non-empty list item', () => {
  assert.equal(mergeCitationItems('- Draw the normal.\n\n+ [1]\n  1. [2] [3]'), '- Draw the normal. [1] [2] [3]\n');
});

test('leaves normal Markdown list items and links unchanged', () => {
  const markdown = '- Draw the normal.\n- [1] describes the setup.\n- [1](https://example.test)\n1. Compare the angles. [3]';
  assert.equal(mergeCitationItems(markdown), markdown);
});

test('keeps fenced code and display math intact', () => {
  const code = '```markdown\n- [1], [3]\n```';
  const math = '$$\nx = 1\n$$';
  assert.equal(mergeCitationItems(`${code}\n\n${math}\n- [2]`), `${code}\n\n${math}\n[2]`);
});

test('joins a nested marker-only bullet under a numbered section', () => {
  const markdown = '1. **Light Absorption**\n    - Chlorophyll absorbs blue and red light.\n    - [1], [3]\n2. **Energy**';
  assert.equal(mergeCitationItems(markdown), '1. **Light Absorption**\n    - Chlorophyll absorbs blue and red light. [1], [3]\n2. **Energy**');
});

test('joins an italicised marker-only bullet', () => {
  assert.equal(mergeCitationItems('- Energy is used.\n  - *[1]*\n  - _[2], [3]_'), '- Energy is used. [1] [2], [3]');
});

test('joins separately italicised markers', () => {
  assert.equal(mergeCitationItems('- Energy is used.\n- *[1]*, *[3]*'), '- Energy is used. [1], [3]');
});
