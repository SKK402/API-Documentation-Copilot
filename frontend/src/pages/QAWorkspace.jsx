import { useState, useEffect } from 'react'
import {
  MessageSquare,
  Send,
  BookOpen,
  Bot,
  User,
  Trash2,
  ChevronDown,
  ChevronUp,
  AlertTriangle,
  Database,
  RefreshCw,
  Code2,
  CheckCircle2,
  Clock,
  Cpu,
} from 'lucide-react'
import { useQA } from '../hooks/useQA'
import apiClient from '../api/client'
import toast from 'react-hot-toast'

export default function QAWorkspace() {
  const [repositories, setRepositories] = useState([])
  const [selectedRepoId, setSelectedRepoId] = useState('')
  const [question, setQuestion] = useState('')
  const [expandedCitations, setExpandedCitations] = useState({})

  const {
    sessions,
    loading,
    error,
    indexStatus,
    indexing,
    ask,
    clearSessions,
    fetchHistory,
    fetchIndexStatus,
    indexRepo,
  } = useQA()

  useEffect(() => {
    async function loadRepos() {
      try {
        const { data } = await apiClient.get('/api/v1/repositories')
        setRepositories(data)
        if (data.length > 0) {
          const initialId = data[0].id
          setSelectedRepoId(initialId)
          fetchHistory(initialId)
          fetchIndexStatus(initialId)
        }
      } catch (err) {
        toast.error(err.response?.data?.detail || err.message || 'Failed to load repositories')
        setRepositories([])
      }
    }
    loadRepos()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const handleRepoChange = (newRepoId) => {
    setSelectedRepoId(newRepoId)
    fetchHistory(newRepoId)
    fetchIndexStatus(newRepoId)
  }

  const handleIndex = async () => {
    if (!selectedRepoId) return
    try {
      await indexRepo(selectedRepoId)
    } catch (err) {
      // handled in hook
    }
  }

  const toggleCitationExpand = (sessionIdx, citationIdx) => {
    const key = `${sessionIdx}-${citationIdx}`
    setExpandedCitations((prev) => ({
      ...prev,
      [key]: !prev[key],
    }))
  }

  const handleSubmit = async (e) => {
    e.preventDefault()
    if (!question.trim()) return
    if (!selectedRepoId) {
      toast.error('Please select a repository')
      return
    }

    try {
      await ask(selectedRepoId, question)
      setQuestion('')
    } catch (err) {
      // handled in useQA
    }
  }

  const isInsufficientEvidence = (session) => {
    return (
      session.retrieval_confidence === 'LOW' ||
      (session.answer && session.answer.toLowerCase().includes('insufficient evidence'))
    )
  }

  return (
    <div className="space-y-4 max-w-5xl h-[calc(100vh-7rem)] flex flex-col">
      {/* Workspace Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 pb-3 border-b border-gray-800 flex-shrink-0">
        <div>
          <h2 className="text-xl font-bold text-white flex items-center gap-2">
            <MessageSquare className="w-5 h-5 text-indigo-400" />
            Semantic RAG & Codebase Q&A
          </h2>
          <p className="text-xs text-gray-400">
            Ask natural-language questions grounded strictly on AST facts with verified citations
          </p>
        </div>

        {/* Repository selector & Indexing controls */}
        <div className="flex items-center gap-2 flex-wrap">
          <select
            value={selectedRepoId}
            onChange={(e) => handleRepoChange(e.target.value)}
            className="bg-gray-900 border border-gray-800 rounded-lg text-xs text-gray-200 px-3 py-2 focus:outline-none focus:ring-2 focus:ring-indigo-500"
          >
            {repositories.map((r) => (
              <option key={r.id} value={r.id}>
                {r.name}
              </option>
            ))}
          </select>

          {/* Indexing trigger & status button */}
          <button
            onClick={handleIndex}
            disabled={indexing || !selectedRepoId}
            className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium transition-colors ${
              indexStatus?.status === 'INDEXED'
                ? 'bg-emerald-950/60 text-emerald-400 border border-emerald-800/60 hover:bg-emerald-900/60'
                : 'bg-indigo-600 hover:bg-indigo-700 text-white'
            } disabled:opacity-50`}
            title={
              indexStatus?.status === 'INDEXED'
                ? `Vector indexed (${indexStatus.indexed_functions_count || 0} functions). Click to re-index.`
                : 'Index repository functions into ChromaDB'
            }
          >
            {indexing ? (
              <>
                <RefreshCw className="w-3.5 h-3.5 animate-spin" />
                Indexing...
              </>
            ) : indexStatus?.status === 'INDEXED' ? (
              <>
                <CheckCircle2 className="w-3.5 h-3.5 text-emerald-400" />
                Indexed ({indexStatus.indexed_functions_count})
              </>
            ) : (
              <>
                <Database className="w-3.5 h-3.5" />
                Index Codebase
              </>
            )}
          </button>

          <button
            onClick={clearSessions}
            className="p-2 text-gray-500 hover:text-red-400 hover:bg-gray-900 rounded-lg transition-colors"
            title="Clear conversation"
          >
            <Trash2 className="w-4 h-4" />
          </button>
        </div>
      </div>

      {/* Error Banner */}
      {error && (
        <div className="bg-red-950/50 border border-red-800 text-red-200 text-xs px-3 py-2 rounded-lg flex items-center justify-between">
          <div className="flex items-center gap-2">
            <AlertTriangle className="w-4 h-4 text-red-400 flex-shrink-0" />
            <span>{error}</span>
          </div>
        </div>
      )}

      {/* Messages Feed */}
      <div className="flex-1 overflow-y-auto space-y-4 pr-1">
        {sessions.length === 0 ? (
          <div className="h-full flex flex-col items-center justify-center text-center p-8 text-gray-500">
            <Bot className="w-12 h-12 text-indigo-500/40 mb-3" />
            <h3 className="text-base font-semibold text-gray-300">Semantic Codebase Assistant</h3>
            <p className="text-xs text-gray-500 max-w-md mt-1">
              Ask about function signatures, API parameters, return types, or architecture patterns.
              Answers are synthesized from ChromaDB vector search and include exact line-range citations.
            </p>
            {indexStatus?.status !== 'INDEXED' && (
              <div className="mt-4 p-3 bg-amber-950/30 border border-amber-800/50 rounded-lg text-xs text-amber-300 max-w-md flex items-center gap-2">
                <AlertTriangle className="w-4 h-4 flex-shrink-0 text-amber-400" />
                <span>
                  This repository has not been vector indexed yet. Click <strong>Index Codebase</strong> above for optimal semantic retrieval.
                </span>
              </div>
            )}
          </div>
        ) : (
          sessions.map((item, sessionIdx) => {
            const insufficient = isInsufficientEvidence(item)

            return (
              <div key={item.id || sessionIdx} className="space-y-3">
                {/* User question */}
                <div className="flex items-start gap-3 bg-gray-900/60 border border-gray-800 p-3.5 rounded-xl">
                  <div className="w-7 h-7 rounded-lg bg-indigo-600/30 text-indigo-400 flex items-center justify-center flex-shrink-0">
                    <User className="w-4 h-4" />
                  </div>
                  <div className="flex-1 text-sm text-gray-200 font-medium">{item.question}</div>
                </div>

                {/* Bot answer */}
                <div className="flex items-start gap-3 bg-gray-900 border border-gray-800 p-4 rounded-xl">
                  <div
                    className={`w-7 h-7 rounded-lg flex items-center justify-center flex-shrink-0 ${
                      insufficient
                        ? 'bg-amber-600/20 text-amber-400'
                        : 'bg-emerald-600/20 text-emerald-400'
                    }`}
                  >
                    <Bot className="w-4 h-4" />
                  </div>

                  <div className="flex-1 space-y-3 text-sm text-gray-300 min-w-0">
                    {/* Insufficient Evidence Warning Banner */}
                    {insufficient && (
                      <div className="flex items-center gap-2 p-2.5 bg-amber-950/40 border border-amber-800/60 rounded-lg text-xs text-amber-300">
                        <AlertTriangle className="w-4 h-4 text-amber-400 flex-shrink-0" />
                        <div>
                          <strong>Insufficient Evidence:</strong> Grounded response reflects limited
                          direct codebase matches. No assumptions were made.
                        </div>
                      </div>
                    )}

                    {/* Formatted Answer Body */}
                    <div className="prose prose-invert prose-sm max-w-none leading-relaxed whitespace-pre-line">
                      {item.answer}
                    </div>

                    {/* Metadata stats bar */}
                    <div className="flex items-center gap-4 text-[11px] text-gray-500 pt-1">
                      {item.retrieval_confidence && (
                        <span
                          className={`font-medium ${
                            item.retrieval_confidence === 'HIGH'
                              ? 'text-emerald-400'
                              : item.retrieval_confidence === 'MEDIUM'
                              ? 'text-yellow-400'
                              : 'text-amber-400'
                          }`}
                        >
                          Confidence: {item.retrieval_confidence}
                        </span>
                      )}
                      {item.model_used && (
                        <span className="flex items-center gap-1">
                          <Cpu className="w-3 h-3 text-gray-400" />
                          {item.model_used}
                        </span>
                      )}
                      {item.response_time_ms && (
                        <span className="flex items-center gap-1">
                          <Clock className="w-3 h-3 text-gray-400" />
                          {Math.round(item.response_time_ms)}ms
                        </span>
                      )}
                    </div>

                    {/* Citations section */}
                    {item.citations && item.citations.length > 0 && (
                      <div className="pt-3 border-t border-gray-800/80">
                        <div className="text-[11px] uppercase tracking-wider text-gray-400 font-semibold mb-2 flex items-center gap-1.5">
                          <BookOpen className="w-3.5 h-3.5 text-indigo-400" />
                          Source Citations ({item.citations.length})
                        </div>

                        <div className="space-y-2">
                          {item.citations.map((c, cIdx) => {
                            const isExpanded = !!expandedCitations[`${sessionIdx}-${cIdx}`]
                            const fnName = c.function_name ? `${c.function_name}()` : ''
                            const lineRange =
                              c.line_start && c.line_end
                                ? `Lines ${c.line_start}-${c.line_end}`
                                : c.line_start
                                ? `Line ${c.line_start}`
                                : ''

                            return (
                              <div
                                key={cIdx}
                                className="bg-gray-950 border border-gray-800 rounded-lg overflow-hidden text-xs"
                              >
                                <div
                                  onClick={() => toggleCitationExpand(sessionIdx, cIdx)}
                                  className="flex items-center justify-between p-2.5 cursor-pointer hover:bg-gray-900/60 transition-colors"
                                >
                                  <div className="flex items-center gap-2 flex-wrap font-mono">
                                    <span className="text-gray-200 font-semibold">{c.file_path}</span>
                                    {fnName && <span className="text-indigo-400">{fnName}</span>}
                                    {lineRange && <span className="text-emerald-400">{lineRange}</span>}
                                    {c.relevance_score != null && (
                                      <span className="text-gray-500 text-[10px]">
                                        ({Math.round(c.relevance_score * 100)}% relevance)
                                      </span>
                                    )}
                                  </div>

                                  <button className="text-gray-500 hover:text-gray-300 ml-2">
                                    {isExpanded ? (
                                      <ChevronUp className="w-3.5 h-3.5" />
                                    ) : (
                                      <ChevronDown className="w-3.5 h-3.5" />
                                    )}
                                  </button>
                                </div>

                                {/* Expandable source code excerpt */}
                                {isExpanded && (
                                  <div className="border-t border-gray-800 p-3 bg-black/60 font-mono text-[11px] overflow-x-auto text-gray-300">
                                    <div className="text-[10px] text-gray-500 mb-1 flex items-center gap-1 font-sans">
                                      <Code2 className="w-3 h-3 text-indigo-400" />
                                      Source Excerpt: {c.file_path} ({lineRange})
                                    </div>
                                    <pre className="text-emerald-300 whitespace-pre">
                                      {c.source_excerpt ||
                                        '# Source code available in repository file at specified lines.'}
                                    </pre>
                                  </div>
                                )}
                              </div>
                            )
                          })}
                        </div>
                      </div>
                    )}
                  </div>
                </div>
              </div>
            )
          })
        )}

        {/* Loading state indicator */}
        {loading && (
          <div className="flex items-center gap-3 bg-gray-900 border border-gray-800 p-4 rounded-xl">
            <div className="w-7 h-7 rounded-lg bg-indigo-600/20 text-indigo-400 flex items-center justify-center">
              <RefreshCw className="w-4 h-4 animate-spin" />
            </div>
            <div className="text-xs text-gray-400">
              Retrieving semantic vectors from ChromaDB and synthesizing evidence-grounded answer...
            </div>
          </div>
        )}
      </div>

      {/* Question Input Box */}
      <form onSubmit={handleSubmit} className="flex-shrink-0 pt-2">
        <div className="flex items-center gap-2 bg-gray-900 border border-gray-800 rounded-xl p-2 focus-within:ring-2 focus-within:ring-indigo-500">
          <input
            type="text"
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            placeholder="Ask about function signatures, API parameters, error types, or implementation details..."
            disabled={loading}
            className="flex-1 bg-transparent px-3 py-1.5 text-sm text-white placeholder-gray-500 focus:outline-none disabled:opacity-50"
          />
          <button
            type="submit"
            disabled={loading || !question.trim()}
            className="p-2.5 bg-indigo-600 hover:bg-indigo-700 text-white rounded-lg transition-colors disabled:opacity-40 disabled:hover:bg-indigo-600"
          >
            <Send className="w-4 h-4" />
          </button>
        </div>
      </form>
    </div>
  )
}
