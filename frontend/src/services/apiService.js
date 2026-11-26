import apiClient from '../api/client'

export const AuthService = {
  login: async (credentials) => {
    const { data } = await apiClient.post('/api/v1/auth/login', credentials)
    return data
  },
  getCurrentUser: async () => {
    const { data } = await apiClient.get('/api/v1/auth/me')
    return data
  },
}

export const RepositoryService = {
  list: async () => {
    const { data } = await apiClient.get('/api/v1/repositories')
    return data
  },
  get: async (repoId) => {
    const { data } = await apiClient.get(`/api/v1/repositories/${repoId}`)
    return data
  },
  create: async (payload) => {
    const { data } = await apiClient.post('/api/v1/repositories', payload)
    return data
  },
  triggerScan: async (repoId) => {
    const { data } = await apiClient.post(`/api/v1/repositories/${repoId}/scan`)
    return data
  },
  index: async (repoId, incremental = true) => {
    const { data } = await apiClient.post(`/api/v1/repositories/${repoId}/index`, null, {
      params: { incremental },
    })
    return data
  },
  getIndexStatus: async (repoId) => {
    const { data } = await apiClient.get(`/api/v1/repositories/${repoId}/index/status`)
    return data
  },
}

export const FunctionService = {
  list: async (repoId, params) => {
    const { data } = await apiClient.get(`/api/v1/repositories/${repoId}/functions`, { params })
    return data
  },
  get: async (repoId, functionId) => {
    const { data } = await apiClient.get(`/api/v1/repositories/${repoId}/functions/${functionId}`)
    return data
  },
  approve: async (repoId, functionId) => {
    const { data } = await apiClient.post(`/api/v1/repositories/${repoId}/functions/${functionId}/approve`)
    return data
  },
  regenerate: async (repoId, functionId) => {
    const { data } = await apiClient.post(`/api/v1/repositories/${repoId}/functions/${functionId}/regenerate`)
    return data
  },
}

export const QAService = {
  ask: async (repositoryId, question, options = {}) => {
    const payload = {
      repository_id: repositoryId,
      question,
      top_k: options.top_k || 5,
      file_filter: options.file_filter || null,
      function_filter: options.function_filter || null,
    }
    const { data } = await apiClient.post('/api/v1/qa', payload)
    return data
  },
  getHistory: async (repositoryId, page = 1, pageSize = 20) => {
    const { data } = await apiClient.get('/api/v1/qa/history', {
      params: { repository_id: repositoryId, page, page_size: pageSize },
    })
    return data
  },
  getSession: async (sessionId) => {
    const { data } = await apiClient.get(`/api/v1/qa/${sessionId}`)
    return data
  },
}

export const HealthService = {
  checkHealth: async () => {
    const { data } = await apiClient.get('/health')
    return data
  },
}

export const StalenessService = {
  list: async (params) => {
    const { data } = await apiClient.get('/api/v1/staleness', { params })
    return data
  },
  listFunctions: async (params) => {
    const { data } = await apiClient.get('/api/v1/staleness/functions', { params })
    return data
  },
  listByRepo: async (repoId, isResolved) => {
    const params = isResolved !== undefined ? { is_resolved: isResolved } : {}
    const { data } = await apiClient.get(`/api/v1/staleness/repository/${repoId}`, { params })
    return data
  },
  get: async (flagId) => {
    const { data } = await apiClient.get(`/api/v1/staleness/${flagId}`)
    return data
  },
  getHistory: async (fnId) => {
    const { data } = await apiClient.get(`/api/v1/staleness/function/${fnId}/history`)
    return data
  },
  regenerateFlag: async (flagId) => {
    const { data } = await apiClient.post(`/api/v1/staleness/${flagId}/regenerate`)
    return data
  },
  regenerateFunction: async (fnId) => {
    const { data } = await apiClient.post(`/api/v1/staleness/function/${fnId}/regenerate`)
    return data
  },
  bulkRegenerate: async (repoId) => {
    const { data } = await apiClient.post(`/api/v1/staleness/repository/${repoId}/regenerate-all`)
    return data
  },
  resolve: async (flagId, justification) => {
    const { data } = await apiClient.post(`/api/v1/staleness/${flagId}/resolve`, { justification })
    return data
  },
  override: async (flagId, justification) => {
    const { data } = await apiClient.post(`/api/v1/staleness/${flagId}/override`, { justification })
    return data
  },
}

function triggerDownload(blob, filename) {
  const url = window.URL.createObjectURL(new Blob([blob]))
  const link = document.createElement('a')
  link.href = url
  link.setAttribute('download', filename)
  document.body.appendChild(link)
  link.click()
  link.remove()
  window.URL.revokeObjectURL(url)
}

export const ExportService = {
  downloadFunctionMarkdown: async (functionId, fileName = 'function.md') => {
    const response = await apiClient.get(`/api/v1/export/functions/${functionId}/markdown`, {
      responseType: 'blob',
    })
    triggerDownload(response.data, fileName)
  },
  downloadRepoMarkdown: async (repoId, fileName = 'documentation.md') => {
    const response = await apiClient.get(`/api/v1/export/repositories/${repoId}/markdown`, {
      responseType: 'blob',
    })
    triggerDownload(response.data, fileName)
  },
  downloadOpenAPI: async (repoId, fileName = 'openapi.json') => {
    const response = await apiClient.get(`/api/v1/export/repositories/${repoId}/openapi.json`, {
      responseType: 'blob',
    })
    triggerDownload(response.data, fileName)
  },
  downloadPDFReport: async (repoId, fileName = 'verification-report.pdf') => {
    const response = await apiClient.get(`/api/v1/export/repositories/${repoId}/report.pdf`, {
      responseType: 'blob',
    })
    triggerDownload(response.data, fileName)
  },
}
