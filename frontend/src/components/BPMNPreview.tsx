import React, { useMemo, useState, useRef } from 'react'
import { ZoomIn, ZoomOut, RotateCcw, Maximize2, Minimize2, AlertCircle, Eye } from 'lucide-react'

interface BPMNPreviewProps {
  xml: string
  title?: string
  compact?: boolean
}

interface ParsedShape {
  id: string
  name: string
  type: string
  x: number
  y: number
  width: number
  height: number
  calledElement?: string
  isPoolOrLane?: boolean
}

interface ParsedEdge {
  id: string
  name: string
  sourceRef: string
  targetRef: string
  isAssociation?: boolean
  waypoints: Array<{ x: number; y: number }>
}

interface ParsedDiagram {
  processId: string
  processName: string
  poolsAndLanes: ParsedShape[]
  nodes: ParsedShape[]
  edges: ParsedEdge[]
  bounds: { minX: number; minY: number; maxX: number; maxY: number }
  error?: string
}

const NODE_TAGS = new Set([
  'startEvent',
  'endEvent',
  'intermediateCatchEvent',
  'intermediateThrowEvent',
  'boundaryEvent',
  'task',
  'userTask',
  'serviceTask',
  'sendTask',
  'receiveTask',
  'manualTask',
  'businessRuleTask',
  'scriptTask',
  'callActivity',
  'subProcess',
  'exclusiveGateway',
  'parallelGateway',
  'inclusiveGateway',
  'eventBasedGateway',
  'complexGateway',
  'textAnnotation',
])

function localName(el: Element): string {
  return el.localName || el.tagName.split(':').pop() || el.tagName
}

function wrapText(text: string, maxCharsPerLine: number, maxLines: number = 3): string[] {
  if (!text) return []
  const words = text.trim().split(/\s+/)
  const lines: string[] = []
  let current = ''

  for (const word of words) {
    if ((current + ' ' + word).trim().length <= maxCharsPerLine) {
      current = (current + ' ' + word).trim()
    } else {
      if (current) lines.push(current)
      current = word
      if (lines.length >= maxLines - 1) break
    }
  }
  if (current) {
    if (lines.length >= maxLines) {
      lines[maxLines - 1] = lines[maxLines - 1].slice(0, Math.max(1, maxCharsPerLine - 1)) + '…'
    } else {
      lines.push(current)
    }
  }
  return lines.slice(0, maxLines)
}

