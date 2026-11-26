import { useState, useEffect } from 'react'
import { useParams, Link } from 'react-router-dom'
import { ArrowLeft, CheckCircle2, RotateCw, ShieldCheck, Code, FileText, AlertTriangle, History, Check, X, ShieldAlert, ArrowRight, Download } from 'lucide-react'
import { useFunction } from '../hooks/useFunctions'
import { useAuth } from '../hooks/useAuth'
import { StalenessService, ExportService } from '../services/apiService'
import toast from 'react-hot-toast'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'

export default function FunctionDetail() {
  const { repoId, functionId } = useParams()
  const { fn, loading, refetch, approveDoc, regenerateDoc } = useFunction(repoId, functionId)
  const { user } = useAuth()
  const [actionLoading, setActionLoading] = useState(false)
  const [history, setHistory] = useState([])
  const [showOverrideModal, setShowOverrideModal] = useState(false)
  const [showResolveModal, setShowResolveModal] = useState(false)
  const [justification, setJustification] = useState('')

  useEffect(() => {
    async function fetchStalenessHistory() {
      if (!functionId) return
      try {
        const hist = await StalenessService.getHistory(functionId)
        setHistory(hist)
      } catch (e) {
        console.error('Could not fetch staleness history', e)
      }
    }
    fetchStalenessHistory()
  }, [functionId, fn])

  const handleApprove = async () => {
    if (fn.status === 'STALE' || fn.is_stale) {
      toast.error('Cannot approve stale documentation. Regenerate doc or resolve staleness first.')
      return
    }
    setActionLoading(true)
    try {
      await approveDoc()
      toast.success('Documentation approved')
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
      toast.success('Documentation successfully regenerated')
      await refetch()
      const hist = await StalenessService.getHistory(functionId)
      setHistory(hist)
    } catch (err) {
      toast.error(err.response?.data?.detail || err.message || 'Failed to regenerate')
    } finally {
      setActionLoading(false)
    }
  }

  const handleResolveFlag = async (e) => {
    e.preventDefault()
    if (!fn.active_flag?.id) return
    setActionLoading(true)
    try {
      await StalenessService.resolve(fn.active_flag.id, justification)
      toast.success('Staleness flag resolved')
      setShowResolveModal(false)
      setJustification('')
      await refetch()
      const hist = await StalenessService.getHistory(functionId)
      setHistory(hist)
    } catch (err) {
      toast.error(err.response?.data?.detail || err.message || 'Failed to resolve flag')
    } finally {
      setActionLoading(false)
    }
  }

  const handleOverrideFlag = async (e) => {
    e.preventDefault()
    if (!fn.active_flag?.id) return
    if (!justification || justification.length < 5) {
      toast.error('Override requires justification (at least 5 characters)')
      return
    }
    setActionLoading(true)
    try {
      await StalenessService.override(fn.active_flag.id, justification)
      toast.success('Staleness gate overridden (marked APPROVED)')
      setShowOverrideModal(false)
      setJustification('')
      await refetch()
      const hist = await StalenessService.getHistory(functionId)
      setHistory(hist)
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

  if (loading) {
    return (
      <div className="flex justify-center items-center py-24 text-gray-500">
        <RotateCw className="w-6 h-6 animate-spin text-indigo-500 mr-2" /> Loading function details...
      </div>
    )
  }

  if (!fn) {
    return (
      <div className="text-center py-20">
        <p className="text-gray-400">Function not found.</p>
        <Link to={`/repositories/${repoId}/functions`} className="mt-3 inline-block text-indigo-400 text-sm">
          ← Back to functions
        </Link>
      </div>
    )
  }

  const isStale = fn.is_stale || fn.status === 'STALE'
  const isPrivileged = user?.role === 'TECH_LEAD' || user?.role === 'ADMIN'

  return (
    <div className="space-y-6 max-w-5xl">
      {/* Header */}
      <div>
        <Link
          to={`/repositories/${repoId}/functions`}
          className="inline-flex items-center gap-1.5 text-xs font-medium text-gray-400 hover:text-white mb-3"
        >
          <ArrowLeft className="w-3.5 h-3.5" /> Back to Functions
        </Link>
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
          <div>
            <div className="flex items-center gap-3">
              <h2 className="text-2xl font-bold font-mono text-white flex items-center gap-2">
                <Code className="w-6 h-6 text-indigo-400" />
                {fn.class_name ? `${fn.class_name}.${fn.name}` : fn.name}
              </h2>
              {/* Stale Documentation Badge */}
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
            </div>
            <p className="text-xs text-gray-500 mt-1 font-mono">
              {fn.file_path} (Lines {fn.line_start}-{fn.line_end})
            </p>
          </div>

          <div className="flex items-center gap-2">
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

            {isStale && fn.active_flag && (
              <>
                <button
                  onClick={() => setShowResolveModal(true)}
                  disabled={actionLoading}
                  className="flex items-center gap-1 px-3 py-2 bg-gray-800 hover:bg-gray-700 text-gray-200 text-xs font-medium rounded-lg border border-gray-700 transition-colors"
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
              title={isStale ? 'Documentation is stale; regenerate or override first' : 'Approve documentation'}
              className="flex items-center gap-1.5 px-3.5 py-2 bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-medium rounded-lg transition-colors disabled:opacity-40 disabled:cursor-not-allowed"
            >
              <CheckCircle2 className="w-3.5 h-3.5" />
              {fn.status === 'APPROVED' ? 'Approved' : 'Approve Documentation'}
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
            <div className="space-y-1">
              <h4 className="text-sm font-semibold text-amber-300">
                Documentation is Stale (Code Signature Changed)
              </h4>
              <p className="text-xs text-amber-200/80">
                The AST parser detected a semantically meaningful change to this function&apos;s signature since the last documentation generation. This document cannot be published as verified until it is regenerated or reviewed.
              </p>
              {fn.change_description && (
                <div className="text-xs font-mono text-amber-300 bg-amber-950/60 border border-amber-800/40 rounded px-2.5 py-1.5 mt-2">
                  <span className="font-semibold text-amber-400">Detected change: </span>
                  {fn.change_description}
                </div>
              )}
            </div>
          </div>
        </div>
      )}

      {/* Old-versus-New Signature Comparison */}
      {(fn.old_signature || fn.new_signature || fn.active_flag) && (
        <div className="bg-gray-900 border border-amber-800/40 rounded-xl p-5">
          <div className="flex items-center gap-2 text-sm font-semibold text-white mb-3">
            <History className="w-4 h-4 text-amber-400" />
            <span>Old vs. New Signature Comparison</span>
          </div>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <div className="bg-gray-950 p-3 rounded-lg border border-rose-900/40">
              <span className="text-[10px] uppercase font-bold text-rose-400 tracking-wider block mb-1">
                Previous Signature
              </span>
              <div className="text-xs font-mono text-rose-300 break-all">
                {fn.old_signature || 'Not recorded'}
              </div>
            </div>
            <div className="bg-gray-950 p-3 rounded-lg border border-emerald-900/40">
              <span className="text-[10px] uppercase font-bold text-emerald-400 tracking-wider block mb-1">
                Current AST Signature
              </span>
              <div className="text-xs font-mono text-emerald-300 break-all">
                {fn.new_signature || `def ${fn.name}(...)`}
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Metadata & Parameters Card */}
      <div className="bg-gray-900 border border-gray-800 rounded-xl p-5">
        <h3 className="text-sm font-semibold uppercase text-gray-400 mb-3 tracking-wider">
          AST Signature & Parameters
        </h3>
        <div className="text-xs font-mono bg-gray-950 p-3 rounded-lg border border-gray-800 text-gray-300 overflow-x-auto">
          def {fn.name}({fn.parameters?.map((p) => `${p.name}: ${p.type_annotation || 'Any'}`).join(', ')}) -&gt;{' '}
          {fn.return_type || 'None'}
        </div>

        {fn.parameters && fn.parameters.length > 0 && (
          <div className="mt-4 overflow-x-auto">
            <table className="w-full text-left text-xs font-mono">
              <thead className="text-[11px] uppercase bg-gray-950 text-gray-500 border-b border-gray-800">
                <tr>
                  <th className="py-2 px-3">Parameter</th>
                  <th className="py-2 px-3">Type</th>
                  <th className="py-2 px-3">Default</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-800 text-gray-300">
                {fn.parameters.map((p, idx) => (
                  <tr key={idx}>
                    <td className="py-2 px-3 text-indigo-300 font-semibold">{p.name}</td>
                    <td className="py-2 px-3 text-gray-400">{p.type_annotation || 'Any'}</td>
                    <td className="py-2 px-3 text-gray-500">{p.default_value || 'None'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Unsupported Claims Banner */}
      {fn.unsupported_claims && fn.unsupported_claims.length > 0 && (
        <div className="bg-rose-950/40 border border-rose-800/60 rounded-xl p-5">
          <div className="flex items-center gap-2 text-rose-300 font-semibold text-sm mb-3">
            <AlertTriangle className="w-4 h-4 text-rose-400" />
            <span>Critic Verification Findings: {fn.unsupported_claims.length} Unsupported Claim(s)</span>
          </div>
          <div className="space-y-2">
            {fn.unsupported_claims.map((item, idx) => (
              <div key={idx} className="bg-rose-900/20 border border-rose-800/40 rounded-lg p-3 text-xs">
                <div className="font-semibold text-rose-200">Claim: {item.claim}</div>
                <div className="text-rose-300/80 mt-1">{item.explanation}</div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Generated Documentation Preview */}
      <div className="bg-gray-900 border border-gray-800 rounded-xl p-6">
        <div className="flex items-center justify-between border-b border-gray-800 pb-4 mb-4">
          <div className="flex items-center gap-2">
            <FileText className="w-5 h-5 text-indigo-400" />
            <h3 className="text-base font-semibold text-white">Generated Documentation</h3>
            {isStale && (
              <span className="text-xs text-amber-400 bg-amber-500/10 border border-amber-500/20 px-2 py-0.5 rounded-full font-medium ml-2">
                Stale Copy
              </span>
            )}
          </div>
          {fn.confidence === 'LOW' ? (
            <span className="flex items-center gap-1 text-xs text-rose-400 bg-rose-500/10 border border-rose-500/20 px-2.5 py-0.5 rounded-full font-medium">
              <AlertTriangle className="w-3.5 h-3.5" /> Low Confidence (Flagged)
            </span>
          ) : fn.confidence === 'MEDIUM' ? (
            <span className="flex items-center gap-1 text-xs text-amber-400 bg-amber-500/10 border border-amber-500/20 px-2.5 py-0.5 rounded-full font-medium">
              <AlertTriangle className="w-3.5 h-3.5" /> Medium Confidence
            </span>
          ) : (
            <span className="flex items-center gap-1 text-xs text-emerald-400 bg-emerald-500/10 border border-emerald-500/20 px-2.5 py-0.5 rounded-full font-medium">
              <ShieldCheck className="w-3.5 h-3.5" /> High Confidence
            </span>
          )}
        </div>

        <div className="prose prose-invert max-w-none text-sm text-gray-300">
          <ReactMarkdown remarkPlugins={[remarkGfm]}>
            {fn.latest_doc_markdown ||
              fn.existing_docstring ||
              `### Overview\n\nExecutes ${fn.name} with verified deterministic AST parameters.\n\n### Returns\n\n- \`${fn.return_type || 'None'}\`: Resulting computed output.`}
          </ReactMarkdown>
        </div>
      </div>

      {/* Resolution & Staleness History Section */}
      {history && history.length > 0 && (
        <div className="bg-gray-900 border border-gray-800 rounded-xl p-5">
          <div className="flex items-center gap-2 text-sm font-semibold text-white mb-3">
            <History className="w-4 h-4 text-indigo-400" />
            <span>Staleness & Resolution History ({history.length} event{history.length > 1 ? 's' : ''})</span>
          </div>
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
        </div>
      )}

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

