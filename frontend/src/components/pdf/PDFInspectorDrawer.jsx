import React, { useState } from 'react';
import Icon from '../common/Icon';
import { motion, AnimatePresence } from 'framer-motion';

// Shows a citation's excerpt, book and page. The PDFs are not hosted; when the book has an
// official_url, "Open page N" links to the official PDF at that page.
export default function PDFInspectorDrawer({ isOpen, onClose, citation }) {
  const [copied, setCopied] = useState(false);

  const textbookName = citation?.textbook_name || 'Textbook';
  const page = Number(citation?.page_number) || 1;
  const snippet = citation?.snippet || '';
  const officialUrl = citation?.official_url;

  const handleCopySnippet = () => {
    if (snippet) {
      navigator.clipboard.writeText(snippet);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    }
  };

  return (
    <AnimatePresence>
      {isOpen && (
        <>
          {/* Backdrop */}
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 0.4 }}
            exit={{ opacity: 0 }}
            className="fixed inset-0 bg-black z-40"
            onClick={onClose}
          />

          {/* Slide-in Drawer */}
          <motion.div
            initial={{ x: '100%' }}
            animate={{ x: 0 }}
            exit={{ x: '100%' }}
            transition={{ type: 'spring', damping: 26, stiffness: 220 }}
            className="fixed right-0 top-0 bottom-0 w-full md:w-[480px] bg-surface z-50 shadow-2xl flex flex-col border-l border-outline-variant"
            role="dialog"
            aria-label={`Citation: ${textbookName}, page ${page}`}
          >
            {/* Header */}
            <div className="h-16 flex items-center justify-between px-5 border-b border-outline-variant bg-surface-container-lowest flex-shrink-0">
              <div className="flex items-center gap-3 min-w-0 pr-2">
                <div className="w-8 h-8 rounded-lg bg-primary/10 text-primary flex items-center justify-center flex-shrink-0 shadow-xs">
                  <Icon name="menu_book" style={{ fontSize: '18px' }} />
                </div>
                <div className="min-w-0">
                  <h2 className="text-sm font-semibold text-on-surface truncate" title={textbookName}>
                    {textbookName}
                  </h2>
                  <p className="text-[11px] text-on-surface-variant">
                    <span className="font-semibold text-primary">Page {page}</span>
                  </p>
                </div>
              </div>

              <button
                onClick={onClose}
                className="p-1.5 hover:bg-surface-container text-on-surface-variant hover:text-on-surface rounded-lg"
                title="Close"
                aria-label="Close"
              >
                <Icon name="close" style={{ fontSize: '20px' }} />
              </button>
            </div>

            {/* Excerpt */}
            <div className="flex-1 overflow-auto px-5 py-4">
              <div className="flex items-center justify-between gap-1.5 text-[11px] font-semibold text-primary uppercase tracking-wider mb-1.5">
                <div className="flex items-center gap-1.5">
                  <Icon name="format_quote" style={{ fontSize: '15px' }} />
                  <span>Textbook excerpt (page {page})</span>
                </div>
                {snippet && (
                  <button
                    onClick={handleCopySnippet}
                    className="text-[11px] font-medium text-on-surface-variant hover:text-primary transition-colors flex items-center gap-1 normal-case px-1.5 py-0.5 rounded hover:bg-surface-container-high"
                    title="Copy excerpt to clipboard"
                  >
                    <Icon name={copied ? 'check' : 'content_copy'} style={{ fontSize: '12px' }} />
                    {copied ? 'Copied' : 'Copy'}
                  </button>
                )}
              </div>
              <div className="text-sm text-on-surface leading-relaxed font-sans bg-surface-container-lowest p-3 rounded-lg border border-outline-variant/60 shadow-xs whitespace-pre-line">
                {snippet ? `"${snippet}"` : 'No excerpt available.'}
              </div>

              {officialUrl && (
                <a
                  href={`${officialUrl}#page=${page}`}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="mt-4 inline-flex px-4 py-2 bg-primary text-on-primary rounded-lg text-xs font-medium items-center gap-1.5 hover:bg-primary-container"
                >
                  <Icon name="open_in_new" style={{ fontSize: '14px' }} /> Open page {page}
                </a>
              )}
            </div>
          </motion.div>
        </>
      )}
    </AnimatePresence>
  );
}
