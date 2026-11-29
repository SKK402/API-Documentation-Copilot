import { ChevronLeft, ChevronRight } from 'lucide-react'

export default function Pagination({
  page = 1,
  pageSize = 10,
  total = 0,
  totalPages = 0,
  hasNext = false,
  hasPrevious = false,
  onPageChange,
  onPageSizeChange,
  pageSizeOptions = [10, 25, 50],
  loading = false,
  className = '',
}) {
  const derivedTotalPages = totalPages || (total > 0 ? Math.ceil(total / pageSize) : 0)

  // Compute pagination range with ellipsis
  const getPageNumbers = () => {
    if (derivedTotalPages <= 7) {
      return Array.from({ length: derivedTotalPages }, (_, i) => i + 1)
    }

    if (page <= 4) {
      return [1, 2, 3, 4, 5, '...', derivedTotalPages]
    }

    if (page >= derivedTotalPages - 3) {
      return [
        1,
        '...',
        derivedTotalPages - 4,
        derivedTotalPages - 3,
        derivedTotalPages - 2,
        derivedTotalPages - 1,
        derivedTotalPages,
      ]
    }

    return [1, '...', page - 1, page, page + 1, '...', derivedTotalPages]
  }

  const startItem = total === 0 ? 0 : (page - 1) * pageSize + 1
  const endItem = Math.min(page * pageSize, total)

  if (total === 0 && !loading) {
    return null
  }

  return (
    <div
      className={`flex flex-col sm:flex-row items-center justify-between gap-4 py-3 px-4 bg-gray-900/60 border border-gray-800 rounded-xl text-xs text-gray-400 ${className}`}
    >
      {/* Result Count & Page Size */}
      <div className="flex items-center gap-4">
        <span>
          Showing <span className="font-semibold text-white">{startItem}</span> to{' '}
          <span className="font-semibold text-white">{endItem}</span> of{' '}
          <span className="font-semibold text-white">{total}</span> results
        </span>

        {onPageSizeChange && (
          <div className="flex items-center gap-1.5 border-l border-gray-800 pl-4">
            <span>Per page:</span>
            <select
              value={pageSize}
              disabled={loading}
              onChange={(e) => onPageSizeChange(Number(e.target.value))}
              className="bg-gray-950 border border-gray-800 rounded-md text-gray-200 px-2 py-1 focus:outline-none focus:ring-1 focus:ring-indigo-500 disabled:opacity-50"
            >
              {pageSizeOptions.map((sz) => (
                <option key={sz} value={sz}>
                  {sz}
                </option>
              ))}
            </select>
          </div>
        )}
      </div>

      {/* Navigation Controls */}
      <div className="flex items-center gap-1.5">
        <button
          onClick={() => onPageChange(page - 1)}
          disabled={!hasPrevious && page <= 1 || loading}
          className="flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-gray-800 bg-gray-950 text-gray-300 hover:bg-gray-800 hover:text-white disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
          aria-label="Previous page"
        >
          <ChevronLeft className="w-3.5 h-3.5" />
          <span className="hidden sm:inline">Prev</span>
        </button>

        {/* Page Buttons */}
        <div className="flex items-center gap-1">
          {getPageNumbers().map((pNum, idx) => {
            if (pNum === '...') {
              return (
                <span key={`ellipsis-${idx}`} className="px-2 py-1 text-gray-600 select-none">
                  …
                </span>
              )
            }
            const isActive = pNum === page
            return (
              <button
                key={pNum}
                onClick={() => onPageChange(pNum)}
                disabled={loading}
                className={`w-8 h-8 rounded-lg text-xs font-medium transition-colors ${
                  isActive
                    ? 'bg-indigo-600 text-white font-semibold shadow-sm'
                    : 'bg-gray-950 border border-gray-800 text-gray-400 hover:text-white hover:bg-gray-800'
                } disabled:opacity-50`}
              >
                {pNum}
              </button>
            )
          })}
        </div>

        <button
          onClick={() => onPageChange(page + 1)}
          disabled={!hasNext && page >= derivedTotalPages || loading}
          className="flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-gray-800 bg-gray-950 text-gray-300 hover:bg-gray-800 hover:text-white disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
          aria-label="Next page"
        >
          <span className="hidden sm:inline">Next</span>
          <ChevronRight className="w-3.5 h-3.5" />
        </button>
      </div>
    </div>
  )
}
