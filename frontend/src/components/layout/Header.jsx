import { useState } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import { Bell, Search } from 'lucide-react'

const routeLabels = {
  '/dashboard':    'Dashboard',
  '/repositories': 'Repositories',
  '/search':        'Global Function Search',
  '/team-activity': 'Team Activity',
  '/qa':           'Q&A Workspace',
}

export default function Header() {
  const { pathname } = useLocation()
  const navigate = useNavigate()
  const [headerQuery, setHeaderQuery] = useState('')

  const label = Object.entries(routeLabels).find(([key]) => pathname.startsWith(key))?.[1] ?? 'API Doc Copilot'

  const handleSearchSubmit = (e) => {
    e.preventDefault()
    if (headerQuery.trim()) {
      navigate(`/search?q=${encodeURIComponent(headerQuery.trim())}`)
    } else {
      navigate('/search')
    }
  }

  return (
    <header className="sticky top-0 z-20 h-14 bg-gray-900/80 backdrop-blur border-b border-gray-800 flex items-center justify-between px-6 gap-4">
      <div className="flex items-center gap-4 flex-1 max-w-xl">
        <h1 className="text-white font-semibold text-base whitespace-nowrap hidden sm:block">{label}</h1>

        {/* Global Search Bar */}
        <form onSubmit={handleSearchSubmit} className="relative flex-1">
          <Search className="w-4 h-4 absolute left-3 top-2.5 text-gray-500" />
          <input
            type="text"
            value={headerQuery}
            onChange={(e) => setHeaderQuery(e.target.value)}
            placeholder="Search all functions across repos (press Enter)..."
            className="w-full pl-9 pr-3 py-1.5 bg-gray-950/70 border border-gray-800 rounded-lg text-xs text-white placeholder-gray-500 focus:outline-none focus:ring-1 focus:ring-indigo-500 transition-all font-mono"
          />
        </form>
      </div>

      <div className="flex items-center gap-3">
        <button
          className="p-2 rounded-lg text-gray-500 hover:text-gray-300 hover:bg-gray-800 transition-colors"
          aria-label="Notifications"
        >
          <Bell className="w-4 h-4" />
        </button>
        <div className="w-7 h-7 rounded-full bg-indigo-600 flex items-center justify-center">
          <span className="text-white text-xs font-bold">U</span>
        </div>
      </div>
    </header>
  )
}
