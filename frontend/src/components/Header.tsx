import React from 'react'
import type { LLMInfo, RAGStatus } from '../types'

interface HeaderProps {
  llmInfo?: LLMInfo | null
  ragStatus?: RAGStatus | null
}

export const Header: React.FC<HeaderProps> = () => {
  return (
    <header className="px-6 py-3 flex items-center justify-between border-b border-border/80 bg-surface/80 backdrop-blur-md sticky top-0 z-40">
      {/* Brand Identity */}
      <div className="flex items-center gap-3">
        <div className="w-8 h-8 rounded-lg bg-surface-elevated border border-border flex items-center justify-center text-accent shadow-panel">
          <svg
            className="w-4 h-4 text-accent"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="2"
            strokeLinecap="round"
            strokeLinejoin="round"
          >
            <rect x="3" y="3" width="6" height="6" rx="1.5" />
            <rect x="15" y="15" width="6" height="6" rx="1.5" />
            <path d="M9 6h6a3 3 0 0 1 3 3v6" />
            <path d="M9 18H6a3 3 0 0 1-3-3V9" />
          </svg>
        </div>

        <span className="text-sm font-semibold tracking-tight text-slate-100">
          ERP Agentic Planner
        </span>
      </div>
    </header>
  )
}
