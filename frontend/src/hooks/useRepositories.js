import { useState, useEffect, useCallback } from 'react'
import apiClient from '../api/client'
import toast from 'react-hot-toast'

export function useRepositories() {
  const [repositories, setRepositories] = useState([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)

  const fetchRepositories = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const { data } = await apiClient.get('/api/v1/repositories')
      setRepositories(data)
    } catch (err) {
      setError(err.message)
      toast.error(err.message)
    } finally {
      setLoading(false)
    }
  }, [])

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

  return { repositories, loading, error, fetchRepositories, registerRepository, triggerScan, pollJob }
}
