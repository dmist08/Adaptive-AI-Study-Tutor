import React, { createContext, useContext, useState, useCallback, useEffect, useRef } from 'react';
import { useAuth } from './AuthContext';
import * as sessionsApi from '../api/sessions';
import { getWeakTopics } from '../api/tutor';

const ChatContext = createContext(null);

export function ChatProvider({ children }) {
  const { user } = useAuth();
  const [sessions, setSessions] = useState([]);
  const [activeSession, setActiveSession] = useState(null);
  const [loading, setLoading] = useState(true);
  const [historyError, setHistoryError] = useState(false);
  const [weakTopics, setWeakTopics] = useState([]);
  const pendingSession = useRef(null);
  const userId = user?.id || user?.firebaseUid;

  const refreshWeakTopics = useCallback(async () => {
    try {
      setWeakTopics(await getWeakTopics());
    } catch (error) {
      // Older backends have no progress endpoint.
      if (error.response?.status !== 404) console.warn('Could not load weak topics:', error);
    }
  }, []);

  useEffect(() => {
    if (!userId) return;
    let active = true;
    sessionsApi.getSessions()
      .then((list) => {
        if (!active) return;
        setSessions(list || []);
        setActiveSession(list?.[0] || null);
      })
      .catch(() => { if (active) setHistoryError(true); })
      .finally(() => { if (active) setLoading(false); });
    refreshWeakTopics();
    return () => { active = false; };
  }, [userId, refreshWeakTopics]);

  const updateSessionTitle = useCallback((sessionId, title) => {
    const updated = { updated_at: new Date().toISOString(), ...(title ? { title } : {}) };
    setSessions((previous) => {
      const match = previous.find((session) => session.id === sessionId);
      return match ? [{ ...match, ...updated }, ...previous.filter((session) => session.id !== sessionId)] : previous;
    });
    setActiveSession((previous) => previous?.id === sessionId ? { ...previous, ...updated } : previous);
  }, []);

  const newSession = useCallback(() => {
    if (!userId) return Promise.resolve(null);
    if (!pendingSession.current) {
      // The chat service uses this legacy title to detect an untitled session.
      pendingSession.current = sessionsApi.createSession('New Research')
        .then((session) => {
          setSessions((previous) => [session, ...previous]);
          setActiveSession(session);
          return session;
        })
        .catch((error) => {
          console.error('Could not start a chat:', error);
          return null;
        })
        .finally(() => { pendingSession.current = null; });
    }
    return pendingSession.current;
  }, [userId]);

  const removeSession = async (sessionId) => {
    await sessionsApi.deleteSession(sessionId);
    const remaining = sessions.filter((session) => session.id !== sessionId);
    setSessions((previous) => previous.filter((session) => session.id !== sessionId));
    setActiveSession((previous) => previous?.id === sessionId ? remaining[0] || null : previous);
  };

  return (
    <ChatContext.Provider value={{
      sessions, activeSession, setActiveSession, newSession, removeSession, updateSessionTitle,
      loading, historyError, weakTopics, refreshWeakTopics,
    }}>
      {children}
    </ChatContext.Provider>
  );
}

export function useChat() {
  const context = useContext(ChatContext);
  if (!context) throw new Error('useChat must be used within a ChatProvider');
  return context;
}
