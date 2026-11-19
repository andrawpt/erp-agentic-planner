import React from 'react'
import { Sun, Moon } from 'lucide-react'

interface HeaderProps {
  theme: 'dark' | 'light'
  onToggleTheme: () => void
}

export const Header: React.FC<HeaderProps> = ({ theme, onToggleTheme }) => {
  return (
    <header className="px-6 py-3 flex items-center justify-between border-b border-border/80 bg-surface/80 backdrop-blur-md sticky top-0 z-40">
      {/* Brand Identity */}
      <h1 className="text-lg font-bold tracking-tight text-slate-100">
        ERP Agentic Planner
      </h1>

      {/* Theme Switcher */}
      <button
        type="button"
        onClick={onToggleTheme}
        className="h-8 px-3 rounded-md text-xs font-medium text-slate-200 bg-surface-subtle hover:bg-surface-elevated border border-border/70 hover:border-border transition-colors inline-flex items-center gap-1.5"
        title={theme === 'dark' ? 'Switch to Light Mode' : 'Switch to Dark Mode'}
      >
        {theme === 'dark' ? (
          <>
            <Sun className="w-3.5 h-3.5 text-amber-400" />
            <span>Light</span>
          </>
        ) : (
          <>
            <Moon className="w-3.5 h-3.5 text-indigo-500" />
            <span>Dark</span>
          </>
        )}
      </button>
    </header>
  )
}
