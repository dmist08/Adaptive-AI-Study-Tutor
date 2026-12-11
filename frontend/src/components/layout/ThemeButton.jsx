import React from 'react';
import { Moon, Sun } from 'lucide-react';
import { useTheme } from '../../contexts/ThemeContext';

export default function ThemeButton() {
  const { isDark, toggleTheme } = useTheme();
  const label = isDark ? 'Use light theme' : 'Use dark theme';
  const Symbol = isDark ? Sun : Moon;

  return (
    <button type="button" className="icon-button" aria-label={label} title={label} onClick={toggleTheme}>
      <Symbol size={19} aria-hidden="true" />
    </button>
  );
}
