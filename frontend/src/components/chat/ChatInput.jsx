import React, { useState, useRef } from 'react';
import { ArrowUp } from 'lucide-react';
import { sanitizePaste } from '../../utils/pasteSanitizer';

const modes = [
  { id: 'answer', label: 'Answer', placeholder: 'Ask a textbook question' },
  { id: 'hint', label: 'Hint', placeholder: 'Ask for a hint' },
  { id: 'quiz', label: 'Quiz', placeholder: 'Choose a topic for a quiz' },
  { id: 'check_answer', label: 'Check', placeholder: 'Enter the question and your answer' },
];

export default function ChatInput({ onSend, disabled, mode, onModeChange }) {
  const [content, setContent] = useState('');
  const textarea = useRef(null);
  const form = useRef(null);
  const placeholder = modes.find(({ id }) => id === mode).placeholder;

  function resize() {
    const input = textarea.current;
    if (!input) return;
    input.style.height = 'auto';
    input.style.height = Math.min(input.scrollHeight, 160) + 'px';
  }

  function handlePaste(event) {
    const pasted = event.clipboardData.getData('text/plain');
    const cleaned = sanitizePaste(pasted);
    if (cleaned === pasted.trim()) return;
    event.preventDefault();
    const input = event.currentTarget;
    input.setRangeText(cleaned, input.selectionStart, input.selectionEnd, 'end');
    setContent(input.value);
    resize();
  }

  async function submit(event) {
    event.preventDefault();
    if (disabled || !content.trim()) return;
    const draft = content;
    if (await onSend(draft.trim())) {
      setContent((current) => current === draft ? '' : current);
      requestAnimationFrame(resize);
    }
  }

  return (
    <form ref={form} className="chat-composer" onSubmit={submit}>
      <label htmlFor="chat-message" className="sr-only">{placeholder}</label>
      <textarea
        ref={textarea}
        id="chat-message"
        rows={1}
        value={content}
        placeholder={placeholder}
        onChange={(event) => { setContent(event.target.value); resize(); }}
        onPaste={handlePaste}
        onKeyDown={(event) => {
          if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing && event.keyCode !== 229) {
            event.preventDefault();
            form.current.requestSubmit();
          }
        }}
      />
      <div className="composer-actions">
        <fieldset className="mode-switch">
          <legend className="sr-only">Tutor mode</legend>
          {modes.map(({ id, label }) => (
            <label key={id}>
              <input type="radio" name="tutor-mode" value={id} checked={mode === id} onChange={() => onModeChange(id)} />
              <span>{label}</span>
            </label>
          ))}
        </fieldset>
        <button type="submit" className="button button-primary send-button" disabled={disabled || !content.trim()}>
          Send <ArrowUp size={17} aria-hidden="true" />
        </button>
      </div>
    </form>
  );
}
