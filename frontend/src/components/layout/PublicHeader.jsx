import React from 'react';
import { BookOpen } from 'lucide-react';
import { Link } from 'react-router-dom';
import ThemeButton from './ThemeButton';

export default function PublicHeader({ action, compactBrand = false }) {
  return (
    <header className="public-top">
      <Link to="/" className="brand">
        <BookOpen size={21} aria-hidden="true" />
        {compactBrand ? (
          <>
            <span className="brand-full">Adaptive AI Study Tutor</span>
            <span className="brand-short">Study Tutor</span>
          </>
        ) : 'Adaptive AI Study Tutor'}
      </Link>
      <div className="top-actions"><ThemeButton />{action}</div>
    </header>
  );
}
