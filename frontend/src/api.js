import { signIn } from './auth'

export function resolveApiBase(configured, production) {
  const value = configured?.trim() || (production ? '' : 'http://localhost:8000')
  try {
    const parsed = new URL(value)
    if (!['http:', 'https:'].includes(parsed.protocol) || parsed.pathname !== '/' ||
        parsed.username || parsed.password || parsed.search || parsed.hash) return ''
    return parsed.origin
  } catch {
    return ''
  }
}

const API_URL = resolveApiBase(import.meta.env.VITE_API_URL, import.meta.env.PROD)
const DEMO_KEY = 'finx-demo-session'
export const demoSessionEvents = new EventTarget()
let demoOpening
async function openDemo() {
  if (!globalThis.sessionStorage || globalThis.sessionStorage.getItem(DEMO_KEY)) return
  demoOpening ??= request('/api/demo/session', {method:'POST'})
    .then(({token})=>globalThis.sessionStorage?.setItem(DEMO_KEY,token))
    .finally(()=>{demoOpening=undefined})
  await demoOpening
}
async function request(path, options = {}, retry = true) {
  const demo = path.startsWith('/api/demo/') && path !== '/api/demo/session'
    || path.startsWith('/api/ml/') && !path.includes('data_mode=real')
    || path === '/api/chat' && JSON.parse(options.body || '{}').data_mode === 'demo'
  const storage = globalThis.sessionStorage
  if (demo) await openDemo()
  const token = demo ? storage?.getItem(DEMO_KEY) : null
  if (!API_URL) throw new Error('Set VITE_API_URL to the FinX API origin and rebuild the frontend.')
  let response
  try {
    response = await fetch(`${API_URL}${path}`, {
      ...options,
      headers: {
        ...(options.body ? { 'Content-Type': 'application/json' } : {}),
        ...options.headers,
        ...(token ? {'X-FinX-Demo-Session': token} : {}),
      },
    })
  } catch {
    throw new Error(
      `Could not reach the API at ${API_URL}. Check that the backend is running, its CORS settings allow this frontend, and VITE_API_URL is correct.`,
    )
  }

  const safeToRetry = !options.method || options.method === 'GET'
    || ['/api/chat', '/api/demo/what-if', '/api/demo/transactions/draft',
      '/api/demo/transactions/import-preview'].includes(path)
  if (response.status === 204) return null
  const data = await response.json().catch(() => null)
  if (!response.ok) {
    if (token && response.status === 410 && data?.code === 'demo_session_expired') {
      if (storage.getItem(DEMO_KEY) === token) {
        storage.removeItem(DEMO_KEY)
        demoSessionEvents.dispatchEvent(new Event('expired'))
      }
      if (retry && safeToRetry) return request(path, options, false)
    }
    const detail = data?.detail
    throw new Error(
      typeof detail === 'string'
        ? detail
        : `Request failed with status ${response.status}.`,
    )
  }
  if (token && storage.getItem(DEMO_KEY) !== token) {
    if (retry && safeToRetry) return request(path, options, false)
    throw new Error('The demo session changed. Refresh the dashboard and review the current data.')
  }
  return data
}

function queryString(params) {
  return new URLSearchParams(params).toString()
}

const organizationHeaders = ({ token, organization }) => ({
  Authorization: `Bearer ${token}`,
  'X-FinX-Organization': organization,
})

function companyRequest(workspace, path, method = 'GET', data) {
  return request('/api/company' + path, {
    method, headers: organizationHeaders(workspace),
    ...(data === undefined ? {} : { body: JSON.stringify(data) }),
  })
}

