import React, { useRef, useState } from 'react'
import { Upload, X, Code2, Columns, Square, Eye } from 'lucide-react'
import { BPMNPreview } from './BPMNPreview'

interface BPMNEditorPanelProps {
  oldXml: string
  newXml: string
  setOldXml: (val: string) => void
  setNewXml: (val: string) => void
}

export const BPMNEditorPanel: React.FC<BPMNEditorPanelProps> = ({
  oldXml,
  newXml,
  setOldXml,
  setNewXml,
}) => {
  const [activeTab, setActiveTab] = useState<'old' | 'new' | 'split'>('old')
  const [displayMode, setDisplayMode] = useState<'preview' | 'xml'>('preview')
  const oldFileInput = useRef<HTMLInputElement>(null)
  const newFileInput = useRef<HTMLInputElement>(null)

  const handleFileUpload = (e: React.ChangeEvent<HTMLInputElement>, setter: (v: string) => void) => {
    const file = e.target.files?.[0]
    if (!file) return
    const reader = new FileReader()
    reader.onload = (event) => {
      setter((event.target?.result as string) || '')
    }
    reader.readAsText(file)
    e.target.value = ''
  }

  const getLineCount = (text: string) => {
    if (!text.trim()) return 0
    return text.split('\n').length
  }

  const renderSingleEditor = (
    label: string,
    value: string,
    setter: (v: string) => void,
    inputRef: React.RefObject<HTMLInputElement>,
    placeholder: string
  ) => {
    const lines = getLineCount(value)
    return (
      <div className="flex-1 flex flex-col p-4 gap-2.5">
        <div className="flex items-center justify-between text-xs">
          <div className="flex items-center gap-2">
            <span className="font-medium text-slate-200">{label}</span>
            <span className="text-[11px] font-mono text-slate-400 bg-surface-subtle px-1.5 py-0.5 rounded border border-border/60">
              {lines} {lines === 1 ? 'line' : 'lines'}
            </span>
          </div>

          <div className="flex items-center gap-1.5">
            {value && (
              <button
                type="button"
                onClick={() => setter('')}
                className="text-[11px] text-slate-400 hover:text-slate-200 px-2 py-0.5 rounded hover:bg-surface-elevated transition-colors inline-flex items-center gap-1"
                title={`Clear ${label}`}
              >
                <X className="w-3 h-3" />
                <span>Clear</span>
              </button>
            )}

            <button
              type="button"
              onClick={() => inputRef.current?.click()}
              className="text-[11px] font-medium text-slate-300 hover:text-slate-100 bg-surface-subtle hover:bg-surface-elevated px-2.5 py-0.5 rounded border border-border/60 transition-colors inline-flex items-center gap-1"
            >
              <Upload className="w-3 h-3 text-slate-400" />
              <span>Upload .bpmn</span>
            </button>
            <input
              type="file"
              ref={inputRef}
              className="hidden"
              accept=".bpmn,.xml"
              onChange={(e) => handleFileUpload(e, setter)}
            />
          </div>
        </div>

        {displayMode === 'preview' ? (
          <BPMNPreview xml={value} title={label} compact={activeTab === 'split'} />
        ) : (
          <div className="relative flex-1 rounded-lg border border-border/70 bg-surface-subtle/70 focus-within:border-accent/80 focus-within:ring-1 focus-within:ring-accent/40 transition-all overflow-hidden flex flex-col">
            <textarea
              value={value}
              onChange={(e) => setter(e.target.value)}
              placeholder={placeholder}
              spellCheck={false}
              className="w-full flex-1 min-h-[160px] bg-transparent text-slate-200 font-mono text-xs leading-relaxed p-3 outline-none resize-none"
            />
            {!value && (
              <div className="absolute inset-0 pointer-events-none flex items-center justify-center text-slate-400 text-xs">
                <span className="flex items-center gap-1.5">
                  <Code2 className="w-4 h-4 text-slate-400" />
                  <span>Empty process XML</span>
                </span>
              </div>
            )}
          </div>
        )}
      </div>
    )
  }

  return (
    <div className="flex flex-col border-b border-border/60">
      {/* Editor View Switcher Header */}
      <div className="px-4 py-2 border-b border-border/50 bg-surface/40 flex items-center justify-between">
        <div className="flex items-center gap-1 bg-surface-subtle p-0.5 rounded-md border border-border/60 text-xs">
          <button
            type="button"
            onClick={() => setActiveTab('old')}
            className={`px-3 py-1 rounded text-xs font-medium transition-colors ${
              activeTab === 'old'
                ? 'bg-surface-elevated text-slate-100 shadow-sm'
                : 'text-slate-400 hover:text-slate-200'
            }`}
          >
            Baseline BPMN
            {oldXml && (
              <span className="ml-1.5 text-[10px] font-mono text-slate-400">
                ({getLineCount(oldXml)})
              </span>
            )}
          </button>

          <button
            type="button"
            onClick={() => setActiveTab('new')}
            className={`px-3 py-1 rounded text-xs font-medium transition-colors ${
              activeTab === 'new'
                ? 'bg-surface-elevated text-slate-100 shadow-sm'
                : 'text-slate-400 hover:text-slate-200'
            }`}
          >
            Evolved BPMN
            {newXml && (
              <span className="ml-1.5 text-[10px] font-mono text-slate-400">
                ({getLineCount(newXml)})
              </span>
            )}
          </button>
        </div>

        <div className="flex items-center gap-2">
          {/* Preview vs XML Mode Toggle */}
          <div className="flex items-center gap-0.5 bg-surface-subtle p-0.5 rounded-md border border-border/60 text-xs">
            <button
              type="button"
              onClick={() => setDisplayMode('preview')}
              className={`px-2 py-1 rounded text-[11px] font-medium inline-flex items-center gap-1 transition-colors ${
                displayMode === 'preview'
                  ? 'bg-surface-elevated text-accent shadow-sm'
                  : 'text-slate-400 hover:text-slate-200'
              }`}
              title="Visual BPMN diagram preview"
            >
              <Eye className="w-3 h-3" />
              <span>Preview</span>
            </button>
            <button
              type="button"
              onClick={() => setDisplayMode('xml')}
              className={`px-2 py-1 rounded text-[11px] font-medium inline-flex items-center gap-1 transition-colors ${
                displayMode === 'xml'
                  ? 'bg-surface-elevated text-slate-100 shadow-sm'
                  : 'text-slate-400 hover:text-slate-200'
              }`}
              title="Edit raw BPMN XML"
            >
              <Code2 className="w-3 h-3" />
              <span>XML</span>
            </button>
          </div>

          <button
            type="button"
            onClick={() => setActiveTab(activeTab === 'split' ? 'old' : 'split')}
            className={`h-7 px-2.5 rounded text-xs font-medium inline-flex items-center gap-1.5 transition-colors border ${
              activeTab === 'split'
                ? 'bg-surface-elevated text-accent border-accent/40'
                : 'text-slate-400 hover:text-slate-200 bg-surface-subtle border-border/60'
            }`}
            title="Toggle side-by-side split view"
          >
            {activeTab === 'split' ? (
              <>
                <Square className="w-3.5 h-3.5" />
                <span>Tabs</span>
              </>
            ) : (
              <>
                <Columns className="w-3.5 h-3.5" />
                <span>Split View</span>
              </>
            )}
          </button>
        </div>
      </div>

      {/* Editor Body */}
      {activeTab === 'split' ? (
        <div className="grid grid-cols-1 md:grid-cols-2 divide-y md:divide-y-0 md:divide-x divide-border/60">
          {renderSingleEditor(
            'Baseline BPMN',
            oldXml,
            setOldXml,
            oldFileInput,
            'Paste baseline BPMN 2.0 XML...'
          )}
          {renderSingleEditor(
            'Evolved BPMN',
            newXml,
            setNewXml,
            newFileInput,
            'Paste target BPMN 2.0 XML...'
          )}
        </div>
      ) : activeTab === 'old' ? (
        renderSingleEditor(
          'Baseline BPMN (Current Architecture)',
          oldXml,
          setOldXml,
          oldFileInput,
          'Paste baseline BPMN 2.0 XML or load a preset scenario...'
        )
      ) : (
        renderSingleEditor(
          'Evolved BPMN (Target Architecture)',
          newXml,
          setNewXml,
          newFileInput,
          'Paste target BPMN 2.0 XML with new authorization/credit check gates...'
        )
      )}
    </div>
  )
}
