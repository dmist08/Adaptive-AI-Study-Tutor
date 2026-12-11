import React, { useEffect } from 'react';
import api from '../api/client';
import ChatView from '../components/chat/ChatView';

let warmupRequested = false;

export default function ChatPage() {
  useEffect(() => {
    if (warmupRequested) return;
    warmupRequested = true;
    void api.post('/api/warmup').catch(() => {});
  }, []);

  return <ChatView />;
}