function parseBPMNForPreview(xml: string): ParsedDiagram | null {
  if (!xml || !xml.trim()) return null

  const parser = new DOMParser()
  const doc = parser.parseFromString(xml.trim(), 'application/xml')
  const parseError = doc.querySelector('parsererror')
  if (parseError) {
    return {
      processId: '',
      processName: '',
      poolsAndLanes: [],
      nodes: [],
      edges: [],
      bounds: { minX: 0, minY: 0, maxX: 600, maxY: 300 },
      error: 'Invalid BPMN XML syntax.',
    }
  }

  let processId = ''
  let processName = ''

  const elementsById = new Map<
    string,
    { id: string; name: string; type: string; calledElement?: string }
  >()
  const flowDefs = new Map<
    string,
    { id: string; name: string; sourceRef: string; targetRef: string; isAssociation?: boolean }
  >()
  const shapeBounds = new Map<string, { x: number; y: number; width: number; height: number }>()
  const edgeWaypoints = new Map<string, Array<{ x: number; y: number }>>()

  const allElements = Array.from(doc.getElementsByTagName('*'))

  for (const el of allElements) {
    const tag = localName(el)

    if (tag === 'process' && !processId) {
      processId = el.getAttribute('id') || ''
      processName = el.getAttribute('name') || ''
    } else if (tag === 'participant' || tag === 'lane') {
      const id = el.getAttribute('id')
      if (id) {
        elementsById.set(id, {
          id,
          name: el.getAttribute('name') || '',
          type: tag,
        })
      }
    } else if (NODE_TAGS.has(tag)) {
      const id = el.getAttribute('id')
      if (!id) continue
      let name = el.getAttribute('name') || ''
      if (tag === 'textAnnotation') {
        const textEl = Array.from(el.children).find((c) => localName(c) === 'text')
        name = (textEl?.textContent || '').trim()
      }
      elementsById.set(id, {
        id,
        name,
        type: tag,
        calledElement: el.getAttribute('calledElement') || undefined,
      })
    } else if (tag === 'sequenceFlow' || tag === 'messageFlow' || tag === 'association') {
      const id = el.getAttribute('id')
      const sourceRef = el.getAttribute('sourceRef') || ''
      const targetRef = el.getAttribute('targetRef') || ''
      if (id && sourceRef && targetRef) {
        let name = el.getAttribute('name') || ''
        if (!name && tag === 'sequenceFlow') {
          const condEl = Array.from(el.children).find((c) => localName(c) === 'conditionExpression')
          if (condEl?.textContent?.trim()) {
            name = condEl.textContent.trim()
          }
        }
        flowDefs.set(id, {
          id,
          name,
          sourceRef,
          targetRef,
          isAssociation: tag === 'association',
        })
      }
    } else if (tag === 'BPMNShape') {
      const ref = el.getAttribute('bpmnElement')
      const boundsEl = Array.from(el.children).find((c) => localName(c) === 'Bounds')
      if (ref && boundsEl) {
        shapeBounds.set(ref, {
          x: parseFloat(boundsEl.getAttribute('x') || '0'),
          y: parseFloat(boundsEl.getAttribute('y') || '0'),
          width: parseFloat(boundsEl.getAttribute('width') || '100'),
          height: parseFloat(boundsEl.getAttribute('height') || '60'),
        })
      }
    } else if (tag === 'BPMNEdge') {
      const ref = el.getAttribute('bpmnElement')
      if (ref) {
        const pts: Array<{ x: number; y: number }> = []
        for (const child of Array.from(el.children)) {
          if (localName(child) === 'waypoint') {
            pts.push({
              x: parseFloat(child.getAttribute('x') || '0'),
              y: parseFloat(child.getAttribute('y') || '0'),
            })
          }
        }
        if (pts.length >= 2) {
          edgeWaypoints.set(ref, pts)
        }
      }
    }
  }

  const poolsAndLanes: ParsedShape[] = []
  const nodes: ParsedShape[] = []
  const nodePosMap = new Map<string, ParsedShape>()

  // Auto-layout fallback counter for elements without BPMNShape coordinates
  let fallbackIdx = 0
  let maxExistingX = 120
  let baseExistingY = 160
  for (const b of shapeBounds.values()) {
    if (b.x + b.width > maxExistingX) maxExistingX = b.x + b.width
    if (b.y > 0 && baseExistingY === 160) baseExistingY = b.y
  }

  for (const [id, info] of elementsById.entries()) {
    const b = shapeBounds.get(id)
    if (info.type === 'participant' || info.type === 'lane') {
      if (b) {
        poolsAndLanes.push({
          id,
          name: info.name,
          type: info.type,
          x: b.x,
          y: b.y,
          width: b.width,
          height: b.height,
          isPoolOrLane: true,
        })
      }
      continue
    }

    const isEvent = info.type.toLowerCase().includes('event')
    const isGateway = info.type.toLowerCase().includes('gateway')
    const defaultW = isEvent ? 36 : isGateway ? 50 : info.type === 'textAnnotation' ? 140 : 120
    const defaultH = isEvent ? 36 : isGateway ? 50 : info.type === 'textAnnotation' ? 48 : 72

    let x: number
    let y: number
    let width: number
    let height: number

    if (b) {
      x = b.x
      y = b.y
      width = b.width || defaultW
      height = b.height || defaultH
    } else {
      x = (shapeBounds.size > 0 ? maxExistingX + 60 : 60) + fallbackIdx * 170
      y = baseExistingY + (isEvent ? 18 : isGateway ? 11 : 0)
      width = defaultW
      height = defaultH
      fallbackIdx += 1
    }

    const shape: ParsedShape = {
      id,
      name: info.name,
      type: info.type,
      x,
      y,
      width,
      height,
      calledElement: info.calledElement,
    }
    nodes.push(shape)
    nodePosMap.set(id, shape)
  }

  const edges: ParsedEdge[] = []
  for (const [id, fl] of flowDefs.entries()) {
    let waypoints = edgeWaypoints.get(id)
    if (!waypoints) {
      const src = nodePosMap.get(fl.sourceRef)
      const tgt = nodePosMap.get(fl.targetRef)
      if (src && tgt) {
        waypoints = [
          { x: src.x + src.width / 2, y: src.y + src.height / 2 },
          { x: tgt.x + tgt.width / 2, y: tgt.y + tgt.height / 2 },
        ]
      }
    }
    if (waypoints && waypoints.length >= 2) {
      edges.push({
        id,
        name: fl.name,
        sourceRef: fl.sourceRef,
        targetRef: fl.targetRef,
        isAssociation: fl.isAssociation,
        waypoints,
      })
    }
  }

  let minX = Infinity
  let minY = Infinity
  let maxX = -Infinity
  let maxY = -Infinity

  const expand = (x: number, y: number) => {
    if (x < minX) minX = x
    if (y < minY) minY = y
    if (x > maxX) maxX = x
    if (y > maxY) maxY = y
  }

  for (const s of [...poolsAndLanes, ...nodes]) {
    expand(s.x, s.y)
    expand(s.x + s.width, s.y + s.height + 24)
  }
  for (const e of edges) {
    for (const pt of e.waypoints) {
      expand(pt.x, pt.y)
    }
  }

  if (!isFinite(minX)) {
    minX = 0
    minY = 0
    maxX = 600
    maxY = 300
  }

  const pad = 44
  return {
    processId,
    processName,
    poolsAndLanes,
    nodes,
    edges,
    bounds: {
      minX: minX - pad,
      minY: minY - pad,
      maxX: maxX + pad,
      maxY: maxY + pad,
    },
  }
}

