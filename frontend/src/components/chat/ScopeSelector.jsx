import React from 'react';

export const subjects = {
  maths: 'Maths',
  science: 'Science',
  social_science: 'Social Science',
  physics: 'Physics',
  chemistry: 'Chemistry',
  biology: 'Biology',
};

const fields = [
  { name: 'standard', label: 'Standard', options: [9, 10, 11, 12].map((standard) => [standard, 'Std ' + standard]) },
  { name: 'subject', label: 'Subject', options: Object.entries(subjects) },
  { name: 'medium', label: 'Medium', options: [['en', 'English'], ['gu', 'Gujarati']] },
];

export default function ScopeSelector({ scope, onChange }) {
  function setField(name, value) {
    const next = { ...scope };
    if (!value) delete next[name];
    else next[name] = name === 'standard' ? Number(value) : value;
    onChange(next);
  }

  return (
    <div className="chat-scope" role="group" aria-label="Textbook scope">
      {fields.map(({ name, label, options }) => (
        <div key={name} className="field">
          <label htmlFor={'scope-' + name}>{label}</label>
          <select id={'scope-' + name} className="field-control" value={scope[name] ?? ''}
            onChange={(event) => setField(name, event.target.value)}>
            <option value="">Auto</option>
            {options.map(([value, text]) => <option key={value} value={value}>{text}</option>)}
          </select>
        </div>
      ))}
    </div>
  );
}
