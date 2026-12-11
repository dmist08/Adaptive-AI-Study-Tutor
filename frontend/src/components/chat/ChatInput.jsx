import React, { useEffect, useId, useLayoutEffect, useRef, useState } from 'react';
import { ArrowUp, Plus, X } from 'lucide-react';
import { sanitizePaste } from '../../utils/pasteSanitizer';

const tools = [
  { mode: 'hint', label: 'Get a hint', description: 'Get a clue to try the problem yourself.', placeholder: 'Ask for a hint' },
  { mode: 'quiz', label: 'Quiz me', description: 'Practice the topic with a short quiz.', placeholder: 'Choose a topic for a quiz' },
  { mode: 'check_answer', label: 'Check my answer', description: 'Compare your answer with the textbook.', placeholder: 'Enter the question and your answer' },
];

const menuPositions = {
  ArrowDown: (index, length) => (index + 1) % length,
  ArrowUp: (index, length) => (index - 1 + length) % length,
  Home: () => 0,
  End: (_index, length) => length - 1,
};

export default function ChatInput({ onSend, disabled, mode, onModeChange }) {
  const [content, setContent] = useState('');
  const [menuOpen, setMenuOpen] = useState(false);
  const textarea = useRef(null);
  const form = useRef(null);
  const toolsArea = useRef(null);
  const menuButton = useRef(null);
  const menu = useRef(null);
  const initialItem = useRef(0);
  const menuId = useId();
  const tool = tools.find((item) => item.mode === mode);
  const placeholder = tool?.placeholder || 'Ask a textbook question';

  useLayoutEffect(() => {
    if (menuOpen) menu.current.children[initialItem.current].focus();
  }, [menuOpen]);

  useEffect(() => {
    if (!menuOpen) return;
    function closeOnOutsideClick(event) {
      if (!toolsArea.current?.contains(event.target)) setMenuOpen(false);
    }
    document.addEventListener('pointerdown', closeOnOutsideClick);
    return () => document.removeEventListener('pointerdown', closeOnOutsideClick);
  }, [menuOpen]);

  function openMenu(index = 0) {
    initialItem.current = index;
    setMenuOpen(true);
  }

  function handleMenuKey(event) {
    if (event.key === 'Escape' || event.key === 'Tab') {
      if (event.key === 'Escape') event.preventDefault();
      setMenuOpen(false);
      menuButton.current.focus();
      return;
    }

    const nextPosition = menuPositions[event.key];
    if (!nextPosition) return;
    const items = [...menu.current.children];
    const index = items.indexOf(document.activeElement);
    event.preventDefault();
    items[nextPosition(index, items.length)].focus();
  }

  function chooseTool(nextMode) {
    onModeChange(nextMode);
    setMenuOpen(false);
    textarea.current.focus();
  }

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
    // clear at once like other chat apps; put the draft back if the message was not sent
    setContent('');
    requestAnimationFrame(resize);
    if (!(await onSend(draft.trim()))) {
      setContent((current) => current === '' ? draft : current);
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
          if (event.nativeEvent.isComposing || event.keyCode === 229) return;
          if (event.key === 'Backspace' && !content && tool) {
            event.preventDefault();
            chooseTool('answer');
          }
          if (event.key === 'Enter' && !event.shiftKey) {
            event.preventDefault();
            form.current.requestSubmit();
          }
        }}
      />
      <div className="composer-actions">
        <div className="study-actions">
          <div className="study-tools" ref={toolsArea} onBlur={(event) => {
            if (!event.currentTarget.contains(event.relatedTarget)) setMenuOpen(false);
          }}>
            <button
              ref={menuButton}
              type="button"
              className="icon-button study-tools-button"
              id={menuId + '-button'}
              aria-label="Study tools"
              aria-haspopup="menu"
              aria-expanded={menuOpen}
              aria-controls={menuOpen ? menuId : undefined}
              onClick={() => menuOpen ? setMenuOpen(false) : openMenu()}
              onKeyDown={(event) => {
                if (event.key !== 'ArrowDown' && event.key !== 'ArrowUp') return;
                event.preventDefault();
                const index = event.key === 'ArrowUp' ? tools.length - 1 : 0;
                if (menuOpen) menu.current.children[index].focus();
                else openMenu(index);
              }}
            >
              <Plus size={18} aria-hidden="true" />
            </button>
            {menuOpen && (
              <div ref={menu} id={menuId} className="study-tools-menu" role="menu" aria-labelledby={menuId + '-button'} onKeyDown={handleMenuKey}>
                {tools.map(({ mode: nextMode, label, description }) => {
                  const id = menuId + '-' + nextMode;
                  return (
                    <button key={nextMode} type="button" role="menuitem" tabIndex={-1}
                      aria-labelledby={id} aria-describedby={id + '-description'} onClick={() => chooseTool(nextMode)}>
                      <span id={id}>{label}</span>
                      <span id={id + '-description'} className="meta">{description}</span>
                    </button>
                  );
                })}
              </div>
            )}
          </div>
          {tool && (
            <button className="tool-chip" type="button" aria-label={'Clear ' + tool.label} onClick={() => chooseTool('answer')}>
              {tool.label} <X size={14} aria-hidden="true" />
            </button>
          )}
        </div>
        <button type="submit" className="button button-primary send-button" aria-label="Send" disabled={disabled || !content.trim()}>
          <ArrowUp size={18} aria-hidden="true" />
        </button>
      </div>
    </form>
  );
}
