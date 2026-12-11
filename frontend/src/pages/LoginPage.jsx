import React, { useState } from 'react';
import { Eye, EyeOff } from 'lucide-react';
import { Link, useNavigate } from 'react-router-dom';
import { useAuth } from '../contexts/AuthContext';
import { validateEmail } from '../api/auth';
import PublicHeader from '../components/layout/PublicHeader';
import './auth.css';

const disposableDomains = new Set([
  'tempmail.com', '10minutemail.com', 'guerrillamail.com', 'sharklasers.com', 'mailinator.com',
  'dispostable.com', 'yopmail.com', 'throwawaymail.com', 'fakeinbox.com', 'getairmail.com',
  'mohmal.com', 'crazymailing.com', 'inboxkitten.com', 'generator.email', 'trashmail.com',
  'nada.ltd', 'armyspy.com', 'cuvox.de', 'dayrep.com', 'einrot.com', 'fleckens.hu',
  'gustr.com', 'jourrapide.com', 'rhyta.com', 'superrito.com', 'teleworm.us',
]);

const views = {
  login: { title: 'Sign in', action: 'Sign in', busy: 'Signing in…' },
  register: { title: 'Create an account', action: 'Create account', busy: 'Creating account…' },
  reset: { title: 'Reset your password', action: 'Send reset link', busy: 'Sending link…' },
};

const authErrors = {
  'auth/email-already-in-use': 'This email already has an account. Try signing in.',
  'auth/account-exists-with-different-credential': 'This email already has an account. Sign in with your original method.',
  'auth/invalid-email': 'Enter a valid email address.',
  'auth/weak-password': 'Use at least six characters for your password.',
  'auth/user-not-found': 'No account was found for this email address.',
  'auth/wrong-password': 'The email or password is incorrect.',
  'auth/invalid-credential': 'The email or password is incorrect.',
  'auth/too-many-requests': 'Too many attempts. Try again later.',
  'auth/network-request-failed': 'Check your connection and try again.',
  'auth/popup-blocked': 'Allow pop-ups for this site and try again.',
  'auth/popup-closed-by-user': 'The Google sign-in window was closed.',
  'auth/unauthorized-domain': 'Google sign-in is unavailable on this address.',
  'auth/operation-not-allowed': 'This sign-in method is unavailable.',
};

export default function LoginPage() {
  const { user, login, loginWithGoogle, register, resetPassword } = useAuth();
  const navigate = useNavigate();
  const [view, setView] = useState('login');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [pending, setPending] = useState(null);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const { title, action, busy } = views[view];

  function changeView(nextView) {
    setView(nextView);
    setError('');
    setNotice('');
    setPassword('');
    setShowPassword(false);
  }

  async function submitEmail(event) {
    event.preventDefault();
    setError('');
    setNotice('');
    const address = email.trim().toLowerCase();
    if (disposableDomains.has(address.split('@')[1])) {
      setError('Enter a permanent email address.');
      return;
    }

    setPending('email');
    try {
      if (view !== 'login') await validateEmail(address);
      if (view === 'reset') {
        await resetPassword(address);
        setNotice('Check your inbox for a password reset link.');
      } else if (view === 'register') {
        await register(address, password);
        changeView('login');
        setNotice('Check your inbox to verify your email.');
      } else {
        await login(address, password);
        navigate('/app', { replace: true });
      }
    } catch (failure) {
      const detail = failure.response?.data?.detail;
      setError(authErrors[failure.code] || (typeof detail === 'string' ? detail : 'The request failed. Try again.'));
    } finally {
      setPending(null);
    }
  }

  async function submitGoogle() {
    setError('');
    setNotice('');
    setPending('google');
    try {
      await loginWithGoogle();
      navigate('/app', { replace: true });
    } catch (failure) {
      setError(authErrors[failure.code] || 'Google sign-in failed. Try again.');
    } finally {
      setPending(null);
    }
  }

  const Visibility = showPassword ? EyeOff : Eye;

  return (
    <>
      <PublicHeader />
      <main className="reading-column page-pad">
        <section className="auth-panel" aria-labelledby="auth-heading">
          <h1 id="auth-heading">{title}</h1>
          {notice && <p role="status" className="notice">{notice}</p>}
          {error && <p role="alert" className="notice">{error}</p>}
          {user ? <Link className="button button-primary" to="/app">Continue to your chats</Link> : (
            <>
              <form onSubmit={submitEmail} className="auth-form">
                <label className="field" htmlFor="email">Email
                  <input className="field-control" id="email" type="email" autoComplete="email"
                    value={email} onChange={(event) => setEmail(event.target.value)} required />
                </label>
                {view !== 'reset' && (
                  <div className="field">
                    <div className="field-label-row">
                      <label htmlFor="password">Password</label>
                      {view === 'login' && <button type="button" className="text-link" disabled={Boolean(pending)}
                        onClick={() => changeView('reset')}>Forgot password?</button>}
                    </div>
                    <div className="password-field">
                      <input className="field-control" id="password" type={showPassword ? 'text' : 'password'}
                        autoComplete={view === 'register' ? 'new-password' : 'current-password'}
                        value={password} onChange={(event) => setPassword(event.target.value)} required minLength={view === 'register' ? 6 : undefined} />
                      <button className="icon-button" type="button" aria-label={showPassword ? 'Hide password' : 'Show password'}
                        onClick={() => setShowPassword(!showPassword)}><Visibility size={17} aria-hidden="true" /></button>
                    </div>
                  </div>
                )}
                <button type="submit" className="button button-primary" disabled={Boolean(pending)}>{pending === 'email' ? busy : action}</button>
              </form>
              {view !== 'reset' && (
                <>
                  <div className="auth-divider" aria-hidden="true">or</div>
                  <button type="button" className="button google-button" disabled={Boolean(pending)} onClick={submitGoogle}>
                    {pending === 'google' ? 'Opening Google…' : 'Continue with Google'}
                  </button>
                </>
              )}
              <button type="button" className="text-link auth-alternate" disabled={Boolean(pending)}
                onClick={() => changeView(view === 'login' ? 'register' : 'login')}>
                {view === 'login' ? 'Create an account' : 'Back to sign in'}
              </button>
            </>
          )}
        </section>
      </main>
    </>
  );
}
