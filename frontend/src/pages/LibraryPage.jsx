import React, { useCallback, useEffect, useState } from 'react';
import { RotateCw } from 'lucide-react';
import DocumentCard from '../components/library/DocumentCard';
import { getDocuments } from '../api/documents';
import { subjects } from '../components/chat/ScopeSelector';
import './workspace-pages.css';

export default function LibraryPage() {
  const [documents, setDocuments] = useState([]);
  const [filter, setFilter] = useState('');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(false);

  const loadDocuments = useCallback(async (showLoading = true) => {
    if (showLoading) setLoading(true);
    try {
      setDocuments(await getDocuments() || []);
      setError(false);
    } catch {
      setError(true);
    } finally {
      if (showLoading) setLoading(false);
    }
  }, []);

  useEffect(() => { loadDocuments(); }, [loadDocuments]);
  const hasPending = documents.some(({ status }) => status === 'Uploaded' || status === 'Processing');
  useEffect(() => {
    if (!hasPending) return;
    const timer = setInterval(() => loadDocuments(false), 3000);
    return () => clearInterval(timer);
  }, [hasPending, loadDocuments]);

  const subjectOptions = [...new Set(documents.map(({ subject }) => subject).filter(Boolean))].sort();
  const filtered = documents.filter(({ subject }) => !filter || subject === filter);

  return (
    <div className="reading-column page-pad">
      <h1>Textbook library</h1>
      <div className="library-toolbar">
        <div className="field"><label htmlFor="library-subject">Subject</label>
          <select className="field-control" id="library-subject" value={filter} onChange={(event) => setFilter(event.target.value)}>
            <option value="">All subjects</option>
            {subjectOptions.map((subject) => <option key={subject} value={subject}>{subjects[subject] || subject}</option>)}
          </select>
        </div>
        <button type="button" className="icon-button" onClick={() => loadDocuments()} aria-label="Refresh library" title="Refresh library" disabled={loading}>
          <RotateCw size={18} aria-hidden="true" />
        </button>
      </div>
      {error && <p role="alert" className="notice">Could not refresh the textbook list. Try again.</p>}
      {loading ? <p className="meta" role="status">Loading textbooks…</p> : (
        <>
          <p className="meta library-count" role="status">{filtered.length} {filtered.length === 1 ? 'textbook' : 'textbooks'}</p>
          {filtered.length > 0 ? (
            <ul className="library-list">
              {filtered.map((document) => <DocumentCard key={document.id} document={document}
                onDelete={(id) => setDocuments((list) => list.filter((book) => book.id !== id))} />)}
            </ul>
          ) : <p className="muted">{error ? 'The textbook list is unavailable.' : 'No textbooks found.'}</p>}
        </>
      )}
    </div>
  );
}
