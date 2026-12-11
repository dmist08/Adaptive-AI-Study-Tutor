import React, { useState } from 'react';
import { BookOpen } from 'lucide-react';
import { getDocumentPdfUrl, deleteDocument } from '../../api/documents';
import { useAuth } from '../../contexts/AuthContext';
import { externalBookUrl, standardLabel } from '../../utils/citations';
import { subjects } from '../chat/ScopeSelector';

const mediums = { en: 'English', gu: 'Gujarati' };

export default function DocumentCard({ document, onDelete }) {
  const { isAdmin } = useAuth();
  const [pending, setPending] = useState(false);
  const [error, setError] = useState('');
  const title = document.textbook_name || document.title || document.filename || 'Textbook';
  const url = externalBookUrl(document.official_url);
  const status = document.status === 'Completed' || document.status === 'Verified' ? '' : document.status;
  const metadata = [
    standardLabel(document.standard),
    subjects[document.subject] || document.subject,
    mediums[document.medium] || document.medium,
    document.page_count && document.page_count + ' pages',
    status,
  ].filter(Boolean).join(' · ');

  async function openPdf() {
    try {
      window.open(await getDocumentPdfUrl(document.id), '_blank', 'noopener,noreferrer');
    } catch {
      setError('Could not open the textbook.');
    }
  }

  async function remove() {
    if (!window.confirm('Delete “' + title + '” from the library?')) return;
    setPending(true);
    setError('');
    try {
      await deleteDocument(document.id);
      onDelete(document.id);
    } catch {
      setError('Could not delete the textbook.');
      setPending(false);
    }
  }

  return (
    <li className="library-row">
      <BookOpen className="book-icon" size={21} aria-hidden="true" />
      <div className="book-details">
        <h2>{title}</h2>
        {metadata && <p className="meta">{metadata}</p>}
        {error && <p className="meta" role="alert">{error}</p>}
      </div>
      <div className="book-actions">
        {url && <a className="text-link" href={url} target="_blank" rel="noreferrer">Open book</a>}
        {!url && isAdmin && <button className="text-link" type="button" onClick={openPdf}>Open PDF</button>}
        {isAdmin && <button className="text-link" type="button" onClick={remove} disabled={pending}>Delete</button>}
      </div>
    </li>
  );
}
