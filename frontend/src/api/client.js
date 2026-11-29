import axios from 'axios'
import { useAuthStore } from '../store/authStore'

const baseURL = import.meta.env.VITE_API_URL || 'http://localhost:8000'

const apiClient = axios.create({
  baseURL,
  headers: { 'Content-Type': 'application/json' },
})

// Request interceptor: attach JWT
apiClient.interceptors.request.use(
  (config) => {
    const token = localStorage.getItem('access_token')
    if (token) {
      config.headers.Authorization = `Bearer ${token}`
    }
    return config
  },
  (error) => Promise.reject(error)
)

// Response interceptor: handle errors & token refresh
apiClient.interceptors.response.use(
  (response) => response,
  async (error) => {
    // ── Abort / Cancel errors: pass through untouched so callers can detect them ──
    if (
      error.name === 'CanceledError' ||
      error.code === 'ERR_CANCELED' ||
      error.message === 'canceled'
    ) {
      return Promise.reject(error)
    }

    const originalRequest = error.config
    const isLoginEndpoint = originalRequest?.url?.includes('/auth/login')
    const isRefreshEndpoint = originalRequest?.url?.includes('/auth/refresh')

    if (error.response?.status === 401 && !isLoginEndpoint && !isRefreshEndpoint && !originalRequest?._retry) {
      originalRequest._retry = true
      const refreshToken = localStorage.getItem('refresh_token')
      if (refreshToken) {
        try {
          const { data } = await axios.post(`${baseURL}/api/v1/auth/refresh`, {
            refresh_token: refreshToken,
          })
          if (data?.access_token) {
            localStorage.setItem('access_token', data.access_token)
            if (data.refresh_token) {
              localStorage.setItem('refresh_token', data.refresh_token)
            }
            useAuthStore.getState().setTokens(data.access_token, data.refresh_token)
            originalRequest.headers.Authorization = `Bearer ${data.access_token}`
            return apiClient(originalRequest)
          }
        } catch (refreshErr) {
          localStorage.removeItem('access_token')
          localStorage.removeItem('refresh_token')
          localStorage.removeItem('auth-storage')
          window.location.href = '/login'
          return Promise.reject(refreshErr)
        }
      } else {
        localStorage.removeItem('access_token')
        localStorage.removeItem('refresh_token')
        localStorage.removeItem('auth-storage')
        window.location.href = '/login'
      }
    }

    const message =
      error.response?.data?.detail ||
      error.response?.data?.message ||
      error.message ||
      'An unexpected error occurred'
    return Promise.reject(new Error(typeof message === 'string' ? message : JSON.stringify(message)))
  }
)

export default apiClient
