import { BrowserRouter, Routes, Route, Navigate } from 'react-router-dom'
import { Toaster } from 'react-hot-toast'
import { useAuthStore } from './store/authStore'
import Layout from './components/layout/Layout'
import Login from './pages/Login'
import Dashboard from './pages/Dashboard'
import Repositories from './pages/Repositories'
import FunctionList from './pages/FunctionList'
import FunctionDetail from './pages/FunctionDetail'
import QAWorkspace from './pages/QAWorkspace'
import TeamActivity from './pages/TeamActivity'
import ChangeDetail from './pages/ChangeDetail'
import GlobalSearch from './pages/GlobalSearch'

function ProtectedRoute({ children }) {
  const isAuthenticated = useAuthStore((s) => s.isAuthenticated)
  if (!isAuthenticated) return <Navigate to="/login" replace />
  return children
}

export default function App() {
  return (
    <BrowserRouter>
      <Toaster
        position="top-right"
        toastOptions={{
          style: {
            background: '#1f2937',
            color: '#f9fafb',
            border: '1px solid #374151',
          },
          success: { iconTheme: { primary: '#22c55e', secondary: '#f9fafb' } },
          error:   { iconTheme: { primary: '#ef4444', secondary: '#f9fafb' } },
        }}
      />
      <Routes>
        <Route path="/login" element={<Login />} />
        <Route path="/" element={<Navigate to="/dashboard" replace />} />
        <Route
          path="/*"
          element={
            <ProtectedRoute>
              <Layout />
            </ProtectedRoute>
          }
        >
          <Route path="dashboard" element={<Dashboard />} />
          <Route path="search" element={<GlobalSearch />} />
          <Route path="repositories" element={<Repositories />} />
          <Route path="repositories/:repoId/functions" element={<FunctionList />} />
          <Route path="repositories/:repoId/functions/:functionId" element={<FunctionDetail />} />
          <Route path="team-activity" element={<TeamActivity />} />
          <Route path="team-activity/:changeId" element={<ChangeDetail />} />
          <Route path="changes/:changeId" element={<ChangeDetail />} />
          <Route path="qa" element={<QAWorkspace />} />
        </Route>
      </Routes>
    </BrowserRouter>
  )
}
