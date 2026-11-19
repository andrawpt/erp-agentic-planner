import React from 'react'
import { GitCompare, RefreshCw, Layers, FileCode, FolderOpen, FileSearch } from 'lucide-react'
import type { RepoBPMNFile } from '../types'

interface ToolbarProps {
  repoPath: string
  setRepoPath: (path: string) => void
  repoBpmnFiles: RepoBPMNFile[]
  selectedBpmnPath: string
  onSelectRepoBpmn: (relativePath: string) => void
  onLoadSample: (sampleId: string) => void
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
  onSelectRepoBpmn,
  onLoadSample,
  onSyncRAG,
  onAnalyzeDiff,
  onGeneratePlan,
  isDiffLoading,
  isPlanLoading,
  isRAGLoading,
}) => {
  return (
    <div className="px-6 py-2.5 bg-surface/30 border-b border-border/60 flex flex-col gap-2">
      {/* Row 1: Dynamic Local Repository & BPMN Discovery */}
      <div className="flex items-center justify-between gap-3 flex-wrap">
        <div className="flex items-center gap-2 flex-1 min-w-[280px] flex-wrap">
          <div className="flex items-center gap-1.5 text-xs font-medium text-slate-400 select-none">
            <FolderOpen className="w-3.5 h-3.5 text-slate-400" />
            <span>Target Repo:</span>
          </div>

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
            className="h-7 px-2.5 rounded-md text-xs font-mono text-slate-100 bg-surface-subtle border border-border/70 focus:border-accent focus:outline-none w-56 md:w-72"
          />

          <button
            type="button"
            onClick={onSyncRAG}
            disabled={isRAGLoading || isPlanLoading}
            className="h-7 px-2.5 rounded-md text-xs font-medium text-slate-200 hover:text-white bg-surface-subtle hover:bg-surface-elevated border border-border/70 hover:border-border transition-colors inline-flex items-center gap-1.5 disabled:opacity-40"
            title="Index target local repository & scan BPMN files"
          >
            <RefreshCw className={`w-3 h-3 text-slate-400 ${isRAGLoading ? 'animate-spin text-accent' : ''}`} />
            <span>{isRAGLoading ? 'Indexing...' : 'Load & Index Repo'}</span>
          </button>

          {repoBpmnFiles.length > 0 && (
            <>
              <div className="h-3.5 w-px bg-border/80" aria-hidden="true" />
              <div className="flex items-center gap-1.5">
                <FileSearch className="w-3.5 h-3.5 text-emerald-400 shrink-0" />
                <select
                  value={selectedBpmnPath}
                  onChange={(e) => {
                    if (e.target.value) onSelectRepoBpmn(e.target.value)
                  }}
                  disabled={isPlanLoading || isDiffLoading}
                  className="h-7 px-2 rounded-md text-xs text-slate-100 bg-surface-subtle border border-border/70 focus:border-accent focus:outline-none max-w-[260px] md:max-w-[340px]"
                  title="Select baseline BPMN file discovered in target repository"
                >
                  <option value="">Select Repo BPMN ({repoBpmnFiles.length} found)...</option>
                  {repoBpmnFiles.map((f) => (
                    <option key={f.relative_path} value={f.relative_path}>
                      {f.level ? `[${f.level}] ` : ''}
                      {f.process_name || f.filename} ({f.relative_path})
                    </option>
                  ))}
                </select>
              </div>
            </>
          )}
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
                <span>Synthesizing Plan(s)...</span>
              </>
            ) : (
              <span>Generate Engineering Plan</span>
            )}
          </button>
        </div>
      </div>

      {/* Row 2: Built-in Sample Presets */}
      <div className="flex items-center gap-2 text-xs">
        <span className="text-[11px] font-medium text-slate-400 mr-1 flex items-center gap-1 select-none">
          <Layers className="w-3 h-3 text-slate-400" />
          <span>Built-in Presets:</span>
        </span>

        <button
          type="button"
          onClick={() => onLoadSample('p2p')}
          disabled={isPlanLoading || isDiffLoading}
          className="h-6 px-2.5 rounded text-[11px] font-medium text-slate-300 bg-surface-subtle/60 hover:bg-surface-elevated border border-border/60 transition-colors inline-flex items-center gap-1 disabled:opacity-40"
          title="Load Procure-to-Pay workflow sample with budget authorization"
        >
          <FileCode className="w-3 h-3 text-slate-400" />
          <span>P2P (Budget Auth)</span>
        </button>

        <button
          type="button"
          onClick={() => onLoadSample('o2c')}
          disabled={isPlanLoading || isDiffLoading}
          className="h-6 px-2.5 rounded text-[11px] font-medium text-slate-300 bg-surface-subtle/60 hover:bg-surface-elevated border border-border/60 transition-colors inline-flex items-center gap-1 disabled:opacity-40"
          title="Load Order-to-Cash workflow sample with credit check"
        >
          <FileCode className="w-3 h-3 text-slate-400" />
          <span>O2C (Credit Check)</span>
        </button>
      </div>
    </div>
  )
}
