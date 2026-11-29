import { useState } from 'react'
import { QAService, RepositoryService } from '../services/apiService'
import toast from 'react-hot-toast'

export function useQA() {
  const [sessions, setSessions] = useState([])
  const [loading, setLoading] = useState(false)
  const [indexStatus, setIndexStatus] = useState(null)
  const [indexing, setIndexing] = useState(false)
  const [error, setError] = useState(null)

  const fetchHistory = async (repoId) => {
    if (!repoId) return
    setError(null)
    try {
      const data = await QAService.getHistory(repoId)
      if (data?.items) {
        setSessions(data.items.slice().reverse())
      }
    } catch (err) {
      // Fallback to legacy path if query parameter is not supported by legacy backend
      try {
        const sessionData = await QAService.getSession(repoId)
        if (sessionData) setSessions([sessionData])
      } catch (_inner) {
        // Ignore initial history failure
      }
    }
  }

  const fetchIndexStatus = async (repoId) => {
    if (!repoId) return
    try {
      const statusData = await RepositoryService.getIndexStatus(repoId)
      setIndexStatus(statusData)
      return statusData
    } catch (err) {
      console.warn('Could not fetch index status:', err)
    }
  }

  const indexRepo = async (repoId) => {
    if (!repoId) return
    setIndexing(true)
    setError(null)
    try {
      const res = await RepositoryService.index(repoId)
      toast.success(`Indexed ${res.indexed_count || 0} functions into vector storage`)
      await fetchIndexStatus(repoId)
      return res
    } catch (err) {
      const msg = err.response?.data?.detail || err.message || 'Indexing failed'
      toast.error(msg)
      setError(msg)
      throw err
    } finally {
      setIndexing(false)
    }
  }

  const ask = async (repoId, question, options = {}) => {
    setLoading(true)
    setError(null)
    try {
      const data = await QAService.ask(repoId, question, options)
      setSessions((prev) => [...prev, data])
      return data
    } catch (err) {
      const msg = err.response?.data?.detail || err.message || 'Failed to submit question'
      toast.error(msg)
      setError(msg)
      throw err
    } finally {
      setLoading(false)
    }
  }

  const clearSessions = () => {
    setSessions([])
    setError(null)
  }

  return {
    sessions,
    loading,
    error,
    indexStatus,
    indexing,
    ask,
    clearSessions,
    fetchHistory,
    fetchIndexStatus,
    indexRepo,
  }
}
