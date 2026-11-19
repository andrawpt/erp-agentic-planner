export interface BPMNNode {
  id: string
  name: string
  type: string
  lane?: string | null
  incoming?: string[]
  outgoing?: string[]
  attributes?: Record<string, any>
}

export interface NodeModification {
  id: string
  name: string
  type: string
  changed_fields: Record<string, { old: any; new: any }>
  old_node: BPMNNode
  new_node: BPMNNode
}

export interface BPMNDelta {
  added_nodes: BPMNNode[]
  modified_nodes: NodeModification[]
  removed_nodes: BPMNNode[]
  added_flows: any[]
  modified_flows: any[]
  removed_flows: any[]
  summary: {
    added_nodes: number
    modified_nodes: number
    removed_nodes: number
    added_flows: number
    modified_flows: number
    removed_flows: number
    total_changes: number
  }
}

export interface RAGStatus {
  is_indexed: boolean
  total_chunks: number
  by_layer: Record<string, number>
  by_domain: Record<string, number>
  last_indexed_at?: string | null
  repo_path?: string | null
  repo_name?: string | null
}

export interface RepoBPMNFile {
  relative_path: string
  filename: string
  level: string
  process_id: string
  process_name: string
  called_elements: string[]
}

export interface RepoBPMNListResponse {
  repo_path: string
  repo_name: string
  total: number
  files: RepoBPMNFile[]
}

export interface RepoBPMNFileContent {
  repo_path: string
  repo_name: string
  relative_path: string
  level: string
  process_id: string
  process_name: string
  xml_content: string
}

export interface LLMInfo {
  provider: string
  model: string
  temperature: number
  max_tokens: number | null
  is_api_key_configured: boolean
}

export interface PlanItem {
  unit_id: string
  title: string
  change_type: string
  primary_node_ids: string[]
  plan_markdown: string
  execution_spec?: Record<string, any> | null
  delta_summary: Record<string, any>
  retrieved_chunks_count: number
}

export interface PlanResponse {
  plan_markdown: string
  execution_spec?: Record<string, any> | null
  plans?: PlanItem[]
  total_plans?: number
  target_repo_name?: string
  delta_summary: Record<string, any>
  retrieved_chunks_count: number
  provider: string
  model: string
  metadata: Record<string, any>
}

export interface SampleP2P {
  title: string
  description: string
  old_xml: string
  new_xml: string
}

