import React from 'react';
import { ArrowRight } from 'lucide-react';
import { Link } from 'react-router-dom';
import { useAuth } from '../contexts/AuthContext';
import PublicHeader from '../components/layout/PublicHeader';
import './workspace-pages.css';

const modes = [
  ['Answer', 'Ask a question and follow the source to the textbook page.'],
  ['Hint', 'Get a clue and work out the answer yourself.'],
  ['Quiz', 'Try a short quiz and review the explanations.'],
  ['Check', 'Compare your answer with the textbook.'],
];

export default function LandingPage() {
  const { user } = useAuth();
  const target = user ? '/app/chat' : '/login';

  return (
    <>
      <PublicHeader compactBrand action={!user && <Link to="/login" className="button">Sign in</Link>} />
      <main className="landing-page">
        <section className="landing-intro" aria-labelledby="landing-title">
          <h1 id="landing-title">Study your <span>Gujarat Board</span> textbooks</h1>
          <p>For Std 9–12 students in English and Gujarati medium.</p>
          <Link className="button button-primary" to={target}>Open study tutor <ArrowRight size={17} aria-hidden="true" /></Link>
        </section>
        <section className="landing-modes" aria-labelledby="modes-title">
          <h2 id="modes-title">Four ways to study</h2>
          <dl>
            {modes.map(([mode, description]) => (
              <div key={mode}>
                <dt>{mode}</dt>
                <dd>{description}</dd>
              </div>
            ))}
          </dl>
        </section>
      </main>
    </>
  );
}