export const api = {
  companyConfig: (workspace) => companyRequest(workspace, '/config'),
  companyOverview: (workspace, month) => companyRequest(workspace, '/overview?' + queryString({ month })),
  companyReport: (workspace, month) => companyRequest(workspace, '/report?' + queryString({ month })),
  companyTransactions: (month, workspace) => companyRequest(workspace, '/transactions?' + queryString({ month })),
  companySave: (workspace, id, data) => companyRequest(workspace, id ? '/transactions/' + encodeURIComponent(id) : '/transactions', id ? 'PUT' : 'POST', data),
  companyDelete: (workspace, id) => companyRequest(workspace, '/transactions/' + encodeURIComponent(id), 'DELETE'),
  companyBudget: (workspace, data) => companyRequest(workspace, '/budgets', 'PUT', data),
  companyAnalyst: (workspace, data) => companyRequest(workspace, '/analyst', 'POST', data),
  companyScenario: (workspace, data) => companyRequest(workspace, '/what-if', 'POST', data),
  companyPredictions: (workspace, month, department_id) => companyRequest(workspace, '/predictions?' + queryString({ month, department_id })),
  companyImportTemplate: () => API_URL ? API_URL + '/api/company/import/template' : '',
  companyImportPreview: (workspace, content) => companyRequest(workspace, '/import/preview', 'POST', { content }),
  companyImportConfirm: (workspace, content, confirmation) => companyRequest(workspace, '/import/confirm', 'POST', { content, confirmation }),
  transactionDraft: (workspace, data) => workspace ? companyRequest(workspace, '/transactions/draft', 'POST', data)
    : request('/api/demo/transactions/draft', {method:'POST', body:JSON.stringify(data)}),
  demoImportPreview: content => request('/api/demo/transactions/import-preview', {method:'POST',body:JSON.stringify({content})}),
  demoConfig: () => request('/api/demo/config'),
  demoSave: (id, data) => request('/api/demo/transactions' + (id ? '/' + encodeURIComponent(id) : ''),
    {method:id?'PUT':'POST',body:JSON.stringify(data)}),
  demoRemove: id => request('/api/demo/transactions/'+encodeURIComponent(id),{method:'DELETE'}),
  demoImportConfirm: content => request('/api/demo/transactions/import-confirm',{method:'POST',body:JSON.stringify({content})}),
  demoOverview: (month) => request(`/api/demo/overview?${queryString({ month })}`),
  demoTransactions: (month) => request(`/api/demo/transactions?${queryString({ month })}`),
  demoDepartments: (month) => request(`/api/demo/departments?${queryString({ month })}`),
  demoReport: (month, period = "month") => request(`/api/demo/report?${queryString(period === "month" ? {month} : {month,period})}`),
  demoScenario: (scenario) => request('/api/demo/what-if', {
    method: 'POST',
    body: JSON.stringify(scenario),
  }),
  forecastDashboard: (department, as_of, narrative = false) =>
    request('/api/demo/forecast-dashboard?' + queryString({department, as_of, narrative})),
  forecasts: (department, asOf) => request(`/api/ml/forecasts?${queryString({ department, as_of: asOf, data_mode: 'demo' })}`),
  anomalies: (department, month, limit = 25) => request(`/api/ml/anomalies?${queryString({ department, month, limit, data_mode: 'demo' })}`),
  predictiveBudget: (department, asOf) => request(`/api/ml/budget-alerts?${queryString({ department, as_of: asOf, data_mode: 'demo' })}`),
  modelPerformance: () => request('/api/ml/performance'),
  account: (token) => request('/api/company/account', { headers: { Authorization: `Bearer ${token}` } }),
  session: (token) => request('/api/session', { headers: { Authorization: `Bearer ${token}` } }),
  realTransactions: async (month, workspace) => ({
    transactions: await request(`/api/transactions?${queryString({ month })}`, { headers: organizationHeaders(workspace) }),
  }),
  saveRealTransaction: (workspace, id, transaction) => request(id ? `/api/transactions/${encodeURIComponent(id)}` : '/api/transactions', {
    method: id ? 'PUT' : 'POST',
    headers: organizationHeaders(workspace),
    body: JSON.stringify(transaction),
  }),
  deleteRealTransaction: (workspace, id) => request(`/api/transactions/${encodeURIComponent(id)}`, {
    method: 'DELETE', headers: organizationHeaders(workspace),
  }),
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
  chat: (message, dataMode, month, accessToken, conversation = {}) =>
    request('/api/chat', {
      method: 'POST',
      body: JSON.stringify({ message, data_mode: dataMode, month, ...conversation }),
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
