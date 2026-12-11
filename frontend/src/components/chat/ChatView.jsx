import React, { lazy, Suspense, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { useChat } from '../../contexts/ChatContext';
import { useAuth } from '../../contexts/AuthContext';
import { streamChat } from '../../api/chat';
import { getSessionHistory } from '../../api/sessions';
import ChatMessage from './ChatMessage';
import ChatInput from './ChatInput';
import ScopeSelector from './ScopeSelector';
import './chat.css';

const PDFInspectorDrawer = lazy(() => import('../pdf/PDFInspectorDrawer'));

export default function ChatView() {
  const { activeSession, loading, newSession, updateSessionTitle } = useChat();
  const { isAdmin } = useAuth();
  const [threads, setThreads] = useState({});
  const [historyError, setHistoryError] = useState(null);
  const [error, setError] = useState(null);
  const [pending, setPending] = useState(false);
  const [streaming, setStreaming] = useState(null);
  const [scope, setScope] = useState({});
  const [mode, setMode] = useState('answer');
  const [selection, setSelection] = useState(null);
  const scrollArea = useRef(null);
  const follow = useRef(true);
  const request = useRef(null);

  const sessionId = activeSession?.id;
  const messages = threads[sessionId];
  const isLoadingHistory = Boolean(sessionId && !messages && historyError !== sessionId);
  const currentStream = streaming?.sessionId === sessionId ? streaming : null;

  useEffect(() => () => request.current?.abort(), []);

  useEffect(() => {
    if (!sessionId) return;
    let active = true;
    setHistoryError(null);

    getSessionHistory(sessionId).then((history) => {
      if (active) setThreads((previous) => previous[sessionId] ? previous : {
        ...previous, [sessionId]: history || [],
      });
    }).catch(() => {
      if (active) setHistoryError(sessionId);
    });

    return () => { active = false; };
  }, [sessionId]);

  useLayoutEffect(() => { follow.current = true; }, [sessionId]);
  useLayoutEffect(() => {
    const area = scrollArea.current;
    if (area && follow.current) area.scrollTop = area.scrollHeight;
  }, [sessionId, messages, currentStream]);

  function append(id, message) {
    setThreads((previous) => ({
      ...previous,
      [id]: [...(previous[id] || []), message],
    }));
  }

  async function send(content) {
    if (request.current || loading || isLoadingHistory) return false;
    const controller = new AbortController();
    request.current = controller;
    setPending(true);
    setError(null);
    follow.current = true;
    let id = sessionId;

    try {
      if (!id) id = (await newSession())?.id;
      if (controller.signal.aborted) return false;
      if (!id) {
        setError({ sessionId, text: 'Could not start a chat. Try again.' });
        return false;
      }
      append(id, { role: 'user', content });
      setStreaming({ sessionId: id, text: '' });

      let text = '';
      try {
        const result = await streamChat({
          session_id: id, content, mode, ...(Object.keys(scope).length ? { scope } : {}),
        }, {
          signal: controller.signal,
          onToken(fragment) {
            if (controller.signal.aborted) return;
            text += fragment;
            setStreaming({ sessionId: id, text });
          },
        });
        if (controller.signal.aborted) return false;
        append(id, {
          role: 'assistant', content: text,
          citations: result.citations, refused: result.refused, quiz: result.quiz,
          verdict: result.verdict, mode: result.mode || mode,
        });
        updateSessionTitle(id, result.session_title);
      } catch (failure) {
        if (!controller.signal.aborted) {
          console.error('Chat request failed:', failure);
          setError({ sessionId: id, text: 'Could not get a reply. Try again.' });
        }
      }

      return true;
    } finally {
      request.current = null;
      if (!controller.signal.aborted) {
        setStreaming(null);
        setPending(false);
      }
    }
  }

  const citation = selection?.sessionId === sessionId ? selection?.citation : null;

  return (
    <section className="chat-page" aria-label="Chat">
      <div className="chat-scope-bar">
        <div className="reading-column"><ScopeSelector scope={scope} onChange={setScope} /></div>
      </div>
      <div className="chat-scroll" ref={scrollArea} onScroll={(event) => {
        const area = event.currentTarget;
        follow.current = area.scrollHeight - area.scrollTop - area.clientHeight < 100;
      }}>
        <div className="reading-column chat-transcript">
          {loading || isLoadingHistory ? <p className="meta" role="status">Loading chats…</p> : (
            <>
              {historyError === sessionId && <p className="notice" role="alert">Could not load earlier messages.</p>}
              {!messages?.length && !currentStream && (
                <div className="chat-empty">
                  <h1>New chat</h1>
                  <p className="muted">Ask about your textbooks, or choose Hint, Quiz or Check below.</p>
                </div>
              )}
              {messages?.map((message, index) => (
                <ChatMessage
                  key={message.id || index} message={message} sessionId={sessionId}
                  onCitationClick={isAdmin ? (source) => setSelection({ sessionId, citation: source }) : undefined}
                />
              ))}
              {currentStream && (currentStream.text
                ? <ChatMessage message={{ role: 'assistant', content: currentStream.text }} />
                : <p className="meta" role="status">Looking in your textbooks…</p>)}
              {error && error.sessionId === sessionId && <p className="notice" role="alert">{error.text}</p>}
            </>
          )}
        </div>
      </div>
      <div className="chat-input-bar">
        <div className="reading-column">
          <ChatInput mode={mode} onModeChange={setMode} onSend={send} disabled={pending || isLoadingHistory || loading} />
        </div>
      </div>
      {citation && (
        <Suspense fallback={null}>
          <PDFInspectorDrawer isOpen citation={citation} onClose={() => setSelection(null)} />
        </Suspense>
      )}
    </section>
  );
}
