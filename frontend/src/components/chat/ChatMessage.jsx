import React, { useId } from 'react';
import ReactMarkdown from 'react-markdown';
import remarkMath from 'remark-math';
import rehypeKatex from 'rehype-katex';
import QuizCard from './QuizCard';
import { externalBookUrl, standardLabel } from '../../utils/citations';

const verdicts = {
  correct: 'Correct',
  partially_correct: 'Partially correct',
  incorrect: 'Incorrect',
};

function remarkCitationLinks({ links }) {
  function addLinks(node) {
    if (!node.children || node.type === 'link' || node.type === 'linkReference') return;
    node.children = node.children.flatMap((child) => {
      if (child.type !== 'text') {
        addLinks(child);
        return [child];
      }
      return child.value.split(/(\s*\[\d+\])/).filter(Boolean).flatMap((value) => {
        const marker = /^(\s*)(\[\d+\])$/.exec(value);
        const target = marker && links.get(marker[2]);
        if (!target) return [{ type: 'text', value }];

        // Keep the source number with the preceding word, even across inline formatting.
        return [
          { type: 'text', value: marker[1] ? '\u00a0' : '\u2060' },
          { type: 'link', url: target, children: [{ type: 'text', value: marker[2] }] },
        ];
      });
    });
  }
  return addLinks;
}

function languageOf(text) {
  return /[\u0A80-\u0AFF]/.test(text) ? 'gu' : undefined;
}

export default function ChatMessage({ message, sessionId, onCitationClick }) {
  const answerId = useId();
  const language = languageOf(message.content);
  if (message.role === 'user') {
    return (
      <article className="chat-question">
        <h2>You</h2>
        <p lang={language}>{message.content}</p>
      </article>
    );
  }
  if (message.refused) {
    return <article className="notice refusal" lang={language}>
      {message.content || 'I could not find an answer in the available textbooks.'}
    </article>;
  }

  const citations = (message.citations || []).map((citation, index) => ({
    ...citation, n: citation.n || index + 1, target: 'source-' + answerId + '-' + (citation.n || index + 1),
  }));
  const links = new Map(citations.map(({ n, target }) => ['[' + n + ']', '#' + target]));
  const label = { hint: 'Hint', quiz: 'Quiz', check_answer: 'Check' }[message.mode] || 'Answer';
  const content = (message.content || '')
    .replace(/\\\(([\s\S]+?)\\\)/g, (_match, math) => '$' + math + '$')
    .replace(/\\\[([\s\S]+?)\\\]/g, (_match, math) => '\n\n$$\n' + math.trim() + '\n$$\n\n');

  return (
    <article className="chat-answer">
      <div className="answer-heading">
        <h2>{label}</h2>
        {verdicts[message.verdict] && <span className="verdict">{verdicts[message.verdict]}</span>}
      </div>
      <div className="answer-text" lang={language}>
        <ReactMarkdown remarkPlugins={[remarkMath, [remarkCitationLinks, { links }]]} rehypePlugins={[rehypeKatex]}>
          {content}
        </ReactMarkdown>
      </div>
      {message.quiz?.questions?.length > 0 && (
        <QuizCard quiz={message.quiz} sessionId={sessionId} links={links} />
      )}
      {citations.length > 0 && (
        <section className="answer-sources" aria-label="Textbook sources">
          <h3>Sources</h3>
          <ol>
            {citations.map((citation) => {
              const url = externalBookUrl(citation.official_url, citation.page_number);
              const label = [
                citation.textbook_name || citation.filename || 'Textbook',
                standardLabel(citation.standard),
                citation.page_number && 'p. ' + citation.page_number,
              ].filter(Boolean).join(' · ');
              return (
                <li key={citation.n} id={citation.target} tabIndex={-1}>
                  <span className="footnote-number" aria-hidden="true">{citation.n}.</span>
                  <span lang={languageOf(label)}>{label}</span>
                  {onCitationClick && (
                    <button type="button" className="text-link" onClick={() => onCitationClick(citation)}>Read excerpt</button>
                  )}
                  {url && (
                    <a className="text-link" href={url} target="_blank" rel="noreferrer"
                      aria-label={'Open page ' + (citation.page_number || '') + ' of ' + (citation.textbook_name || 'the textbook')}>
                      Open page
                    </a>
                  )}
                </li>
              );
            })}
          </ol>
        </section>
      )}
    </article>
  );
}
