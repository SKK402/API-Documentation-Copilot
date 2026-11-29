import { useState, useEffect, useRef, useCallback } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import {
  Search,
  Code2,
  GitBranch,
  ArrowRight,
  ShieldCheck,
  AlertTriangle,
  RotateCw,
  Clock,
  FileCode,
  X,
} from 'lucide-react'
import { FunctionService, RepositoryService } from '../services/apiService'
import Pagination from '../components/common/Pagination'
import toast from 'react-hot-toast'

export default function GlobalSearch() {
  const [searchParams, setSearchParams] = useSearchParams()
  const initialQuery = searchParams.get('q') || ''

  const [query, setQuery] = useState(initialQuery)
  const [debouncedQuery, setDebouncedQuery] = useState(initialQuery)
  const [repositories, setRepositories] = useState([])
  const [selectedRepo, setSelectedRepo] = useState(searchParams.get('repository_id') || '')
  const [statusFilter, setStatusFilter] = useState(searchParams.get('status') || '')
  const [confidenceFilter, setConfidenceFilter] = useState(searchParams.get('confidence') || '')
  const [functionTypeFilter, setFunctionTypeFilter] = useState(searchParams.get('function_type') || '')
  const [sortBy, setSortBy] = useState(searchParams.get('sort_by') || 'name')
  const [sortOrder, setSortOrder] = useState(searchParams.get('sort_order') || 'asc')

  const [page, setPage] = useState(Number(searchParams.get('page')) || 1)
  const [pageSize, setPageSize] = useState(Number(searchParams.get('page_size')) || 10)

  const [results, setResults] = useState([])
  const [total, setTotal] = useState(0)
  const [totalPages, setTotalPages] = useState(0)
  const [hasNext, setHasNext] = useState(false)
  const [hasPrevious, setHasPrevious] = useState(false)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState(null)

  const abortControllerRef = useRef(null)

  // Load available repositories for filtering
  useEffect(() => {
    async function loadRepos() {
      try {
        const data = await RepositoryService.list()
        const items = Array.isArray(data) ? data : data.items || []
        setRepositories(items)
      } catch (err) {
        console.error('Could not load repositories list for search filter:', err)
      }
    }
    loadRepos()
  }, [])

  // Sync state if URL search params change externally (e.g. from header search bar)
  useEffect(() => {
    const qParam = searchParams.get('q')
    if (qParam !== null && qParam !== query) {
      setQuery(qParam)
      setDebouncedQuery(qParam)
    }
  }, [searchParams, query])

  // Debounce search query typing by 300ms
  useEffect(() => {
    const timer = setTimeout(() => {
      setDebouncedQuery(query)
      setPage(1)
    }, 300)
    return () => clearTimeout(timer)
  }, [query])

  // Perform search with abort controller to cancel outdated requests
  const executeSearch = useCallback(async () => {
    if (abortControllerRef.current) {
      abortControllerRef.current.abort()
    }
    const controller = new AbortController()
    abortControllerRef.current = controller

    setLoading(true)
    setError(null)

    try {
      const params = {
        page,
        page_size: pageSize,
        sort_by: sortBy,
        sort_order: sortOrder,
      }
      if (debouncedQuery.trim()) params.q = debouncedQuery.trim()
      if (selectedRepo) params.repository_id = selectedRepo
      if (statusFilter) params.status = statusFilter
      if (confidenceFilter) params.confidence = confidenceFilter
      if (functionTypeFilter) params.function_type = functionTypeFilter

      // Update URL query parameters for bookmarking & sharing
      const urlParams = new URLSearchParams()
      if (debouncedQuery.trim()) urlParams.set('q', debouncedQuery.trim())
      if (selectedRepo) urlParams.set('repository_id', selectedRepo)
      if (statusFilter) urlParams.set('status', statusFilter)
      if (confidenceFilter) urlParams.set('confidence', confidenceFilter)
      if (functionTypeFilter) urlParams.set('function_type', functionTypeFilter)
      if (sortBy !== 'name') urlParams.set('sort_by', sortBy)
      if (sortOrder !== 'asc') urlParams.set('sort_order', sortOrder)
      if (page > 1) urlParams.set('page', String(page))
      if (pageSize !== 10) urlParams.set('page_size', String(pageSize))
      setSearchParams(urlParams, { replace: true })

      const data = await FunctionService.search(params, { signal: controller.signal })

      setResults(data.items || [])
      setTotal(data.total || 0)
      setTotalPages(data.total_pages || 0)
      setHasNext(data.has_next || false)
      setHasPrevious(data.has_previous || false)
      setLoading(false)
    } catch (err) {
      // If this controller was already replaced by a newer query, ignore silently
      if (controller.signal.aborted) return
      // Axios cancel / browser abort errors — also ignore silently
      if (
        err.name === 'CanceledError' ||
        err.name === 'AbortError' ||
        err.code === 'ERR_CANCELED' ||
        err.message === 'canceled'
      ) {
        return   // leave loading=true; the next search request will clear it
      }
      setError(err.response?.data?.detail || err.message || 'Search failed')
      toast.error('Search request failed')
      setLoading(false)
    }
  }, [debouncedQuery, selectedRepo, statusFilter, confidenceFilter, functionTypeFilter, sortBy, sortOrder, page, pageSize, setSearchParams])

  useEffect(() => {
    executeSearch()
  }, [executeSearch])

  const handleClearFilters = () => {
    setQuery('')
    setDebouncedQuery('')
    setSelectedRepo('')
    setStatusFilter('')
    setConfidenceFilter('')
    setFunctionTypeFilter('')
    setSortBy('name')
    setSortOrder('asc')
    setPage(1)
  }

  const hasActiveFilters = Boolean(
    query || selectedRepo || statusFilter || confidenceFilter || functionTypeFilter || sortBy !== 'name' || sortOrder !== 'asc'
  )

  return (
    <div className="space-y-6 max-w-7xl mx-auto">
      {/* Header */}
      <div>
        <h2 className="text-2xl font-bold text-white flex items-center gap-2">
          <Search className="w-6 h-6 text-indigo-400" />
          Global Function Search
        </h2>
        <p className="text-sm text-gray-400 mt-1">
          Search, filter, and inspect functions across all authorized repositories by name, signature, parameters, or file path.
        </p>
      </div>

      {/* Main Search Bar */}
      <div className="bg-gray-900 border border-gray-800 rounded-2xl p-4 shadow-xl">
        <div className="relative">
          <Search className="w-5 h-5 absolute left-3.5 top-3.5 text-gray-400" />
          <input
            type="text"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search by function name, signature, parameter name, class name, repo, or file path..."
            className="w-full pl-11 pr-10 py-3 bg-gray-950 border border-gray-800 rounded-xl text-sm text-white placeholder-gray-500 focus:outline-none focus:ring-2 focus:ring-indigo-500 transition-all font-mono"
          />
          {query && (
            <button
              onClick={() => {
                setQuery('')
                setDebouncedQuery('')
                setPage(1)
              }}
              className="absolute right-3 top-3.5 text-gray-400 hover:text-white"
            >
              <X className="w-4 h-4" />
            </button>
          )}
        </div>

        {/* Filter & Sort Controls Grid */}
        <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-5 gap-3 mt-4 pt-3 border-t border-gray-800/80 text-xs">
          {/* Repository Filter */}
          <div>
            <label className="block text-[11px] font-medium text-gray-400 mb-1">Repository</label>
            <select
              value={selectedRepo}
              onChange={(e) => {
                setSelectedRepo(e.target.value)
                setPage(1)
              }}
              className="w-full bg-gray-950 border border-gray-800 rounded-lg py-2 px-2.5 text-gray-300 focus:outline-none focus:ring-1 focus:ring-indigo-500"
            >
              <option value="">All Repositories</option>
              {repositories.map((repo) => (
                <option key={repo.id} value={repo.id}>
                  {repo.name}
                </option>
              ))}
            </select>
          </div>

          {/* Documentation Status Filter */}
          <div>
            <label className="block text-[11px] font-medium text-gray-400 mb-1">Doc Status</label>
            <select
              value={statusFilter}
              onChange={(e) => {
                setStatusFilter(e.target.value)
                setPage(1)
              }}
              className="w-full bg-gray-950 border border-gray-800 rounded-lg py-2 px-2.5 text-gray-300 focus:outline-none focus:ring-1 focus:ring-indigo-500"
            >
              <option value="">All Statuses</option>
              <option value="READY">Ready / Approved</option>
              <option value="REVIEW">Needs Review</option>
              <option value="STALE">Stale</option>
              <option value="FLAGGED">Flagged</option>
              <option value="MISSING">Missing / Pending</option>
            </select>
          </div>

          {/* Critic Confidence Filter */}
          <div>
            <label className="block text-[11px] font-medium text-gray-400 mb-1">Critic Confidence</label>
            <select
              value={confidenceFilter}
              onChange={(e) => {
                setConfidenceFilter(e.target.value)
                setPage(1)
              }}
              className="w-full bg-gray-950 border border-gray-800 rounded-lg py-2 px-2.5 text-gray-300 focus:outline-none focus:ring-1 focus:ring-indigo-500"
            >
              <option value="">All Confidence Levels</option>
              <option value="HIGH">High Confidence</option>
              <option value="MEDIUM">Medium Confidence</option>
              <option value="LOW">Low Confidence</option>
            </select>
          </div>

          {/* Function Type Filter */}
          <div>
            <label className="block text-[11px] font-medium text-gray-400 mb-1">Function Type</label>
            <select
              value={functionTypeFilter}
              onChange={(e) => {
                setFunctionTypeFilter(e.target.value)
                setPage(1)
              }}
              className="w-full bg-gray-950 border border-gray-800 rounded-lg py-2 px-2.5 text-gray-300 focus:outline-none focus:ring-1 focus:ring-indigo-500"
            >
              <option value="">All Types</option>
              <option value="function">Function</option>
              <option value="method">Method</option>
              <option value="async function">Async Function</option>
            </select>
          </div>

          {/* Sorting */}
          <div>
            <label className="block text-[11px] font-medium text-gray-400 mb-1">Sort By</label>
            <div className="flex gap-1.5">
              <select
                value={sortBy}
                onChange={(e) => {
                  setSortBy(e.target.value)
                  setPage(1)
                }}
                className="w-full bg-gray-950 border border-gray-800 rounded-lg py-2 px-2.5 text-gray-300 focus:outline-none focus:ring-1 focus:ring-indigo-500"
              >
                <option value="name">Name</option>
                <option value="repository_name">Repository</option>
                <option value="updated_at">Last Updated</option>
                <option value="status">Status</option>
              </select>
              <button
                onClick={() => setSortOrder(sortOrder === 'asc' ? 'desc' : 'asc')}
                className="px-2.5 py-2 bg-gray-950 border border-gray-800 rounded-lg text-gray-300 hover:text-white hover:bg-gray-800"
                title={`Sort order: ${sortOrder.toUpperCase()}`}
              >
                {sortOrder.toUpperCase()}
              </button>
            </div>
          </div>
        </div>

        {hasActiveFilters && (
          <div className="flex items-center justify-between pt-3 mt-3 border-t border-gray-800/60 text-xs text-gray-400">
            <span>Filtering applied</span>
            <button
              onClick={handleClearFilters}
              className="text-indigo-400 hover:text-indigo-300 flex items-center gap-1 font-medium"
            >
              <RotateCw className="w-3 h-3" /> Reset all filters
            </button>
          </div>
        )}
      </div>

      {/* Results Header */}
      <div className="flex items-center justify-between text-xs text-gray-400">
        <span>
          Found <span className="font-semibold text-white">{total}</span> matching function
          {total === 1 ? '' : 's'}
        </span>
        {loading && (
          <span className="flex items-center gap-1.5 text-indigo-400">
            <RotateCw className="w-3.5 h-3.5 animate-spin" /> Searching...
          </span>
        )}
      </div>

      {/* Results List */}
      <div className="space-y-3">
        {loading && results.length === 0 ? (
          <div className="bg-gray-900 border border-gray-800 rounded-2xl p-12 text-center text-gray-500">
            <RotateCw className="w-8 h-8 animate-spin text-indigo-500 mx-auto mb-3" />
            <p className="text-sm font-medium text-gray-300">Searching repositories...</p>
          </div>
        ) : error ? (
          <div className="bg-rose-950/20 border border-rose-800/40 rounded-2xl p-8 text-center text-rose-300">
            <AlertTriangle className="w-8 h-8 text-rose-400 mx-auto mb-2" />
            <p className="text-sm font-semibold">{error}</p>
            <button
              onClick={executeSearch}
              className="mt-3 px-4 py-2 bg-rose-600/30 border border-rose-500/50 hover:bg-rose-600/50 text-white rounded-lg text-xs"
            >
              Try Again
            </button>
          </div>
        ) : results.length === 0 ? (
          <div className="bg-gray-900 border border-gray-800 rounded-2xl p-12 text-center text-gray-500">
            <Code2 className="w-10 h-10 mx-auto mb-3 opacity-30 text-indigo-400" />
            <h3 className="text-base font-semibold text-gray-300">No matching functions found</h3>
            <p className="text-xs text-gray-500 mt-1 max-w-sm mx-auto">
              No functions matched your query or filters. Try broadening your keywords or removing filters.
            </p>
            {hasActiveFilters && (
              <button
                onClick={handleClearFilters}
                className="mt-4 px-4 py-2 bg-gray-800 hover:bg-gray-700 text-gray-200 rounded-lg text-xs font-medium border border-gray-700"
              >
                Clear Filters
              </button>
            )}
          </div>
        ) : (
          results.map((fn) => {
            const isApproved = fn.status === 'READY' || fn.status === 'APPROVED'
            const isStale = fn.status === 'STALE'
            const isFlagged = fn.status === 'FLAGGED'

            return (
              <div
                key={fn.id}
                className="bg-gray-900 border border-gray-800 hover:border-gray-700 rounded-2xl p-5 transition-all shadow-md hover:shadow-indigo-950/20 group"
              >
                <div className="flex flex-col md:flex-row md:items-start justify-between gap-4">
                  <div className="space-y-2 flex-1 min-w-0">
                    {/* Function Name and Repository Badges */}
                    <div className="flex flex-wrap items-center gap-2">
                      <h3 className="text-base font-bold font-mono text-white group-hover:text-indigo-300 transition-colors flex items-center gap-1.5">
                        <Code2 className="w-4 h-4 text-indigo-400 shrink-0" />
                        {fn.class_name ? `${fn.class_name}.${fn.name}` : fn.name}
                      </h3>

                      {/* Repository Badge */}
                      <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-xs font-medium bg-gray-800 text-gray-300 border border-gray-700">
                        <GitBranch className="w-3 h-3 text-indigo-400" />
                        {fn.repository_name}
                      </span>

                      {/* Type Badge */}
                      <span className="px-2 py-0.5 rounded text-[11px] font-mono bg-indigo-950/60 text-indigo-300 border border-indigo-800/40">
                        {fn.function_type}
                      </span>

                      {/* Status Badge */}
                      <span
                        className={`inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-xs font-semibold ${
                          isApproved
                            ? 'bg-emerald-500/10 text-emerald-400 border border-emerald-500/20'
                            : isStale
                            ? 'bg-amber-500/20 text-amber-300 border border-amber-500/40'
                            : isFlagged
                            ? 'bg-rose-500/20 text-rose-300 border border-rose-500/40'
                            : 'bg-gray-800 text-gray-400 border border-gray-700'
                        }`}
                      >
                        {isStale && <AlertTriangle className="w-3 h-3 text-amber-400" />}
                        {fn.status}
                      </span>

                      {/* Critic Confidence Badge */}
                      {fn.confidence && (
                        <span
                          className={`inline-flex items-center gap-1 px-2 py-0.5 rounded text-[11px] font-medium ${
                            fn.confidence === 'HIGH'
                              ? 'bg-emerald-950/40 text-emerald-400 border border-emerald-800/50'
                              : fn.confidence === 'MEDIUM'
                              ? 'bg-amber-950/40 text-amber-300 border border-amber-800/50'
                              : 'bg-rose-950/40 text-rose-300 border border-rose-800/50'
                          }`}
                        >
                          <ShieldCheck className="w-3 h-3" />
                          Critic: {fn.confidence}
                        </span>
                      )}
                    </div>

                    {/* Complete Signature Code Box */}
                    <div className="bg-gray-950 border border-gray-800/80 rounded-lg px-3 py-2 font-mono text-xs text-indigo-200 overflow-x-auto">
                      <code>{fn.signature}</code>
                    </div>

                    {/* Short Description */}
                    {fn.description && (
                      <p className="text-xs text-gray-300 line-clamp-2 leading-relaxed">
                        {fn.description}
                      </p>
                    )}

                    {/* File Path and Last Updated Footer */}
                    <div className="flex flex-wrap items-center gap-4 text-xs text-gray-500 pt-1">
                      <span className="flex items-center gap-1 font-mono text-gray-400">
                        <FileCode className="w-3.5 h-3.5 text-gray-500" />
                        {fn.file_path} (L{fn.line_start}–L{fn.line_end})
                      </span>
                      {fn.last_updated && (
                        <span className="flex items-center gap-1">
                          <Clock className="w-3.5 h-3.5" />
                          Updated: {new Date(fn.last_updated).toLocaleDateString()}
                        </span>
                      )}
                    </div>
                  </div>

                  {/* Open Function Button */}
                  <div className="shrink-0 flex items-center md:self-center">
                    <Link
                      to={`/repositories/${fn.repository_id}/functions/${fn.id}`}
                      className="flex items-center gap-1.5 px-4 py-2 bg-indigo-600 hover:bg-indigo-700 text-white rounded-xl text-xs font-semibold shadow-md transition-all group-hover:shadow-indigo-600/30"
                    >
                      <span>Open Function</span>
                      <ArrowRight className="w-3.5 h-3.5" />
                    </Link>
                  </div>
                </div>
              </div>
            )
          })
        )}
      </div>

      {/* Pagination Controls */}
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
