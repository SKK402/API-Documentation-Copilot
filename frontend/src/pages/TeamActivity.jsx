import { useState, useEffect, useCallback } from 'react'
import { Link } from 'react-router-dom'
import {
  Users,
  GitCommit,
  GitPullRequest,
  CheckCircle,
  AlertTriangle,
  Clock,
  Filter,
  RefreshCw,
  FolderTree,
  ChevronRight,
  ShieldCheck,
  Building,
  UserPlus,
} from 'lucide-react'
import toast from 'react-hot-toast'
import { AnalyticsService, TeamService, ChangeService, RepositoryService } from '../services/apiService'

export default function TeamActivity() {
  const [loading, setLoading] = useState(true)
  const [refreshing, setRefreshing] = useState(false)
  // Default to 'ownership' tab so team management tools are immediately visible
  const [activeTab, setActiveTab] = useState('ownership') // 'overview' | 'changes' | 'ownership'
  
  // Analytics State
  const [analytics, setAnalytics] = useState(null)
  
  // Changes List State & Filters
  const [changes, setChanges] = useState([])
  const [teams, setTeams] = useState([])
  const [repositories, setRepositories] = useState([])
  
  // Filters
  const [filterTeam, setFilterTeam] = useState('')
  const [filterDeveloper, setFilterDeveloper] = useState('')
  const [filterRepo, setFilterRepo] = useState('')
  const [filterDateFrom, setFilterDateFrom] = useState('')
  const [filterDateTo, setFilterDateTo] = useState('')
  const [filterFilePath, setFilterFilePath] = useState('')
  const [filterChangeType, setFilterChangeType] = useState('')
  const [filterPullRequest, setFilterPullRequest] = useState('')

  // Ownership Config State
  const [ownershipRules, setOwnershipRules] = useState([])
  const [newTeamName, setNewTeamName] = useState('')
  const [newTeamDesc, setNewTeamDesc] = useState('')
  const [newRuleTeamId, setNewRuleTeamId] = useState('')
  const [newRuleRepoId, setNewRuleRepoId] = useState('')
  const [newRulePattern, setNewRulePattern] = useState('')
  const [orgSyncName, setOrgSyncName] = useState('')
  const [syncingOrg, setSyncingOrg] = useState(false)
  const [syncingCodeownersRepoId, setSyncingCodeownersRepoId] = useState('')

  const fetchChanges = useCallback(async () => {
    try {
      const params = {}
      if (filterTeam) params.team_name = filterTeam
      if (filterDeveloper) params.developer = filterDeveloper
      if (filterRepo) params.repository = filterRepo
      if (filterDateFrom) params.date_from = filterDateFrom
      if (filterDateTo) params.date_to = filterDateTo
      if (filterFilePath) params.file_path = filterFilePath
      if (filterChangeType) params.change_type = filterChangeType
      if (filterPullRequest) params.pull_request = parseInt(filterPullRequest, 10)

      const changesData = await ChangeService.list(params)
      setChanges(changesData || [])
    } catch (err) {
      console.error('Failed to fetch changes', err)
    }
  }, [filterTeam, filterDeveloper, filterRepo, filterDateFrom, filterDateTo, filterFilePath, filterChangeType, filterPullRequest])

  const fetchOwnershipRules = useCallback(async () => {
    try {
      const rules = await TeamService.getRules()
      setOwnershipRules(rules || [])
    } catch (err) {
      console.error('Failed to fetch ownership rules', err)
    }
  }, [])

  const loadData = useCallback(async (showLoading = true) => {
    if (showLoading) setLoading(true)
    else setRefreshing(true)
    try {
      const [analyticsData, teamsData, reposData] = await Promise.all([
        AnalyticsService.getTeamActivity().catch(() => null),
        TeamService.list().catch(() => []),
        RepositoryService.list().catch(() => []),
      ])
      setAnalytics(analyticsData)
      setTeams(teamsData || [])
      setRepositories(reposData || [])

      await fetchChanges()
      // Always load ownership rules so the tab badge count is accurate
      await fetchOwnershipRules()
    } catch (err) {
      console.error('Failed to load team activity data', err)
      toast.error('Could not load team analytics')
    } finally {
      setLoading(false)
      setRefreshing(false)
    }
  }, [fetchChanges, fetchOwnershipRules])

  useEffect(() => {
    loadData()
  }, [loadData])

  useEffect(() => {
    fetchChanges()
  }, [fetchChanges])

  useEffect(() => {
    if (activeTab === 'ownership') {
      fetchOwnershipRules()
    }
  }, [activeTab, fetchOwnershipRules])

  const handleCreateTeam = async (e) => {
    e.preventDefault()
    if (!newTeamName.trim()) return
    try {
      await TeamService.create({ name: newTeamName.trim(), description: newTeamDesc.trim() })
      toast.success(`Team "${newTeamName}" created`)
      setNewTeamName('')
      setNewTeamDesc('')
      const updated = await TeamService.list()
      setTeams(updated)
    } catch (err) {
      toast.error(err?.response?.data?.detail || 'Failed to create team')
    }
  }

  const handleCreateRule = async (e) => {
    e.preventDefault()
    if (!newRuleTeamId || !newRuleRepoId || !newRulePattern.trim()) {
      toast.error('All fields are required')
      return
    }
    try {
      await TeamService.createRule({
        team_id: newRuleTeamId,
        repository_id: newRuleRepoId,
        path_pattern: newRulePattern.trim(),
        ownership_source: 'MANUAL_MAPPING',
        priority: 5,
      })
      toast.success('Ownership rule added')
      setNewRulePattern('')
      fetchOwnershipRules()
    } catch (err) {
      toast.error(err?.response?.data?.detail || 'Failed to create rule')
    }
  }

  const handleDeleteRule = async (ruleId) => {
    if (!confirm('Are you sure you want to remove this path ownership rule?')) return
    try {
      await TeamService.deleteRule(ruleId)
      toast.success('Ownership rule deleted')
      fetchOwnershipRules()
    } catch (err) {
      toast.error('Failed to delete rule')
    }
  }

  const handleSyncCodeowners = async () => {
    if (!syncingCodeownersRepoId) {
      toast.error('Please select a repository to sync CODEOWNERS')
      return
    }
    try {
      const res = await TeamService.syncCodeowners(syncingCodeownersRepoId)
      if (res.rules_created === 0) {
        toast('No matching teams found in CODEOWNERS — make sure your team slugs/names match what is in the CODEOWNERS file, or add teams manually below.', { icon: 'ℹ️' })
      } else {
        toast.success(res.message || `Synced ${res.rules_created} rules from CODEOWNERS`)
      }
      fetchOwnershipRules()
    } catch (err) {
      const detail = err?.response?.data?.detail || ''
      if (detail.includes('No CODEOWNERS')) {
        toast.error('No CODEOWNERS file found in this repository. Add one at .github/CODEOWNERS, CODEOWNERS, or docs/CODEOWNERS.')
      } else {
        toast.error(detail || 'Failed to sync CODEOWNERS')
      }
    }
  }

  const handleSyncOrgTeams = async () => {
    if (!orgSyncName.trim()) {
      toast.error('Please enter a GitHub organization name')
      return
    }
    setSyncingOrg(true)
    try {
      const res = await TeamService.syncOrgTeams(orgSyncName.trim())
      toast.success(`Synced ${res.teams_synced_count} teams from GitHub org "${orgSyncName}"!`)
      setOrgSyncName('')
      const updated = await TeamService.list()
      setTeams(updated)
    } catch (err) {
      const detail = err?.response?.data?.detail || ''
      if (detail.includes('404') || detail.includes('Not Found')) {
        toast.error(`GitHub org "${orgSyncName}" not found — check the org name and ensure the GitHub token has org:read access.`)
      } else if (detail.includes('401') || detail.includes('403')) {
        toast.error('GitHub token does not have permission to read this organization.')
      } else {
        toast.error(detail || 'Failed to sync GitHub organization teams')
      }
    } finally {
      setSyncingOrg(false)
    }
  }

  const clearFilters = () => {
    setFilterTeam('')
    setFilterDeveloper('')
    setFilterRepo('')
    setFilterDateFrom('')
    setFilterDateTo('')
    setFilterFilePath('')
    setFilterChangeType('')
    setFilterPullRequest('')
  }

  if (loading) {
    return (
      <div className="flex items-center justify-center min-h-[60vh]">
        <div className="flex flex-col items-center gap-3">
          <RefreshCw className="w-8 h-8 text-indigo-500 animate-spin" />
          <p className="text-gray-400 text-sm">Loading team activity intelligence...</p>
        </div>
      </div>
    )
  }

  return (
    <div className="space-y-6">
      {/* Page Header */}
      <div className="flex flex-col md:flex-row md:items-center md:justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-white flex items-center gap-2.5">
            <Users className="w-7 h-7 text-indigo-400" />
            Team Activity & Attribution
          </h1>
          <p className="text-gray-400 text-sm mt-1">
            Real-time change tracking, developer identity attribution, and repository documentation impact
          </p>
        </div>
        <div className="flex items-center gap-2.5">
          <button
            onClick={() => loadData(false)}
            disabled={refreshing}
            className="flex items-center gap-2 px-3 py-1.5 text-xs font-medium text-gray-300 bg-gray-800 hover:bg-gray-700 border border-gray-700 rounded-lg transition-all"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${refreshing ? 'animate-spin' : ''}`} />
            Refresh
          </button>
        </div>
      </div>

      {/* Navigation Tabs */}
      <div className="border-b border-gray-800 flex gap-6">
        <button
          onClick={() => setActiveTab('overview')}
          className={`pb-3 text-sm font-medium border-b-2 transition-all ${
            activeTab === 'overview'
              ? 'border-indigo-500 text-indigo-400'
              : 'border-transparent text-gray-400 hover:text-gray-300'
          }`}
        >
          Activity Overview
        </button>
        <button
          onClick={() => setActiveTab('changes')}
          className={`pb-3 text-sm font-medium border-b-2 transition-all ${
            activeTab === 'changes'
              ? 'border-indigo-500 text-indigo-400'
              : 'border-transparent text-gray-400 hover:text-gray-300'
          }`}
        >
          Change History ({changes.length})
        </button>
        <button
          onClick={() => setActiveTab('ownership')}
          className={`pb-3 text-sm font-medium border-b-2 transition-all ${
            activeTab === 'ownership'
              ? 'border-indigo-500 text-indigo-400'
              : 'border-transparent text-gray-400 hover:text-gray-300'
          }`}
        >
          Team Ownership & Rules ({ownershipRules.length})
        </button>
      </div>

      {/* TAB 1: OVERVIEW */}
      {activeTab === 'overview' && (
        <div className="space-y-6">
          {/* Top Key Metrics */}
          <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
            <div className="bg-gray-900 border border-gray-800 rounded-xl p-4">
              <span className="text-xs font-medium text-gray-400">Total Teams</span>
              <p className="text-2xl font-bold text-white mt-1">{analytics?.total_teams ?? teams.length}</p>
              <span className="text-xs text-indigo-400 mt-1 block">Registered squads</span>
            </div>
            <div className="bg-gray-900 border border-gray-800 rounded-xl p-4">
              <span className="text-xs font-medium text-gray-400">Active Developers</span>
              <p className="text-2xl font-bold text-white mt-1">{analytics?.total_developers ?? 0}</p>
              <span className="text-xs text-gray-500 mt-1 block">GitHub contributors</span>
            </div>
            <div className="bg-gray-900 border border-gray-800 rounded-xl p-4">
              <span className="text-xs font-medium text-gray-400">Total Code Changes</span>
              <p className="text-2xl font-bold text-white mt-1">{analytics?.total_changes ?? 0}</p>
              <span className="text-xs text-emerald-400 mt-1 block">Tracked commits & PRs</span>
            </div>
            <div className="bg-gray-900 border border-gray-800 rounded-xl p-4">
              <span className="text-xs font-medium text-gray-400">Docs Regenerated</span>
              <p className="text-2xl font-bold text-emerald-400 mt-1">{analytics?.doc_updates_count ?? 0}</p>
              <span className="text-xs text-gray-500 mt-1 block">
                Avg time: {analytics?.avg_regeneration_seconds ? `${analytics.avg_regeneration_seconds}s` : 'N/A'}
              </span>
            </div>
          </div>

          {/* Secondary Metric Highlights */}
          <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
            <div className="bg-gray-900/60 border border-amber-900/40 rounded-xl p-4 flex items-center justify-between">
              <div>
                <span className="text-xs font-medium text-amber-300">Stale Documentation</span>
                <p className="text-xl font-bold text-white mt-0.5">
                  {Object.values(analytics?.stale_docs_per_team || {}).reduce((a, b) => a + b, 0)} functions
                </p>
                <span className="text-xs text-amber-400/80">Pending doc regeneration</span>
              </div>
              <AlertTriangle className="w-8 h-8 text-amber-500/50" />
            </div>

            <div className="bg-gray-900/60 border border-red-900/40 rounded-xl p-4 flex items-center justify-between">
              <div>
                <span className="text-xs font-medium text-red-300">LOW Confidence Docs</span>
                <p className="text-xl font-bold text-white mt-0.5">
                  {Object.values(analytics?.low_confidence_per_team || {}).reduce((a, b) => a + b, 0)} findings
                </p>
                <span className="text-xs text-red-400/80">Flagged by critic verification</span>
              </div>
              <ShieldCheck className="w-8 h-8 text-red-500/50" />
            </div>

            <div className="bg-gray-900/60 border border-blue-900/40 rounded-xl p-4 flex items-center justify-between">
              <div>
                <span className="text-xs font-medium text-blue-300">PRs Awaiting Review</span>
                <p className="text-xl font-bold text-white mt-0.5">
                  {(analytics?.awaiting_review_prs || []).length} PRs
                </p>
                <span className="text-xs text-blue-400/80">Unreviewed code changes</span>
              </div>
              <GitPullRequest className="w-8 h-8 text-blue-500/50" />
            </div>
          </div>

          {/* Activity Breakdowns Grid */}
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
            {/* Changes per Team */}
            <div className="bg-gray-900 border border-gray-800 rounded-xl p-5">
              <h3 className="text-sm font-semibold text-white mb-4 flex items-center gap-2">
                <Building className="w-4 h-4 text-indigo-400" />
                Changes Attributed per Team
              </h3>
              {Object.keys(analytics?.changes_per_team || {}).length === 0 ? (
                <p className="text-gray-500 text-xs py-4 text-center">No team changes recorded yet.</p>
              ) : (
                <div className="space-y-3">
                  {Object.entries(analytics.changes_per_team).map(([teamName, count]) => {
                    const maxVal = Math.max(...Object.values(analytics.changes_per_team), 1)
                    const pct = Math.round((count / maxVal) * 100)
                    return (
                      <div key={teamName}>
                        <div className="flex justify-between text-xs mb-1">
                          <span className={`font-medium ${teamName === 'Team not identified' ? 'text-amber-400' : 'text-gray-300'}`}>
                            {teamName}
                          </span>
                          <span className="text-gray-400">{count} changes</span>
                        </div>
                        <div className="w-full bg-gray-800 rounded-full h-2">
                          <div
                            className={`h-2 rounded-full ${teamName === 'Team not identified' ? 'bg-amber-500' : 'bg-indigo-500'}`}
                            style={{ width: `${pct}%` }}
                          />
                        </div>
                      </div>
                    )
                  })}
                </div>
              )}
            </div>

            {/* Changes per Developer */}
            <div className="bg-gray-900 border border-gray-800 rounded-xl p-5">
              <h3 className="text-sm font-semibold text-white mb-4 flex items-center gap-2">
                <Users className="w-4 h-4 text-emerald-400" />
                Changes by Developer
              </h3>
              {Object.keys(analytics?.changes_per_developer || {}).length === 0 ? (
                <p className="text-gray-500 text-xs py-4 text-center">No developer activity yet.</p>
              ) : (
                <div className="space-y-3">
                  {Object.entries(analytics.changes_per_developer).map(([dev, count]) => {
                    const maxVal = Math.max(...Object.values(analytics.changes_per_developer), 1)
                    const pct = Math.round((count / maxVal) * 100)
                    return (
                      <div key={dev}>
                        <div className="flex justify-between text-xs mb-1">
                          <span className="text-gray-300 font-medium">{dev}</span>
                          <span className="text-gray-400">{count} modifications</span>
                        </div>
                        <div className="w-full bg-gray-800 rounded-full h-2">
                          <div className="bg-emerald-500 h-2 rounded-full" style={{ width: `${pct}%` }} />
                        </div>
                      </div>
                    )
                  })}
                </div>
              )}
            </div>
          </div>

          {/* Recently Changed Functions */}
          <div className="bg-gray-900 border border-gray-800 rounded-xl p-5">
            <h3 className="text-sm font-semibold text-white mb-3 flex items-center gap-2">
              <FolderTree className="w-4 h-4 text-purple-400" />
              Recently Changed Functions & Documentation Impact
            </h3>
            {(analytics?.recently_changed_functions || []).length === 0 ? (
              <p className="text-gray-500 text-xs py-4 text-center">No function modifications detected yet.</p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs text-gray-300">
                  <thead className="bg-gray-800/60 text-gray-400 border-b border-gray-800 uppercase tracking-wider">
                    <tr>
                      <th className="py-2.5 px-3">Function Name</th>
                      <th className="py-2.5 px-3">File Path</th>
                      <th className="py-2.5 px-3">Responsible Team</th>
                      <th className="py-2.5 px-3">Developer</th>
                      <th className="py-2.5 px-3">Change Type</th>
                      <th className="py-2.5 px-3">Doc Status</th>
                      <th className="py-2.5 px-3">Confidence</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-gray-800">
                    {analytics.recently_changed_functions.map((fn, idx) => (
                      <tr key={idx} className="hover:bg-gray-800/40">
                        <td className="py-2.5 px-3 font-mono font-medium text-white">{fn.function_name}</td>
                        <td className="py-2.5 px-3 font-mono text-gray-400">{fn.file_path}</td>
                        <td className="py-2.5 px-3">
                          <span className={`px-2 py-0.5 rounded text-[11px] font-medium ${
                            fn.team_name === 'Team not identified'
                              ? 'bg-amber-900/30 text-amber-300 border border-amber-800/40'
                              : 'bg-indigo-900/40 text-indigo-300 border border-indigo-800/40'
                          }`}>
                            {fn.team_name}
                          </span>
                        </td>
                        <td className="py-2.5 px-3 text-gray-300">{fn.developer_name}</td>
                        <td className="py-2.5 px-3">
                          <span className="px-1.5 py-0.5 bg-gray-800 rounded text-gray-300 text-[11px]">
                            {fn.change_type}
                          </span>
                        </td>
                        <td className="py-2.5 px-3">
                          {fn.is_stale ? (
                            <span className="text-amber-400 flex items-center gap-1">
                              <AlertTriangle className="w-3 h-3" /> Stale
                            </span>
                          ) : (
                            <span className="text-emerald-400 flex items-center gap-1">
                              <CheckCircle className="w-3 h-3" /> Up to date
                            </span>
                          )}
                        </td>
                        <td className="py-2.5 px-3">
                          <span className={`px-1.5 py-0.5 rounded text-[10px] font-medium ${
                            fn.confidence === 'HIGH' ? 'bg-emerald-900/50 text-emerald-300' :
                            fn.confidence === 'LOW' ? 'bg-red-900/50 text-red-300' :
                            'bg-yellow-900/50 text-yellow-300'
                          }`}>
                            {fn.confidence}
                          </span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          {/* Activity Timeline */}
          <div className="bg-gray-900 border border-gray-800 rounded-xl p-5">
            <h3 className="text-sm font-semibold text-white mb-4 flex items-center gap-2">
              <Clock className="w-4 h-4 text-cyan-400" />
              Team Activity Timeline
            </h3>
            {(analytics?.timeline || []).length === 0 ? (
              <p className="text-gray-500 text-xs py-4 text-center">No activity timeline entries yet.</p>
            ) : (
              <div className="space-y-4">
                {analytics.timeline.map((entry, idx) => (
                  <div key={idx} className="flex items-start gap-3 border-l-2 border-gray-800 pl-4 py-1">
                    <div className="w-2 h-2 rounded-full bg-indigo-500 mt-1.5 -ml-[21px]" />
                    <div className="flex-1">
                      <div className="flex items-center justify-between">
                        <Link
                          to={`/team-activity/${entry.id}`}
                          className="text-sm font-medium text-white hover:text-indigo-400 transition-colors"
                        >
                          {entry.title || `Change Event ${entry.id.substring(0, 8)}`}
                        </Link>
                        <span className="text-xs text-gray-500">
                          {entry.timestamp ? new Date(entry.timestamp).toLocaleString() : ''}
                        </span>
                      </div>
                      <div className="flex items-center gap-3 mt-1 text-xs text-gray-400">
                        <span>Repo: <strong className="text-gray-300">{entry.repository_name}</strong></span>
                        <span>Team: <strong className="text-indigo-300">{entry.team_name}</strong></span>
                        <span>By: <strong className="text-gray-300">{entry.developer_name}</strong></span>
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}

      {/* TAB 2: CHANGE HISTORY WITH ADVANCED FILTERS */}
      {activeTab === 'changes' && (
        <div className="space-y-5">
          {/* Filter Bar */}
          <div className="bg-gray-900 border border-gray-800 rounded-xl p-4 space-y-3">
            <div className="flex items-center justify-between">
              <span className="text-xs font-semibold text-gray-300 flex items-center gap-2 uppercase tracking-wider">
                <Filter className="w-3.5 h-3.5 text-indigo-400" /> Filter Change Events
              </span>
              <button
                onClick={clearFilters}
                className="text-xs text-indigo-400 hover:text-indigo-300 transition-colors"
              >
                Clear all filters
              </button>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-4 gap-3 text-xs">
              <div>
                <label className="block text-gray-400 mb-1">Team</label>
                <select
                  value={filterTeam}
                  onChange={(e) => setFilterTeam(e.target.value)}
                  className="w-full bg-gray-800 border border-gray-700 rounded-lg px-2.5 py-1.5 text-white"
                >
                  <option value="">All Teams</option>
                  {teams.map((t) => (
                    <option key={t.id} value={t.name}>{t.name}</option>
                  ))}
                  <option value="Team not identified">Team not identified</option>
                </select>
              </div>

              <div>
                <label className="block text-gray-400 mb-1">Developer</label>
                <input
                  type="text"
                  placeholder="e.g. octocat"
                  value={filterDeveloper}
                  onChange={(e) => setFilterDeveloper(e.target.value)}
                  className="w-full bg-gray-800 border border-gray-700 rounded-lg px-2.5 py-1.5 text-white"
                />
              </div>

              <div>
                <label className="block text-gray-400 mb-1">Repository</label>
                <input
                  type="text"
                  placeholder="e.g. backend"
                  value={filterRepo}
                  onChange={(e) => setFilterRepo(e.target.value)}
                  className="w-full bg-gray-800 border border-gray-700 rounded-lg px-2.5 py-1.5 text-white"
                />
              </div>

              <div>
                <label className="block text-gray-400 mb-1">PR Number</label>
                <input
                  type="number"
                  placeholder="e.g. 42"
                  value={filterPullRequest}
                  onChange={(e) => setFilterPullRequest(e.target.value)}
                  className="w-full bg-gray-800 border border-gray-700 rounded-lg px-2.5 py-1.5 text-white"
                />
              </div>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-3 gap-3 text-xs pt-1">
              <div>
                <label className="block text-gray-400 mb-1">Date From</label>
                <input
                  type="date"
                  value={filterDateFrom}
                  onChange={(e) => setFilterDateFrom(e.target.value)}
                  className="w-full bg-gray-800 border border-gray-700 rounded-lg px-2.5 py-1.5 text-white"
                />
              </div>
              <div>
                <label className="block text-gray-400 mb-1">Date To</label>
                <input
                  type="date"
                  value={filterDateTo}
                  onChange={(e) => setFilterDateTo(e.target.value)}
                  className="w-full bg-gray-800 border border-gray-700 rounded-lg px-2.5 py-1.5 text-white"
                />
              </div>
              <div>
                <label className="block text-gray-400 mb-1">File Path</label>
                <input
                  type="text"
                  placeholder="e.g. backend/app/auth.py"
                  value={filterFilePath}
                  onChange={(e) => setFilterFilePath(e.target.value)}
                  className="w-full bg-gray-800 border border-gray-700 rounded-lg px-2.5 py-1.5 text-white"
                />
              </div>
            </div>
          </div>

          {/* Changes List */}
          <div className="space-y-3">
            {changes.length === 0 ? (
              <div className="bg-gray-900 border border-gray-800 rounded-xl p-8 text-center">
                <GitCommit className="w-10 h-10 text-gray-600 mx-auto mb-2" />
                <h4 className="text-white font-medium text-sm">No change events match your criteria</h4>
                <p className="text-gray-500 text-xs mt-1">Try clearing filters or triggering a repository rescan.</p>
              </div>
            ) : (
              changes.map((item) => (
                <Link
                  key={item.id}
                  to={`/team-activity/${item.id}`}
                  className="block bg-gray-900 hover:bg-gray-850 border border-gray-800 hover:border-indigo-600/50 rounded-xl p-4 transition-all group"
                >
                  <div className="flex flex-col md:flex-row md:items-center justify-between gap-2">
                    <div>
                      <div className="flex items-center gap-2">
                        <span className="px-2 py-0.5 rounded text-[11px] font-semibold bg-indigo-900/40 text-indigo-400 border border-indigo-800/40">
                          {item.event_type}
                        </span>
                        <span className={`px-2 py-0.5 rounded text-[11px] font-medium ${
                          item.primary_team_name === 'Team not identified'
                            ? 'bg-amber-900/30 text-amber-300 border border-amber-800/40'
                            : 'bg-purple-900/40 text-purple-300 border border-purple-800/40'
                        }`}>
                          {item.primary_team_name || 'Team not identified'}
                        </span>
                        <h4 className="text-sm font-semibold text-white group-hover:text-indigo-400 transition-colors">
                          {item.pull_request_title || item.summary || `Commit ${item.commit_sha ? item.commit_sha.substring(0, 8) : ''}`}
                        </h4>
                      </div>
                      <div className="flex flex-wrap items-center gap-4 text-xs text-gray-400 mt-2">
                        <span>Developer: <strong className="text-gray-200">{item.developer_name || item.github_username}</strong></span>
                        <span>Repo: <strong className="text-gray-200">{item.repository_name}</strong></span>
                        {item.pull_request_number && (
                          <span>PR: <strong className="text-blue-400">#{item.pull_request_number}</strong></span>
                        )}
                        {item.commit_sha && (
                          <span className="font-mono text-[11px]">SHA: {item.commit_sha.substring(0, 7)}</span>
                        )}
                      </div>
                    </div>

                    <div className="flex items-center gap-4 text-xs text-gray-400">
                      <div className="text-right">
                        <div>{item.changed_files_count} files changed</div>
                        <div className="text-indigo-400">{item.functions_affected_count} functions affected</div>
                      </div>
                      <ChevronRight className="w-4 h-4 text-gray-500 group-hover:text-white transition-colors" />
                    </div>
                  </div>
                </Link>
              ))
            )}
          </div>
        </div>
      )}

      {/* TAB 3: TEAM OWNERSHIP & RULES CONFIGURATION */}
      {activeTab === 'ownership' && (
        <div className="space-y-6">
          {/* Quick Actions Bar */}
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            {/* Create Team Form */}
            <div className="bg-gray-900 border border-gray-800 rounded-xl p-4">
              <h3 className="text-sm font-semibold text-white mb-3 flex items-center gap-2">
                <UserPlus className="w-4 h-4 text-indigo-400" />
                Register New Team
              </h3>
              <form onSubmit={handleCreateTeam} className="space-y-2.5">
                <div>
                  <input
                    type="text"
                    placeholder="Team Name (e.g. Payments Team, Backend Team)"
                    value={newTeamName}
                    onChange={(e) => setNewTeamName(e.target.value)}
                    className="w-full bg-gray-800 border border-gray-700 rounded-lg px-3 py-1.5 text-xs text-white"
                  />
                </div>
                <div>
                  <input
                    type="text"
                    placeholder="Description (optional)"
                    value={newTeamDesc}
                    onChange={(e) => setNewTeamDesc(e.target.value)}
                    className="w-full bg-gray-800 border border-gray-700 rounded-lg px-3 py-1.5 text-xs text-white"
                  />
                </div>
                <button
                  type="submit"
                  className="px-3 py-1.5 bg-indigo-600 hover:bg-indigo-500 text-white rounded-lg text-xs font-medium transition-colors"
                >
                  Create Team
                </button>
              </form>
            </div>

            {/* Sync GitHub Teams */}
            <div className="bg-gray-900 border border-gray-800 rounded-xl p-4">
              <h3 className="text-sm font-semibold text-white mb-3 flex items-center gap-2">
                <RefreshCw className="w-4 h-4 text-emerald-400" />
                Sync GitHub Organization Teams
              </h3>
              <p className="text-xs text-gray-400 mb-2">
                Automatically imports authorized organization teams and member rosters.
                <span className="block text-amber-400/70 mt-1">⚠ Requires a GitHub token with <code>org:read</code> scope and your user must be a member of the org.</span>
              </p>
              <div className="flex gap-2">
                <input
                  type="text"
                  placeholder="GitHub Org (e.g. acme-corp)"
                  value={orgSyncName}
                  onChange={(e) => setOrgSyncName(e.target.value)}
                  className="flex-1 bg-gray-800 border border-gray-700 rounded-lg px-3 py-1.5 text-xs text-white"
                />
                <button
                  onClick={handleSyncOrgTeams}
                  disabled={syncingOrg}
                  className="px-3 py-1.5 bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50 text-white rounded-lg text-xs font-medium transition-colors"
                >
                  {syncingOrg ? 'Syncing...' : 'Sync Teams'}
                </button>
              </div>
            </div>
          </div>

          {/* Path-to-Team Ownership Rules */}
          <div className="bg-gray-900 border border-gray-800 rounded-xl p-5 space-y-4">
            <div className="flex flex-col md:flex-row md:items-center justify-between gap-3">
              <div>
                <h3 className="text-sm font-semibold text-white flex items-center gap-2">
                  <FolderTree className="w-4 h-4 text-indigo-400" />
                  Repository Path-to-Team Ownership Rules
                </h3>
                <p className="text-xs text-gray-400 mt-0.5">
                  Direct directory mappings (e.g. <code className="text-indigo-300">backend/</code> &rarr; Backend Team, <code className="text-indigo-300">frontend/</code> &rarr; Frontend Team)
                </p>
              </div>

              {/* CODEOWNERS Sync */}
              <div className="flex items-center gap-2">
                <select
                  value={syncingCodeownersRepoId}
                  onChange={(e) => setSyncingCodeownersRepoId(e.target.value)}
                  className="bg-gray-800 border border-gray-700 rounded-lg px-2.5 py-1.5 text-xs text-white"
                >
                  <option value="">Select repo to sync CODEOWNERS</option>
                  {repositories.map((r) => (
                    <option key={r.id} value={r.id}>{r.name}</option>
                  ))}
                </select>
                <button
                  onClick={handleSyncCodeowners}
                  className="px-3 py-1.5 bg-gray-800 hover:bg-gray-700 border border-gray-700 text-xs font-medium text-white rounded-lg transition-colors"
                >
                  Sync CODEOWNERS
                </button>
              </div>
            </div>

            {/* Add Rule Form */}
            <form onSubmit={handleCreateRule} className="grid grid-cols-1 md:grid-cols-4 gap-2.5 bg-gray-850 p-3 rounded-lg border border-gray-800">
              <select
                value={newRuleRepoId}
                onChange={(e) => setNewRuleRepoId(e.target.value)}
                className="bg-gray-800 border border-gray-700 rounded-lg px-2.5 py-1.5 text-xs text-white"
              >
                <option value="">Select Repository</option>
                {repositories.map((r) => (
                  <option key={r.id} value={r.id}>{r.name}</option>
                ))}
              </select>

              <select
                value={newRuleTeamId}
                onChange={(e) => setNewRuleTeamId(e.target.value)}
                className="bg-gray-800 border border-gray-700 rounded-lg px-2.5 py-1.5 text-xs text-white"
              >
                <option value="">Select Owning Team</option>
                {teams.map((t) => (
                  <option key={t.id} value={t.id}>{t.name}</option>
                ))}
              </select>

              <input
                type="text"
                placeholder="Path Pattern (e.g. backend/ or payment/*)"
                value={newRulePattern}
                onChange={(e) => setNewRulePattern(e.target.value)}
                className="bg-gray-800 border border-gray-700 rounded-lg px-2.5 py-1.5 text-xs text-white"
              />

              <button
                type="submit"
                className="px-3 py-1.5 bg-indigo-600 hover:bg-indigo-500 text-white rounded-lg text-xs font-medium transition-colors"
              >
                Add Rule
              </button>
            </form>

            {/* Rules Table */}
            {ownershipRules.length === 0 ? (
              <p className="text-gray-500 text-xs py-4 text-center">No path ownership rules configured yet.</p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs text-gray-300">
                  <thead className="bg-gray-800/60 text-gray-400 border-b border-gray-800 uppercase tracking-wider">
                    <tr>
                      <th className="py-2.5 px-3">Path Pattern</th>
                      <th className="py-2.5 px-3">Owning Team</th>
                      <th className="py-2.5 px-3">Source</th>
                      <th className="py-2.5 px-3">Priority</th>
                      <th className="py-2.5 px-3 text-right">Action</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-gray-800">
                    {ownershipRules.map((rule) => (
                      <tr key={rule.id} className="hover:bg-gray-800/40">
                        <td className="py-2.5 px-3 font-mono font-medium text-white">{rule.path_pattern}</td>
                        <td className="py-2.5 px-3 text-indigo-400 font-semibold">{rule.team_name}</td>
                        <td className="py-2.5 px-3">
                          <span className={`px-1.5 py-0.5 rounded text-[10px] ${
                            rule.ownership_source === 'CODEOWNERS' ? 'bg-purple-900/40 text-purple-300' : 'bg-gray-800 text-gray-300'
                          }`}>
                            {rule.ownership_source}
                          </span>
                        </td>
                        <td className="py-2.5 px-3 text-gray-400">{rule.priority}</td>
                        <td className="py-2.5 px-3 text-right">
                          <button
                            onClick={() => handleDeleteRule(rule.id)}
                            className="text-red-400 hover:text-red-300 transition-colors"
                          >
                            Delete
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  )
}
