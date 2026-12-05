const API_URL = (import.meta.env.VITE_API_URL || 'http://localhost:8000').replace(
  /\/+$/,
  '',
)
const SUPABASE_URL = (import.meta.env.VITE_SUPABASE_URL || '').replace(/\/+$/, '')
const SUPABASE_ANON_KEY = import.meta.env.VITE_SUPABASE_ANON_KEY || ''

async function signIn(email, password) {
  if (!SUPABASE_URL || !SUPABASE_ANON_KEY) {
    throw new Error('Set VITE_SUPABASE_URL and VITE_SUPABASE_ANON_KEY to enable real mode.')
  }

  let response
  try {
    response = await fetch(`${SUPABASE_URL}/auth/v1/token?grant_type=password`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        apikey: SUPABASE_ANON_KEY,
      },
      body: JSON.stringify({ email, password }),
    })
  } catch {
    throw new Error('Could not reach Supabase Auth. Check the Supabase URL and network.')
  }

  const data = await response.json().catch(() => null)
  if (!response.ok || !data?.access_token) {
    throw new Error(data?.msg || data?.message || 'Supabase sign-in failed.')
  }
  return data
}

async function request(path, options = {}) {
  let response
  try {
    response = await fetch(`${API_URL}${path}`, {
      ...options,
      headers: {
        ...(options.body ? { 'Content-Type': 'application/json' } : {}),
        ...options.headers,
      },
    })
  } catch {
    throw new Error(
      `Could not reach the API at ${API_URL}. Check that the backend is running, its CORS settings allow this frontend, and VITE_API_URL is correct.`,
    )
  }

  if (response.status === 204) return null
  const data = await response.json().catch(() => null)
  if (!response.ok) {
    const detail = data?.detail
    throw new Error(
      typeof detail === 'string'
        ? detail
        : `Request failed with status ${response.status}.`,
    )
  }
  return data
}

function queryString(params) {
  return new URLSearchParams(params).toString()
}

export const api = {
  health: () => request('/api/health'),
  dashboard: (month) =>
    request(`/api/dashboard?${queryString(month ? { month } : {})}`),
  transactions: (month) =>
    request(`/api/transactions?${queryString(month ? { month } : {})}`),
  createTransaction: (transaction, accessToken) =>
    request('/api/transactions', {
      method: 'POST',
      body: JSON.stringify(transaction),
      ...(accessToken ? { headers: { Authorization: `Bearer ${accessToken}` } } : {}),
    }),
  deleteTransaction: (id) =>
    request(`/api/transactions/${encodeURIComponent(id)}`, { method: 'DELETE' }),
  compareBudget: (budget) =>
    request('/api/budgets/compare', {
      method: 'POST',
      body: JSON.stringify(budget),
    }),
  insights: (month) =>
    request(`/api/insights?${queryString({ month })}`),
  monthlyReport: (month) =>
    request(`/api/reports/monthly?${queryString({ month })}`),
  budgetAlerts: (month) =>
    request(`/api/budgets/alerts?${queryString({ month })}`),
  saveCategoryBudget: (budget) =>
    request('/api/budgets/categories', {
      method: 'PUT',
      body: JSON.stringify(budget),
    }),
  chat: (message, dataMode, month, accessToken) =>
    request('/api/chat', {
      method: 'POST',
      body: JSON.stringify({ message, data_mode: dataMode, month }),
      ...(accessToken ? { headers: { Authorization: `Bearer ${accessToken}` } } : {}),
    }),
  signIn,
  categorize: (transaction) =>
    request('/api/ai/categorize', {
      method: 'POST',
      body: JSON.stringify(transaction),
    }),
  askAssistant: (question) =>
    request('/api/ai/assistant', {
      method: 'POST',
      body: JSON.stringify({ question }),
    }),
  simulate: (scenario) =>
    request('/api/what-if', {
      method: 'POST',
      body: JSON.stringify(scenario),
    }),
}

export const apiBaseUrl = API_URL
