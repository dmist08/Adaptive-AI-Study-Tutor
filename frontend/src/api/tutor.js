import api from './client';

export async function getWeakTopics() {
  const response = await api.get('/api/progress/weak-topics');
  return response.data;
}

export async function saveQuizAttempt(attempt) {
  const response = await api.post('/api/quiz/attempts', attempt);
  return response.data;
}
