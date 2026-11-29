import { useState } from 'react'
import { useParams, Link } from 'react-router-dom'
import { Search, Filter, Code, ArrowLeft, RefreshCw, AlertTriangle } from 'lucide-react'
import { useFunctions } from '../hooks/useFunctions'
import Pagination from '../components/common/Pagination'

export default function FunctionList() {
  const { repoId } = useParams()
  const [search, setSearch] = useState('')
  const [statusFilter, setStatusFilter] = useState('')
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState(10)

  const { functions, total, totalPages, hasNext, hasPrevious, loading, refetch } = useFunctions(repoId, {
    page,
    pageSize,
    search,
    status: statusFilter,
  })

  return (
    <div className="space-y-6">
      {/* Navigation & Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <Link
            to="/repositories"
            className="inline-flex items-center gap-1.5 text-xs font-medium text-gray-400 hover:text-white mb-2"
          >
            <ArrowLeft className="w-3.5 h-3.5" /> Back to Repositories
          </Link>
          <h2 className="text-xl font-bold text-white">Extracted Functions</h2>
          <p className="text-sm text-gray-400">
            Functions parsed deterministically via Tree-Sitter AST ({total} total)
          </p>
        </div>
        <button
          onClick={() => refetch()}
          className="p-2 bg-gray-900 border border-gray-800 hover:bg-gray-800 text-gray-300 rounded-lg text-sm self-start sm:self-auto"
          title="Refresh"
        >
          <RefreshCw className="w-4 h-4" />
        </button>
      </div>

      {/* Filter / Search Bar */}
      <div className="flex flex-col sm:flex-row gap-3">
        <div className="relative flex-1">
          <Search className="w-4 h-4 absolute left-3 top-3 text-gray-500" />
          <input
            type="text"
            placeholder="Search function name or file path..."
            value={search}
            onChange={(e) => {
              setSearch(e.target.value)
              setPage(1)
            }}
            className="w-full pl-9 pr-3 py-2 bg-gray-900 border border-gray-800 rounded-lg text-sm text-white placeholder-gray-500 focus:outline-none focus:ring-2 focus:ring-indigo-500"
          />
        </div>

        <div className="flex items-center gap-2">
          <button
            onClick={() => {
              setStatusFilter(statusFilter === 'STALE' ? '' : 'STALE')
              setPage(1)
            }}
            className={`flex items-center gap-1.5 px-3 py-2 text-xs font-medium rounded-lg border transition-colors ${
              statusFilter === 'STALE'
                ? 'bg-amber-600/30 text-amber-300 border-amber-500/50'
                : 'bg-gray-900 text-gray-400 border-gray-800 hover:text-white'
            }`}
          >
            <AlertTriangle className="w-3.5 h-3.5 text-amber-400" />
            Stale Only
          </button>
          <Filter className="w-4 h-4 text-gray-500" />
          <select
            value={statusFilter}
            onChange={(e) => {
              setStatusFilter(e.target.value)
              setPage(1)
            }}
            className="bg-gray-900 border border-gray-800 rounded-lg text-sm text-gray-300 px-3 py-2 focus:outline-none focus:ring-2 focus:ring-indigo-500"
          >
            <option value="">All Statuses</option>
            <option value="APPROVED">Approved</option>
            <option value="REVIEW">Needs Review</option>
            <option value="PENDING">Pending</option>
            <option value="STALE">Stale</option>
            <option value="FLAGGED">Flagged</option>
          </select>
        </div>
      </div>

      {/* Functions Table */}
      <div className="bg-gray-900 border border-gray-800 rounded-xl overflow-hidden">
        {loading ? (
          <div className="flex justify-center items-center py-20 text-gray-500">
            <RefreshCw className="w-5 h-5 animate-spin mr-2 text-indigo-500" /> Loading functions...
          </div>
        ) : functions.length === 0 ? (
          <div className="text-center py-16 text-gray-500">
            <Code className="w-10 h-10 mx-auto mb-3 opacity-40" />
            <p className="text-base font-medium text-gray-300">No functions found</p>
            <p className="text-xs text-gray-500 mt-1">Try triggering a scan from the repositories page.</p>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="text-xs uppercase bg-gray-950 text-gray-400 border-b border-gray-800">
                <tr>
                  <th className="py-3 px-4">Function / Method</th>
                  <th className="py-3 px-4">File Path</th>
                  <th className="py-3 px-4">Lines</th>
                  <th className="py-3 px-4">Status</th>
                  <th className="py-3 px-4 text-right">Action</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-800">
                {functions.map((fn) => (
                  <tr key={fn.id} className="hover:bg-gray-800/40">
                    <td className="py-3 px-4 font-mono text-xs text-indigo-300">
                      <div className="font-semibold flex items-center gap-1.5">
                        <Code className="w-3.5 h-3.5 text-gray-400" />
                        {fn.class_name ? `${fn.class_name}.${fn.name}` : fn.name}
                      </div>
                      {fn.return_type && (
                        <div className="text-[10px] text-gray-500">returns: {fn.return_type}</div>
                      )}
                    </td>
                    <td className="py-3 px-4 text-xs text-gray-400 truncate max-w-xs">{fn.file_path}</td>
                    <td className="py-3 px-4 text-xs text-gray-400 font-mono">
                      L{fn.line_start} - L{fn.line_end}
                    </td>
                    <td className="py-3 px-4">
                      <span
                        className={`inline-flex items-center gap-1 px-2.5 py-0.5 text-xs rounded-full font-medium ${
                          fn.status === 'APPROVED'
                            ? 'bg-emerald-500/10 text-emerald-400 border border-emerald-500/20'
                            : fn.status === 'STALE'
                            ? 'bg-amber-500/20 text-amber-300 border border-amber-500/40 font-semibold'
                            : fn.status === 'FLAGGED'
                            ? 'bg-rose-500/20 text-rose-300 border border-rose-500/40 font-semibold'
                            : 'bg-gray-700/50 text-gray-300 border border-gray-600/30'
                        }`}
                      >
                        {fn.status === 'STALE' && <AlertTriangle className="w-3 h-3 text-amber-400" />}
                        {fn.status}
                      </span>
                    </td>
                    <td className="py-3 px-4 text-right">
                      <Link
                        to={`/repositories/${repoId}/functions/${fn.id}`}
                        className="text-indigo-400 hover:text-indigo-300 text-xs font-semibold"
                      >
                        View Doc →
                      </Link>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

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
    </div>
  )
}
