import React from 'react';
import { BookOpen } from 'lucide-react';
import { externalBookUrl, standardLabel } from '../../utils/citations';
import { subjects } from '../../utils/textbooks';

const mediums = { en: 'English', gu: 'Gujarati' };

export default function DocumentCard({ document }) {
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

  return (
    <li className="library-row">
      <BookOpen className="book-icon" size={21} aria-hidden="true" />
      <div className="book-details">
        <h2>{title}</h2>
        {metadata && <p className="meta">{metadata}</p>}
      </div>
      {url && <div className="book-actions"><a className="text-link" href={url} target="_blank" rel="noreferrer">Open book</a></div>}
    </li>
  );
}
