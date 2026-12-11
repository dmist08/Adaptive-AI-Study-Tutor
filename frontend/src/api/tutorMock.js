const citation = {
  n: 1, document_id: 'std10-en-science', textbook_name: 'Science', standard: 10,
  subject: 'science', medium: 'en', page_number: 112,
  snippet: 'The angle of incidence is equal to the angle of reflection. Both angles are measured from the normal.',
  official_url: null,
};
const quiz = {
  topic: 'Reflection of light', standard: 10, subject: 'science',
  questions: [
    { id: 'q1', type: 'mcq', question: 'What do you measure the angle of incidence from?',
      options: ['The surface of the mirror', 'The normal', 'The reflected ray'], answer: 'B',
      explanation: 'Measure the angle between the incident ray and the normal.', citation_n: 1 },
    { id: 'q2', type: 'short', question: 'A ray meets a mirror at 30° to the normal. What is the angle of reflection?',
      answer: '30°', explanation: 'The angle of reflection equals the angle of incidence.', citation_n: 1 },
  ],
};
const previews = {
  hint: { text: 'Draw a line perpendicular to the mirror. Which two angles can you measure from that line? [1]' },
  quiz: { text: 'Try these questions about reflection of light.', quiz },
  check_answer: { text: 'You identified the two equal angles. Measure them from the normal, which is perpendicular to the mirror. [1]', verdict: 'partially_correct' },
};
const attempts = new Map();

export function mockStreamChat({ mode, scope }, onToken) {
  const { text, ...result } = previews[mode];
  const standard = scope?.standard ?? quiz.standard;
  onToken(text);
  return {
    mode,
    refused: false,
    session_title: quiz.topic,
    citations: [{ ...citation, document_id: 'std' + standard + '-en-science', standard }],
    quiz: result.quiz ? { ...result.quiz, standard } : null,
    verdict: result.verdict ?? null,
  };
}

export function mockQuizAttempt({ standard, subject, topic, score, total }) {
  const key = JSON.stringify([standard, subject, topic]);
  const aggregate = attempts.get(key) || { standard, subject, topic, attempts: 0, sum: 0 };
  aggregate.attempts++;
  aggregate.sum += score / total;
  attempts.set(key, aggregate);
  return { id: 'dev-quiz-attempt' };
}

export function mockWeakTopics() {
  return [...attempts.values()]
    .map(({ sum, ...topic }) => ({ ...topic, avg_score: sum / topic.attempts }))
    .sort((left, right) => left.avg_score - right.avg_score)
    .slice(0, 5);
}
