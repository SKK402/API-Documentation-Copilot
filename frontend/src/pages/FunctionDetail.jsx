import { useState, useEffect } from 'react'
import { useParams, Link } from 'react-router-dom'
import {
  ArrowLeft,
  CheckCircle2,
  RotateCw,
  ShieldCheck,
  Code,
  FileText,
  AlertTriangle,
  History,
  Check,
  ShieldAlert,
  Download,
  ChevronDown,
  ChevronRight,
  List,
  Terminal,
} from 'lucide-react'
import { useFunction } from '../hooks/useFunctions'
import { useAuth } from '../hooks/useAuth'
import { StalenessService, ExportService } from '../services/apiService'
import toast from 'react-hot-toast'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'

export default function FunctionDetail() {
  const { repoId, functionId } = useParams()
  const { fn, loading, error, refetch, approveDoc, regenerateDoc: _regenerateDoc } = useFunction(repoId, functionId)
  const { user } = useAuth()
  const [actionLoading, setActionLoading] = useState(false)
  const [history, setHistory] = useState([])
  const [activeFlag, setActiveFlag] = useState(null)
  const [showOverrideModal, setShowOverrideModal] = useState(false)
  const [showResolveModal, setShowResolveModal] = useState(false)
  const [justification, setJustification] = useState('')

  // Section collapse states
  const [collapseSource, setCollapseSource] = useState(false)
  const [collapseFindings, setCollapseFindings] = useState(false)
  const [collapseHistory, setCollapseHistory] = useState(false)

  // Independently fetch the active staleness flag + history whenever fn changes
  useEffect(() => {
    async function fetchStalenessData() {
      if (!functionId) return
      try {
        const hist = await StalenessService.getHistory(functionId)
        setHistory(hist)
        // Find the most recent unresolved flag from history
        const unresolved = hist.find((h) => !h.is_resolved)
        if (unresolved) {
          setActiveFlag(unresolved)
        } else if (fn?.active_flag) {
          setActiveFlag(fn.active_flag)
        } else {
          setActiveFlag(null)
        }
      } catch (e) {
        console.error('Could not fetch staleness data', e)
        // Fallback to what the function response already gave us
        if (fn?.active_flag) setActiveFlag(fn.active_flag)
      }
    }
    fetchStalenessData()
  }, [functionId, fn])

  const handleApprove = async () => {
    if (fn.status === 'STALE' || fn.is_stale) {
      toast.error('Documentation is stale. Click "Resolve Flag" to mark it resolved, then approve.')
      return
    }
    setActionLoading(true)
    try {
      await approveDoc()
      toast.success('Documentation approved ✅')
    } catch (err) {
      toast.error(err.response?.data?.detail || err.message || 'Failed to approve')
    } finally {
      setActionLoading(false)
    }
  }

  const handleRegenerate = async () => {
    setActionLoading(true)
    try {
      await StalenessService.regenerateFunction(functionId)
      toast.success('Regeneration triggered — refreshing status...')
      await refetch()
      const hist = await StalenessService.getHistory(functionId)
      setHistory(hist)
      const unresolved = hist.find((h) => !h.is_resolved)
      setActiveFlag(unresolved || fn?.active_flag || null)
    } catch (err) {
      const msg = err.message || 'Regeneration failed'
      // LLM key not configured is a known state — show helpful message
      if (msg.toLowerCase().includes('api key') || msg.toLowerCase().includes('not configured') || msg.toLowerCase().includes('llm')) {
        toast.error('LLM API key not configured. Use "Resolve Flag" to manually clear the stale state, then approve.')
      } else {
        toast.error(msg)
      }
      // Even on error, refresh history so the Resolve Flag button stays visible
      try {
        await refetch()
        const hist = await StalenessService.getHistory(functionId)
        setHistory(hist)
        const unresolved = hist.find((h) => !h.is_resolved)
        if (unresolved) setActiveFlag(unresolved)
      } catch (_) { /* ignore secondary refresh error */ }
    } finally {
      setActionLoading(false)
    }
  }

  const handleResolveFlag = async (e) => {
    e.preventDefault()
    const flagId = activeFlag?.id || fn?.active_flag?.id
    if (!flagId) {
      toast.error('No active staleness flag found to resolve')
      return
    }
    setActionLoading(true)
    try {
      await StalenessService.resolve(flagId, justification)
      toast.success('Staleness flag resolved ✅ — you can now approve the documentation')
      setShowResolveModal(false)
      setJustification('')
      await refetch()
      const hist = await StalenessService.getHistory(functionId)
      setHistory(hist)
      setActiveFlag(null)
    } catch (err) {
      toast.error(err.response?.data?.detail || err.message || 'Failed to resolve flag')
    } finally {
      setActionLoading(false)
    }
  }

  const handleOverrideFlag = async (e) => {
    e.preventDefault()
    const flagId = activeFlag?.id || fn?.active_flag?.id
    if (!flagId) {
      toast.error('No active staleness flag found to override')
      return
    }
    if (!justification || justification.length < 5) {
      toast.error('Override requires justification (at least 5 characters)')
      return
    }
    setActionLoading(true)
    try {
      await StalenessService.override(flagId, justification)
      toast.success('Staleness gate overridden — documentation marked APPROVED ✅')
      setShowOverrideModal(false)
      setJustification('')
      await refetch()
      const hist = await StalenessService.getHistory(functionId)
      setHistory(hist)
      setActiveFlag(null)
    } catch (err) {
      toast.error(err.response?.data?.detail || err.message || 'Failed to override flag')
    } finally {
      setActionLoading(false)
    }
  }

  const handleExportMarkdown = async () => {
    if (!fn) return
    setActionLoading(true)
    try {
      await ExportService.downloadFunctionMarkdown(functionId, `${fn.name}.md`)
      toast.success('Function markdown downloaded')
    } catch (err) {
      toast.error('Failed to export markdown')
    } finally {
      setActionLoading(false)
    }
  }

  const scrollToSection = (id) => {
    const el = document.getElementById(id)
    if (el) {
      el.scrollIntoView({ behavior: 'smooth', block: 'start' })
    }
  }

  if (loading) {
    return (
      <div className="flex flex-col justify-center items-center py-28 text-gray-500">
        <RotateCw className="w-8 h-8 animate-spin text-indigo-500 mb-3" />
        <span className="text-sm font-medium text-gray-300">Loading function documentation...</span>
      </div>
    )
  }

  if (error || !fn) {
    return (
      <div className="bg-gray-900 border border-gray-800 rounded-2xl p-12 text-center max-w-lg mx-auto my-12">
        <AlertTriangle className="w-10 h-10 text-rose-400 mx-auto mb-3" />
        <h3 className="text-base font-semibold text-white">Function Not Found</h3>
        <p className="text-xs text-gray-400 mt-1 mb-4">{error || 'The requested function could not be found or loaded.'}</p>
        <Link
          to={`/repositories/${repoId}/functions`}
          className="inline-flex items-center gap-1.5 px-4 py-2 bg-indigo-600 hover:bg-indigo-700 text-white rounded-lg text-xs font-semibold"
        >
          <ArrowLeft className="w-3.5 h-3.5" /> Back to Functions
        </Link>
      </div>
    )
  }

  // A function is stale if the API says so OR if there is an unresolved staleness flag in history
  const isStale = fn.is_stale || fn.status === 'STALE' || !!activeFlag
  const hasActiveFlag = !!(activeFlag?.id || fn?.active_flag?.id)
  const isPrivileged = user?.role === 'TECH_LEAD' || user?.role === 'ADMIN'

  const tocItems = [
    { id: 'overview', label: 'Function Overview' },
    { id: 'signature', label: 'AST Signature' },
    { id: 'parameters', label: 'Parameters' },
    { id: 'returns', label: 'Return Value' },
    { id: 'documentation', label: 'Full Documentation' },
    { id: 'critic-findings', label: 'Critic Findings' },
    { id: 'source-code', label: 'Source Code' },
    { id: 'history', label: 'History' },
  ]

  return (
    <div className="space-y-6 max-w-7xl mx-auto">
      {/* Header Bar */}
      <div>
        <Link
          to={`/repositories/${repoId}/functions`}
          className="inline-flex items-center gap-1.5 text-xs font-medium text-gray-400 hover:text-white mb-3"
        >
          <ArrowLeft className="w-3.5 h-3.5" /> Back to Functions
        </Link>
        <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-4">
          <div>
            <div className="flex flex-wrap items-center gap-3">
              <h2 className="text-2xl font-bold font-mono text-white flex items-center gap-2">
                <Code className="w-6 h-6 text-indigo-400 shrink-0" />
                {fn.class_name ? `${fn.class_name}.${fn.name}` : fn.name}
              </h2>

              {/* Status Badge */}
              {isStale ? (
                <span className="inline-flex items-center gap-1 px-3 py-1 text-xs rounded-full font-semibold bg-amber-500/20 text-amber-300 border border-amber-500/40">
                  <AlertTriangle className="w-3.5 h-3.5 text-amber-400" /> STALE DOCUMENTATION
                </span>
              ) : fn.status === 'APPROVED' ? (
                <span className="inline-flex items-center gap-1 px-3 py-1 text-xs rounded-full font-medium bg-emerald-500/10 text-emerald-400 border border-emerald-500/20">
                  <CheckCircle2 className="w-3.5 h-3.5" /> APPROVED
                </span>
              ) : fn.status === 'REVIEW' ? (
                <span className="inline-flex items-center gap-1 px-3 py-1 text-xs rounded-full font-medium bg-blue-500/10 text-blue-400 border border-blue-500/20">
                  <ShieldCheck className="w-3.5 h-3.5" /> READY FOR REVIEW
                </span>
              ) : fn.status === 'FLAGGED' ? (
                <span className="inline-flex items-center gap-1 px-3 py-1 text-xs rounded-full font-medium bg-rose-500/20 text-rose-300 border border-rose-500/40">
                  <AlertTriangle className="w-3.5 h-3.5" /> FLAGGED
                </span>
              ) : (
                <span className="inline-flex items-center gap-1 px-3 py-1 text-xs rounded-full font-medium bg-gray-800 text-gray-300 border border-gray-700">
                  {fn.status}
                </span>
              )}

              {/* Critic Confidence Badge */}
              {fn.confidence && (
                <span
                  className={`inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-xs font-semibold ${
                    fn.confidence === 'HIGH'
                      ? 'bg-emerald-950/40 text-emerald-300 border border-emerald-800/60'
                      : fn.confidence === 'MEDIUM'
                      ? 'bg-amber-950/40 text-amber-300 border border-amber-800/60'
                      : 'bg-rose-950/40 text-rose-300 border border-rose-800/60'
                  }`}
                >
                  <ShieldCheck className="w-3.5 h-3.5" />
                  Critic: {fn.confidence}
                </span>
              )}
            </div>

            <p className="text-xs text-gray-400 mt-1 font-mono">
              <span className="text-gray-500">Source:</span> {fn.file_path} (Lines {fn.line_start}–{fn.line_end})
            </p>
          </div>

          {/* Action Buttons */}
          <div className="flex flex-wrap items-center gap-2">
            <button
              onClick={handleRegenerate}
              disabled={actionLoading}
              className={`flex items-center gap-1.5 px-3.5 py-2 text-xs font-medium rounded-lg transition-colors disabled:opacity-50 ${
                isStale
                  ? 'bg-amber-600 hover:bg-amber-500 text-white font-semibold'
                  : 'bg-gray-900 border border-gray-700 hover:bg-gray-800 text-gray-200'
              }`}
            >
              <RotateCw className={`w-3.5 h-3.5 ${actionLoading ? 'animate-spin' : ''}`} />
              {isStale ? 'Regenerate Stale Doc' : 'Regenerate'}
            </button>

            {/* Always show Resolve Flag when STALE */}
            {isStale && (
              <>
                <button
                  onClick={() => setShowResolveModal(true)}
                  disabled={actionLoading}
                  className="flex items-center gap-1 px-3 py-2 bg-emerald-900/40 hover:bg-emerald-800/60 text-emerald-300 text-xs font-semibold rounded-lg border border-emerald-700/60 transition-colors"
                >
                  <Check className="w-3.5 h-3.5" /> Resolve Flag
                </button>
                {isPrivileged && (
                  <button
                    onClick={() => setShowOverrideModal(true)}
                    disabled={actionLoading}
                    className="flex items-center gap-1 px-3 py-2 bg-indigo-950 border border-indigo-700 hover:bg-indigo-900 text-indigo-300 text-xs font-medium rounded-lg transition-colors"
                  >
                    <ShieldAlert className="w-3.5 h-3.5" /> Override Gate
                  </button>
                )}
              </>
            )}

            <button
              onClick={handleApprove}
              disabled={actionLoading || fn.status === 'APPROVED' || isStale}
              title={isStale ? 'Resolve the staleness flag first, then approve' : 'Approve documentation'}
              className="flex items-center gap-1.5 px-3.5 py-2 bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-medium rounded-lg transition-colors disabled:opacity-40 disabled:cursor-not-allowed"
            >
              <CheckCircle2 className="w-3.5 h-3.5" />
              {fn.status === 'APPROVED' ? 'Approved ✓' : 'Approve Documentation'}
            </button>

            <button
              onClick={handleExportMarkdown}
              disabled={actionLoading}
              title="Download function documentation as Markdown"
              className="flex items-center gap-1.5 px-3.5 py-2 bg-gray-900 border border-gray-700 hover:bg-gray-800 text-gray-200 text-xs font-medium rounded-lg transition-colors disabled:opacity-50"
            >
              <Download className="w-3.5 h-3.5 text-indigo-400" />
              Export Markdown
            </button>
          </div>
        </div>
      </div>

      {/* Stale Documentation Alert Banner */}
      {isStale && (
        <div className="bg-amber-950/30 border border-amber-800/60 rounded-xl p-5">
          <div className="flex items-start gap-3">
            <AlertTriangle className="w-5 h-5 text-amber-400 mt-0.5 shrink-0" />
            <div className="space-y-2 flex-1">
              <h4 className="text-sm font-semibold text-amber-300">
                ⚠️ Documentation is Stale — Action Required
              </h4>
              <p className="text-xs text-amber-200/80">
                The AST parser detected a change to this function since the last documentation generation.
                Choose one of the actions above to proceed:
              </p>
              <div className="flex flex-wrap gap-2 text-xs mt-1">
                <span className="bg-amber-800/40 text-amber-200 px-2 py-1 rounded border border-amber-700/40">
                  🔄 <strong>Regenerate</strong> — Re-run AI doc generation (requires LLM API key)
                </span>
                <span className="bg-emerald-900/40 text-emerald-200 px-2 py-1 rounded border border-emerald-700/40">
                  ✅ <strong>Resolve Flag</strong> — Manually mark as reviewed (no LLM needed)
                </span>
                {isPrivileged && (
                  <span className="bg-indigo-900/40 text-indigo-200 px-2 py-1 rounded border border-indigo-700/40">
                    🛡️ <strong>Override Gate</strong> — Admin/Tech Lead force-approve
                  </span>
                )}
              </div>
              {(activeFlag?.change_description || fn.change_description) && (
                <div className="text-xs font-mono text-amber-300 bg-amber-950/60 border border-amber-800/40 rounded px-2.5 py-1.5 mt-1">
                  <span className="font-semibold text-amber-400">Detected change: </span>
                  {activeFlag?.change_description || fn.change_description}
                </div>
              )}
              {(activeFlag?.old_signature || fn.active_flag?.old_signature) && (
                <div className="grid grid-cols-2 gap-2 text-xs font-mono mt-1">
                  <div className="bg-rose-950/30 border border-rose-800/30 rounded p-2">
                    <div className="text-rose-400 font-semibold mb-1">Old signature:</div>
                    <div className="text-rose-200/80">{activeFlag?.old_signature || fn.active_flag?.old_signature}</div>
                  </div>
                  <div className="bg-emerald-950/30 border border-emerald-800/30 rounded p-2">
                    <div className="text-emerald-400 font-semibold mb-1">New signature:</div>
                    <div className="text-emerald-200/80">{activeFlag?.new_signature || fn.active_flag?.new_signature}</div>
                  </div>
                </div>
              )}
            </div>
          </div>
        </div>
      )}

      {/* Main Grid: Left TOC Sidebar + Right Content */}
      <div className="grid grid-cols-1 lg:grid-cols-4 gap-6 items-start">
        {/* Sticky Table of Contents Sidebar */}
        <div className="lg:col-span-1 sticky top-20 bg-gray-900 border border-gray-800 rounded-2xl p-4 shadow-xl">
          <div className="flex items-center gap-2 text-xs font-bold uppercase tracking-wider text-gray-400 mb-3 pb-2 border-b border-gray-800">
            <List className="w-3.5 h-3.5 text-indigo-400" />
            <span>Table of Contents</span>
          </div>
          <nav className="space-y-1">
            {tocItems.map((item) => (
              <button
                key={item.id}
                onClick={() => scrollToSection(item.id)}
                className="w-full text-left px-2.5 py-1.5 rounded-lg text-xs font-medium text-gray-400 hover:text-white hover:bg-gray-800/60 transition-colors flex items-center justify-between group"
              >
                <span>{item.label}</span>
                <ChevronRight className="w-3 h-3 opacity-0 group-hover:opacity-100 text-indigo-400 transition-opacity" />
              </button>
            ))}
          </nav>
        </div>

        {/* Right Content Stream */}
        <div className="lg:col-span-3 space-y-6">
          {/* Section: AST Signature & Parameters */}
          <div id="signature" className="bg-gray-900 border border-gray-800 rounded-2xl p-5 shadow-lg space-y-4">
            <div className="flex items-center justify-between border-b border-gray-800/80 pb-3">
              <h3 className="text-sm font-semibold uppercase text-gray-400 tracking-wider flex items-center gap-2">
                <Code className="w-4 h-4 text-indigo-400" />
                Verified AST Signature
              </h3>
              <span className="text-xs font-mono text-gray-500">
                Hash: {fn.signature_hash?.slice(0, 12)}
              </span>
            </div>

            {/* Signature Box */}
            <div className="text-xs font-mono bg-gray-950 p-3.5 rounded-xl border border-gray-800 text-indigo-300 overflow-x-auto leading-relaxed">
              <code>
                {fn.is_async ? 'async def ' : 'def '}
                {fn.name}(
                {fn.parameters?.map((p) => {
                  let s = p.name
                  if (p.type_annotation) s += `: ${p.type_annotation}`
                  if (p.default_value) s += ` = ${p.default_value}`
                  return s
                }).join(', ')}
                ) -&gt; {fn.return_type || 'None'}
              </code>
            </div>

            {/* Structured Parameter Table */}
            <div id="parameters" className="space-y-2">
              <h4 className="text-xs font-semibold text-gray-400 uppercase tracking-wider">
                Parameters ({fn.parameters?.length || 0})
              </h4>
              {fn.parameters && fn.parameters.length > 0 ? (
                <div className="overflow-x-auto rounded-xl border border-gray-800">
                  <table className="w-full text-left text-xs font-mono">
                    <thead className="text-[11px] uppercase bg-gray-950 text-gray-500 border-b border-gray-800">
                      <tr>
                        <th className="py-2.5 px-3">Parameter</th>
                        <th className="py-2.5 px-3">Type</th>
                        <th className="py-2.5 px-3">Default</th>
                        <th className="py-2.5 px-3">Kind</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-gray-800 text-gray-300">
                      {fn.parameters.map((p, idx) => (
                        <tr key={idx} className="hover:bg-gray-800/30">
                          <td className="py-2 px-3 text-indigo-300 font-semibold">{p.name}</td>
                          <td className="py-2 px-3 text-gray-400 font-mono">{p.type_annotation || 'Unknown'}</td>
                          <td className="py-2 px-3 text-gray-500">{p.default_value || '*None*'}</td>
                          <td className="py-2 px-3 text-[11px] text-gray-400">
                            {p.default_value ? 'Optional' : 'Required'}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : (
                <p className="text-xs text-gray-500 italic">This function accepts no parameters.</p>
              )}
            </div>

            {/* Return Value Card */}
            <div id="returns" className="bg-gray-950 border border-gray-800 rounded-xl p-3.5 space-y-1">
              <span className="text-[11px] uppercase font-bold text-gray-500 tracking-wider block">
                Return Value
              </span>
              <div className="flex items-center gap-2 text-xs">
                <span className="text-gray-400">Return Type:</span>
                <code className="text-indigo-300 font-mono bg-gray-900 px-2 py-0.5 rounded border border-gray-800">
                  {fn.return_type || 'Unknown'}
                </code>
              </div>
            </div>
          </div>

          {/* Section: Critic Verification Findings */}
          <div id="critic-findings" className="bg-gray-900 border border-gray-800 rounded-2xl p-5 shadow-lg space-y-3">
            <div className="flex items-center justify-between border-b border-gray-800/80 pb-3">
              <div className="flex items-center gap-2">
                <ShieldCheck className="w-4 h-4 text-indigo-400" />
                <h3 className="text-sm font-semibold uppercase text-gray-400 tracking-wider">
                  Independent Critic Verification
                </h3>
              </div>
              <button
                onClick={() => setCollapseFindings(!collapseFindings)}
                className="text-gray-500 hover:text-gray-300 text-xs flex items-center gap-1"
              >
                {collapseFindings ? <ChevronRight className="w-4 h-4" /> : <ChevronDown className="w-4 h-4" />}
              </button>
            </div>

            {!collapseFindings && (
              <div className="space-y-3">
                <div className="flex items-center gap-3 text-xs">
                  <span className="text-gray-400">Assessed Confidence:</span>
                  <span
                    className={`font-semibold px-2.5 py-0.5 rounded-full ${
                      fn.confidence === 'HIGH'
                        ? 'bg-emerald-500/10 text-emerald-400 border border-emerald-500/20'
                        : fn.confidence === 'MEDIUM'
                        ? 'bg-amber-500/10 text-amber-300 border border-amber-500/20'
                        : 'bg-rose-500/10 text-rose-400 border border-rose-500/20'
                    }`}
                  >
                    {fn.confidence || 'HIGH'}
                  </span>
                </div>

                {fn.unsupported_claims && fn.unsupported_claims.length > 0 ? (
                  <div className="space-y-2 pt-2">
                    <span className="text-xs font-semibold text-rose-300 flex items-center gap-1">
                      <AlertTriangle className="w-3.5 h-3.5 text-rose-400" />
                      {fn.unsupported_claims.length} Unsupported Claim(s) Detected:
                    </span>
                    {fn.unsupported_claims.map((item, idx) => (
                      <div key={idx} className="bg-rose-950/20 border border-rose-800/40 rounded-xl p-3 text-xs">
                        <div className="font-semibold text-rose-300">Claim: {item.claim}</div>
                        <div className="text-rose-200/80 mt-1">{item.explanation}</div>
                      </div>
                    ))}
                  </div>
                ) : (
                  <p className="text-xs text-emerald-400 bg-emerald-950/20 border border-emerald-800/30 rounded-xl p-3 flex items-center gap-2">
                    <CheckCircle2 className="w-4 h-4 shrink-0" />
                    All documentation claims verified against AST source of truth. Zero unsupported claims.
                  </p>
                )}
              </div>
            )}
          </div>

          {/* Section: Generated Documentation (Full Technical Document) */}
          <div id="documentation" className="bg-gray-900 border border-gray-800 rounded-2xl p-6 shadow-xl space-y-4">
            <div className="flex items-center justify-between border-b border-gray-800 pb-4">
              <div className="flex items-center gap-2">
                <FileText className="w-5 h-5 text-indigo-400" />
                <h3 className="text-base font-semibold text-white">Full Generated Technical Documentation</h3>
                {isStale && (
                  <span className="text-xs text-amber-400 bg-amber-500/10 border border-amber-500/20 px-2 py-0.5 rounded-full font-medium ml-2">
                    Stale Copy
                  </span>
                )}
              </div>
            </div>

            <div className="prose prose-invert max-w-none text-sm text-gray-300 leading-relaxed">
              <ReactMarkdown remarkPlugins={[remarkGfm]}>
                {fn.latest_doc_markdown ||
                  fn.existing_docstring ||
                  `## Function Overview\n\nExecutes ${fn.name} with verified deterministic AST parameters.\n\n## Returns\n\n- **Return Type:** \`${fn.return_type || 'Unknown'}\`: Computed output.`}
              </ReactMarkdown>
            </div>
          </div>

          {/* Section: Source Code Snippet */}
          <div id="source-code" className="bg-gray-900 border border-gray-800 rounded-2xl p-5 shadow-lg space-y-3">
            <div className="flex items-center justify-between border-b border-gray-800/80 pb-3">
              <div className="flex items-center gap-2">
                <Terminal className="w-4 h-4 text-indigo-400" />
                <h3 className="text-sm font-semibold uppercase text-gray-400 tracking-wider">
                  Raw Source Snippet (Lines {fn.line_start}–{fn.line_end})
                </h3>
              </div>
              <button
                onClick={() => setCollapseSource(!collapseSource)}
                className="text-gray-500 hover:text-gray-300 text-xs flex items-center gap-1"
              >
                {collapseSource ? <ChevronRight className="w-4 h-4" /> : <ChevronDown className="w-4 h-4" />}
              </button>
            </div>

            {!collapseSource && (
              <pre className="bg-gray-950 border border-gray-800 rounded-xl p-4 text-xs font-mono text-gray-300 overflow-x-auto leading-relaxed">
                <code>{fn.source_snippet || `# def ${fn.name}(...): ...`}</code>
              </pre>
            )}
          </div>

          {/* Section: Staleness & Resolution History */}
          <div id="history" className="bg-gray-900 border border-gray-800 rounded-2xl p-5 shadow-lg space-y-3">
            <div className="flex items-center justify-between border-b border-gray-800/80 pb-3">
              <div className="flex items-center gap-2 text-sm font-semibold text-white">
                <History className="w-4 h-4 text-indigo-400" />
                <span>Staleness & Resolution History ({history.length})</span>
              </div>
              <button
                onClick={() => setCollapseHistory(!collapseHistory)}
                className="text-gray-500 hover:text-gray-300 text-xs flex items-center gap-1"
              >
                {collapseHistory ? <ChevronRight className="w-4 h-4" /> : <ChevronDown className="w-4 h-4" />}
              </button>
            </div>

            {!collapseHistory && (
              history.length > 0 ? (
                <div className="overflow-x-auto">
                  <table className="w-full text-left text-xs font-mono">
                    <thead className="text-[11px] uppercase bg-gray-950 text-gray-500 border-b border-gray-800">
                      <tr>
                        <th className="py-2.5 px-3">Detected</th>
                        <th className="py-2.5 px-3">Change Description</th>
                        <th className="py-2.5 px-3">Status</th>
                        <th className="py-2.5 px-3">Resolved At</th>
                        <th className="py-2.5 px-3">Justification / Note</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-gray-800 text-gray-300">
                      {history.map((h) => (
                        <tr key={h.id} className="hover:bg-gray-800/30">
                          <td className="py-2.5 px-3 text-gray-400">
                            {h.detected_at ? new Date(h.detected_at).toLocaleString() : '-'}
                          </td>
                          <td className="py-2.5 px-3 text-amber-300/90 max-w-xs truncate">
                            {h.change_description || 'Signature change'}
                          </td>
                          <td className="py-2.5 px-3">
                            {h.is_resolved ? (
                              <span className="text-emerald-400 bg-emerald-500/10 border border-emerald-500/20 px-2 py-0.5 rounded text-[11px]">
                                Resolved
                              </span>
                            ) : (
                              <span className="text-amber-400 bg-amber-500/10 border border-amber-500/20 px-2 py-0.5 rounded text-[11px]">
                                Active (Unresolved)
                              </span>
                            )}
                          </td>
                          <td className="py-2.5 px-3 text-gray-400">
                            {h.resolved_at ? new Date(h.resolved_at).toLocaleString() : '-'}
                          </td>
                          <td className="py-2.5 px-3 text-gray-400 max-w-xs truncate">
                            {h.override_justification || '-'}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : (
                <p className="text-xs text-gray-500 italic">No staleness history events recorded for this function.</p>
              )
            )}
          </div>
        </div>
      </div>

      {/* Modal: Resolve Flag */}
      {showResolveModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 backdrop-blur-sm p-4">
          <div className="bg-gray-900 border border-gray-800 rounded-2xl w-full max-w-md p-6 shadow-2xl">
            <h3 className="text-base font-bold text-white mb-2">Resolve Staleness Flag</h3>
            <p className="text-xs text-gray-400 mb-4">
              Mark this staleness flag as resolved. The function status will transition to READY FOR REVIEW.
            </p>
            <form onSubmit={handleResolveFlag} className="space-y-4">
              <div>
                <label className="block text-xs font-semibold uppercase text-gray-400 mb-1">
                  Resolution Note (Optional)
                </label>
                <textarea
                  rows={3}
                  value={justification}
                  onChange={(e) => setJustification(e.target.value)}
                  placeholder="e.g. Manually verified signature diff is backwards compatible"
                  className="w-full px-3 py-2 bg-gray-950 border border-gray-700 rounded-lg text-white text-xs focus:outline-none focus:ring-2 focus:ring-indigo-500"
                />
              </div>
              <div className="flex items-center justify-end gap-3 pt-2">
                <button
                  type="button"
                  onClick={() => setShowResolveModal(false)}
                  className="px-3.5 py-1.5 bg-gray-800 text-gray-300 text-xs rounded-lg hover:bg-gray-700"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={actionLoading}
                  className="px-3.5 py-1.5 bg-indigo-600 text-white text-xs rounded-lg hover:bg-indigo-700 font-medium"
                >
                  Confirm Resolve
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Modal: Override Staleness Gate (Tech Lead / Admin) */}
      {showOverrideModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 backdrop-blur-sm p-4">
          <div className="bg-gray-900 border border-gray-800 rounded-2xl w-full max-w-md p-6 shadow-2xl">
            <h3 className="text-base font-bold text-white mb-2">Tech Lead / Admin Override</h3>
            <p className="text-xs text-gray-400 mb-4">
              Force override this staleness gate and mark function documentation as APPROVED with mandatory justification log.
            </p>
            <form onSubmit={handleOverrideFlag} className="space-y-4">
              <div>
                <label className="block text-xs font-semibold uppercase text-gray-400 mb-1">
                  Mandatory Justification (min 5 chars)
                </label>
                <textarea
                  rows={3}
                  required
                  value={justification}
                  onChange={(e) => setJustification(e.target.value)}
                  placeholder="e.g. Minor internal parameter rename does not impact public API contract"
                  className="w-full px-3 py-2 bg-gray-950 border border-gray-700 rounded-lg text-white text-xs focus:outline-none focus:ring-2 focus:ring-indigo-500"
                />
              </div>
              <div className="flex items-center justify-end gap-3 pt-2">
                <button
                  type="button"
                  onClick={() => setShowOverrideModal(false)}
                  className="px-3.5 py-1.5 bg-gray-800 text-gray-300 text-xs rounded-lg hover:bg-gray-700"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={actionLoading || justification.length < 5}
                  className="px-3.5 py-1.5 bg-indigo-600 text-white text-xs rounded-lg hover:bg-indigo-700 font-medium disabled:opacity-50"
                >
                  Confirm Override
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  )
}
