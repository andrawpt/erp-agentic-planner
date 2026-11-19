import { useState, useEffect } from 'react'
import { Header } from './components/Header'
import { Toolbar } from './components/Toolbar'
import { BPMNEditorPanel } from './components/BPMNEditorPanel'
import { SemanticDeltaViewer } from './components/SemanticDeltaViewer'
import { PlanViewer } from './components/PlanViewer'
import {
  fetchLLMInfo,
  fetchRAGStatus,
  triggerRAGIndex,
  fetchRepoBPMNFiles,
  fetchRepoBPMNFileContent,
  fetchSampleById,
  computeBPMNDiff,
  generateEngineeringPlan,
} from './services/api'
import type { BPMNDelta, LLMInfo, RAGStatus, RepoBPMNFile, PlanItem } from './types'
import { Workflow, CheckCircle, AlertCircle, Info, X } from 'lucide-react'

interface Toast {
  id: string
  type: 'success' | 'error' | 'info'
  message: string
}

export function App() {
  const [llmInfo, setLlmInfo] = useState<LLMInfo | null>(null)
  const [ragStatus, setRagStatus] = useState<RAGStatus | null>(null)
  const [repoPath, setRepoPath] = useState<string>('simple-cuti')
  const [repoBpmnFiles, setRepoBpmnFiles] = useState<RepoBPMNFile[]>([])
  const [selectedBpmnPath, setSelectedBpmnPath] = useState<string>('')

  const [oldXml, setOldXml] = useState<string>('')
  const [newXml, setNewXml] = useState<string>('')
  const [delta, setDelta] = useState<BPMNDelta | null>(null)

  const [planMarkdown, setPlanMarkdown] = useState<string>('')
  const [executionSpec, setExecutionSpec] = useState<Record<string, any> | null>(null)
  const [plans, setPlans] = useState<PlanItem[]>([])
  const [retrievedCount, setRetrievedCount] = useState<number>(0)

  const [isDiffLoading, setIsDiffLoading] = useState<boolean>(false)
  const [isPlanLoading, setIsPlanLoading] = useState<boolean>(false)
  const [isRAGLoading, setIsRAGLoading] = useState<boolean>(false)

  const [toasts, setToasts] = useState<Toast[]>([])

  const addToast = (type: 'success' | 'error' | 'info', message: string) => {
    const id = Math.random().toString(36).substring(2, 9)
    setToasts((prev) => [...prev, { id, type, message }])
    setTimeout(() => {
      setToasts((prev) => prev.filter((t) => t.id !== id))
    }, 4500)
  }

  const removeToast = (id: string) => {
    setToasts((prev) => prev.filter((t) => t.id !== id))
  }

  useEffect(() => {
    fetchLLMInfo().then(setLlmInfo).catch(console.error)
    fetchRAGStatus()
      .then((status) => {
        setRagStatus(status)
        if (status.repo_path) {
          setRepoPath(status.repo_path)
          fetchRepoBPMNFiles(status.repo_path)
            .then((res) => setRepoBpmnFiles(res.files || []))
            .catch(() => {})
        }
      })
      .catch(console.error)
  }, [])

  const handleSelectRepoBpmn = async (relativePath: string) => {
    setSelectedBpmnPath(relativePath)
    try {
      const data = await fetchRepoBPMNFileContent(relativePath, repoPath)
      setOldXml(data.xml_content)
      setNewXml(data.xml_content)
      setDelta(null)
      addToast(
        'success',
        `Loaded baseline BPMN "${data.process_name || data.relative_path}" into editor. Edit Target BPMN to compute changes.`
      )
    } catch (err: any) {
      addToast('error', 'Failed to load BPMN file: ' + (err.message || String(err)))
    }
  }

  const handleLoadSample = async (sampleId: string = 'p2p') => {
    try {
      const data = await fetchSampleById(sampleId)
      setOldXml(data.old_xml)
      setNewXml(data.new_xml)
      setSelectedBpmnPath('')

      const diffResult = await computeBPMNDiff(data.old_xml, data.new_xml)
      setDelta(diffResult)
      addToast('success', `Loaded sample ${sampleId.toUpperCase()} with ${diffResult.summary.total_changes} semantic changes.`)
    } catch (err: any) {
      addToast('error', 'Failed to load sample: ' + (err.message || String(err)))
    }
  }

  const handleSyncRAG = async () => {
    setIsRAGLoading(true)
    try {
      const status = await triggerRAGIndex(repoPath.trim() || undefined)
      setRagStatus(status)
      if (status.repo_path) {
        setRepoPath(status.repo_path)
      }
      const bpmnRes = await fetchRepoBPMNFiles(status.repo_path || repoPath.trim() || undefined)
      setRepoBpmnFiles(bpmnRes.files || [])
      setSelectedBpmnPath('')
      addToast(
        'success',
        `Indexed ${status.total_chunks} chunks from ${status.repo_name || 'repository'} and found ${bpmnRes.total} BPMN file(s).`
      )
    } catch (err: any) {
      addToast('error', 'RAG indexing error: ' + (err.message || String(err)))
    } finally {
      setIsRAGLoading(false)
    }
  }

  const handleAnalyzeDiff = async () => {
    if (!oldXml.trim() || !newXml.trim()) {
      addToast('info', 'Please provide or upload both baseline and evolved BPMN XML.')
      return
    }

    setIsDiffLoading(true)
    try {
      const diffResult = await computeBPMNDiff(oldXml, newXml)
      setDelta(diffResult)
      addToast('success', `Analysis complete: ${diffResult.summary.total_changes} changes detected.`)
    } catch (err: any) {
      addToast('error', 'Diff analysis error: ' + (err.message || String(err)))
    } finally {
      setIsDiffLoading(false)
    }
  }

  const handleGeneratePlan = async () => {
    if (!oldXml.trim() || !newXml.trim()) {
      addToast('info', 'Please provide both baseline and evolved BPMN XML to generate a plan.')
      return
    }

    setIsPlanLoading(true)
    try {
      if (!delta) {
        const diffResult = await computeBPMNDiff(oldXml, newXml)
        setDelta(diffResult)
      }

      const res = await generateEngineeringPlan(oldXml, newXml, undefined, repoPath.trim() || undefined)
      setPlanMarkdown(res.plan_markdown)
      setExecutionSpec(res.execution_spec || null)
      setPlans(res.plans || [])
      setRetrievedCount(res.retrieved_chunks_count)
      const count = res.total_plans || (res.plans ? res.plans.length : 1)
      addToast(
        'success',
        `Synthesized ${count} plan(s) for ${res.target_repo_name || 'target repo'} referencing ${res.retrieved_chunks_count} codebase chunks.`
      )
    } catch (err: any) {
      addToast('error', 'Plan generation failed: ' + (err.message || String(err)))
    } finally {
      setIsPlanLoading(false)
    }
  }

  return (
    <div className="flex flex-col h-screen overflow-hidden bg-bg text-slate-100">
      <Header llmInfo={llmInfo} ragStatus={ragStatus} />

      <Toolbar
        repoPath={repoPath}
        setRepoPath={setRepoPath}
        repoBpmnFiles={repoBpmnFiles}
        selectedBpmnPath={selectedBpmnPath}
        onSelectRepoBpmn={handleSelectRepoBpmn}
        onLoadSample={handleLoadSample}
        onSyncRAG={handleSyncRAG}
        onAnalyzeDiff={handleAnalyzeDiff}
        onGeneratePlan={handleGeneratePlan}
        isDiffLoading={isDiffLoading}
        isPlanLoading={isPlanLoading}
        isRAGLoading={isRAGLoading}
      />

      {/* Main Workspace with comfortable padding and modern panel cards */}
      <main className="flex-1 p-3 md:p-4 gap-3 md:gap-4 grid grid-cols-1 lg:grid-cols-[46%_54%] overflow-hidden">
        {/* Left Studio Panel */}
        <section className="rounded-xl border border-border/80 overflow-y-auto flex flex-col bg-surface shadow-panel">
          <div className="bg-surface/90 border-b border-border/60 px-4 py-2.5 sticky top-0 z-10 flex items-center justify-between backdrop-blur-md">
            <div className="flex items-center gap-2">
              <Workflow className="w-3.5 h-3.5 text-slate-400" />
              <span className="text-xs font-semibold text-slate-200">
                Process Workflow &amp; Semantic Delta
              </span>
            </div>
            <span className="text-[11px] font-mono text-slate-400">
              Delta Engine
            </span>
          </div>

          <BPMNEditorPanel
            oldXml={oldXml}
            newXml={newXml}
            setOldXml={setOldXml}
            setNewXml={setNewXml}
          />

          <SemanticDeltaViewer delta={delta} />
        </section>

        {/* Right Plan Workspace Panel */}
        <section className="rounded-xl border border-border/80 overflow-hidden flex flex-col bg-surface shadow-panel">
          <PlanViewer
            markdown={planMarkdown}
            executionSpec={executionSpec}
            plans={plans}
            retrievedCount={retrievedCount}
          />
        </section>
      </main>

      {/* Non-intrusive Toast Notifications */}
      {toasts.length > 0 && (
        <aside
          aria-label="Notifications"
          className="fixed bottom-4 right-4 z-50 flex flex-col gap-2 max-w-md pointer-events-none"
        >
          {toasts.map((toast) => (
            <div
              key={toast.id}
              className="pointer-events-auto flex items-start gap-2.5 p-3 rounded-lg bg-surface-elevated border border-border/80 shadow-elevated text-xs animate-in fade-in slide-in-from-bottom-2 duration-200"
            >
              {toast.type === 'success' && (
                <CheckCircle className="w-4 h-4 text-emerald-400 shrink-0 mt-0.5" />
              )}
              {toast.type === 'error' && (
                <AlertCircle className="w-4 h-4 text-rose-400 shrink-0 mt-0.5" />
              )}
              {toast.type === 'info' && (
                <Info className="w-4 h-4 text-blue-400 shrink-0 mt-0.5" />
              )}

              <span className="flex-1 text-slate-200 leading-relaxed">{toast.message}</span>

              <button
                type="button"
                onClick={() => removeToast(toast.id)}
                className="text-slate-400 hover:text-slate-200 p-0.5 rounded transition-colors"
                title="Dismiss notification"
              >
                <X className="w-3.5 h-3.5" />
              </button>
            </div>
          ))}
        </aside>
      )}
    </div>
  )
}

export default App
