import React from 'react'
import type { RepoBPMNFile, PlanningMode } from '../types'

interface ToolbarProps {
  repoPath: string
  setRepoPath: (path: string) => void
  repoBpmnFiles: RepoBPMNFile[]
  selectedBpmnPath: string
  activeBpmnTab: 'old' | 'new'
  onSelectRepoBpmn: (relativePath: string) => void
  planningMode: PlanningMode
  setPlanningMode: (mode: PlanningMode) => void
  onSyncRAG: () => void
  onAnalyzeDiff: () => void
  onGeneratePlan: () => void
  isDiffLoading: boolean
  isPlanLoading: boolean
  isRAGLoading: boolean
}

export const Toolbar: React.FC<ToolbarProps> = ({
  repoPath,
  setRepoPath,
  repoBpmnFiles,
  selectedBpmnPath,
  activeBpmnTab,
  onSelectRepoBpmn,
  planningMode,
  setPlanningMode,
  onSyncRAG,
  onAnalyzeDiff,
  onGeneratePlan,
  isDiffLoading,
  isPlanLoading,
  isRAGLoading,
}) => {
  return (
    <div className="px-6 py-2.5 bg-surface/30 border-b border-border/60 flex items-center justify-between gap-3 flex-wrap">
      {/* Left: Target Repository & BPMN Selector */}
      <div className="flex items-center gap-2 flex-1 min-w-[260px] flex-wrap">
        <span className="text-xs font-medium text-slate-400 select-none">
          Target Repo
        </span>

        <input
          type="text"
          value={repoPath}
          onChange={(e) => setRepoPath(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && !isRAGLoading && !isPlanLoading) {
              onSyncRAG()
            }
          }}
          placeholder="e.g. simple-cuti or /abs/path/to/repo"
          className="h-8 px-2.5 rounded-md text-xs font-mono text-slate-100 bg-surface-subtle border border-border/70 focus:border-accent focus:outline-none w-52 md:w-64"
        />

        <button
          type="button"
          onClick={onSyncRAG}
          disabled={isRAGLoading || isPlanLoading}
          className="h-8 px-3 rounded-md text-xs font-medium text-slate-200 hover:text-white bg-surface-subtle hover:bg-surface-elevated border border-border/70 hover:border-border transition-colors inline-flex items-center gap-1.5 disabled:opacity-40"
          title="Index target local repository & scan BPMN files"
        >
          {isRAGLoading && (
            <span className="w-3 h-3 border-2 border-slate-400/40 border-t-accent rounded-full animate-spin" />
          )}
          <span>{isRAGLoading ? 'Indexing...' : 'Load & Index'}</span>
        </button>

        {repoBpmnFiles.length > 0 && (
          <select
            value={selectedBpmnPath}
            onChange={(e) => {
              if (e.target.value) onSelectRepoBpmn(e.target.value)
            }}
            disabled={isPlanLoading || isDiffLoading}
            className="h-8 px-2.5 rounded-md text-xs text-slate-100 bg-surface-subtle border border-border/70 focus:border-accent focus:outline-none max-w-[240px] md:max-w-[300px]"
            title={`Load selected BPMN into ${activeBpmnTab === 'new' ? 'New BPMN' : 'Base BPMN'}`}
          >
            <option value="" className="bg-slate-900">
              Select BPMN → {activeBpmnTab === 'new' ? 'New' : 'Base'} ({repoBpmnFiles.length})
            </option>
            {repoBpmnFiles.map((f) => (
              <option key={f.relative_path} value={f.relative_path} className="bg-slate-900">
                {f.level ? `[${f.level}] ` : ''}
                {f.process_name || f.filename} ({f.relative_path})
              </option>
            ))}
          </select>
        )}
      </div>

      {/* Right: Mode Selector & Actions */}
      <div className="flex items-center gap-2 flex-wrap">
        <select
          value={planningMode}
          onChange={(e) => setPlanningMode(e.target.value as PlanningMode)}
          disabled={isPlanLoading}
          className="h-8 px-2.5 rounded-md text-xs font-medium text-slate-100 bg-surface-subtle border border-border/70 focus:border-accent focus:outline-none cursor-pointer"
          title="Select planning architecture scenario"
        >
          <option value="single_no_rag" className="bg-slate-900">
            1. Single Agent (No RAG)
          </option>
          <option value="single_rag" className="bg-slate-900">
            2. Single Agent (With RAG)
          </option>
          <option value="multi_rag" className="bg-slate-900">
            3. Multi-Agent (LangGraph + RAG)
          </option>
        </select>

        <button
          type="button"
          onClick={onAnalyzeDiff}
          disabled={isDiffLoading || isPlanLoading}
          className="h-8 px-3 rounded-md text-xs font-medium text-slate-200 bg-surface-subtle hover:bg-surface-elevated active:bg-surface border border-border/70 hover:border-border transition-colors disabled:opacity-40"
        >
          {isDiffLoading ? 'Diffing...' : 'Analyze Diff'}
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
              <span>Generating...</span>
            </>
          ) : (
            <span>Generate Plan</span>
          )}
        </button>
      </div>
    </div>
  )
}
