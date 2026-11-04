import React from 'react'
import { GitCommit, CheckCircle2 } from 'lucide-react'
import type { BPMNDelta } from '../types'

interface SemanticDeltaViewerProps {
  delta: BPMNDelta | null
}

export const SemanticDeltaViewer: React.FC<SemanticDeltaViewerProps> = ({ delta }) => {
  const totalChanges = delta?.summary.total_changes || 0

  return (
    <div className="p-4 flex flex-col gap-3">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2">
          <GitCommit className="w-4 h-4 text-slate-400" />
          <span className="text-xs font-semibold text-slate-200">Semantic Process Delta</span>
        </div>
        <span className="font-mono text-[11px] px-2 py-0.5 rounded-md bg-surface-subtle border border-border/60 text-slate-300">
          {totalChanges} {totalChanges === 1 ? 'change' : 'changes'} detected
        </span>
      </div>

      {/* Change Item List */}
      <div className="flex flex-col gap-2 max-h-72 overflow-y-auto pr-1">
        {!delta ? (
          <div className="rounded-lg border border-dashed border-border/80 p-6 text-center text-xs text-slate-400 bg-surface-subtle/30 flex flex-col items-center justify-center gap-1.5">
            <GitCommit className="w-5 h-5 text-slate-400 mb-1" />
            <span className="font-medium text-slate-200">No Process Delta Computed</span>
            <span className="text-slate-400 max-w-xs text-[11px] leading-relaxed">
              Load a sample or click &quot;Analyze BPMN Diff&quot; to calculate semantic mutations between process models.
            </span>
          </div>
        ) : totalChanges === 0 ? (
          <div className="rounded-lg border border-border/70 p-5 text-center text-xs text-slate-400 bg-surface-subtle flex flex-col items-center justify-center gap-1">
            <CheckCircle2 className="w-5 h-5 text-emerald-400 mb-0.5" />
            <span className="font-medium text-slate-200">Identical Models</span>
            <span className="text-slate-400 text-[11px]">No structural or property changes detected between models.</span>
          </div>
        ) : (
          <>
            {/* Added Nodes */}
            {delta.added_nodes.map((node) => (
              <div
                key={node.id}
                className="bg-surface-subtle/80 border border-border/70 hover:border-border hover:bg-surface-elevated/40 p-2.5 rounded-lg text-xs transition-all"
              >
                <div className="flex items-center justify-between gap-2 mb-1">
                  <span className="font-mono text-slate-300 font-medium text-[11px] shrink-0">
                    {node.id}
                  </span>
                  {node.lane && (
                    <span className="text-[10px] font-mono text-slate-400 bg-surface px-1.5 py-0.5 rounded border border-border/60 truncate shrink-0">
                      {node.lane}
                    </span>
                  )}
                </div>

                <div className="text-slate-100 font-medium text-xs truncate">
                  {node.name || '(unnamed task)'}
                </div>

                <div className="text-[11px] text-slate-400 mt-1 font-mono">
                  type: <span className="text-slate-300">{node.type}</span>
                </div>
              </div>
            ))}

            {/* Modified Nodes */}
            {delta.modified_nodes.map((mod) => (
              <div
                key={mod.id}
                className="bg-surface-subtle/80 border border-border/70 hover:border-border hover:bg-surface-elevated/40 p-2.5 rounded-lg text-xs transition-all"
              >
                <div className="flex items-center justify-between gap-2 mb-1">
                  <span className="font-mono text-slate-300 font-medium text-[11px] shrink-0">
                    {mod.id}
                  </span>
                </div>

                <div className="text-slate-100 font-medium text-xs truncate">
                  {mod.name || '(unnamed task)'}
                </div>

                <div className="flex flex-wrap gap-1 mt-1.5 text-[11px]">
                  <span className="text-slate-400">Mutated:</span>
                  {Object.keys(mod.changed_fields).map((field) => (
                    <span
                      key={field}
                      className="font-mono text-[10px] px-1.5 py-0.2 rounded bg-surface border border-border/60 text-amber-300"
                    >
                      {field}
                    </span>
                  ))}
                </div>
              </div>
            ))}

            {/* Removed Nodes */}
            {delta.removed_nodes.map((node) => (
              <div
                key={node.id}
                className="bg-surface-subtle/80 border border-border/70 hover:border-border hover:bg-surface-elevated/40 p-2.5 rounded-lg text-xs transition-all opacity-75"
              >
                <div className="flex items-center justify-between gap-2 mb-1">
                  <span className="font-mono text-slate-400 font-medium text-[11px] shrink-0">
                    {node.id}
                  </span>
                </div>

                <div className="text-slate-300 text-xs line-through truncate">
                  {node.name || '(unnamed task)'}
                </div>

                <div className="text-[11px] text-slate-400 mt-1 font-mono">
                  type: <span className="text-slate-400">{node.type}</span>
                </div>
              </div>
            ))}
          </>
        )}
      </div>
    </div>
  )
}
