import { useAuthStore } from '../store/authStore'

export function useAuth() {
  const { user, accessToken, isAuthenticated, setAuth, logout } = useAuthStore()
  return { user, accessToken, isAuthenticated, setAuth, logout }
}
