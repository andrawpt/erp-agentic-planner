import type {
  BPMNDelta,
  LLMInfo,
  RAGStatus,
  PlanResponse,
  PlanningMode,
  SampleP2P,
  RepoBPMNListResponse,
  RepoBPMNFileContent,
} from '../types'

const BASE_URL = '/api/v1'

export async function fetchLLMInfo(): Promise<LLMInfo> {
  const res = await fetch(`${BASE_URL}/llm/info`)
  if (!res.ok) throw new Error('Failed to retrieve LLM info')
  return res.json()
}

export async function fetchRAGStatus(): Promise<RAGStatus> {
  const res = await fetch(`${BASE_URL}/rag/status`)
  if (!res.ok) throw new Error('Failed to retrieve RAG status')
  return res.json()
}

export async function triggerRAGIndex(repoPath?: string): Promise<RAGStatus> {
  const res = await fetch(`${BASE_URL}/rag/index`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(repoPath ? { repo_path: repoPath } : {}),
  })
  if (!res.ok) {
    const err = await res.json().catch(() => ({}))
    throw new Error(err.detail || 'Failed to index codebase')
  }
  return res.json()
}

export async function fetchRepoBPMNFiles(repoPath?: string): Promise<RepoBPMNListResponse> {
  const query = repoPath ? `?repo_path=${encodeURIComponent(repoPath)}` : ''
  const res = await fetch(`${BASE_URL}/rag/bpmn-files${query}`)
  if (!res.ok) {
    const err = await res.json().catch(() => ({}))
    throw new Error(err.detail || 'Failed to scan BPMN files in repository')
  }
  return res.json()
}

export async function fetchRepoBPMNFileContent(
  relativePath: string,
  repoPath?: string
): Promise<RepoBPMNFileContent> {
  const params = new URLSearchParams({ path: relativePath })
  if (repoPath) params.set('repo_path', repoPath)
  const res = await fetch(`${BASE_URL}/rag/bpmn-file?${params.toString()}`)
  if (!res.ok) {
    const err = await res.json().catch(() => ({}))
    throw new Error(err.detail || 'Failed to read BPMN file')
  }
  return res.json()
}

export async function fetchSampleById(sampleId: string = 'p2p'): Promise<SampleP2P> {
  const res = await fetch(`${BASE_URL}/bpmn/samples/${sampleId}`)
  if (!res.ok) throw new Error(`Failed to load sample BPMN (${sampleId})`)
  return res.json()
}

export async function computeBPMNDiff(oldXml: string, newXml: string): Promise<BPMNDelta> {
  const res = await fetch(`${BASE_URL}/bpmn/diff`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ old_bpmn_xml: oldXml, new_bpmn_xml: newXml }),
  })
  if (!res.ok) {
    const err = await res.json().catch(() => ({}))
    throw new Error(err.detail || 'Diff computation failed')
  }
  return res.json()
}

export async function generateEngineeringPlan(
  oldXml: string,
  newXml: string,
  customInstructions?: string,
  targetRepoPath?: string,
  mode: PlanningMode = 'single_rag'
): Promise<PlanResponse> {
  const res = await fetch(`${BASE_URL}/plan/generate`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      old_bpmn_xml: oldXml,
      new_bpmn_xml: newXml,
      mode,
      custom_instructions: customInstructions,
      target_repo_path: targetRepoPath || undefined,
    }),
  })
  if (!res.ok) {
    const err = await res.json().catch(() => ({}))
    throw new Error(err.detail || 'Plan generation failed')
  }
  return res.json()
}
