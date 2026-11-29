import { useState, useEffect, useCallback } from 'react'
import apiClient from '../api/client'
import toast from 'react-hot-toast'

export function useFunctions(repoId, { page = 1, pageSize = 10, search = '', status = '', sortBy = 'name', sortOrder = 'asc' } = {}) {
  const [functions, setFunctions] = useState([])
  const [total, setTotal] = useState(0)
  const [totalPages, setTotalPages] = useState(0)
  const [hasNext, setHasNext] = useState(false)
  const [hasPrevious, setHasPrevious] = useState(false)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)

  const fetchFunctions = useCallback(async () => {
    if (!repoId) return
    setLoading(true)
    setError(null)
    try {
      const params = { page, page_size: pageSize, sort_by: sortBy, sort_order: sortOrder }
      if (search) params.search = search
      if (status) params.status = status
      const { data } = await apiClient.get(`/api/v1/repositories/${repoId}/functions`, { params })
      const items = data.items ?? (Array.isArray(data) ? data : [])
      setFunctions(items)
      const count = data.total ?? items.length
      setTotal(count)
      setTotalPages(data.total_pages ?? Math.ceil(count / pageSize))
      setHasNext(data.has_next ?? (page < Math.ceil(count / pageSize)))
      setHasPrevious(data.has_previous ?? (page > 1))
    } catch (err) {
      setError(err.message)
      toast.error(err.message)
    } finally {
      setLoading(false)
    }
  }, [repoId, page, pageSize, search, status, sortBy, sortOrder])

  useEffect(() => {
    fetchFunctions()
  }, [fetchFunctions])

  return { functions, total, totalPages, hasNext, hasPrevious, loading, error, refetch: fetchFunctions }
}

export function useFunction(repoId, functionId) {
  const [fn, setFn] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)

  const fetchFunction = useCallback(async () => {
    if (!repoId || !functionId) return
    setLoading(true)
    setError(null)
    try {
      const { data } = await apiClient.get(`/api/v1/repositories/${repoId}/functions/${functionId}`)
      setFn(data)
    } catch (err) {
      setError(err.message)
      toast.error(err.message)
    } finally {
      setLoading(false)
    }
  }, [repoId, functionId])

  useEffect(() => {
    fetchFunction()
  }, [fetchFunction])

  const approveDoc = async () => {
    const { data } = await apiClient.post(`/api/v1/repositories/${repoId}/functions/${functionId}/approve`)
    await fetchFunction()
    return data
  }

  const regenerateDoc = async () => {
    const { data } = await apiClient.post(`/api/v1/repositories/${repoId}/functions/${functionId}/regenerate`)
    await fetchFunction()
    return data
  }

  return { fn, loading, error, refetch: fetchFunction, approveDoc, regenerateDoc }
}
