import { useState, useEffect, useCallback } from 'react'
import apiClient from '../api/client'
import toast from 'react-hot-toast'

export function useFunctions(repoId, { page = 1, pageSize = 20, search = '', status = '' } = {}) {
  const [functions, setFunctions] = useState([])
  const [total, setTotal] = useState(0)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)

  const fetchFunctions = useCallback(async () => {
    if (!repoId) return
    setLoading(true)
    setError(null)
    try {
      const params = { page, page_size: pageSize }
      if (search) params.search = search
      if (status) params.status = status
      const { data } = await apiClient.get(`/api/v1/repositories/${repoId}/functions`, { params })
      setFunctions(data.items ?? data)
      setTotal(data.total ?? (data.items ?? data).length)
    } catch (err) {
      setError(err.message)
      toast.error(err.message)
    } finally {
      setLoading(false)
    }
  }, [repoId, page, pageSize, search, status])

  useEffect(() => {
    fetchFunctions()
  }, [fetchFunctions])

  return { functions, total, loading, error, refetch: fetchFunctions }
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
