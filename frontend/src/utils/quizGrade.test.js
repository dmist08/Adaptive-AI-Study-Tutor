import assert from 'node:assert/strict';
import { test } from 'node:test';

import { shortAnswerMatches } from './quizGrade.js';

test('accepts answers that use the textbook key words in other order', () => {
  assert.ok(shortAnswerMatches('light reflects from objects into our eyes',
    'Objects reflect the incident light, and the reflected light enters our eyes, making the objects visible.'));
  assert.ok(shortAnswerMatches('30°', '30°'));
});

test('rejects wrong or near-empty answers', () => {
  assert.ok(!shortAnswerMatches('propagation of sound', 'The straight-line propagation of light (ray model)'));
  assert.ok(!shortAnswerMatches('light', 'Objects reflect the incident light into our eyes.'));
  assert.ok(!shortAnswerMatches('', 'Diffraction'));
  assert.ok(!shortAnswerMatches('refraction', 'Diffraction'));
  // a synonym the textbook does not use is rejected; an opposite must never pass
  assert.ok(!shortAnswerMatches('rectilinear propagation of light',
    'The straight-line propagation of light (ray model) is used to study reflection.'));
  assert.ok(!shortAnswerMatches('resistance decreases with temperature', 'Resistance increases with temperature.'));
});
