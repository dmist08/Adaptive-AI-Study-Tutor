import React, { useEffect, useRef, useState } from 'react';
import { Outlet } from 'react-router-dom';
import Sidebar from './Sidebar';
import TopAppBar from './TopAppBar';
import { ChatProvider } from '../../contexts/ChatContext';

const compactLayout = '(max-width: 760px)';

function Workspace() {
  const [compact, setCompact] = useState(() => window.matchMedia(compactLayout).matches);
  const [desktopOpen, setDesktopOpen] = useState(true);
  const [mobileOpen, setMobileOpen] = useState(false);
  const mobileSidebar = useRef(null);

  useEffect(() => {
    const query = window.matchMedia(compactLayout);
    const onChange = () => {
      setCompact(query.matches);
      setMobileOpen(false);
    };
    query.addEventListener('change', onChange);
    return () => query.removeEventListener('change', onChange);
  }, []);

  useEffect(() => {
    const dialog = mobileSidebar.current;
    if (mobileOpen && !dialog.open) dialog.showModal();
    if (!mobileOpen && dialog.open) dialog.close();
  }, [mobileOpen]);

  return (
    <div className="app-shell">
      <a href="#workspace-content" className="skip-link button">Skip to content</a>
      {!compact && desktopOpen && <Sidebar />}
      <dialog
        ref={mobileSidebar}
        className="mobile-navigation"
        aria-label="Study navigation"
        onClose={() => setMobileOpen(false)}
        onClick={(event) => {
          if (event.target === event.currentTarget) setMobileOpen(false);
        }}
      >
        {mobileOpen && <Sidebar onClose={() => setMobileOpen(false)} />}
      </dialog>
      <div className="app-body">
        <TopAppBar
          sidebarOpen={compact ? mobileOpen : desktopOpen}
          onToggleSidebar={() => compact ? setMobileOpen((open) => !open) : setDesktopOpen((open) => !open)}
        />
        <main id="workspace-content" tabIndex={-1} className="app-main"><Outlet /></main>
      </div>
    </div>
  );
}

export default function AppLayout() {
  return <ChatProvider><Workspace /></ChatProvider>;
}
