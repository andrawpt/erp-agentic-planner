import React from 'react'
import { GitCompare, RefreshCw, Layers, FileCode } from 'lucide-react'

interface ToolbarProps {
  onLoadSample: (sampleId: string) => void
  onSyncRAG: () => void
  onAnalyzeDiff: () => void
  onGeneratePlan: () => void
  isDiffLoading: boolean
  isPlanLoading: boolean
  isRAGLoading: boolean
}

export const Toolbar: React.FC<ToolbarProps> = ({
  onLoadSample,
  onSyncRAG,
  onAnalyzeDiff,
  onGeneratePlan,
  isDiffLoading,
  isPlanLoading,
  isRAGLoading,
}) => {
  return (
    <div className="px-6 py-2.5 bg-surface/30 border-b border-border/60 flex items-center justify-between gap-4 flex-wrap">
      {/* Test Scenarios & Knowledge Base Synchronization */}
      <div className="flex items-center gap-3">
        <div className="flex items-center gap-1.5">
          <span className="text-xs font-medium text-slate-400 mr-1 flex items-center gap-1 select-none">
            <Layers className="w-3.5 h-3.5 text-slate-400" />
            <span>Presets:</span>
          </span>

          <button
            type="button"
            onClick={() => onLoadSample('p2p')}
            disabled={isPlanLoading || isDiffLoading}
            className="h-7 px-3 rounded-md text-xs font-medium text-slate-200 bg-surface-subtle hover:bg-surface-elevated active:bg-surface border border-border/70 hover:border-border transition-colors inline-flex items-center gap-1.5 disabled:opacity-40"
            title="Load Procure-to-Pay workflow sample with budget authorization"
          >
            <FileCode className="w-3 h-3 text-slate-400" />
            <span>P2P (Budget Auth)</span>
          </button>

          <button
            type="button"
            onClick={() => onLoadSample('o2c')}
            disabled={isPlanLoading || isDiffLoading}
            className="h-7 px-3 rounded-md text-xs font-medium text-slate-200 bg-surface-subtle hover:bg-surface-elevated active:bg-surface border border-border/70 hover:border-border transition-colors inline-flex items-center gap-1.5 disabled:opacity-40"
            title="Load Order-to-Cash workflow sample with credit check"
          >
            <FileCode className="w-3 h-3 text-slate-400" />
            <span>O2C (Credit Check)</span>
          </button>
        </div>

        <div className="h-3.5 w-px bg-border/80" aria-hidden="true" />

        <button
          type="button"
          onClick={onSyncRAG}
          disabled={isRAGLoading || isPlanLoading}
          className="h-7 px-2.5 rounded-md text-xs font-medium text-slate-300 hover:text-slate-100 bg-transparent hover:bg-surface-subtle border border-border/50 hover:border-border transition-colors inline-flex items-center gap-1.5 disabled:opacity-40"
          title="Re-index Simple-ERP codebase into FAISS"
        >
          <RefreshCw className={`w-3 h-3 text-slate-400 ${isRAGLoading ? 'animate-spin text-accent' : ''}`} />
          <span>{isRAGLoading ? 'Indexing Codebase...' : 'Sync RAG Index'}</span>
        </button>
      </div>

      {/* Action Triggers */}
      <div className="flex items-center gap-2.5">
        <button
          type="button"
          onClick={onAnalyzeDiff}
          disabled={isDiffLoading || isPlanLoading}
          className="h-8 px-3.5 rounded-md text-xs font-medium text-slate-200 bg-surface-subtle hover:bg-surface-elevated active:bg-surface border border-border/70 hover:border-border transition-colors inline-flex items-center gap-1.5 disabled:opacity-40"
        >
          <GitCompare className={`w-3.5 h-3.5 text-slate-400 ${isDiffLoading ? 'animate-pulse' : ''}`} />
          <span>{isDiffLoading ? 'Diffing Models...' : 'Analyze BPMN Diff'}</span>
        </button>

        <button
          type="button"
          onClick={onGeneratePlan}
          disabled={isPlanLoading}
          className="h-8 px-4 rounded-md text-xs font-medium text-white bg-accent hover:bg-accent-hover active:bg-blue-700 shadow-panel transition-all inline-flex items-center gap-2 disabled:opacity-40"
        >
          {isPlanLoading ? (
            <>
              <span className="w-3.5 h-3.5 border-2 border-white/30 border-t-white rounded-full animate-spin" />
              <span>Synthesizing Plan...</span>
            </>
          ) : (
            <span>Generate Engineering Plan</span>
          )}
        </button>
      </div>
    </div>
  )
}
