import type { BPMNDelta, LLMInfo, RAGStatus, PlanResponse, SampleP2P } from '../types'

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

export async function triggerRAGIndex(): Promise<RAGStatus> {
  const res = await fetch(`${BASE_URL}/rag/index`, { method: 'POST' })
  if (!res.ok) throw new Error('Failed to index codebase')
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
  customInstructions?: string
): Promise<PlanResponse> {
  const res = await fetch(`${BASE_URL}/plan/generate`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      old_bpmn_xml: oldXml,
      new_bpmn_xml: newXml,
      custom_instructions: customInstructions,
    }),
  })
  if (!res.ok) {
    const err = await res.json().catch(() => ({}))
    throw new Error(err.detail || 'Plan generation failed')
  }
  return res.json()
}