export const BPMNPreview: React.FC<BPMNPreviewProps> = ({ xml, title, compact = false }) => {
  const [zoom, setZoom] = useState<number>(1)
  const [pan, setPan] = useState<{ x: number; y: number }>({ x: 0, y: 0 })
  const [isDragging, setIsDragging] = useState(false)
  const [selectedNode, setSelectedNode] = useState<ParsedShape | null>(null)
  const [isExpanded, setIsExpanded] = useState(false)
  const dragStart = useRef<{ x: number; y: number; panX: number; panY: number }>({
    x: 0,
    y: 0,
    panX: 0,
    panY: 0,
  })

  const diagram = useMemo(() => parseBPMNForPreview(xml), [xml])

  const handleReset = () => {
    setZoom(1)
    setPan({ x: 0, y: 0 })
  }

  const handleMouseDown = (e: React.MouseEvent) => {
    setIsDragging(true)
    dragStart.current = { x: e.clientX, y: e.clientY, panX: pan.x, panY: pan.y }
  }

  const handleMouseMove = (e: React.MouseEvent) => {
    if (!isDragging) return
    setPan({
      x: dragStart.current.panX + (e.clientX - dragStart.current.x),
      y: dragStart.current.panY + (e.clientY - dragStart.current.y),
    })
  }

  const handleMouseUp = () => setIsDragging(false)

  if (!diagram) {
    return (
      <div className="h-[220px] rounded-lg border border-dashed border-border/70 bg-surface-subtle/30 flex flex-col items-center justify-center text-slate-400 text-xs gap-1.5">
        <Eye className="w-4 h-4 text-slate-500" />
        <span>No BPMN XML loaded to preview</span>
      </div>
    )
  }

  if (diagram.error) {
    return (
      <div className="h-[220px] rounded-lg border border-rose-500/40 bg-rose-500/10 flex flex-col items-center justify-center text-rose-300 text-xs gap-1.5 p-4 text-center">
        <AlertCircle className="w-4 h-4" />
        <span>{diagram.error}</span>
      </div>
    )
  }

  const vbWidth = Math.max(diagram.bounds.maxX - diagram.bounds.minX, 200)
  const vbHeight = Math.max(diagram.bounds.maxY - diagram.bounds.minY, 160)

  const renderDiagramSurface = (heightClass: string) => (
    <div className="bpmn-preview-shell flex flex-col rounded-lg border border-border/70 bg-[#0b1120] overflow-hidden">
      {/* Preview Toolbar */}
      <div className="px-3 py-1.5 bg-surface-subtle/80 border-b border-border/60 flex items-center justify-between gap-2 text-[11px]">
        <div className="flex items-center gap-2 min-w-0">
          <span className="font-medium text-slate-200 truncate">
            {diagram.processName || title || 'BPMN Diagram'}
          </span>
          {diagram.processId && (
            <span className="font-mono text-[10px] text-slate-400 bg-surface px-1.5 py-0.5 rounded border border-border/60 truncate">
              {diagram.processId}
            </span>
          )}
          <span className="text-[10px] text-slate-500 shrink-0">
            {diagram.nodes.length} nodes · {diagram.edges.length} flows
          </span>
        </div>

        <div className="flex items-center gap-1 shrink-0">
          <button
            type="button"
            onClick={() => setZoom((z) => Math.max(0.4, +(z - 0.15).toFixed(2)))}
            className="p-1 rounded text-slate-400 hover:text-slate-100 hover:bg-surface-elevated transition-colors"
            title="Zoom out"
          >
            <ZoomOut className="w-3.5 h-3.5" />
          </button>
          <span className="font-mono text-[10px] text-slate-400 w-9 text-center">
            {Math.round(zoom * 100)}%
          </span>
          <button
            type="button"
            onClick={() => setZoom((z) => Math.min(2.5, +(z + 0.15).toFixed(2)))}
            className="p-1 rounded text-slate-400 hover:text-slate-100 hover:bg-surface-elevated transition-colors"
            title="Zoom in"
          >
            <ZoomIn className="w-3.5 h-3.5" />
          </button>
          <button
            type="button"
            onClick={handleReset}
            className="p-1 rounded text-slate-400 hover:text-slate-100 hover:bg-surface-elevated transition-colors"
            title="Reset view"
          >
            <RotateCcw className="w-3.5 h-3.5" />
          </button>
          <button
            type="button"
            onClick={() => setIsExpanded((v) => !v)}
            className="p-1 rounded text-slate-400 hover:text-slate-100 hover:bg-surface-elevated transition-colors"
            title={isExpanded ? 'Close fullscreen' : 'Expand diagram'}
          >
            {isExpanded ? <Minimize2 className="w-3.5 h-3.5" /> : <Maximize2 className="w-3.5 h-3.5" />}
          </button>
        </div>
      </div>

      {/* Interactive SVG Canvas */}
      <div
        className={`bpmn-preview-canvas relative w-full ${heightClass} overflow-hidden select-none ${
          isDragging ? 'cursor-grabbing' : 'cursor-grab'
        }`}
        style={{
          backgroundImage: 'radial-gradient(rgba(148, 163, 184, 0.14) 1px, transparent 1px)',
          backgroundSize: '18px 18px',
        }}
        onMouseDown={handleMouseDown}
        onMouseMove={handleMouseMove}
        onMouseUp={handleMouseUp}
        onMouseLeave={handleMouseUp}
      >
        <svg
          className="w-full h-full"
          viewBox={`${diagram.bounds.minX} ${diagram.bounds.minY} ${vbWidth} ${vbHeight}`}
          preserveAspectRatio="xMidYMid meet"
        >
          <defs>
            <marker
              id="bpmn-arrow"
              viewBox="0 0 10 10"
              refX="9"
              refY="5"
              markerWidth="6"
              markerHeight="6"
              orient="auto-start-reverse"
            >
              <path d="M 0 1.5 L 10 5 L 0 8.5 z" fill="#94a3b8" />
            </marker>
          </defs>

          <g
            style={{
              transform: `translate(${pan.x}px, ${pan.y}px) scale(${zoom})`,
              transformOrigin: 'center center',
            }}
          >
            {/* 1. Pools & Lanes */}
            {diagram.poolsAndLanes.map((lane) => (
              <g key={lane.id}>
                <rect
                  data-bpmn-role="lane"
                  x={lane.x}
                  y={lane.y}
                  width={lane.width}
                  height={lane.height}
                  rx={4}
                  fill={lane.type === 'participant' ? 'rgba(30, 41, 59, 0.35)' : 'rgba(15, 23, 42, 0.35)'}
                  stroke="#334155"
                  strokeWidth={lane.type === 'participant' ? 1.5 : 1}
                />
                {lane.name && (
                  <text
                    x={lane.x + 12}
                    y={lane.y + 18}
                    fill="#94a3b8"
                    fontSize={11}
                    fontWeight={600}
                    fontFamily="ui-sans-serif, system-ui, sans-serif"
                  >
                    {lane.name}
                  </text>
                )}
              </g>
            ))}

            {/* 2. Sequence Flows & Associations */}
            {diagram.edges.map((edge) => {
              const pointsAttr = edge.waypoints.map((p) => `${p.x},${p.y}`).join(' ')
              const midIdx = Math.floor((edge.waypoints.length - 1) / 2)
              const p1 = edge.waypoints[midIdx]
              const p2 = edge.waypoints[midIdx + 1] || p1
              const labelX = (p1.x + p2.x) / 2
              const labelY = (p1.y + p2.y) / 2 - 6

              return (
                <g key={edge.id}>
                  <polyline
                    points={pointsAttr}
                    fill="none"
                    stroke={edge.isAssociation ? '#64748b' : '#94a3b8'}
                    strokeWidth={edge.isAssociation ? 1.2 : 1.5}
                    strokeDasharray={edge.isAssociation ? '4 3' : undefined}
                    markerEnd={edge.isAssociation ? undefined : 'url(#bpmn-arrow)'}
                  />
                  {edge.name && (
                    <text
                      x={labelX}
                      y={labelY}
                      textAnchor="middle"
                      fill="#cbd5e1"
                      fontSize={9.5}
                      fontFamily="ui-sans-serif, system-ui, sans-serif"
                    >
                      {edge.name.length > 26 ? edge.name.slice(0, 25) + '…' : edge.name}
                    </text>
                  )}
                </g>
              )
            })}

            {/* 3. Nodes (Events, Gateways, Tasks, Call Activities, Annotations) */}
            {diagram.nodes.map((node) => {
              const cx = node.x + node.width / 2
              const cy = node.y + node.height / 2
              const isSelected = selectedNode?.id === node.id
              const t = node.type

              if (t === 'startEvent' || t === 'endEvent' || t.toLowerCase().includes('event')) {
                const r = Math.min(node.width, node.height) / 2
                const isStart = t === 'startEvent'
                const isEnd = t === 'endEvent'
                const stroke = isStart ? '#10b981' : isEnd ? '#f43f5e' : '#f59e0b'
                const fill = isStart
                  ? 'rgba(16, 185, 129, 0.16)'
                  : isEnd
                  ? 'rgba(244, 63, 94, 0.16)'
                  : 'rgba(245, 158, 11, 0.16)'

                return (
                  <g
                    key={node.id}
                    onClick={(e) => {
                      e.stopPropagation()
                      setSelectedNode(node)
                    }}
                    className="cursor-pointer"
                  >
                    <circle
                      cx={cx}
                      cy={cy}
                      r={r}
                      fill={fill}
                      stroke={isSelected ? '#38bdf8' : stroke}
                      strokeWidth={isEnd ? 3 : 2}
                    />
                    {!isStart && !isEnd && (
                      <circle cx={cx} cy={cy} r={Math.max(r - 4, 4)} fill="none" stroke={stroke} strokeWidth={1.2} />
                    )}
                    {node.name && (
                      <text
                        x={cx}
                        y={node.y + node.height + 14}
                        textAnchor="middle"
                        fill="#cbd5e1"
                        fontSize={10}
                        fontFamily="ui-sans-serif, system-ui, sans-serif"
                      >
                        {node.name}
                      </text>
                    )}
                  </g>
                )
              }

              if (t.toLowerCase().includes('gateway')) {
                const pts = `${cx},${node.y} ${node.x + node.width},${cy} ${cx},${node.y + node.height} ${node.x},${cy}`
                const symbol =
                  t === 'exclusiveGateway' ? '×' : t === 'parallelGateway' ? '+' : t === 'inclusiveGateway' ? '○' : '?'
                return (
                  <g
                    key={node.id}
                    onClick={(e) => {
                      e.stopPropagation()
                      setSelectedNode(node)
                    }}
                    className="cursor-pointer"
                  >
                    <polygon
                      points={pts}
                      fill="rgba(245, 158, 11, 0.14)"
                      stroke={isSelected ? '#38bdf8' : '#f59e0b'}
                      strokeWidth={1.8}
                    />
                    <text
                      x={cx}
                      y={cy + 5}
                      textAnchor="middle"
                      fill="#fbbf24"
                      fontSize={16}
                      fontWeight={700}
                    >
                      {symbol}
                    </text>
                    {node.name && (
                      <text
                        x={cx}
                        y={node.y + node.height + 14}
                        textAnchor="middle"
                        fill="#cbd5e1"
                        fontSize={10}
                        fontFamily="ui-sans-serif, system-ui, sans-serif"
                      >
                        {node.name.length > 28 ? node.name.slice(0, 27) + '…' : node.name}
                      </text>
                    )}
                  </g>
                )
              }

              if (t === 'textAnnotation') {
                const lines = wrapText(node.name, Math.max(16, Math.floor(node.width / 6.5)), 4)
                return (
                  <g
                    key={node.id}
                    onClick={(e) => {
                      e.stopPropagation()
                      setSelectedNode(node)
                    }}
                    className="cursor-pointer"
                  >
                    <path
                      d={`M ${node.x + 12} ${node.y} L ${node.x} ${node.y} L ${node.x} ${node.y + node.height} L ${node.x + 12} ${node.y + node.height}`}
                      fill="rgba(30, 41, 59, 0.55)"
                      stroke={isSelected ? '#38bdf8' : '#64748b'}
                      strokeWidth={1.5}
                    />
                    {lines.map((line, i) => (
                      <text
                        key={i}
                        x={node.x + 8}
                        y={node.y + 15 + i * 12}
                        fill="#94a3b8"
                        fontSize={9.5}
                        fontStyle="italic"
                        fontFamily="ui-sans-serif, system-ui, sans-serif"
                      >
                        {line}
                      </text>
                    ))}
                  </g>
                )
              }

              // Tasks, Call Activities, SubProcesses
              const isCall = t === 'callActivity'
              const lines = wrapText(node.name || node.id, Math.max(12, Math.floor(node.width / 6.8)), 3)
              const startTextY = cy - ((lines.length - 1) * 12) / 2 + 3

              return (
                <g
                  key={node.id}
                  onClick={(e) => {
                    e.stopPropagation()
                    setSelectedNode(node)
                  }}
                  className="cursor-pointer"
                >
                  <rect
                    data-bpmn-role="task"
                    x={node.x}
                    y={node.y}
                    width={node.width}
                    height={node.height}
                    rx={8}
                    fill={isCall ? 'rgba(99, 102, 241, 0.16)' : 'rgba(30, 41, 59, 0.92)'}
                    stroke={isSelected ? '#38bdf8' : isCall ? '#818cf8' : '#60a5fa'}
                    strokeWidth={isCall ? 2.6 : 1.5}
                  />
                  {isCall && (
                    <rect
                      x={cx - 6}
                      y={node.y + node.height - 13}
                      width={12}
                      height={10}
                      rx={2}
                      fill="none"
                      stroke="#818cf8"
                      strokeWidth={1.2}
                    />
                  )}
                  {isCall && (
                    <text x={cx} y={node.y + node.height - 5} textAnchor="middle" fill="#a5b4fc" fontSize={9}>
                      +
                    </text>
                  )}
                  {lines.map((line, i) => (
                    <text
                      key={i}
                      x={cx}
                      y={startTextY + i * 12}
                      textAnchor="middle"
                      fill="#f1f5f9"
                      fontSize={10.5}
                      fontWeight={500}
                      fontFamily="ui-sans-serif, system-ui, sans-serif"
                    >
                      {line}
                    </text>
                  ))}
                </g>
              )
            })}
          </g>
        </svg>

        {/* Selected Element Info Pill */}
        {selectedNode && (
          <div className="absolute bottom-2 left-2 right-2 px-3 py-1.5 rounded-md bg-surface/95 border border-border/80 text-[11px] flex items-center justify-between gap-2 backdrop-blur-md">
            <div className="flex items-center gap-2 min-w-0 flex-wrap">
              <span className="font-mono text-accent font-semibold">{selectedNode.id}</span>
              <span className="px-1.5 py-0.5 rounded bg-surface-subtle text-slate-300 font-mono text-[10px]">
                {selectedNode.type}
              </span>
              {selectedNode.name && (
                <span className="text-slate-200 truncate">{selectedNode.name}</span>
              )}
              {selectedNode.calledElement && (
                <span className="text-indigo-300 font-mono text-[10px]">
                  → {selectedNode.calledElement}
                </span>
              )}
            </div>
            <button
              type="button"
              onClick={() => setSelectedNode(null)}
              className="text-slate-400 hover:text-slate-200 text-[10px] shrink-0"
            >
              Close
            </button>
          </div>
        )}
      </div>
    </div>
  )

  return (
    <>
      {renderDiagramSurface(compact ? 'h-[210px]' : 'h-[260px]')}

      {isExpanded && (
        <div
          className="fixed inset-0 z-50 bg-black/75 backdrop-blur-sm p-4 md:p-8 flex items-center justify-center"
          onClick={() => setIsExpanded(false)}
        >
          <div className="w-full max-w-6xl" onClick={(e) => e.stopPropagation()}>
            {renderDiagramSurface('h-[78vh]')}
          </div>
        </div>
      )}
    </>
  )
}
