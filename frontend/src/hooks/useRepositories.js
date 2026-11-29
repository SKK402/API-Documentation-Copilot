import { useState, useEffect, useCallback } from 'react'
import apiClient from '../api/client'
import toast from 'react-hot-toast'

export function useRepositories({ page, pageSize, sortBy = 'name', sortOrder = 'asc' } = {}) {
  const [repositories, setRepositories] = useState([])
  const [total, setTotal] = useState(0)
  const [totalPages, setTotalPages] = useState(0)
  const [hasNext, setHasNext] = useState(false)
  const [hasPrevious, setHasPrevious] = useState(false)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)

  const fetchRepositories = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const params = {}
      if (page) params.page = page
      if (pageSize) params.page_size = pageSize
      if (sortBy) params.sort_by = sortBy
      if (sortOrder) params.sort_order = sortOrder
      const { data } = await apiClient.get('/api/v1/repositories', { params })
      if (Array.isArray(data)) {
        setRepositories(data)
        setTotal(data.length)
        setTotalPages(1)
        setHasNext(false)
        setHasPrevious(false)
      } else {
        setRepositories(data.items || [])
        setTotal(data.total || 0)
        setTotalPages(data.total_pages || 0)
        setHasNext(data.has_next || false)
        setHasPrevious(data.has_previous || false)
      }
    } catch (err) {
      setError(err.message)
      toast.error(err.message)
    } finally {
      setLoading(false)
    }
  }, [page, pageSize, sortBy, sortOrder])

  useEffect(() => {
    fetchRepositories()
  }, [fetchRepositories])

  const registerRepository = async (payload) => {
    const { data } = await apiClient.post('/api/v1/repositories', payload)
    await fetchRepositories()
    return data
  }

  const triggerScan = async (repoId) => {
    const { data } = await apiClient.post(`/api/v1/repositories/${repoId}/scan`)
    return data
  }

  const pollJob = async (jobId) => {
    const { data } = await apiClient.get(`/api/v1/jobs/${jobId}`)
    return data
  }

  return {
    repositories,
    total,
    totalPages,
    hasNext,
    hasPrevious,
    loading,
    error,
    fetchRepositories,
    registerRepository,
    triggerScan,
    pollJob,
  }
}
