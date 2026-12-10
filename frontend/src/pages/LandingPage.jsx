import React from 'react';
import { useNavigate } from 'react-router-dom';
import { motion } from 'framer-motion';
import { useTheme } from '../contexts/ThemeContext';
import Icon from '../components/common/Icon';
import AmbientGradient from '../components/landing/AmbientGradient';
import WordReveal from '../components/landing/WordReveal';

export default function LandingPage() {
  const navigate = useNavigate();
  const { isDark, toggleTheme } = useTheme();

  return (
    <div className="min-h-screen bg-surface flex flex-col md:flex-row overflow-hidden relative transition-colors duration-200">
      <AmbientGradient />

      {/* Theme Toggle Button */}
      <div className="absolute top-4 right-4 sm:top-6 sm:right-6 z-20">
        <button
          type="button"
          onClick={toggleTheme}
          className="p-2.5 px-3.5 rounded-xl bg-surface-container-lowest/80 backdrop-blur-md border border-outline-variant/40 text-on-surface-variant hover:text-primary hover:border-primary/40 shadow-sm transition-all flex items-center gap-2 text-xs font-medium focus:outline-none focus:ring-2 focus:ring-primary/40"
          title={isDark ? 'Switch to Light Mode' : 'Switch to Dark Mode'}
          aria-label="Toggle Theme"
        >
          <Icon name={isDark ? 'light_mode' : 'dark_mode'} style={{ fontSize: '18px' }} />
          <span className="hidden sm:inline font-sans">{isDark ? 'Light' : 'Dark'}</span>
        </button>
      </div>
      
      <div className="flex-1 flex flex-col justify-center p-8 md:p-16 z-10">
        <motion.h1 
          initial={{ opacity: 0, y: 20 }}
          animate={{ opacity: 1, y: 0 }}
          className="text-4xl md:text-6xl font-display font-bold text-on-surface mb-6 max-w-xl leading-tight"
        >
          Ask your textbooks anything.
        </motion.h1>
        
        <motion.p 
          initial={{ opacity: 0, y: 20 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ delay: 0.2 }}
          className="text-lg text-on-surface-variant mb-8 max-w-lg leading-relaxed"
        >
          The official conversational AI assistant for the Gujarat State School Board. 
          Search, study, and verify answers directly from Std 9 to 12 textbooks.
        </motion.p>
        
        <motion.div 
          initial={{ opacity: 0, y: 20 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ delay: 0.4 }}
          className="flex gap-4"
        >
          <button 
            onClick={() => navigate('/login')} 
            className="bg-primary text-on-primary px-8 py-3 rounded-full font-medium hover:bg-primary-container hover:text-on-primary-container transition-colors shadow-md hover:shadow-lg"
          >
            Enter Study
          </button>
          <button className="bg-surface-container-high text-on-surface px-8 py-3 rounded-full font-medium hover:bg-surface-container-highest transition-colors">
            Watch Demo
          </button>
        </motion.div>

        <motion.div
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          transition={{ delay: 0.8 }}
          className="flex gap-6 mt-12 text-sm text-on-surface-variant"
        >
          <span className="flex items-center gap-2">
            <span className="w-2 h-2 rounded-full bg-subject-maths"></span>
            Mathematics
          </span>
          <span className="flex items-center gap-2">
            <span className="w-2 h-2 rounded-full bg-subject-science"></span>
            Science
          </span>
          <span className="flex items-center gap-2">
            <span className="w-2 h-2 rounded-full bg-subject-social"></span>
            Social Science
          </span>
        </motion.div>
      </div>
      
      <div className="flex-1 hidden md:flex items-center justify-center relative z-10">
        <div className="max-w-sm w-full p-8 rounded-3xl bg-surface-container-lowest/80 backdrop-blur-md border border-outline-variant/40 shadow-lg">
          <Icon name="school" className="text-primary" style={{ fontSize: '48px' }} />
          <h3 className="text-xl font-display font-bold text-on-surface mt-4">Adaptive AI Study Tutor</h3>
          <ul className="mt-4 space-y-3 text-sm text-on-surface-variant">
            <li className="flex items-center gap-2"><Icon name="menu_book" style={{ fontSize: '18px' }} /> Answers only from official textbooks</li>
            <li className="flex items-center gap-2"><Icon name="format_quote" style={{ fontSize: '18px' }} /> Page citations for every answer</li>
            <li className="flex items-center gap-2"><Icon name="translate" style={{ fontSize: '18px' }} /> English and Gujarati medium, Std 9 to 12</li>
          </ul>
        </div>
      </div>
    </div>
  );
}
