import React from 'react';
import { PanelLeft } from 'lucide-react';
import { useMatch } from 'react-router-dom';
import ThemeButton from './ThemeButton';

export default function TopAppBar({ onToggleSidebar, sidebarOpen }) {
  const library = useMatch('/app/library');
  const settings = useMatch('/app/settings');

  return (
    <header className="app-top">
      <div className="top-actions">
        <button
          type="button"
          className="icon-button"
          aria-label="Toggle sidebar"
          aria-expanded={sidebarOpen}
          onClick={onToggleSidebar}
        >
          <PanelLeft size={20} aria-hidden="true" />
        </button>
        <span className="top-title">{library ? 'Library' : settings ? 'Settings' : 'Chat'}</span>
      </div>
      <ThemeButton />
    </header>
  );
}
