import { auth } from '../firebase';

function readEvent(block) {
  let type = 'message';
  const data = [];
  for (const line of block.split(/\r?\n/)) {
    if (line.startsWith('event:')) type = line.slice(6).trim();
    if (line.startsWith('data:')) data.push(line.slice(5).replace(/^ /, ''));
  }
  if (!data.length) return null;
  const value = data.join('\n');
  if (value === '[DONE]') return { type: 'done', data: {} };

  // Existing chat responses wrap type and data inside the JSON payload.
  const payload = JSON.parse(value);
  return payload.event
    ? { type: payload.event, data: payload.data, detail: payload.detail }
    : { type, data: payload };
}

export async function streamChat(request, { onToken, signal }) {
  if (import.meta.env.DEV && import.meta.env.VITE_MOCK_TUTOR === '1' && request.mode !== 'answer') {
    const { mockStreamChat } = await import('./tutorMock');
    return mockStreamChat(request, onToken);
  }

  const currentUser = auth.currentUser;
  if (!currentUser) throw new Error('Sign in to continue.');

  const response = await fetch('/api/chat/stream', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Authorization: 'Bearer ' + await currentUser.getIdToken(),
    },
    body: JSON.stringify(request),
    signal,
  });
  if (!response.ok || !response.body) {
    const error = await response.json().catch(() => ({}));
    throw new Error(typeof error.detail === 'string' ? error.detail : 'Could not get a reply.');
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';

  try {
    while (true) {
      const { done, value } = await reader.read();
      buffer += decoder.decode(value, { stream: !done });
      const blocks = buffer.split(/\r?\n\r?\n/);
      buffer = done ? '' : blocks.pop();

      for (const block of blocks) {
        const event = readEvent(block);
        if (event?.type === 'token') onToken(event.data?.text ?? event.data ?? '');
        if (event?.type === 'done') return event.data || {};
        if (event?.type === 'error') throw new Error(event.data?.detail || event.detail || 'The reply was interrupted.');
      }
      if (done) throw new Error('The reply was interrupted.');
    }
  } finally {
    await reader.cancel().catch(() => {});
    reader.releaseLock();
  }
}
