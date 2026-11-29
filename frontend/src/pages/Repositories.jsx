import { useState, useEffect } from 'react'
import { Link } from 'react-router-dom'
import { GitBranch, Plus, Play, RefreshCw, Code2, AlertTriangle, RotateCw, Download } from 'lucide-react'
import { useRepositories } from '../hooks/useRepositories'
import { StalenessService, ExportService } from '../services/apiService'
import Pagination from '../components/common/Pagination'
import toast from 'react-hot-toast'

export default function Repositories() {
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState(10)
  const { repositories, total, totalPages, hasNext, hasPrevious, loading, fetchRepositories, registerRepository, triggerScan } = useRepositories({
    page,
    pageSize,
  })
  const [showModal, setShowModal] = useState(false)
  const [formData, setFormData] = useState({
    name: '',
    git_url: '',
    description: '',
    default_branch: 'main',
  })
  const [submitting, setSubmitting] = useState(false)
  const [scanningId, setScanningId] = useState(null)
  const [bulkRegeneratingId, setBulkRegeneratingId] = useState(null)
  const [staleCounts, setStaleCounts] = useState({})
  const [exportingId, setExportingId] = useState(null)

  const handleExport = async (repoId, repoName, type) => {
    setExportingId(`${repoId}-${type}`)
    try {
      if (type === 'markdown') {
        await ExportService.downloadRepoMarkdown(repoId, `${repoName}-docs.md`)
        toast.success('Repository documentation downloaded (.md)')
      } else if (type === 'openapi') {
        await ExportService.downloadOpenAPI(repoId, `${repoName}-openapi.json`)
        toast.success('OpenAPI specification downloaded (.json)')
      } else if (type === 'pdf') {
        await ExportService.downloadPDFReport(repoId, `${repoName}-verification-report.pdf`)
        toast.success('Verification report downloaded (.pdf)')
      }
    } catch (err) {
      toast.error(`Failed to export ${type.toUpperCase()}`)
    } finally {
      setExportingId(null)
    }
  }

  useEffect(() => {
    async function loadStaleCounts() {
      if (!repositories || repositories.length === 0) return
      const counts = {}
      for (const repo of repositories) {
        try {
          const flags = await StalenessService.listByRepo(repo.id, false)
          counts[repo.id] = flags.length
        } catch (_err) {
          counts[repo.id] = 0
        }
      }
      setStaleCounts(counts)
    }
    loadStaleCounts()
  }, [repositories])

  const handleBulkRegenerate = async (repoId) => {
    setBulkRegeneratingId(repoId)
    try {
      const res = await StalenessService.bulkRegenerate(repoId)
      toast.success(`Bulk regeneration completed: ${res.regenerated} updated, ${res.failed} failed`)
      const flags = await StalenessService.listByRepo(repoId, false)
      setStaleCounts((prev) => ({ ...prev, [repoId]: flags.length }))
      await fetchRepositories()
    } catch (err) {
      toast.error(err.message || 'Bulk regeneration failed')
    } finally {
      setBulkRegeneratingId(null)
    }
  }

  const handleSubmit = async (e) => {
    e.preventDefault()
    setSubmitting(true)
    try {
      await registerRepository(formData)
      toast.success('Repository registered successfully')
      setShowModal(false)
      setFormData({ name: '', git_url: '', description: '', default_branch: 'main' })
    } catch (err) {
      toast.error(err.message || 'Failed to register repository')
    } finally {
      setSubmitting(false)
    }
  }

  const handleScan = async (repoId) => {
    setScanningId(repoId)
    try {
      await triggerScan(repoId)
      toast.success('Repository scan triggered')
      await fetchRepositories()
    } catch (err) {
      toast.error(err.message || 'Scan failed to trigger')
    } finally {
      setScanningId(null)
    }
  }

  return (
    <div className="space-y-6">
      {/* Page Title & Action */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <h2 className="text-xl font-bold text-white">Repositories</h2>
          <p className="text-sm text-gray-400">Manage codebases tracked for automated documentation</p>
        </div>
        <div className="flex items-center gap-3">
          <button
            onClick={() => fetchRepositories()}
            className="p-2 bg-gray-900 border border-gray-800 hover:bg-gray-800 text-gray-300 rounded-lg text-sm"
            title="Refresh"
          >
            <RefreshCw className="w-4 h-4" />
          </button>
          <button
            onClick={() => setShowModal(true)}
            className="flex items-center gap-2 px-4 py-2 bg-indigo-600 hover:bg-indigo-700 text-white rounded-lg text-sm font-medium transition-colors"
          >
            <Plus className="w-4 h-4" /> Register Repository
          </button>
        </div>
      </div>

      {/* Repositories List */}
      {loading ? (
        <div className="flex justify-center items-center py-24 text-gray-500">
          <RefreshCw className="w-6 h-6 animate-spin text-indigo-500 mr-3" /> Loading repositories...
        </div>
      ) : repositories.length === 0 ? (
        <div className="bg-gray-900 border border-gray-800 rounded-2xl p-12 text-center">
          <div className="w-12 h-12 bg-gray-800 text-gray-400 rounded-full flex items-center justify-center mx-auto mb-4">
            <GitBranch className="w-6 h-6" />
          </div>
          <h3 className="text-base font-semibold text-white">No repositories registered</h3>
          <p className="text-sm text-gray-500 mt-1 max-w-sm mx-auto">
            Add a Git repository to parse Python functions and generate verified documentation.
          </p>
          <button
            onClick={() => setShowModal(true)}
            className="mt-4 px-4 py-2 bg-indigo-600 hover:bg-indigo-700 text-white text-sm font-medium rounded-lg"
          >
            Register Repository
          </button>
        </div>
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-5">
          {repositories.map((repo) => (
            <div key={repo.id} className="bg-gray-900 border border-gray-800 rounded-xl p-5 flex flex-col justify-between">
              <div>
                <div className="flex items-start justify-between gap-2">
                  <h3 className="text-base font-semibold text-white truncate">{repo.name}</h3>
                  <span className="px-2 py-0.5 text-xs rounded-full bg-indigo-500/10 text-indigo-400 border border-indigo-500/20 font-medium">
                    {repo.status}
                  </span>
                </div>
                <p className="text-xs text-gray-500 truncate mt-1">{repo.git_url}</p>
                {repo.description && (
                  <p className="text-sm text-gray-400 mt-3 line-clamp-2">{repo.description}</p>
                )}

                <div className="grid grid-cols-3 gap-3 mt-4 pt-4 border-t border-gray-800 text-xs">
                  <div>
                    <span className="text-gray-500 block">Functions</span>
                    <span className="text-gray-200 font-semibold">{repo.function_count || 0}</span>
                  </div>
                  <div>
                    <span className="text-gray-500 block">Coverage</span>
                    <span className="text-gray-200 font-semibold">{repo.doc_coverage_pct || 0}%</span>
                  </div>
                  <div>
                    <span className="text-gray-500 block">Stale</span>
                    <span className={`font-semibold flex items-center gap-1 ${staleCounts[repo.id] > 0 ? 'text-amber-400' : 'text-gray-400'}`}>
                      {staleCounts[repo.id] > 0 && <AlertTriangle className="w-3 h-3 text-amber-400 inline" />}
                      {staleCounts[repo.id] || 0}
                    </span>
                  </div>
                </div>
              </div>

              {staleCounts[repo.id] > 0 && (
                <div className="mt-3 pt-3 border-t border-amber-900/40">
                  <button
                    onClick={() => handleBulkRegenerate(repo.id)}
                    disabled={bulkRegeneratingId === repo.id}
                    className="w-full flex items-center justify-center gap-1.5 px-3 py-1.5 bg-amber-600/20 hover:bg-amber-600/30 text-amber-300 text-xs font-medium rounded-lg border border-amber-500/30 transition-colors disabled:opacity-50"
                  >
                    <RotateCw className={`w-3.5 h-3.5 ${bulkRegeneratingId === repo.id ? 'animate-spin' : ''}`} />
                    {bulkRegeneratingId === repo.id ? 'Regenerating...' : `Bulk Regenerate (${staleCounts[repo.id]} Stale)`}
                  </button>
                </div>
              )}

              <div className="flex items-center gap-2 mt-4 pt-3 border-t border-gray-800">
                <button
                  onClick={() => handleScan(repo.id)}
                  disabled={scanningId === repo.id}
                  className="flex-1 flex items-center justify-center gap-1.5 px-3 py-1.5 bg-gray-800 hover:bg-gray-700 text-gray-200 text-xs font-medium rounded-lg transition-colors disabled:opacity-50"
                >
                  <Play className="w-3.5 h-3.5 text-emerald-400" />
                  {scanningId === repo.id ? 'Scanning...' : 'Scan AST'}
                </button>
                <Link
                  to={`/repositories/${repo.id}/functions`}
                  className="flex items-center justify-center gap-1 px-3 py-1.5 bg-indigo-600/20 hover:bg-indigo-600/30 text-indigo-400 text-xs font-medium rounded-lg border border-indigo-500/30 transition-colors"
                >
                  <Code2 className="w-3.5 h-3.5" /> Functions
                </Link>
              </div>

              {/* Documentation Export Actions */}
              <div className="mt-2.5 pt-2 border-t border-gray-800/80 flex items-center justify-between text-xs">
                <span className="flex items-center gap-1 font-medium text-gray-500 text-[11px]">
                  <Download className="w-3 h-3 text-gray-400" /> Export:
                </span>
                <div className="flex items-center gap-1.5">
                  <button
                    onClick={() => handleExport(repo.id, repo.name, 'markdown')}
                    disabled={exportingId === `${repo.id}-markdown`}
                    className="px-2 py-0.5 bg-gray-900 border border-gray-700 hover:border-gray-600 text-gray-300 rounded text-[11px] font-mono hover:text-white transition-colors disabled:opacity-50"
                    title="Export full Markdown documentation"
                  >
                    {exportingId === `${repo.id}-markdown` ? '...' : '.MD'}
                  </button>
                  <button
                    onClick={() => handleExport(repo.id, repo.name, 'openapi')}
                    disabled={exportingId === `${repo.id}-openapi`}
                    className="px-2 py-0.5 bg-indigo-950/60 border border-indigo-700/60 hover:border-indigo-500 text-indigo-300 rounded text-[11px] font-mono hover:text-white transition-colors disabled:opacity-50"
                    title="Export grounded OpenAPI 3.0 specification"
                  >
                    {exportingId === `${repo.id}-openapi` ? '...' : 'OpenAPI'}
                  </button>
                  <button
                    onClick={() => handleExport(repo.id, repo.name, 'pdf')}
                    disabled={exportingId === `${repo.id}-pdf`}
                    className="px-2 py-0.5 bg-rose-950/60 border border-rose-700/60 hover:border-rose-500 text-rose-300 rounded text-[11px] font-mono hover:text-white transition-colors disabled:opacity-50"
                    title="Download publication-grade PDF Verification Report"
                  >
                    {exportingId === `${repo.id}-pdf` ? '...' : 'PDF'}
                  </button>
                </div>
              </div>
            </div>
          ))}
        </div>
      )}

      {/* Pagination */}
      <Pagination
        page={page}
        pageSize={pageSize}
        total={total}
        totalPages={totalPages}
        hasNext={hasNext}
        hasPrevious={hasPrevious}
        onPageChange={(p) => setPage(p)}
        onPageSizeChange={(sz) => {
          setPageSize(sz)
          setPage(1)
        }}
        loading={loading}
      />

      {/* Modal: Register Repository */}
      {showModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 backdrop-blur-sm p-4">
          <div className="bg-gray-900 border border-gray-800 rounded-2xl w-full max-w-lg p-6 shadow-2xl">
            <h3 className="text-lg font-bold text-white mb-4">Register Repository</h3>
            <form onSubmit={handleSubmit} className="space-y-4">
              <div>
                <label className="block text-xs font-semibold uppercase text-gray-400 mb-1">Repository Name</label>
                <input
                  type="text"
                  required
                  placeholder="e.g. backend-api"
                  value={formData.name}
                  onChange={(e) => setFormData({ ...formData, name: e.target.value })}
                  className="w-full px-3 py-2 bg-gray-950 border border-gray-700 rounded-lg text-white text-sm focus:outline-none focus:ring-2 focus:ring-indigo-500"
                />
              </div>

              <div>
                <label className="block text-xs font-semibold uppercase text-gray-400 mb-1">Git URL</label>
                <input
                  type="text"
                  required
                  placeholder="https://github.com/org/repo.git"
                  value={formData.git_url}
                  onChange={(e) => setFormData({ ...formData, git_url: e.target.value })}
                  className="w-full px-3 py-2 bg-gray-950 border border-gray-700 rounded-lg text-white text-sm focus:outline-none focus:ring-2 focus:ring-indigo-500"
                />
              </div>

              <div>
                <label className="block text-xs font-semibold uppercase text-gray-400 mb-1">Default Branch</label>
                <input
                  type="text"
                  placeholder="main"
                  value={formData.default_branch}
                  onChange={(e) => setFormData({ ...formData, default_branch: e.target.value })}
                  className="w-full px-3 py-2 bg-gray-950 border border-gray-700 rounded-lg text-white text-sm focus:outline-none focus:ring-2 focus:ring-indigo-500"
                />
              </div>

              <div>
                <label className="block text-xs font-semibold uppercase text-gray-400 mb-1">Description</label>
                <textarea
                  rows={3}
                  placeholder="Optional brief description of repository"
                  value={formData.description}
                  onChange={(e) => setFormData({ ...formData, description: e.target.value })}
                  className="w-full px-3 py-2 bg-gray-950 border border-gray-700 rounded-lg text-white text-sm focus:outline-none focus:ring-2 focus:ring-indigo-500"
                />
              </div>

              <div className="flex items-center justify-end gap-3 pt-4 border-t border-gray-800">
                <button
                  type="button"
                  onClick={() => setShowModal(false)}
                  className="px-4 py-2 bg-gray-800 hover:bg-gray-700 text-gray-300 text-sm font-medium rounded-lg"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={submitting}
                  className="px-4 py-2 bg-indigo-600 hover:bg-indigo-700 text-white text-sm font-medium rounded-lg disabled:opacity-50"
                >
                  {submitting ? 'Registering...' : 'Register'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  )
}
