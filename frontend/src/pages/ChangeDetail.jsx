import { useState, useEffect, useCallback } from 'react'
import { useParams, Link } from 'react-router-dom'
import {
  GitCommit,
  GitPullRequest,
  ArrowLeft,
  ExternalLink,
  ShieldCheck,
  AlertTriangle,
  CheckCircle,
  FileCode,
  Edit3,
  ChevronDown,
  ChevronUp,
} from 'lucide-react'
import toast from 'react-hot-toast'
import { ChangeService, TeamService } from '../services/apiService'

export default function ChangeDetail() {
  const { changeId } = useParams()
  const [loading, setLoading] = useState(true)
  const [change, setChange] = useState(null)
  const [teams, setTeams] = useState([])
  const [expandedFile, setExpandedFile] = useState(null)
  const [expandedFunc, setExpandedFunc] = useState(null)
  
  // Override Modal
  const [showOverrideModal, setShowOverrideModal] = useState(false)
  const [targetAttrId, setTargetAttrId] = useState(null)
  const [overrideTeamId, setOverrideTeamId] = useState('')
  const [overrideTeamName, setOverrideTeamName] = useState('')
  const [overrideReason, setOverrideReason] = useState('')
  const [submittingOverride, setSubmittingOverride] = useState(false)
  const [auditLogs, setAuditLogs] = useState([])

  const loadChange = useCallback(async () => {
    setLoading(true)
    try {
      const [changeData, teamsData] = await Promise.all([
        ChangeService.get(changeId),
        TeamService.list().catch(() => []),
      ])
      setChange(changeData)
      setTeams(teamsData || [])
      if (changeData.changed_files && changeData.changed_files.length > 0) {
        setExpandedFile(changeData.changed_files[0].id)
        if (changeData.changed_files[0].function_changes?.length > 0) {
          setExpandedFunc(changeData.changed_files[0].function_changes[0].id)
        }
      }
    } catch (err) {
      console.error('Failed to load change detail', err)
      toast.error('Could not load change details')
    } finally {
      setLoading(false)
    }
  }, [changeId])

  useEffect(() => {
    if (changeId) {
      loadChange()
    }
  }, [changeId, loadChange])

  const openOverrideModal = async (attr) => {
    setTargetAttrId(attr.id)
    setOverrideTeamId(attr.primary_team_id || '')
    setOverrideTeamName(attr.team_name || '')
    setOverrideReason('')
    setShowOverrideModal(true)

    try {
      const logs = await ChangeService.getAuditTrail(attr.id)
      setAuditLogs(logs || [])
    } catch (err) {
      setAuditLogs([])
    }
  }

  const handleOverrideSubmit = async (e) => {
    e.preventDefault()
    if (!overrideReason.trim()) {
      toast.error('Audit justification reason is required')
      return
    }

    setSubmittingOverride(true)
    try {
      await ChangeService.overrideAttribution({
        attribution_id: targetAttrId,
        new_team_id: overrideTeamId || null,
        new_team_name: overrideTeamName.trim() || 'Team not identified',
        reason: overrideReason.trim(),
      })
      toast.success('Team attribution updated with audit record')
      setShowOverrideModal(false)
      loadChange()
    } catch (err) {
      toast.error(err?.response?.data?.detail || 'Failed to override attribution')
    } finally {
      setSubmittingOverride(false)
    }
  }

  if (loading) {
    return (
      <div className="flex items-center justify-center min-h-[60vh]">
        <p className="text-gray-400 text-sm">Loading change event details...</p>
      </div>
    )
  }

  if (!change) {
    return (
      <div className="text-center py-12">
        <h3 className="text-white text-base font-medium">Change event not found</h3>
        <Link to="/team-activity" className="text-indigo-400 hover:text-indigo-300 text-xs mt-2 inline-block">
          &larr; Back to Team Activity
        </Link>
      </div>
    )
  }

  // Derive primary attribution
  const primaryAttr = (change.attributions && change.attributions[0]) || {
    team_name: change.primary_team_name || 'Team not identified',
    ownership_source: 'UNIDENTIFIED',
    attribution_confidence: 'UNIDENTIFIED',
  }

  const githubCommitUrl = change.commit_sha
    ? `https://github.com/${change.repository_name}/commit/${change.commit_sha}`
    : null

  const githubPrUrl = change.pull_request_number
    ? `https://github.com/${change.repository_name}/pull/${change.pull_request_number}`
    : null

  return (
    <div className="space-y-6">
      {/* Back button */}
      <div>
        <Link
          to="/team-activity"
          className="inline-flex items-center gap-1.5 text-xs text-gray-400 hover:text-white transition-colors"
        >
          <ArrowLeft className="w-3.5 h-3.5" /> Back to Team Activity
        </Link>
      </div>

      {/* Header & Change Information Banner */}
      <div className="bg-gray-900 border border-gray-800 rounded-xl p-6 space-y-4">
        <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-4">
          <div>
            <div className="flex items-center gap-2 mb-2">
              <span className="px-2.5 py-0.5 rounded text-xs font-semibold bg-indigo-900/40 text-indigo-400 border border-indigo-800/40">
                {change.event_type}
              </span>
              <span className={`px-2.5 py-0.5 rounded text-xs font-semibold ${
                primaryAttr.team_name === 'Team not identified'
                  ? 'bg-amber-900/30 text-amber-300 border border-amber-800/40'
                  : 'bg-purple-900/40 text-purple-300 border border-purple-800/40'
              }`}>
                {primaryAttr.team_name}
              </span>
              <span className="px-2 py-0.5 rounded text-[11px] bg-gray-800 text-gray-400">
                Source: {primaryAttr.ownership_source}
              </span>
            </div>
            <h1 className="text-xl font-bold text-white">
              {change.pull_request_title || change.summary || `Commit ${change.commit_sha ? change.commit_sha.substring(0, 8) : ''}`}
            </h1>
            {change.pull_request_description && (
              <p className="text-xs text-gray-400 mt-2 line-clamp-2 max-w-3xl">
                {change.pull_request_description}
              </p>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {primaryAttr.id && (
              <button
                onClick={() => openOverrideModal(primaryAttr)}
                className="flex items-center gap-1.5 px-3 py-1.5 bg-gray-800 hover:bg-gray-700 border border-gray-700 text-xs font-medium text-gray-300 rounded-lg transition-colors"
              >
                <Edit3 className="w-3.5 h-3.5 text-indigo-400" />
                Override Attribution
              </button>
            )}
            {githubCommitUrl && (
              <a
                href={githubCommitUrl}
                target="_blank"
                rel="noreferrer"
                className="flex items-center gap-1.5 px-3 py-1.5 bg-gray-800 hover:bg-gray-700 border border-gray-700 text-xs font-medium text-gray-300 rounded-lg transition-colors"
              >
                <GitCommit className="w-3.5 h-3.5 text-blue-400" /> Commit <ExternalLink className="w-3 h-3 ml-0.5" />
              </a>
            )}
            {githubPrUrl && (
              <a
                href={githubPrUrl}
                target="_blank"
                rel="noreferrer"
                className="flex items-center gap-1.5 px-3 py-1.5 bg-gray-800 hover:bg-gray-700 border border-gray-700 text-xs font-medium text-gray-300 rounded-lg transition-colors"
              >
                <GitPullRequest className="w-3.5 h-3.5 text-green-400" /> PR #{change.pull_request_number} <ExternalLink className="w-3 h-3 ml-0.5" />
              </a>
            )}
          </div>
        </div>

        {/* Detailed Metadata Grid */}
        <div className="grid grid-cols-2 md:grid-cols-4 gap-4 pt-4 border-t border-gray-800/80 text-xs">
          <div>
            <span className="text-gray-500 block">Developer / Author</span>
            <span className="text-white font-medium mt-0.5 block">{change.developer_name || change.github_username}</span>
            {change.commit_author_email && (
              <span className="text-gray-500 text-[11px] block">{change.commit_author_email}</span>
            )}
          </div>
          <div>
            <span className="text-gray-500 block">Repository</span>
            <span className="text-white font-medium mt-0.5 block">{change.repository_name}</span>
            <span className="text-gray-500 text-[11px] block">Org: {change.github_org || 'N/A'}</span>
          </div>
          <div>
            <span className="text-gray-500 block">Timestamp</span>
            <span className="text-white font-medium mt-0.5 block">
              {change.commit_timestamp ? new Date(change.commit_timestamp).toLocaleString() : 'N/A'}
            </span>
            {change.merge_timestamp && (
              <span className="text-emerald-400 text-[11px] block">
                Merged: {new Date(change.merge_timestamp).toLocaleDateString()}
              </span>
            )}
          </div>
          <div>
            <span className="text-gray-500 block">Attribution Confidence</span>
            <span className={`inline-block mt-0.5 px-2 py-0.5 rounded text-[11px] font-semibold ${
              primaryAttr.attribution_confidence === 'HIGH' ? 'bg-emerald-900/40 text-emerald-300' :
              primaryAttr.attribution_confidence === 'LOW' ? 'bg-red-900/40 text-red-300' :
              'bg-amber-900/40 text-amber-300'
            }`}>
              {primaryAttr.attribution_confidence} Confidence
            </span>
          </div>
        </div>
      </div>

      {/* Code Changes & Affected Functions Section */}
      <div className="space-y-4">
        <h2 className="text-lg font-bold text-white flex items-center gap-2">
          <FileCode className="w-5 h-5 text-indigo-400" />
          Code Changes & AST Structural Analysis ({change.changed_files?.length || 0} Files)
        </h2>

        {(change.changed_files || []).map((file) => {
          const isFileOpen = expandedFile === file.id
          return (
            <div key={file.id} className="bg-gray-900 border border-gray-800 rounded-xl overflow-hidden">
              {/* File Header */}
              <div
                onClick={() => setExpandedFile(isFileOpen ? null : file.id)}
                className="flex items-center justify-between px-4 py-3 bg-gray-850 cursor-pointer hover:bg-gray-800/80 transition-colors"
              >
                <div className="flex items-center gap-2.5">
                  <span className={`px-2 py-0.5 rounded text-[10px] font-semibold ${
                    file.change_type === 'ADDED' ? 'bg-emerald-900/40 text-emerald-400' :
                    file.change_type === 'DELETED' ? 'bg-red-900/40 text-red-400' :
                    'bg-blue-900/40 text-blue-400'
                  }`}>
                    {file.change_type}
                  </span>
                  <span className="font-mono text-xs font-semibold text-white">{file.file_path}</span>
                  {file.is_formatting_only && (
                    <span className="px-1.5 py-0.5 rounded bg-gray-800 text-gray-400 text-[10px]">
                      Formatting only
                    </span>
                  )}
                </div>

                <div className="flex items-center gap-4 text-xs">
                  <span className="text-emerald-400">+{file.lines_added}</span>
                  <span className="text-red-400">-{file.lines_deleted}</span>
                  <span className="text-indigo-400 font-medium">
                    {file.function_changes?.length || 0} functions affected
                  </span>
                  {isFileOpen ? <ChevronUp className="w-4 h-4 text-gray-400" /> : <ChevronDown className="w-4 h-4 text-gray-400" />}
                </div>
              </div>

              {/* File Expanded Content */}
              {isFileOpen && (
                <div className="p-4 space-y-4">
                  {/* Functions in this file */}
                  {file.function_changes && file.function_changes.length > 0 && (
                    <div className="space-y-3">
                      <h4 className="text-xs font-semibold text-gray-400 uppercase tracking-wider">
                        Affected Python Functions:
                      </h4>

                      {file.function_changes.map((fn) => {
                        const isFuncOpen = expandedFunc === fn.id
                        return (
                          <div key={fn.id} className="border border-gray-800 rounded-lg bg-gray-950 p-3 space-y-3">
                            <div
                              onClick={() => setExpandedFunc(isFuncOpen ? null : fn.id)}
                              className="flex items-center justify-between cursor-pointer"
                            >
                              <div className="flex items-center gap-2">
                                <span className="font-mono text-xs font-bold text-indigo-400">{fn.function_name}</span>
                                <span className="px-1.5 py-0.5 bg-gray-800 rounded text-[10px] text-gray-300">
                                  {fn.change_type}
                                </span>
                                {fn.documentation_became_stale && (
                                  <span className="px-1.5 py-0.5 bg-amber-900/40 text-amber-300 rounded text-[10px] flex items-center gap-1">
                                    <AlertTriangle className="w-2.5 h-2.5" /> Stale Doc
                                  </span>
                                )}
                                {fn.documentation_regenerated && (
                                  <span className="px-1.5 py-0.5 bg-emerald-900/40 text-emerald-300 rounded text-[10px] flex items-center gap-1">
                                    <CheckCircle className="w-2.5 h-2.5" /> Regenerated
                                  </span>
                                )}
                              </div>
                              <div className="flex items-center gap-2 text-xs text-gray-400">
                                <span>Lines: {fn.new_line_start ?? fn.previous_line_start} - {fn.new_line_end ?? fn.previous_line_end}</span>
                                {isFuncOpen ? <ChevronUp className="w-3.5 h-3.5" /> : <ChevronDown className="w-3.5 h-3.5" />}
                              </div>
                            </div>

                            {/* Function Detailed Comparison */}
                            {isFuncOpen && (
                              <div className="space-y-3 pt-2 border-t border-gray-800/80 text-xs">
                                {fn.change_summary && (
                                  <div className="bg-indigo-950/30 border border-indigo-900/40 rounded-lg p-2.5 text-indigo-300">
                                    <strong>Summary:</strong> {fn.change_summary}
                                  </div>
                                )}

                                {/* Signature comparison */}
                                <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                                  <div className="bg-gray-900 p-2.5 rounded border border-gray-800">
                                    <span className="text-gray-400 text-[11px] block mb-1">Previous Signature:</span>
                                    <code className="text-amber-300 font-mono text-[11px] block overflow-x-auto">
                                      {fn.previous_signature || 'None (New function)'}
                                    </code>
                                  </div>
                                  <div className="bg-gray-900 p-2.5 rounded border border-gray-800">
                                    <span className="text-gray-400 text-[11px] block mb-1">New Signature:</span>
                                    <code className="text-emerald-300 font-mono text-[11px] block overflow-x-auto">
                                      {fn.new_signature || 'None (Deleted function)'}
                                    </code>
                                  </div>
                                </div>

                                {/* Changed parameters list */}
                                {fn.changed_parameters && fn.changed_parameters.length > 0 && (
                                  <div>
                                    <span className="text-gray-400 text-[11px] block mb-1">Parameter Changes:</span>
                                    <div className="bg-gray-900 p-2 rounded border border-gray-800 space-y-1">
                                      {fn.changed_parameters.map((p, pidx) => (
                                        <div key={pidx} className="font-mono text-[11px] text-gray-300">
                                          &bull; {JSON.stringify(p)}
                                        </div>
                                      ))}
                                    </div>
                                  </div>
                                )}

                                {/* Critic Verification Result */}
                                {fn.critic_result && (
                                  <div className="bg-gray-900 p-3 rounded border border-gray-800 space-y-2">
                                    <div className="flex items-center justify-between">
                                      <span className="font-semibold text-gray-300 flex items-center gap-1.5">
                                        <ShieldCheck className="w-3.5 h-3.5 text-indigo-400" />
                                        Critic Verification Findings
                                      </span>
                                      <span className={`px-2 py-0.5 rounded text-[10px] font-bold ${
                                        fn.new_confidence === 'HIGH' ? 'bg-emerald-900/50 text-emerald-300' :
                                        fn.new_confidence === 'LOW' ? 'bg-red-900/50 text-red-300' :
                                        'bg-yellow-900/50 text-yellow-300'
                                      }`}>
                                        {fn.new_confidence || 'MEDIUM'} Confidence
                                      </span>
                                    </div>
                                    {fn.critic_result.unsupported_claims && fn.critic_result.unsupported_claims.length > 0 && (
                                      <div className="space-y-1 text-red-400 text-[11px]">
                                        <p className="font-medium">Unsupported Claims Detected:</p>
                                        {fn.critic_result.unsupported_claims.map((claim, cidx) => (
                                          <div key={cidx} className="bg-red-950/40 p-2 rounded border border-red-900/40">
                                            {typeof claim === 'string' ? claim : JSON.stringify(claim)}
                                          </div>
                                        ))}
                                      </div>
                                    )}
                                  </div>
                                )}
                              </div>
                            )}
                          </div>
                        )
                      })}
                    </div>
                  )}

                  {/* Unified diff snippet */}
                  {file.diff_content && (
                    <div>
                      <h4 className="text-xs font-semibold text-gray-400 mb-2 uppercase tracking-wider">
                        Unified Code Diff:
                      </h4>
                      <pre className="bg-black/80 text-gray-300 p-3 rounded-lg overflow-x-auto text-[11px] font-mono leading-relaxed border border-gray-800">
                        {file.diff_content.split('\n').map((line, lidx) => {
                          const isAdd = line.startsWith('+') && !line.startsWith('+++')
                          const isDel = line.startsWith('-') && !line.startsWith('---')
                          return (
                            <div
                              key={lidx}
                              className={isAdd ? 'text-emerald-400 bg-emerald-950/20' : isDel ? 'text-red-400 bg-red-950/20' : ''}
                            >
                              {line}
                            </div>
                          )
                        })}
                      </pre>
                    </div>
                  )}
                </div>
              )}
            </div>
          )
        })}
      </div>

      {/* Manual Attribution Override Modal */}
      {showOverrideModal && (
        <div className="fixed inset-0 bg-black/70 flex items-center justify-center p-4 z-50">
          <div className="bg-gray-900 border border-gray-800 rounded-xl max-w-lg w-full p-6 space-y-4">
            <h3 className="text-base font-bold text-white flex items-center gap-2">
              <Edit3 className="w-5 h-5 text-indigo-400" />
              Override Responsible Team Attribution
            </h3>
            <p className="text-xs text-gray-400">
              Manual attribution adjustments are recorded permanently in the security audit trail.
            </p>

            <form onSubmit={handleOverrideSubmit} className="space-y-3 text-xs">
              <div>
                <label className="block text-gray-300 mb-1 font-medium">Select Owning Team</label>
                <select
                  value={overrideTeamId}
                  onChange={(e) => {
                    setOverrideTeamId(e.target.value)
                    const selected = teams.find((t) => t.id === e.target.value)
                    if (selected) setOverrideTeamName(selected.name)
                  }}
                  className="w-full bg-gray-800 border border-gray-700 rounded-lg px-3 py-2 text-white"
                >
                  <option value="">Custom Team Name</option>
                  {teams.map((t) => (
                    <option key={t.id} value={t.id}>{t.name}</option>
                  ))}
                </select>
              </div>

              <div>
                <label className="block text-gray-300 mb-1 font-medium">Team Name</label>
                <input
                  type="text"
                  value={overrideTeamName}
                  onChange={(e) => setOverrideTeamName(e.target.value)}
                  className="w-full bg-gray-800 border border-gray-700 rounded-lg px-3 py-2 text-white"
                  placeholder="e.g. Core Infrastructure"
                />
              </div>

              <div>
                <label className="block text-gray-300 mb-1 font-medium">Audit Justification Reason *</label>
                <textarea
                  required
                  rows={3}
                  value={overrideReason}
                  onChange={(e) => setOverrideReason(e.target.value)}
                  placeholder="Explain why this team is responsible for this code change..."
                  className="w-full bg-gray-800 border border-gray-700 rounded-lg px-3 py-2 text-white"
                />
              </div>

              {/* Audit history */}
              {auditLogs.length > 0 && (
                <div className="pt-2 border-t border-gray-800 space-y-2">
                  <span className="font-semibold text-gray-400 block">Previous Audit Log:</span>
                  <div className="max-h-28 overflow-y-auto space-y-1">
                    {auditLogs.map((log) => (
                      <div key={log.id} className="bg-gray-850 p-2 rounded text-[11px] text-gray-300">
                        <span className="text-indigo-300">{log.previous_team_name} &rarr; {log.new_team_name}</span>
                        <div className="text-gray-400 mt-0.5">{log.reason}</div>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              <div className="flex justify-end gap-2 pt-3">
                <button
                  type="button"
                  onClick={() => setShowOverrideModal(false)}
                  className="px-3 py-1.5 bg-gray-800 hover:bg-gray-700 text-gray-300 rounded-lg transition-colors"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={submittingOverride}
                  className="px-4 py-1.5 bg-indigo-600 hover:bg-indigo-500 disabled:opacity-50 text-white rounded-lg font-medium transition-colors"
                >
                  {submittingOverride ? 'Saving...' : 'Save Override'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  )
}
