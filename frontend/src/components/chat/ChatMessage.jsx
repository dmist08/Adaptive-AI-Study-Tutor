import React, { useId, useRef, useState } from 'react';
import { Check, Copy } from 'lucide-react';
import ReactMarkdown from 'react-markdown';
import remarkMath from 'remark-math';
import rehypeKatex from 'rehype-katex';
import QuizCard from './QuizCard';
import { externalBookUrl, standardLabel } from '../../utils/citations';
import { mergeCitationItems } from '../../utils/chatMarkdown';

const verdicts = {
  correct: 'Correct',
  partially_correct: 'Partially correct',
  incorrect: 'Incorrect',
};

function appendReference(children, marker, target) {
  const reference = [
    { type: 'text', value: marker[1] ? '\u00a0' : '\u2060' },
    {
      type: 'link', url: target, data: { hProperties: { 'aria-haspopup': 'dialog' } },
      children: [{ type: 'text', value: marker[2] }],
    },
  ];
  const last = children.at(-1);
  const punctuation = last?.type === 'text' && /^\p{P}+$/u.test(last.value);
  const inline = punctuation ? children.at(-2) : last;
  if (inline?.type === 'inlineMath') {
    const group = children.splice(punctuation ? -2 : -1);
    children.push({
      type: 'citationGroup',
      data: { hName: 'span', hProperties: { className: ['citation-group'] } },
      children: [...group, ...reference],
    });
  } else {
    children.push(...reference);
  }
}

function remarkCitationLinks({ links }) {
  function addLinks(node) {
    if (!node.children || node.type === 'link' || node.type === 'linkReference') return;
    const children = [];
    for (const child of node.children) {
      if (child.type !== 'text') {
        addLinks(child);
        children.push(child);
        continue;
      }

      for (const value of child.value.split(/(\s*\[\d+\])/).filter(Boolean)) {
        const marker = /^(\s*)(\[\d+\])$/.exec(value);
        const target = marker && links.get(marker[2]);
        if (target) appendReference(children, marker, target);
        else children.push({ type: 'text', value });
      }
    }
    node.children = children;
  }
  return addLinks;
}

function languageOf(text) {
  return /[\u0A80-\u0AFF]/.test(text) ? 'gu' : undefined;
}

function CopyResponse({ text }) {
  const [status, setStatus] = useState('');
  const Icon = status === 'copied' ? Check : Copy;

  async function copy() {
    setStatus('');
    try {
      await navigator.clipboard.writeText(text);
      setStatus('copied');
    } catch {
      setStatus('error');
    }
  }

  return (
    <div className="response-actions">
      <button className="icon-button" type="button" aria-label="Copy response" title="Copy response" onClick={copy}>
        <Icon size={16} aria-hidden="true" />
      </button>
      <span role="status" className={status === 'error' ? 'meta' : 'sr-only'}>
        {status === 'copied' ? 'Response copied.' : status === 'error' ? 'Could not copy the response.' : ''}
      </span>
    </div>
  );
}

function quizText(quiz) {
  const questions = quiz?.questions?.map((question, index) => [
    `${index + 1}. ${question.question}`,
    ...(question.options || []).map(option => `   - ${option}`),
  ].join('\n'));
  return questions?.length ? [quiz.topic, questions.join('\n\n')].filter(Boolean).join('\n\n') : '';
}

export default function ChatMessage({ message, sessionId, onCitationClick, streaming = false }) {
  const answerId = useId();
  const sources = useRef(null);
  const language = languageOf(message.content);
  if (message.role === 'user') {
    return (
      <article className="chat-question" aria-label="Your message">
        <p lang={language}>{message.content}</p>
      </article>
    );
  }
  if (message.refused) {
    const refusal = message.content || 'I could not find an answer in the available textbooks.';
    return <article className="chat-answer" aria-label="Tutor message">
      <p className="answer-text refusal" lang={language}>{refusal}</p>
      <CopyResponse text={refusal} />
    </article>;
  }

  const citations = (message.citations || []).map((citation, index) => ({
    ...citation, n: citation.n || index + 1, target: 'source-' + answerId + '-' + (citation.n || index + 1),
  }));
  const links = new Map(citations.map(({ n, target }) => ['[' + n + ']', '#' + target]));
  const label = { hint: 'Hint', quiz: 'Quiz', check_answer: 'Check' }[message.mode];
  const verdict = verdicts[message.verdict];
  const content = mergeCitationItems((message.content || '')
    .replace(/\\\(([\s\S]+?)\\\)/g, (_match, math) => '$' + math + '$')
    .replace(/\\\[([\s\S]+?)\\\]/g, (_match, math) => '\n\n$$\n' + math.trim() + '\n$$\n\n'));
  const response = streaming ? '' : [verdict, content.trim(), quizText(message.quiz)].filter(Boolean).join('\n\n');

  function openReference(event) {
    const href = event.target.closest?.('a')?.getAttribute('href');
    if (!href?.startsWith('#source-') || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    const citation = citations.find(({ target }) => '#' + target === href);
    if (!citation) return;
    sources.current.open = true;
    if (onCitationClick) {
      event.preventDefault();
      onCitationClick(citation);
    }
  }

  return (
    <article className="chat-answer" aria-label="Tutor message" onClick={openReference}>
      {(label || verdict) && (
        <div className="answer-heading">
          {label && <h2>{label}</h2>}
          {verdict && <span className="verdict">{verdict}</span>}
        </div>
      )}
      <div className="answer-text" lang={language}>
        <ReactMarkdown remarkPlugins={[remarkMath, [remarkCitationLinks, { links }]]} rehypePlugins={[[rehypeKatex, { trust: false }]]}>
          {content}
        </ReactMarkdown>
      </div>
      {message.quiz?.questions?.length > 0 && (
        <QuizCard quiz={message.quiz} sessionId={sessionId} links={links} messageId={message.id} saved={message.quiz_result} />
      )}
      {citations.length > 0 && (
        <details className="answer-sources" ref={sources}>
          <summary>{citations.length} {citations.length === 1 ? 'source' : 'sources'}</summary>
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
                    <button type="button" className="text-link" aria-haspopup="dialog" onClick={() => onCitationClick(citation)}>Read excerpt</button>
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
        </details>
      )}
      {response && <CopyResponse text={response} />}
    </article>
  );
}
