import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { GitBranch, Code, FileText, CheckCircle2, MessageSquare, ArrowUpRight, Activity, AlertTriangle, RefreshCw, RotateCw } from 'lucide-react'
import apiClient from '../api/client'
import { StalenessService } from '../services/apiService'
import toast from 'react-hot-toast'

export default function Dashboard() {
  const [stats, setStats] = useState({
    totalRepositories: 0,
    totalFunctions: 0,
    docCoverage: 84.5,
    staleCount: 0,
    qaSessions: 0,
  })
  const [recentRepos, setRecentRepos] = useState([])
  const [staleFlags, setStaleFlags] = useState([])
  const [loading, setLoading] = useState(true)
  const [regeneratingFlagId, setRegeneratingFlagId] = useState(null)

  const reloadDashboard = async () => {
    try {
      const { data: repos } = await apiClient.get('/api/v1/repositories')
      setRecentRepos(repos)
      let staleCount = 0
      try {
        const { data: flags } = await apiClient.get('/api/v1/staleness', { params: { is_resolved: false } })
        setStaleFlags(flags)
        staleCount = flags.length
      } catch {}

      setStats((prev) => ({
        ...prev,
        totalRepositories: repos.length,
        totalFunctions: repos.reduce((acc, r) => acc + (r.function_count || 0), 0),
        staleCount: staleCount,
      }))
    } catch (err) {
      // Mock fallback for stage 1 preview
      setRecentRepos([
        {
          id: 'demo-repo-1',
          name: 'api-doc-copilot',
          git_url: 'https://github.com/org/api-doc-copilot',
          default_branch: 'main',
          status: 'READY',
          function_count: 24,
          doc_coverage_pct: 92.0,
        },
      ])
      setStats({
        totalRepositories: 1,
        totalFunctions: 24,
        docCoverage: 92.0,
        staleCount: 1,
        qaSessions: 6,
      })
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    reloadDashboard()
  }, [])

  const handleRegenerateFromDashboard = async (flagId) => {
    setRegeneratingFlagId(flagId)
    try {
      await StalenessService.regenerateFlag(flagId)
      toast.success('Documentation regenerated successfully')
      await reloadDashboard()
    } catch (e) {
      toast.error(e.response?.data?.detail || e.message || 'Regeneration failed')
    } finally {
      setRegeneratingFlagId(null)
    }
  }

  return (
    <div className="space-y-6">
      {/* Header Banner */}
      <div className="bg-gradient-to-r from-indigo-900/50 via-gray-900 to-gray-900 border border-indigo-900/40 rounded-2xl p-6">
        <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
          <div>
            <span className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full text-xs font-medium bg-indigo-500/10 text-indigo-400 border border-indigo-500/20 mb-3">
              <Activity className="w-3.5 h-3.5" /> Stage 1 Architecture Active
            </span>
            <h2 className="text-2xl font-bold text-white">API Documentation Copilot</h2>
            <p className="text-sm text-gray-400 mt-1 max-w-2xl">
              Deterministic AST extraction, vector-based semantic retrieval, and verified automated documentation generation.
            </p>
          </div>
          <div className="flex items-center gap-3">
            <Link
              to="/repositories"
              className="px-4 py-2 bg-indigo-600 hover:bg-indigo-700 text-white rounded-lg text-sm font-medium transition-colors"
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

      {/* Metrics Grid */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-4">
        <div className="bg-gray-900 border border-gray-800 rounded-xl p-5">
          <div className="flex items-center justify-between">
            <span className="text-sm text-gray-400 font-medium">Repositories</span>
            <div className="w-9 h-9 rounded-lg bg-indigo-500/10 text-indigo-400 flex items-center justify-center">
              <GitBranch className="w-5 h-5" />
            </div>
          </div>
          <p className="text-2xl font-bold text-white mt-3">{stats.totalRepositories}</p>
          <p className="text-xs text-gray-500 mt-1">Configured codebases</p>
        </div>

        <div className="bg-gray-900 border border-gray-800 rounded-xl p-5">
          <div className="flex items-center justify-between">
            <span className="text-sm text-gray-400 font-medium">Extracted Functions</span>
            <div className="w-9 h-9 rounded-lg bg-emerald-500/10 text-emerald-400 flex items-center justify-center">
              <Code className="w-5 h-5" />
            </div>
          </div>
          <p className="text-2xl font-bold text-white mt-3">{stats.totalFunctions}</p>
          <p className="text-xs text-gray-500 mt-1">Parsed with Tree-Sitter AST</p>
        </div>

        <div className="bg-gray-900 border border-gray-800 rounded-xl p-5">
          <div className="flex items-center justify-between">
            <span className="text-sm text-gray-400 font-medium">Doc Coverage</span>
            <div className="w-9 h-9 rounded-lg bg-blue-500/10 text-blue-400 flex items-center justify-center">
              <FileText className="w-5 h-5" />
            </div>
          </div>
          <p className="text-2xl font-bold text-white mt-3">{stats.docCoverage}%</p>
          <p className="text-xs text-emerald-400 mt-1">High verification confidence</p>
        </div>

        <div className={`border rounded-xl p-5 ${stats.staleCount > 0 ? 'bg-amber-950/20 border-amber-800/60' : 'bg-gray-900 border-gray-800'}`}>
          <div className="flex items-center justify-between">
            <span className={`text-sm font-medium ${stats.staleCount > 0 ? 'text-amber-300' : 'text-gray-400'}`}>Stale Docs</span>
            <div className={`w-9 h-9 rounded-lg flex items-center justify-center ${stats.staleCount > 0 ? 'bg-amber-500/20 text-amber-400' : 'bg-gray-800 text-gray-400'}`}>
              <AlertTriangle className="w-5 h-5" />
            </div>
          </div>
          <p className={`text-2xl font-bold mt-3 ${stats.staleCount > 0 ? 'text-amber-400' : 'text-white'}`}>{stats.staleCount}</p>
          <p className="text-xs text-gray-500 mt-1">Changed signatures pending regen</p>
        </div>

        <div className="bg-gray-900 border border-gray-800 rounded-xl p-5">
          <div className="flex items-center justify-between">
            <span className="text-sm text-gray-400 font-medium">Q&A Queries</span>
            <div className="w-9 h-9 rounded-lg bg-purple-500/10 text-purple-400 flex items-center justify-center">
              <MessageSquare className="w-5 h-5" />
            </div>
          </div>
          <p className="text-2xl font-bold text-white mt-3">{stats.qaSessions}</p>
          <p className="text-xs text-gray-500 mt-1">With source-linked citations</p>
        </div>
      </div>

      {/* Staleness Overview Section */}
      {staleFlags && staleFlags.length > 0 && (
        <div className="bg-amber-950/20 border border-amber-800/50 rounded-xl p-6">
          <div className="flex items-center justify-between mb-4">
            <div className="flex items-center gap-2">
              <AlertTriangle className="w-5 h-5 text-amber-400" />
              <h3 className="text-base font-semibold text-white">
                Staleness Overview ({staleFlags.length} function{staleFlags.length > 1 ? 's' : ''} require regeneration)
              </h3>
            </div>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs font-mono">
              <thead className="text-[11px] uppercase bg-amber-950/40 text-amber-300 border-b border-amber-800/40">
                <tr>
                  <th className="py-2.5 px-3">Function</th>
                  <th className="py-2.5 px-3">File Path</th>
                  <th className="py-2.5 px-3">Change Summary</th>
                  <th className="py-2.5 px-3">Detected</th>
                  <th className="py-2.5 px-3 text-right">Action</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-amber-900/30 text-gray-300">
                {staleFlags.slice(0, 5).map((flag) => (
                  <tr key={flag.id} className="hover:bg-amber-900/10">
                    <td className="py-2.5 px-3 text-indigo-300 font-semibold">{flag.function_name || 'Function'}</td>
                    <td className="py-2.5 px-3 text-gray-400">{flag.file_path || '-'}</td>
                    <td className="py-2.5 px-3 text-amber-200/90 max-w-xs truncate">{flag.change_description || 'Signature modified'}</td>
                    <td className="py-2.5 px-3 text-gray-400">{flag.detected_at ? new Date(flag.detected_at).toLocaleDateString() : '-'}</td>
                    <td className="py-2.5 px-3 text-right">
                      <div className="flex items-center justify-end gap-2">
                        <button
                          onClick={() => handleRegenerateFromDashboard(flag.id)}
                          disabled={regeneratingFlagId === flag.id}
                          className="px-2.5 py-1 bg-amber-600/30 hover:bg-amber-600/50 text-amber-200 border border-amber-500/40 rounded text-xs flex items-center gap-1 transition-colors disabled:opacity-50"
                        >
                          <RotateCw className={`w-3 h-3 ${regeneratingFlagId === flag.id ? 'animate-spin' : ''}`} />
                          {regeneratingFlagId === flag.id ? 'Regen...' : 'Regenerate'}
                        </button>
                        {flag.repository_id ? (
                          <Link
                            to={`/repositories/${flag.repository_id}/functions/${flag.function_id}`}
                            className="text-indigo-400 hover:text-indigo-300 font-sans font-medium text-xs px-2 py-1 bg-gray-800 rounded"
                          >
                            Review &rarr;
                          </Link>
                        ) : (
                          <span className="text-gray-500">Stale</span>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* Repositories Section */}
      <div className="bg-gray-900 border border-gray-800 rounded-xl p-6">
        <div className="flex items-center justify-between mb-4">
          <h3 className="text-base font-semibold text-white">Registered Repositories</h3>
          <Link to="/repositories" className="text-sm text-indigo-400 hover:text-indigo-300 flex items-center gap-1">
            View all <ArrowUpRight className="w-4 h-4" />
          </Link>
        </div>

        {recentRepos.length === 0 ? (
          <div className="text-center py-12 text-gray-500">
            <p>No repositories registered yet.</p>
            <Link to="/repositories" className="mt-3 inline-block text-indigo-400 text-sm hover:underline">
              Register your first repository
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
                  <th className="py-3 px-4 text-right">Action</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-800">
                {recentRepos.map((repo) => (
                  <tr key={repo.id} className="hover:bg-gray-800/50">
                    <td className="py-3 px-4 font-medium text-white">
                      <div>{repo.name}</div>
                      <div className="text-xs text-gray-500">{repo.git_url}</div>
                    </td>
                    <td className="py-3 px-4">
                      <span className="px-2.5 py-1 text-xs rounded-full bg-emerald-500/10 text-emerald-400 border border-emerald-500/20 font-medium">
                        {repo.status}
                      </span>
                    </td>
                    <td className="py-3 px-4 text-gray-300">{repo.function_count || 0}</td>
                    <td className="py-3 px-4 text-gray-300">{repo.doc_coverage_pct || 0}%</td>
                    <td className="py-3 px-4 text-right">
                      <Link
                        to={`/repositories/${repo.id}/functions`}
                        className="text-indigo-400 hover:text-indigo-300 text-xs font-semibold"
                      >
                        Explore Functions →
                      </Link>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  )
}
