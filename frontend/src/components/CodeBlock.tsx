import React, { useState } from 'react'
import Prism from 'prismjs'
import 'prismjs/components/prism-python'
import 'prismjs/components/prism-go'
import 'prismjs/components/prism-sql'
import 'prismjs/components/prism-bash'
import 'prismjs/components/prism-json'
import 'prismjs/components/prism-typescript'
import 'prismjs/components/prism-jsx'
import 'prismjs/components/prism-tsx'
import 'prismjs/components/prism-css'
import 'prismjs/components/prism-yaml'
import 'prismjs/components/prism-diff'
import { Check, Copy } from 'lucide-react'

interface CodeBlockProps {
  code: string
  language?: string
}

const LANGUAGE_LABELS: Record<string, { name: string; dotColor: string }> = {
  python: { name: 'Python', dotColor: 'bg-[#ffd343]' },
  py: { name: 'Python', dotColor: 'bg-[#ffd343]' },
  go: { name: 'Go', dotColor: 'bg-[#00add8]' },
  golang: { name: 'Go', dotColor: 'bg-[#00add8]' },
  sql: { name: 'SQL', dotColor: 'bg-[#e38c00]' },
  postgres: { name: 'PostgreSQL', dotColor: 'bg-[#336791]' },
  postgresql: { name: 'PostgreSQL', dotColor: 'bg-[#336791]' },
  typescript: { name: 'TypeScript', dotColor: 'bg-[#3178c6]' },
  ts: { name: 'TypeScript', dotColor: 'bg-[#3178c6]' },
  tsx: { name: 'TSX / React', dotColor: 'bg-[#2563eb]' },
  javascript: { name: 'JavaScript', dotColor: 'bg-[#f7df1e]' },
  js: { name: 'JavaScript', dotColor: 'bg-[#f7df1e]' },
  jsx: { name: 'JSX', dotColor: 'bg-[#61dafb]' },
  json: { name: 'JSON', dotColor: 'bg-[#7fba00]' },
  bash: { name: 'Bash', dotColor: 'bg-[#4eaa25]' },
  sh: { name: 'Shell', dotColor: 'bg-[#4eaa25]' },
  css: { name: 'CSS', dotColor: 'bg-[#9333ea]' },
  yaml: { name: 'YAML', dotColor: 'bg-[#cb171e]' },
  yml: { name: 'YAML', dotColor: 'bg-[#cb171e]' },
  diff: { name: 'Diff', dotColor: 'bg-[#22c55e]' },
}

function getGrammar(lang: string): { grammar: Prism.Grammar; langId: string } | null {
  const norm = lang.toLowerCase().trim()
  const map: Record<string, string> = {
    py: 'python',
    golang: 'go',
    postgres: 'sql',
    postgresql: 'sql',
    ts: 'typescript',
    js: 'javascript',
    sh: 'bash',
    shell: 'bash',
    zsh: 'bash',
    yml: 'yaml',
    html: 'markup',
    xml: 'markup',
  }
  const id = map[norm] || norm
  if (Prism.languages[id]) {
    return { grammar: Prism.languages[id], langId: id }
  }
  return null
}

export const CodeBlock: React.FC<CodeBlockProps> = ({ code, language = '' }) => {
  const [copied, setCopied] = useState(false)
  const normLang = language.toLowerCase().trim()
  const langConfig = LANGUAGE_LABELS[normLang] || {
    name: normLang ? normLang.toUpperCase() : 'CODE',
    dotColor: 'bg-zinc-500',
  }

  const highlightGrammar = getGrammar(normLang)
  let highlightedHtml = ''

  if (highlightGrammar) {
    try {
      highlightedHtml = Prism.highlight(code, highlightGrammar.grammar, highlightGrammar.langId)
    } catch {
      highlightedHtml = ''
    }
  }

  const handleCopy = () => {
    navigator.clipboard.writeText(code)
    setCopied(true)
    setTimeout(() => setCopied(false), 2000)
  }

  return (
    <div className="my-4 rounded-md border border-border overflow-hidden bg-surface-subtle">
      <div className="bg-surface px-3.5 py-1.5 border-b border-border flex items-center justify-between text-xs select-none">
        <div className="flex items-center gap-2">
          <span className={`w-2 h-2 rounded-full ${langConfig.dotColor} shrink-0`} />
          <span className="font-mono text-[11px] font-medium tracking-wide text-zinc-300">
            {langConfig.name}
          </span>
        </div>
        <button
          onClick={handleCopy}
          type="button"
          className="flex items-center gap-1.5 px-2 py-0.5 rounded text-[11px] font-mono text-zinc-400 hover:text-zinc-200 hover:bg-surface-elevated border border-transparent hover:border-border transition-colors"
          title="Copy code to clipboard"
        >
          {copied ? (
            <>
              <Check className="w-3.5 h-3.5 text-emerald-400" />
              <span className="text-emerald-400 font-medium">Copied</span>
            </>
          ) : (
            <>
              <Copy className="w-3.5 h-3.5" />
              <span>Copy</span>
            </>
          )}
        </button>
      </div>

      <div className="p-3.5 overflow-x-auto text-[12px] leading-relaxed font-mono vscode-code-block">
        {highlightedHtml ? (
          <pre className="m-0 p-0 bg-transparent font-mono">
            <code dangerouslySetInnerHTML={{ __html: highlightedHtml }} />
          </pre>
        ) : (
          <pre className="m-0 p-0 text-zinc-300 font-mono">
            <code>{code}</code>
          </pre>
        )}
      </div>
    </div>
  )
}
