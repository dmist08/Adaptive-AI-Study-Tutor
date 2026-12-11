import React, { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useTheme } from '../contexts/ThemeContext';
import { useAuth } from '../contexts/AuthContext';
import { getStudyStandard, saveStudyStandard, textbookStandards } from '../utils/textbooks';
import './workspace-pages.css';

export default function SettingsPage() {
  const { theme, setTheme } = useTheme();
  const { user, updateUserProfile, logout } = useAuth();
  const navigate = useNavigate();
  const [standard, setStandard] = useState(() => getStudyStandard() ?? '');
  const [editing, setEditing] = useState(false);
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');
  const details = [
    ['Name', user.name], ['Username', user.username], ['Email', user.email], ['School', user.school],
  ];

  function changeStandard(event) {
    const value = event.target.value;
    saveStudyStandard(value);
    setStandard(value);
  }

  async function save(event) {
    event.preventDefault();
    const fields = new FormData(event.currentTarget);
    const profile = Object.fromEntries([...fields].map(([key, value]) => [key, value.trim()]));
    profile.username = profile.username.toLowerCase();
    setSaving(true);
    setError('');
    try {
      await updateUserProfile(profile);
      setMessage('Profile saved.');
      setEditing(false);
    } catch (failure) {
      const detail = failure?.response?.data?.detail;
      setError(typeof detail === 'string' ? detail : 'Could not save your profile.');
    } finally {
      setSaving(false);
    }
  }

  async function signOut() {
    try {
      await logout();
      navigate('/login', { replace: true });
    } catch {
      setError('Could not sign out. Try again.');
    }
  }

  return (
    <div className="reading-column page-pad settings-page">
      <h1>Settings</h1>
      {message && <p className="notice" role="status">{message}</p>}
      {error && <p className="notice" role="alert">{error}</p>}
      <section className="settings-section" aria-labelledby="profile-heading">
        <div className="settings-heading">
          <h2 id="profile-heading">Profile</h2>
          {!editing && <button type="button" className="button" onClick={() => {
            setMessage(''); setError(''); setEditing(true);
          }}>Edit profile</button>}
        </div>
        {editing ? (
          <form className="profile-form" onSubmit={save}>
            <label className="field">Name<input name="name" className="field-control" defaultValue={user.name} autoComplete="name" /></label>
            <label className="field">Username<input name="username" className="field-control" defaultValue={user.username} autoComplete="username" required /></label>
            <label className="field">School<input name="school" className="field-control" defaultValue={user.school} /></label>
            <div className="settings-actions">
              <button className="button" type="button" disabled={saving} onClick={() => { setEditing(false); setError(''); }}>Cancel</button>
              <button className="button button-primary" type="submit" disabled={saving}>{saving ? 'Saving…' : 'Save profile'}</button>
            </div>
          </form>
        ) : (
          <dl className="profile-details">
            {details.map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value || 'Not set'}</dd></div>)}
          </dl>
        )}
      </section>
      <section className="settings-section" aria-labelledby="standard-heading">
        <div className="settings-heading">
          <h2 id="standard-heading"><label htmlFor="study-standard">Your standard</label></h2>
          <div className="field">
            <select className="field-control" id="study-standard" value={standard} onChange={changeStandard}>
              <option value="">Not set</option>
              {textbookStandards.map((level) => <option key={level} value={level}>Std {level}</option>)}
            </select>
          </div>
        </div>
      </section>
      <section className="settings-section" aria-labelledby="appearance-heading">
        <div className="settings-heading">
          <h2 id="appearance-heading">Appearance</h2>
          <div className="field">
            <label className="sr-only" htmlFor="settings-theme">Theme</label>
            <select className="field-control" id="settings-theme" value={theme} onChange={(event) => setTheme(event.target.value)}>
              <option value="light">Light</option>
              <option value="dark">Dark</option>
            </select>
          </div>
        </div>
      </section>
      <section className="settings-section" aria-labelledby="account-heading">
        <div className="settings-heading">
          <h2 id="account-heading">Account</h2>
          <button type="button" className="button" onClick={signOut}>Sign out</button>
        </div>
      </section>
    </div>
  );
}
