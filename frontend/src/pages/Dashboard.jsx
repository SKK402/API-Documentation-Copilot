import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  GitBranch,
  Code,
  FileText,
  ShieldCheck,
  AlertTriangle,
  RotateCw,
  ArrowUpRight,
  Activity,
  Server,
  DollarSign,
  Cpu,
  Clock,
  Zap,
  RefreshCw,
  History,
} from 'lucide-react'
import { AnalyticsService, StalenessService } from '../services/apiService'
import toast from 'react-hot-toast'

export default function Dashboard() {
  const [dashboardData, setDashboardData] = useState(null)
  const [observabilityData, setObservabilityData] = useState(null)
  const [staleFlags, setStaleFlags] = useState([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)
  const [regeneratingFlagId, setRegeneratingFlagId] = useState(null)

  const fetchDashboard = async () => {
    try {
      setError(null)
      const [dash, obs, flags] = await Promise.all([
        AnalyticsService.getDashboard(),
        AnalyticsService.getObservability().catch(() => null),
        StalenessService.list({ is_resolved: false }).catch(() => []),
      ])
      setDashboardData(dash)
      setObservabilityData(obs)
      setStaleFlags(flags)
    } catch (err) {
      console.error('Failed to load dashboard metrics:', err)
      setError(err.response?.data?.detail || err.message || 'Failed to fetch dashboard analytics')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    fetchDashboard()
    const interval = setInterval(fetchDashboard, 30000)
    return () => clearInterval(interval)
  }, [])

  const handleRegenerateFlag = async (flagId) => {
    setRegeneratingFlagId(flagId)
    try {
      await StalenessService.regenerateFlag(flagId)
      toast.success('Documentation regenerated successfully')
      await fetchDashboard()
    } catch (err) {
      toast.error(err.response?.data?.detail || err.message || 'Regeneration failed')
    } finally {
      setRegeneratingFlagId(null)
    }
  }

  if (loading) {
    return (
      <div className="flex items-center justify-center min-h-[400px]">
        <div className="flex flex-col items-center gap-3">
          <RotateCw className="w-8 h-8 text-indigo-500 animate-spin" />
          <p className="text-sm text-gray-400">Loading workspace analytics...</p>
        </div>
      </div>
    )
  }

  if (error && !dashboardData) {
    return (
      <div className="bg-red-950/20 border border-red-800/40 rounded-xl p-6 text-center">
        <AlertTriangle className="w-8 h-8 text-red-400 mx-auto mb-2" />
        <h3 className="text-lg font-semibold text-white">Error loading dashboard</h3>
        <p className="text-sm text-red-300 mt-1">{error}</p>
        <button
          onClick={fetchDashboard}
          className="mt-4 px-4 py-2 bg-red-600 hover:bg-red-700 text-white rounded-lg text-sm font-medium transition-colors"
        >
          Retry
        </button>
      </div>
    )
  }

  const {
    total_repositories = 0,
    total_functions = 0,
    total_generated_docs = 0,
    doc_coverage_pct = 0.0,
    verified_docs_count = 0,
    confidence_distribution = { HIGH: 0, MEDIUM: 0, LOW: 0 },
    unsupported_claims_count = 0,
    stale_docs_count = 0,
    recent_scans = [],
    failed_jobs_count: _failed_jobs_count = 0,
    recent_activity = [],
    system_status = 'HEALTHY',
  } = dashboardData || {}

  const obs = observabilityData || {}
  const subsystems = obs.subsystems || {}
  const llmGen = subsystems.llm_generation || {}
  const reqLatency = obs.request_latency || {}

  return (
    <div className="space-y-6">
      {/* Header Banner */}
      <div className="bg-gradient-to-r from-indigo-950 via-gray-900 to-gray-900 border border-indigo-900/40 rounded-2xl p-6 shadow-xl">
        <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
          <div>
            <div className="flex items-center gap-2 mb-3">
              <span className={`inline-flex items-center gap-1.5 px-3 py-1 rounded-full text-xs font-semibold border ${
                system_status === 'HEALTHY'
                  ? 'bg-emerald-500/10 text-emerald-400 border-emerald-500/20'
                  : 'bg-amber-500/10 text-amber-400 border-amber-500/20'
              }`}>
                <Activity className="w-3.5 h-3.5" /> System {system_status}
              </span>
              <span className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full text-xs font-semibold bg-indigo-500/10 text-indigo-400 border border-indigo-500/20">
                <ShieldCheck className="w-3.5 h-3.5" /> Stage 10 Production Ready
              </span>
            </div>
            <h2 className="text-2xl font-bold text-white tracking-tight">API Documentation Copilot</h2>
            <p className="text-sm text-gray-400 mt-1 max-w-2xl">
              Deterministic AST extraction, independent adversarial critic verification, semantic RAG search, and real-time observability.
            </p>
          </div>
          <div className="flex items-center gap-3">
            <button
              onClick={fetchDashboard}
              className="p-2.5 bg-gray-800 hover:bg-gray-700 text-gray-300 rounded-lg text-sm transition-colors border border-gray-700"
              title="Refresh Analytics"
            >
              <RefreshCw className="w-4 h-4" />
            </button>
            <Link
              to="/repositories"
              className="px-4 py-2 bg-indigo-600 hover:bg-indigo-700 text-white rounded-lg text-sm font-medium transition-colors shadow-sm"
            >
              Manage Repositories
            </Link>
            <Link
              to="/qa"
              className="px-4 py-2 bg-gray-800 hover:bg-gray-700 text-gray-200 rounded-lg text-sm font-medium transition-colors border border-gray-700"
            >
              Ask Copilot
            </Link>
          </div>
        </div>
      </div>

      {/* Main KPI Grid */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-4">
        {/* Repositories */}
        <div className="bg-gray-900 border border-gray-800 rounded-xl p-5 shadow-sm hover:border-gray-700 transition-colors">
          <div className="flex items-center justify-between">
            <span className="text-sm text-gray-400 font-medium">Repositories</span>
            <div className="w-9 h-9 rounded-lg bg-indigo-500/10 text-indigo-400 flex items-center justify-center">
              <GitBranch className="w-5 h-5" />
            </div>
          </div>
          <p className="text-2xl font-bold text-white mt-3">{total_repositories}</p>
          <p className="text-xs text-gray-500 mt-1">Configured codebases</p>
        </div>

        {/* Functions */}
        <div className="bg-gray-900 border border-gray-800 rounded-xl p-5 shadow-sm hover:border-gray-700 transition-colors">
          <div className="flex items-center justify-between">
            <span className="text-sm text-gray-400 font-medium">Extracted Functions</span>
            <div className="w-9 h-9 rounded-lg bg-emerald-500/10 text-emerald-400 flex items-center justify-center">
              <Code className="w-5 h-5" />
            </div>
          </div>
          <p className="text-2xl font-bold text-white mt-3">{total_functions}</p>
          <p className="text-xs text-gray-500 mt-1">{total_generated_docs} documented</p>
        </div>

        {/* Coverage */}
        <div className="bg-gray-900 border border-gray-800 rounded-xl p-5 shadow-sm hover:border-gray-700 transition-colors">
          <div className="flex items-center justify-between">
            <span className="text-sm text-gray-400 font-medium">Doc Coverage</span>
            <div className="w-9 h-9 rounded-lg bg-blue-500/10 text-blue-400 flex items-center justify-center">
              <FileText className="w-5 h-5" />
            </div>
          </div>
          <p className="text-2xl font-bold text-white mt-3">{doc_coverage_pct}%</p>
          <p className="text-xs text-emerald-400 mt-1">{verified_docs_count} verified functions</p>
        </div>

        {/* Stale Docs */}
        <div className={`border rounded-xl p-5 shadow-sm transition-colors ${
          stale_docs_count > 0 ? 'bg-amber-950/20 border-amber-800/60' : 'bg-gray-900 border-gray-800'
        }`}>
          <div className="flex items-center justify-between">
            <span className={`text-sm font-medium ${stale_docs_count > 0 ? 'text-amber-300' : 'text-gray-400'}`}>
              Stale Docs
            </span>
            <div className={`w-9 h-9 rounded-lg flex items-center justify-center ${
              stale_docs_count > 0 ? 'bg-amber-500/20 text-amber-400' : 'bg-gray-800 text-gray-400'
            }`}>
              <AlertTriangle className="w-5 h-5" />
            </div>
          </div>
          <p className={`text-2xl font-bold mt-3 ${stale_docs_count > 0 ? 'text-amber-400' : 'text-white'}`}>
            {stale_docs_count}
          </p>
          <p className="text-xs text-gray-500 mt-1">Pending regeneration</p>
        </div>

        {/* Critic Confidence */}
        <div className="bg-gray-900 border border-gray-800 rounded-xl p-5 shadow-sm hover:border-gray-700 transition-colors">
          <div className="flex items-center justify-between">
            <span className="text-sm text-gray-400 font-medium">Critic Audit</span>
            <div className="w-9 h-9 rounded-lg bg-purple-500/10 text-purple-400 flex items-center justify-center">
              <ShieldCheck className="w-5 h-5" />
            </div>
          </div>
          <div className="flex items-baseline gap-2 mt-3">
            <span className="text-xs px-2 py-0.5 rounded bg-emerald-500/20 text-emerald-400 font-mono font-semibold">
              H:{confidence_distribution.HIGH || 0}
            </span>
            <span className="text-xs px-2 py-0.5 rounded bg-amber-500/20 text-amber-400 font-mono font-semibold">
              M:{confidence_distribution.MEDIUM || 0}
            </span>
            <span className="text-xs px-2 py-0.5 rounded bg-red-500/20 text-red-400 font-mono font-semibold">
              L:{confidence_distribution.LOW || 0}
            </span>
          </div>
          <p className="text-xs text-gray-500 mt-1">
            {unsupported_claims_count} unsupported claims flagged
          </p>
        </div>
      </div>

      {/* Operational Observability Bar */}
      {observabilityData && (
        <div className="bg-gray-900/80 border border-gray-800 rounded-xl p-5">
          <div className="flex items-center justify-between mb-4">
            <div className="flex items-center gap-2">
              <Server className="w-4 h-4 text-indigo-400" />
              <h3 className="text-sm font-semibold text-white">Runtime Observability & Cost</h3>
            </div>
            <span className="text-xs text-gray-500">
              Uptime: {Math.floor((obs.uptime_seconds || 0) / 60)}m {Math.floor((obs.uptime_seconds || 0) % 60)}s
            </span>
          </div>
          <div className="grid grid-cols-2 md:grid-cols-4 lg:grid-cols-6 gap-4 text-xs">
            <div className="bg-gray-950 p-3 rounded-lg border border-gray-800/80">
              <div className="flex items-center gap-1.5 text-gray-400 mb-1">
                <Clock className="w-3.5 h-3.5 text-blue-400" /> API Latency (p95)
              </div>
              <div className="text-base font-bold text-white font-mono">{reqLatency.p95_ms || 0} ms</div>
              <div className="text-[10px] text-gray-500 mt-0.5">p50: {reqLatency.p50_ms || 0} ms</div>
            </div>

            <div className="bg-gray-950 p-3 rounded-lg border border-gray-800/80">
              <div className="flex items-center gap-1.5 text-gray-400 mb-1">
                <Zap className="w-3.5 h-3.5 text-amber-400" /> API Requests
              </div>
              <div className="text-base font-bold text-white font-mono">{obs.total_requests || 0}</div>
              <div className="text-[10px] text-emerald-400 mt-0.5">
                2xx: {obs.status_codes?.['2xx'] || 0} | 4xx: {obs.status_codes?.['4xx'] || 0}
              </div>
            </div>

            <div className="bg-gray-950 p-3 rounded-lg border border-gray-800/80">
              <div className="flex items-center gap-1.5 text-gray-400 mb-1">
                <Cpu className="w-3.5 h-3.5 text-emerald-400" /> AST Parse Avg
              </div>
              <div className="text-base font-bold text-white font-mono">
                {subsystems.ast_parsing?.avg_ms || 0} ms
              </div>
              <div className="text-[10px] text-gray-500 mt-0.5">Runs: {subsystems.ast_parsing?.count || 0}</div>
            </div>

            <div className="bg-gray-950 p-3 rounded-lg border border-gray-800/80">
              <div className="flex items-center gap-1.5 text-gray-400 mb-1">
                <Clock className="w-3.5 h-3.5 text-purple-400" /> RAG Latency
              </div>
              <div className="text-base font-bold text-white font-mono">
                {subsystems.rag_retrieval?.avg_ms || 0} ms
              </div>
              <div className="text-[10px] text-gray-500 mt-0.5">Runs: {subsystems.rag_retrieval?.count || 0}</div>
            </div>

            <div className="bg-gray-950 p-3 rounded-lg border border-gray-800/80">
              <div className="flex items-center gap-1.5 text-gray-400 mb-1">
                <Zap className="w-3.5 h-3.5 text-indigo-400" /> LLM Tokens
              </div>
              <div className="text-base font-bold text-white font-mono">
                {(llmGen.total_tokens || 0).toLocaleString()}
              </div>
              <div className="text-[10px] text-gray-500 mt-0.5">Calls: {llmGen.call_count || 0}</div>
            </div>

            <div className="bg-gray-950 p-3 rounded-lg border border-gray-800/80">
              <div className="flex items-center gap-1.5 text-gray-400 mb-1">
                <DollarSign className="w-3.5 h-3.5 text-emerald-400" /> Estimated Cost
              </div>
              <div className="text-base font-bold text-emerald-400 font-mono">
                ${llmGen.estimated_cost_usd || '0.0000'}
              </div>
              <div className="text-[10px] text-gray-500 mt-0.5">USD equivalent</div>
            </div>
          </div>
        </div>
      )}

      {/* Staleness Alerts Section */}
      {staleFlags && staleFlags.length > 0 && (
        <div className="bg-amber-950/20 border border-amber-800/50 rounded-xl p-6">
          <div className="flex items-center justify-between mb-4">
            <div className="flex items-center gap-2">
              <AlertTriangle className="w-5 h-5 text-amber-400" />
              <h3 className="text-base font-semibold text-white">
                Stale Documentation Detected ({staleFlags.length} function{staleFlags.length > 1 ? 's' : ''})
              </h3>
            </div>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs font-mono">
              <thead className="text-[11px] uppercase bg-amber-950/40 text-amber-300 border-b border-amber-800/40">
                <tr>
                  <th className="py-2.5 px-3">Function</th>
                  <th className="py-2.5 px-3">File Path</th>
                  <th className="py-2.5 px-3">Mutation Summary</th>
                  <th className="py-2.5 px-3">Detected At</th>
                  <th className="py-2.5 px-3 text-right">Action</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-amber-900/30 text-gray-300">
                {staleFlags.slice(0, 5).map((flag) => (
                  <tr key={flag.id} className="hover:bg-amber-900/10">
                    <td className="py-2.5 px-3 text-indigo-300 font-semibold">{flag.function_name || 'Function'}</td>
                    <td className="py-2.5 px-3 text-gray-400">{flag.file_path || '-'}</td>
                    <td className="py-2.5 px-3 text-amber-200/90 max-w-xs truncate">
                      {flag.change_description || flag.change_summary || 'Signature modified'}
                    </td>
                    <td className="py-2.5 px-3 text-gray-400">
                      {flag.detected_at ? new Date(flag.detected_at).toLocaleDateString() : '-'}
                    </td>
                    <td className="py-2.5 px-3 text-right">
                      <div className="flex items-center justify-end gap-2">
                        <button
                          onClick={() => handleRegenerateFlag(flag.id)}
                          disabled={regeneratingFlagId === flag.id}
                          className="px-2.5 py-1 bg-amber-600/30 hover:bg-amber-600/50 text-amber-200 border border-amber-500/40 rounded text-xs flex items-center gap-1 transition-colors disabled:opacity-50"
                        >
                          <RotateCw className={`w-3 h-3 ${regeneratingFlagId === flag.id ? 'animate-spin' : ''}`} />
                          {regeneratingFlagId === flag.id ? 'Regenerating...' : 'Regenerate'}
                        </button>
                        {flag.repository_id ? (
                          <Link
                            to={`/repositories/${flag.repository_id}/functions/${flag.function_id}`}
                            className="text-indigo-400 hover:text-indigo-300 font-sans font-medium text-xs px-2 py-1 bg-gray-800 rounded"
                          >
                            Review &rarr;
                          </Link>
                        ) : null}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* Two-Column Grid: Recent Scans and Activity Feed */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        {/* Recent Scans */}
        <div className="lg:col-span-2 bg-gray-900 border border-gray-800 rounded-xl p-6">
          <div className="flex items-center justify-between mb-4">
            <h3 className="text-base font-semibold text-white">Recent Repository Scans</h3>
            <Link to="/repositories" className="text-sm text-indigo-400 hover:text-indigo-300 flex items-center gap-1">
              View all <ArrowUpRight className="w-4 h-4" />
            </Link>
          </div>

          {recent_scans.length === 0 ? (
            <div className="text-center py-12 text-gray-500">
              <p>No repository scans recorded yet.</p>
              <Link to="/repositories" className="mt-3 inline-block text-indigo-400 text-sm hover:underline">
                Register and scan your first repository
              </Link>
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead className="text-xs uppercase bg-gray-950 text-gray-400 border-b border-gray-800">
                  <tr>
                    <th className="py-3 px-4">Repository</th>
                    <th className="py-3 px-4">Status</th>
                    <th className="py-3 px-4">Functions</th>
                    <th className="py-3 px-4">Coverage</th>
                    <th className="py-3 px-4">Last Scanned</th>
                    <th className="py-3 px-4 text-right">Action</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-gray-800">
                  {recent_scans.map((repo) => (
                    <tr key={repo.repository_id} className="hover:bg-gray-800/50">
                      <td className="py-3 px-4 font-medium text-white">
                        <div>{repo.name}</div>
                        <div className="text-xs text-gray-500 font-mono truncate max-w-xs">{repo.git_url}</div>
                      </td>
                      <td className="py-3 px-4">
                        <span className={`px-2.5 py-1 text-xs rounded-full font-medium border ${
                          repo.status === 'READY'
                            ? 'bg-emerald-500/10 text-emerald-400 border-emerald-500/20'
                            : 'bg-amber-500/10 text-amber-400 border-amber-500/20'
                        }`}>
                          {repo.status}
                        </span>
                      </td>
                      <td className="py-3 px-4 text-gray-300 font-mono">{repo.function_count}</td>
                      <td className="py-3 px-4 text-gray-300 font-mono">{repo.doc_coverage_pct}%</td>
                      <td className="py-3 px-4 text-xs text-gray-400">{repo.last_scanned_at || 'Never'}</td>
                      <td className="py-3 px-4 text-right">
                        <Link
                          to={`/repositories/${repo.repository_id}/functions`}
                          className="text-indigo-400 hover:text-indigo-300 text-xs font-semibold"
                        >
                          Explore &rarr;
                        </Link>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>

        {/* Recent Activity Feed */}
        <div className="bg-gray-900 border border-gray-800 rounded-xl p-6">
          <div className="flex items-center justify-between mb-4">
            <div className="flex items-center gap-2">
              <History className="w-4 h-4 text-indigo-400" />
              <h3 className="text-base font-semibold text-white">Recent Activity</h3>
            </div>
          </div>

          {recent_activity.length === 0 ? (
            <p className="text-xs text-gray-500 py-8 text-center">No recent activity logged</p>
          ) : (
            <div className="space-y-3">
              {recent_activity.map((act) => (
                <div key={act.id} className="p-3 rounded-lg bg-gray-950 border border-gray-800/80">
                  <div className="flex items-center justify-between">
                    <span className={`text-[10px] uppercase font-semibold px-1.5 py-0.5 rounded ${
                      act.severity === 'warning'
                        ? 'bg-amber-500/20 text-amber-300'
                        : act.severity === 'success'
                        ? 'bg-emerald-500/20 text-emerald-300'
                        : 'bg-blue-500/20 text-blue-300'
                    }`}>
                      {act.type.replace('_', ' ')}
                    </span>
                    <span className="text-[10px] text-gray-500">{act.timestamp}</span>
                  </div>
                  <p className="text-xs font-medium text-white mt-1.5">{act.title}</p>
                  <p className="text-[11px] text-gray-400 mt-0.5 truncate">{act.description}</p>
                  {act.repository_name && (
                    <span className="text-[10px] text-indigo-400 mt-1 inline-block">
                      Repo: {act.repository_name}
                    </span>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
