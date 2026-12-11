import React, { useId, useRef, useState } from 'react';
import { saveQuizAttempt } from '../../api/tutor';
import { useChat } from '../../contexts/ChatContext';
import { shortAnswerMatches } from '../../utils/quizGrade';

const normalize = (value) => String(value ?? '').normalize('NFKC').trim().toLowerCase().replace(/\s+/g, ' ').replace(/[.!?]+$/, '');

function correctChoice(question) {
  const exact = question.options.findIndex((option) => normalize(option) === normalize(question.answer));
  if (exact !== -1) return exact;
  const letter = /^([a-z])(?:[.)])?$/i.exec(String(question.answer).trim());
  return letter ? letter[1].toUpperCase().charCodeAt(0) - 65 : -1;
}

function correctAnswer(question) {
  return question.type === 'mcq' ? question.options[correctChoice(question)] ?? question.answer : question.answer;
}

export default function QuizCard({ quiz, sessionId, links, messageId, saved }) {
  const quizId = useId();
  const [responses, setResponses] = useState(saved?.responses || {});
  const [score, setScore] = useState(saved ? saved.score : null);
  const [saveState, setSaveState] = useState(saved ? 'saved' : 'idle');
  const saving = useRef(false);
  const { refreshWeakTopics } = useChat();
  const total = quiz.questions.length;
  const complete = quiz.questions.every(({ id }) => normalize(responses[id]) !== '');
  const revealed = score !== null;

  function isCorrect(question) {
    const response = responses[question.id];
    return question.type === 'mcq'
      ? response === correctChoice(question)
      : normalize(response) === normalize(question.answer) || shortAnswerMatches(response, question.answer);
  }

  async function save(value) {
    if (saving.current) return;
    saving.current = true;
    setSaveState('saving');
    try {
      await saveQuizAttempt({
        session_id: sessionId, standard: quiz.standard, subject: quiz.subject,
        topic: quiz.topic, score: value, total, message_id: messageId, responses,
      });
      setSaveState('saved');
      await refreshWeakTopics();
    } catch {
      setSaveState('error');
    } finally {
      saving.current = false;
    }
  }

  function submit(event) {
    event.preventDefault();
    if (!complete || revealed) return;
    const value = quiz.questions.filter(isCorrect).length;
    setScore(value);
    save(value);
  }

  function update(id, value) {
    setResponses((previous) => ({ ...previous, [id]: value }));
  }

  return (
    <form className="quiz-card" onSubmit={submit} aria-labelledby={quizId}>
      <h3 id={quizId}>{quiz.topic}</h3>
      {quiz.questions.map((question, index) => {
        const id = quizId + '-' + question.id;
        const link = links.get('[' + question.citation_n + ']');
        return (
          <fieldset className="quiz-question" key={question.id} disabled={revealed}>
            <legend><span>{index + 1}.</span> {question.question}</legend>
            {question.type === 'mcq' ? (
              <div className="quiz-choices">
                {question.options.map((option, optionIndex) => (
                  <label key={optionIndex}>
                    <input type="radio" name={id} value={optionIndex} checked={responses[question.id] === optionIndex}
                      onChange={() => update(question.id, optionIndex)} />
                    {option}
                  </label>
                ))}
              </div>
            ) : (
              <input className="field-control" aria-label={'Answer to question ' + (index + 1)}
                value={responses[question.id] || ''} onChange={(event) => update(question.id, event.target.value)} />
            )}
            {revealed && (
              <div className="quiz-explanation">
                <strong>{isCorrect(question) ? 'Correct' : 'Correct answer: ' + correctAnswer(question)}</strong>
                <p>{question.explanation?.trimEnd()}{link && <>{'\u00a0'}<a className="text-link" href={link} aria-haspopup="dialog">[{question.citation_n}]</a></>}</p>
              </div>
            )}
          </fieldset>
        );
      })}
      {revealed ? (
        <div className="quiz-result">
          <p role="status"><strong>Score {score}/{total}</strong>
            {' · '}{saveState === 'saved' ? 'Saved' : saveState === 'error' ? 'Could not save' : 'Saving…'}</p>
          {saveState === 'error' && <button className="button" type="button" onClick={() => save(score)}>Retry saving</button>}
        </div>
      ) : <button className="button button-primary" type="submit" disabled={!complete}>Check answers</button>}
    </form>
  );
}
