import React, { useState, useEffect } from 'react'
import { Copy, Check, Download, FileText, Code, ListChecks, Clock, Cpu, ChevronDown, ChevronRight } from 'lucide-react'
import { CodeBlock } from './CodeBlock'
import type { PlanItem } from '../types'

interface PlanViewerProps {
  markdown: string
  executionSpec?: Record<string, any> | null
  plans?: PlanItem[]
  retrievedCount?: number
}

function cleanMarkdown(raw: string): string {
  if (!raw) return ''
  let text = raw.trim()

  if (text.startsWith('[') && text.endsWith(']')) {
    try {
      const parsed = JSON.parse(text)
      if (Array.isArray(parsed) && parsed.length > 0 && typeof parsed[0] === 'object' && parsed[0]?.text) {
        return parsed.map((item: any) => item.text || '').join('')
      }
    } catch {
      // not json
    }

    const prefixMatch = text.match(/^\[\s*\{\s*['"]type['"]\s*:\s*['"]text['"]\s*,\s*['"]text['"]\s*:\s*(['"])/)
    if (prefixMatch) {
      const quote = prefixMatch[1]
      const prefixLen = prefixMatch[0].length
      const endIdx = text.lastIndexOf(quote)
      if (endIdx > prefixLen) {
        const candidate = text.slice(prefixLen, endIdx)
        return candidate
          .replace(/\\n/g, '\n')
          .replace(/\\r/g, '\r')
          .replace(/\\t/g, '\t')
          .replace(/\\'/g, "'")
          .replace(/\\"/g, '"')
          .replace(/\\\\/g, '\\')
      }
    }
  }

  return text
}

function renderInline(text: string): React.ReactNode {
  const parts: React.ReactNode[] = []
  const regex = /(\*\*.*?\*\*|__.*?__|`.*?`|~~.*?~~|\[.*?\]\(https?:\/\/[^\s)]+\)|\*[^*\n]+\*|_[^_\n]+_)/g
  let lastIdx = 0
  let match: RegExpExecArray | null

  while ((match = regex.exec(text)) !== null) {
    if (match.index > lastIdx) {
      parts.push(text.slice(lastIdx, match.index))
    }
    const token = match[0]
    if ((token.startsWith('**') && token.endsWith('**')) || (token.startsWith('__') && token.endsWith('__'))) {
      parts.push(<strong key={match.index} className="font-semibold text-slate-100">{token.slice(2, -2)}</strong>)
    } else if (token.startsWith('~~') && token.endsWith('~~')) {
      parts.push(<del key={match.index} className="line-through text-slate-400">{token.slice(2, -2)}</del>)
    } else if (token.startsWith('`') && token.endsWith('`')) {
      parts.push(
        <code key={match.index} className="px-1.5 py-0.5 rounded bg-surface-elevated border border-border/70 font-mono text-[11px] text-slate-200">
          {token.slice(1, -1)}
        </code>
      )
    } else if (token.startsWith('[') && token.includes('](') && token.endsWith(')')) {
      const linkMatch = token.match(/^\[(.*?)\]\((.*?)\)$/)
      if (linkMatch) {
        parts.push(
          <a key={match.index} href={linkMatch[2]} target="_blank" rel="noopener noreferrer" className="text-accent hover:underline font-medium">
            {linkMatch[1]}
          </a>
        )
      } else {
        parts.push(token)
      }
    } else if ((token.startsWith('*') && token.endsWith('*')) || (token.startsWith('_') && token.endsWith('_'))) {
      parts.push(<em key={match.index} className="italic text-slate-300">{token.slice(1, -1)}</em>)
    }
    lastIdx = regex.lastIndex
  }

  if (lastIdx < text.length) {
    parts.push(text.slice(lastIdx))
  }

  return parts.length > 0 ? parts : text
}

export const PlanViewer: React.FC<PlanViewerProps> = ({ markdown, executionSpec, plans = [] }) => {
  const [copied, setCopied] = useState(false)
  const [viewMode, setViewMode] = useState<'rendered' | 'raw' | 'json'>('rendered')
  const [selectedPlanIdx, setSelectedPlanIdx] = useState<number>(0)
  const [showTraces, setShowTraces] = useState<boolean>(true)

  useEffect(() => {
    setSelectedPlanIdx(0)
  }, [plans, markdown])

  const activePlan = plans.length > 0 ? plans[Math.min(selectedPlanIdx, plans.length - 1)] : null
  const activeMarkdown = activePlan ? activePlan.plan_markdown : markdown
  const activeSpec = activePlan ? activePlan.execution_spec : executionSpec

  const cleanedText = cleanMarkdown(activeMarkdown)
  const jsonText = activeSpec ? JSON.stringify(activeSpec, null, 2) : ''

  const handleCopy = () => {
    const targetText = viewMode === 'json' ? jsonText : cleanedText
    if (!targetText) return
    navigator.clipboard.writeText(targetText)
    setCopied(true)
    setTimeout(() => setCopied(false), 2000)
  }

  const handleDownload = () => {
    if (!cleanedText) return
    const dateSuffix = new Date().toISOString().slice(0, 10)
    const unitPrefix = activePlan ? `${activePlan.unit_id.toLowerCase()}-` : ''
    if (viewMode === 'json' && jsonText) {
      const blob = new Blob([jsonText], { type: 'application/json;charset=utf-8' })
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = `${unitPrefix}engineering-plan-${dateSuffix}.json`
      a.click()
      URL.revokeObjectURL(url)
      return
    }
    const blob = new Blob([cleanedText], { type: 'text/markdown;charset=utf-8' })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `${unitPrefix}engineering-plan-${dateSuffix}.md`
    a.click()
    URL.revokeObjectURL(url)
  }

  const renderElements = (content: string) => {
    const lines = content.split('\n')
    const elements: React.ReactNode[] = []

    let inTable = false
    let tableHeaders: string[] = []
    let tableRows: string[][] = []

    const flushTable = (key: string | number) => {
      if (!inTable) return null
      const tbl = (
        <div key={`tbl-${key}`} className="my-5 overflow-x-auto border border-border/70 rounded-lg">
          <table className="w-full text-left text-xs border-collapse">
            <thead>
              <tr className="bg-surface-subtle border-b border-border/70">
                {tableHeaders.map((th, idx) => (
                  <th key={idx} className="p-3 font-semibold text-slate-200 border-r border-border/70 last:border-r-0">
                    {renderInline(th)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {tableRows.map((row, rIdx) => (
                <tr key={rIdx} className="border-b border-border/50 hover:bg-surface-elevated/40 transition-colors">
                  {row.map((cell, cIdx) => (
                    <td key={cIdx} className="p-2.5 text-slate-300 text-xs border-r border-border/50 last:border-r-0 leading-normal">
                      {renderInline(cell)}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )
      inTable = false
      tableHeaders = []
      tableRows = []
      return tbl
    }

    let codeBlockOpen = false
    let codeLang = ''
    let codeBuffer: string[] = []

    for (let i = 0; i < lines.length; i++) {
      const line = lines[i]
      const trimmed = line.trim()

      if (trimmed.startsWith('```')) {
        if (!codeBlockOpen) {
          codeBlockOpen = true
          codeLang = trimmed.replace('```', '').trim()
          codeBuffer = []
        } else {
          codeBlockOpen = false
          elements.push(
            <CodeBlock
              key={`code-block-${i}`}
              code={codeBuffer.join('\n')}
              language={codeLang}
            />
          )
          codeBuffer = []
        }
        continue
      }

      if (codeBlockOpen) {
        codeBuffer.push(line)
        continue
      }

      if (trimmed.startsWith('|') && trimmed.endsWith('|')) {
        if (trimmed.includes('---')) continue
        const cells = trimmed.split('|').slice(1, -1).map((c) => c.trim())
        if (!inTable) {
          inTable = true
          tableHeaders = cells
        } else {
          tableRows.push(cells)
        }
        continue
      } else if (inTable) {
        const tbl = flushTable(i)
        if (tbl) elements.push(tbl)
      }

      if (trimmed === '---' || trimmed === '***' || trimmed === '___') {
        elements.push(<hr key={`hr-${i}`} className="my-6 border-border/60" />)
        continue
      }

      if (trimmed.startsWith('###### ')) {
        elements.push(
          <h6 key={`h6-${i}`} className="text-xs font-semibold text-slate-400 mt-3 mb-1">
            {renderInline(trimmed.replace(/^######\s+/, ''))}
          </h6>
        )
      } else if (trimmed.startsWith('##### ')) {
        elements.push(
          <h5 key={`h5-${i}`} className="text-xs font-semibold text-slate-300 mt-4 mb-1.5">
            {renderInline(trimmed.replace(/^#####\s+/, ''))}
          </h5>
        )
      } else if (trimmed.startsWith('#### ')) {
        elements.push(
          <h4 key={`h4-${i}`} className="text-xs font-semibold text-slate-200 mt-4 mb-2">
            {renderInline(trimmed.replace(/^####\s+/, ''))}
          </h4>
        )
      } else if (trimmed.startsWith('### ')) {
        elements.push(
          <h3 key={`h3-${i}`} className="text-sm font-semibold text-slate-100 mt-5 mb-2">
            {renderInline(trimmed.replace(/^###\s+/, ''))}
          </h3>
        )
      } else if (trimmed.startsWith('## ')) {
        elements.push(
          <h2 key={`h2-${i}`} className="text-base font-semibold text-slate-100 mt-6 mb-3 pb-1.5 border-b border-border/60">
            {renderInline(trimmed.replace(/^##\s+/, ''))}
          </h2>
        )
      } else if (trimmed.startsWith('# ')) {
        elements.push(
          <h1 key={`h1-${i}`} className="text-xl font-bold tracking-tight text-slate-100 mt-6 mb-4 pb-2 border-b border-border/80">
            {renderInline(trimmed.replace(/^#\s+/, ''))}
          </h1>
        )
      } else if (trimmed.startsWith('>')) {
        elements.push(
          <blockquote key={`quote-${i}`} className="border-l-2 border-accent pl-3.5 my-3 text-sm text-slate-300 bg-surface-subtle py-2 rounded-r-md">
            {renderInline(trimmed.replace(/^>\s*/, ''))}
          </blockquote>
        )
      } else if (trimmed.startsWith('- [ ]') || trimmed.startsWith('- [x]')) {
        const checked = trimmed.startsWith('- [x]')
        const text = trimmed.replace(/- \[[ x]\]/, '').trim()
        elements.push(
          <div key={`check-${i}`} className="flex items-start gap-2.5 text-sm text-slate-300 my-1.5 ml-1">
            <span className={`w-4 h-4 rounded border mt-0.5 flex items-center justify-center text-xs shrink-0 ${checked ? 'bg-accent border-accent text-white font-bold' : 'border-border/80 bg-surface-subtle'}`}>
              {checked ? '✓' : ''}
            </span>
            <span>{renderInline(text)}</span>
          </div>
        )
      } else if (trimmed.startsWith('- ') || trimmed.startsWith('* ')) {
        const indent = line.search(/\S/)
        const marginClass = indent > 3 ? 'ml-8' : indent > 1 ? 'ml-6' : 'ml-4'
        elements.push(
          <li key={`li-${i}`} className={`text-sm text-slate-300 ${marginClass} mb-1.5 list-disc leading-relaxed`}>
            {renderInline(trimmed.replace(/^[-*]\s+/, ''))}
          </li>
        )
      } else if (/^\d+\.\s+/.test(trimmed)) {
        const indent = line.search(/\S/)
        const marginClass = indent > 3 ? 'ml-8' : indent > 1 ? 'ml-6' : 'ml-4'
        elements.push(
          <div key={`num-${i}`} className={`text-sm text-slate-300 ${marginClass} mb-1.5 leading-relaxed flex gap-2`}>
            <span className="font-mono text-slate-400 shrink-0">{trimmed.match(/^\d+\./)?.[0]}</span>
            <span>{renderInline(trimmed.replace(/^\d+\.\s+/, ''))}</span>
          </div>
        )
      } else if (trimmed) {
        elements.push(
          <p key={`p-${i}`} className="text-sm text-slate-300 leading-relaxed mb-3.5">
            {renderInline(line)}
          </p>
        )
      }
    }

    if (codeBlockOpen && codeBuffer.length > 0) {
      elements.push(
        <CodeBlock
          key="unclosed-code-block"
          code={codeBuffer.join('\n')}
          language={codeLang}
        />
      )
    }

    if (inTable) {
      const tbl = flushTable(lines.length)
      if (tbl) elements.push(tbl)
    }

    return elements
  }

  return (
    <div className="flex flex-col h-full bg-surface">
      {/* Viewer Header */}
      <div className="px-5 py-2.5 border-b border-border/60 flex items-center justify-between sticky top-0 z-10 bg-surface/90 backdrop-blur-md">
        <div className="flex items-center gap-2.5">
          <FileText className="w-4 h-4 text-slate-400" />
          <span className="text-xs font-semibold text-slate-200">
            Synthesized Implementation Plan
          </span>
        </div>

        <div className="flex items-center gap-2">
          {/* Segmented control for View Mode */}
          <div className="flex bg-surface-subtle p-0.5 rounded-md border border-border/60 text-xs">
            <button
              type="button"
              onClick={() => setViewMode('rendered')}
              className={`px-2.5 py-1 rounded transition-colors text-xs font-medium inline-flex items-center gap-1.5 ${
                viewMode === 'rendered'
                  ? 'bg-surface-elevated text-slate-100 shadow-sm'
                  : 'text-slate-400 hover:text-slate-200'
              }`}
            >
              <FileText className="w-3 h-3" />
              <span>Rendered</span>
            </button>
            <button
              type="button"
              onClick={() => setViewMode('raw')}
              className={`px-2.5 py-1 rounded transition-colors text-xs font-medium inline-flex items-center gap-1.5 ${
                viewMode === 'raw'
                  ? 'bg-surface-elevated text-slate-100 shadow-sm'
                  : 'text-slate-400 hover:text-slate-200'
              }`}
            >
              <Code className="w-3 h-3" />
              <span>Raw MD</span>
            </button>
            {activeSpec && (
              <button
                type="button"
                onClick={() => setViewMode('json')}
                className={`px-2.5 py-1 rounded transition-colors text-xs font-medium inline-flex items-center gap-1.5 ${
                  viewMode === 'json'
                    ? 'bg-surface-elevated text-slate-100 shadow-sm'
                    : 'text-slate-400 hover:text-slate-200'
                }`}
              >
                <Code className="w-3 h-3" />
                <span>JSON Spec</span>
              </button>
            )}
          </div>

          <button
            type="button"
            onClick={handleCopy}
            disabled={!cleanedText}
            className="h-7 px-2.5 rounded-md text-xs font-medium text-slate-300 hover:text-slate-100 bg-surface-subtle hover:bg-surface-elevated border border-border/60 disabled:opacity-40 transition-colors inline-flex items-center gap-1.5"
            title={viewMode === 'json' ? 'Copy JSON execution spec' : 'Copy markdown to clipboard'}
          >
            {copied ? (
              <>
                <Check className="w-3.5 h-3.5 text-emerald-400" />
                <span className="text-emerald-400">Copied</span>
              </>
            ) : (
              <>
                <Copy className="w-3.5 h-3.5 text-slate-400" />
                <span>Copy</span>
              </>
            )}
          </button>

          <button
            type="button"
            onClick={handleDownload}
            disabled={!cleanedText}
            className="h-7 px-2.5 rounded-md text-xs font-medium text-slate-300 hover:text-slate-100 bg-surface-subtle hover:bg-surface-elevated border border-border/60 disabled:opacity-40 transition-colors inline-flex items-center gap-1.5"
            title={viewMode === 'json' ? 'Download JSON execution spec' : 'Download markdown plan'}
          >
            <Download className="w-3.5 h-3.5 text-slate-400" />
            <span>{viewMode === 'json' ? 'Export JSON' : 'Export MD'}</span>
          </button>
        </div>
      </div>

      {/* Daftar Plan (Multi-Plan List per BPMN Change Unit) */}
      {plans.length > 0 && (
        <div className="px-5 py-2.5 border-b border-border/60 bg-surface-subtle/30 flex flex-col gap-2">
          <div className="flex items-center justify-between gap-2 flex-wrap">
            <span className="text-[11px] font-semibold uppercase tracking-wider text-slate-400 inline-flex items-center gap-1.5">
              <ListChecks className="w-3.5 h-3.5 text-accent" />
              <span>Generated Plans ({plans.length})</span>
            </span>
            {activePlan && (
              <div className="flex items-center gap-2 text-[11px] font-mono text-slate-400 flex-wrap">
                {activePlan.mode && (
                  <span className="px-1.5 py-0.5 rounded bg-indigo-500/15 text-indigo-300 border border-indigo-500/30 inline-flex items-center gap-1">
                    <Cpu className="w-3 h-3" />
                    {activePlan.mode}
                  </span>
                )}
                {typeof activePlan.latency_ms === 'number' && activePlan.latency_ms > 0 && (
                  <span className="inline-flex items-center gap-1">
                    <Clock className="w-3 h-3" />
                    {(activePlan.latency_ms / 1000).toFixed(1)}s
                  </span>
                )}
                {typeof activePlan.llm_calls === 'number' && (
                  <span>{activePlan.llm_calls} LLM call{activePlan.llm_calls > 1 ? 's' : ''}</span>
                )}
                <span>· {activePlan.retrieved_chunks_count} chunks</span>
              </div>
            )}
          </div>
          <div className="flex flex-wrap gap-2">
            {plans.map((item, idx) => {
              const isSelected = idx === selectedPlanIdx
              const status = item.execution_spec?.plan_status || 'DRAFT'
              const isReady = status === 'READY'
              return (
                <button
                  key={item.unit_id}
                  type="button"
                  onClick={() => setSelectedPlanIdx(idx)}
                  className={`px-3 py-1.5 rounded-lg border text-left transition-all flex items-center gap-2 text-xs ${
                    isSelected
                      ? 'bg-surface-elevated border-accent/80 text-slate-100 shadow-sm'
                      : 'bg-surface/60 border-border/60 text-slate-300 hover:bg-surface-elevated/60 hover:border-border'
                  }`}
                >
                  <span className="font-mono text-[11px] font-semibold text-accent">
                    {item.unit_id}
                  </span>
                  <span className="font-medium truncate max-w-[220px]" title={item.title}>
                    {item.title}
                  </span>
                  <span
                    className={`px-1.5 py-0.5 rounded text-[10px] font-mono font-semibold ${
                      isReady
                        ? 'bg-emerald-500/15 text-emerald-300 border border-emerald-500/30'
                        : 'bg-amber-500/15 text-amber-300 border border-amber-500/30'
                    }`}
                  >
                    {status}
                  </span>
                </button>
              )
            })}
          </div>

          {/* Agent Execution Trace (especially helpful for Multi-Agent LangGraph mode) */}
          {activePlan?.agent_traces && activePlan.agent_traces.length > 0 && (
            <div className="mt-1 rounded-lg border border-border/60 bg-surface/60 overflow-hidden">
              <button
                type="button"
                onClick={() => setShowTraces((v) => !v)}
                className="w-full px-3 py-1.5 flex items-center justify-between text-[11px] font-medium text-slate-300 hover:bg-surface-elevated/40 transition-colors"
              >
                <span className="inline-flex items-center gap-1.5">
                  {showTraces ? <ChevronDown className="w-3.5 h-3.5" /> : <ChevronRight className="w-3.5 h-3.5" />}
                  <span>Agent Execution Trace ({activePlan.agent_traces.length} step{activePlan.agent_traces.length > 1 ? 's' : ''})</span>
                </span>
                <span className="text-[10px] font-mono text-slate-400">
                  {showTraces ? 'Hide' : 'Show'}
                </span>
              </button>
              {showTraces && (
                <div className="px-3 pb-2.5 pt-1 flex flex-col gap-1.5 border-t border-border/50">
                  {activePlan.agent_traces.map((tr) => (
                    <div
                      key={`${tr.step}-${tr.agent_name}`}
                      className="flex items-start justify-between gap-3 text-[11px] bg-surface-subtle/50 px-2.5 py-1.5 rounded border border-border/40"
                    >
                      <div className="flex items-start gap-2 min-w-0">
                        <span className="font-mono text-[10px] text-accent font-semibold shrink-0 mt-0.5">
                          #{tr.step}
                        </span>
                        <div className="min-w-0">
                          <span className="font-semibold text-slate-200 mr-2">{tr.agent_name}</span>
                          <span className="text-slate-400">{tr.summary}</span>
                        </div>
                      </div>
                      <div className="flex items-center gap-1.5 shrink-0 font-mono text-[10px]">
                        <span
                          className={`px-1.5 py-0.5 rounded ${
                            tr.status === 'REVISION_REQUESTED'
                              ? 'bg-amber-500/15 text-amber-300'
                              : 'bg-emerald-500/15 text-emerald-300'
                          }`}
                        >
                          {tr.status}
                        </span>
                        <span className="text-slate-400">{(tr.duration_ms / 1000).toFixed(1)}s</span>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}
        </div>
      )}

      {/* Main Content Area */}
      <div className="p-6 md:p-8 flex-1 overflow-y-auto">
        {!cleanedText ? (
          <div className="h-full min-h-[380px] rounded-xl border border-dashed border-border/80 p-10 text-center text-slate-400 flex flex-col items-center justify-center gap-3 bg-surface-subtle/20">
            <div className="w-10 h-10 rounded-xl bg-surface-subtle border border-border/60 flex items-center justify-center text-slate-400">
              <FileText className="w-5 h-5 text-slate-400" />
            </div>
            <div className="flex flex-col items-center gap-1 max-w-sm">
              <span className="text-sm font-semibold text-slate-200">No Implementation Plan Generated Yet</span>
              <p className="text-xs text-slate-400 leading-relaxed">
                Click &quot;Generate Plan&quot; in the toolbar above to synthesize code changes based on BPMN delta and RAG index.
              </p>
            </div>
          </div>
        ) : viewMode === 'json' && jsonText ? (
          <pre className="font-mono text-xs text-slate-200 whitespace-pre-wrap leading-relaxed p-4 bg-surface-subtle/80 rounded-lg border border-border/70">
            {jsonText}
          </pre>
        ) : viewMode === 'raw' ? (
          <pre className="font-mono text-xs text-slate-200 whitespace-pre-wrap leading-relaxed p-4 bg-surface-subtle/80 rounded-lg border border-border/70">
            {cleanedText}
          </pre>
        ) : (
          <div className="max-w-3xl mx-auto">{renderElements(cleanedText)}</div>
        )}
      </div>
    </div>
  )
}
