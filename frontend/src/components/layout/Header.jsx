import { useLocation } from 'react-router-dom'
import { Bell } from 'lucide-react'

const routeLabels = {
  '/dashboard':    'Dashboard',
  '/repositories': 'Repositories',
  '/qa':           'Q&A Workspace',
}

export default function Header() {
  const { pathname } = useLocation()

  const label = Object.entries(routeLabels).find(([key]) => pathname.startsWith(key))?.[1] ?? 'API Doc Copilot'

  return (
    <header className="sticky top-0 z-20 h-14 bg-gray-900/80 backdrop-blur border-b border-gray-800 flex items-center justify-between px-6">
      <h1 className="text-white font-semibold text-base">{label}</h1>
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
