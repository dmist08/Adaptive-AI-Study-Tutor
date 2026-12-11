import React, { useId, useLayoutEffect, useRef, useState } from 'react';
import { X } from 'lucide-react';
import { externalBookUrl, standardLabel } from '../../utils/citations';
import './citation-drawer.css';

export default function PDFInspectorDrawer({ isOpen, onClose, citation }) {
  const drawer = useRef(null);
  const title = useId();
  const [copyStatus, setCopyStatus] = useState('');
  const textbook = citation?.textbook_name || 'Textbook';
  const page = Number(citation?.page_number) || 1;
  const snippet = citation?.snippet?.trim();
  const url = externalBookUrl(citation?.official_url, page);
  const metadata = [standardLabel(citation?.standard), 'Page ' + page].filter(Boolean).join(' · ');

  useLayoutEffect(() => {
    const panel = drawer.current;
    if (isOpen && !panel.open) panel.showModal();
    if (!isOpen && panel.open) panel.close();
  }, [isOpen]);

  async function copyExcerpt() {
    try {
      await navigator.clipboard.writeText(snippet);
      setCopyStatus('Excerpt copied.');
    } catch {
      setCopyStatus('Could not copy the excerpt.');
    }
  }

  return (
    <dialog className="citation-drawer" ref={drawer} aria-labelledby={title} onClose={onClose} onClick={(event) => {
      if (event.target === event.currentTarget) drawer.current.close();
    }}>
      <div className="citation-panel">
        <header className="citation-header">
          <div>
            <h2 id={title}>{textbook}</h2>
            <p className="meta">{metadata}</p>
          </div>
          <button className="icon-button" type="button" aria-label="Close excerpt" onClick={() => drawer.current.close()}>
            <X size={19} aria-hidden="true" />
          </button>
        </header>
        <div className="citation-excerpt">
          {snippet ? <blockquote>{snippet}</blockquote> : <p className="muted">No excerpt available.</p>}
          <div className="citation-actions">
            {url && <a className="button button-primary" href={url} target="_blank" rel="noreferrer">Open page {page}</a>}
            {snippet && <button className="button" type="button" onClick={copyExcerpt}>Copy excerpt</button>}
          </div>
          {copyStatus && <p className="meta" role="status">{copyStatus}</p>}
        </div>
      </div>
    </dialog>
  );
}
