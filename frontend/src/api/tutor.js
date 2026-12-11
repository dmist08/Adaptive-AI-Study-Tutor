import api from './client';

export async function getWeakTopics() {
  if (import.meta.env.DEV && import.meta.env.VITE_MOCK_TUTOR === '1') {
    const { mockWeakTopics } = await import('./tutorMock');
    return mockWeakTopics();
  }
  const response = await api.get('/api/progress/weak-topics');
  return response.data;
}

export async function saveQuizAttempt(attempt) {
  if (import.meta.env.DEV && import.meta.env.VITE_MOCK_TUTOR === '1') {
    const { mockQuizAttempt } = await import('./tutorMock');
    return mockQuizAttempt(attempt);
  }
  const response = await api.post('/api/quiz/attempts', attempt);
  return response.data;
}
