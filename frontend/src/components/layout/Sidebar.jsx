import React, { useState } from 'react';
import { BookOpen, MessageSquare, Plus, Settings, Trash2, X } from 'lucide-react';
import { Link, NavLink, useNavigate } from 'react-router-dom';
import { useChat } from '../../contexts/ChatContext';

const groups = ['Today', 'This week', 'Older'];

function groupSessions(sessions) {
  const today = new Date();
  today.setHours(0, 0, 0, 0);
  const week = new Date(today);
  week.setDate(today.getDate() - ((today.getDay() + 6) % 7));
  const grouped = Object.fromEntries(groups.map((group) => [group, []]));

  for (const session of sessions) {
    const stamp = session.updated_at || session.created_at;
    // SQLite history timestamps were stored in UTC without an offset.
    const date = new Date(stamp?.match(/^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d$/) ? stamp.replace(' ', 'T') + 'Z' : stamp);
    grouped[date >= today ? 'Today' : date >= week ? 'This week' : 'Older'].push(session);
  }
  return grouped;
}

const navItems = [
  { label: 'Chat', to: '/app/chat', Icon: MessageSquare },
  { label: 'Library', to: '/app/library', Icon: BookOpen },
  { label: 'Settings', to: '/app/settings', Icon: Settings },
];

export default function Sidebar({ onClose }) {
  const navigate = useNavigate();
  const { sessions, activeSession, setActiveSession, newSession, removeSession, weakTopics = [], loading, historyError } = useChat();
  const [creating, setCreating] = useState(false);
  const [error, setError] = useState('');
  const grouped = groupSessions(sessions);

  function openChat() {
    navigate('/app/chat');
    onClose?.();
  }

  async function startChat() {
    setCreating(true);
    setError('');
    try {
      if (await newSession()) openChat();
      else setError('Could not start a chat. Try again.');
    } finally {
      setCreating(false);
    }
  }

  return (
    <aside className="sidebar" aria-label="Study workspace">
      <div className="sidebar-top">
        <Link to="/app/chat" className="brand" onClick={onClose}>
          <BookOpen size={20} aria-hidden="true" /> Study Tutor
        </Link>
        {onClose && <button type="button" className="icon-button" aria-label="Close sidebar" onClick={onClose}><X size={19} aria-hidden="true" /></button>}
      </div>
      <button type="button" className="button button-primary" disabled={creating || loading} onClick={startChat}>
        <Plus size={18} aria-hidden="true" /> New chat
      </button>
      <nav className="sidebar-nav" aria-label="Workspace">
        {navItems.map(({ label, to, Icon }) => (
          <NavLink key={to} to={to} onClick={onClose}><Icon size={17} aria-hidden="true" /> {label}</NavLink>
        ))}
      </nav>
      <div className="sidebar-history" aria-label="Chat history">
        {error && <p className="meta" role="alert">{error}</p>}
        {historyError && <p className="meta px-2" role="alert">Could not load chat history.</p>}
        {!loading && !historyError && !sessions.length && <p className="meta px-2">No previous chats.</p>}
        {groups.filter((group) => grouped[group].length).map((group) => (
          <section key={group} className="history-group">
            <h2 className="sidebar-label">{group}</h2>
            <ul className="history-list">
              {grouped[group].map((session) => {
                const title = !session.title || ['New Research', 'Research Session', 'New Session'].includes(session.title) ? 'New chat' : session.title;
                return (
                  <li key={session.id} className="history-row">
                    <button type="button" title={title} className="history-link" aria-current={activeSession?.id === session.id ? 'true' : undefined}
                      onClick={() => { setActiveSession(session); openChat(); }}>{title}</button>
                    <button
                      type="button" className="icon-button" aria-label={`Delete chat: ${title}`}
                      onClick={() => {
                        if (window.confirm(`Delete “${title}”?`)) removeSession(session.id).catch(() => setError('Could not delete the chat.'));
                      }}
                    ><Trash2 size={14} aria-hidden="true" /></button>
                  </li>
                );
              })}
            </ul>
          </section>
        ))}
      </div>
      <section className="weak-topics" aria-labelledby="weak-topics-title">
        <h2 id="weak-topics-title" className="sidebar-label">Weak topics</h2>
        {weakTopics.length ? (
          <ul className="weak-list">
            {weakTopics.map(({ standard, subject, topic, avg_score }) => (
              <li key={`${standard}-${subject}-${topic}`} className="meta">
                <span>{topic}<br />Std {standard} · {subject.replaceAll('_', ' ')}</span>
                <strong aria-label={`Average score ${Math.round(avg_score * 100)} percent`}>{Math.round(avg_score * 100)}%</strong>
              </li>
            ))}
          </ul>
        ) : <p className="meta px-2">Complete a quiz to see what to review.</p>}
      </section>
    </aside>
  );
}
