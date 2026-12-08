import { afterEach, describe, expect, it, vi } from 'vitest'
import { api, apiBaseUrl, resolveApiBase } from './api'

afterEach(() => vi.unstubAllGlobals())

describe('backend API client', () => {
  it('passes demo follow-up context to FinX and keeps company consent explicit', async () => {
    const fetchMock = vi.fn().mockResolvedValue({ ok: true, status: 200, json: async () => ({}) })
    vi.stubGlobal('fetch', fetchMock)
    await api.chat('Compare with October', 'demo', '2026-11', undefined, {
      conversational: true, history: ['What was November revenue?'],
    })
    await api.companyAnalyst({ token: 'test-token', organization: 'fixture-org' }, {
      month: '2026-11', message: 'Revenue', allow_external: false, history: [],
    })
    const [demo, company] = fetchMock.mock.calls
    expect(JSON.parse(demo[1].body)).toMatchObject({
      data_mode: 'demo', conversational: true, history: ['What was November revenue?'],
    })
    expect(JSON.parse(company[1].body).allow_external).toBe(false)
    expect(company[1].headers['X-FinX-Organization']).toBe('fixture-org')
  })

  it('requires a configured production origin and normalizes a valid deployment URL', () => {
    expect(resolveApiBase(undefined, true)).toBe('')
    expect(resolveApiBase('finx.example.com', true)).toBe('')
    expect(resolveApiBase('https://finx.example.com/api', true)).toBe('')
    expect(resolveApiBase(' https://finx.example.com/ ', true)).toBe('https://finx.example.com')
    expect(resolveApiBase(undefined, false)).toBe('http://localhost:8000')
  })

  it('uses the configured API base URL and lists a selected month', async () => {
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => [],
    })
    vi.stubGlobal('fetch', fetchMock)

    await api.transactions('2026-03')

    expect(apiBaseUrl).toMatch(/^https?:\/\//)
    expect(fetchMock).toHaveBeenCalledWith(
      `${apiBaseUrl}/api/transactions?month=2026-03`,
      { headers: {} },
    )
  })

  it('posts validated transaction data to the existing create route', async () => {
    const transaction = {
      type: 'expense',
      amount: '17.45',
      category: 'food',
      description: 'Lunch',
      transaction_date: '2026-03-01',
    }
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      status: 201,
      json: async () => ({ id: 'txn-1', ...transaction }),
    })
    vi.stubGlobal('fetch', fetchMock)

    await api.createTransaction(transaction)

    expect(fetchMock).toHaveBeenCalledWith(`${apiBaseUrl}/api/transactions`, {
      method: 'POST',
      body: JSON.stringify(transaction),
      headers: { 'Content-Type': 'application/json' },
    })
  })

  it('uses the existing budget and AI endpoint paths', async () => {
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => ({}),
    })
    vi.stubGlobal('fetch', fetchMock)

    await api.health()
    await api.dashboard('2026-03')
    await api.compareBudget({ month: '2026-03' })
    await api.insights('2026-03')
    await api.monthlyReport('2026-03')
    await api.budgetAlerts('2026-03')
    await api.saveCategoryBudget({
      month: '2026-03',
      category: 'food',
      budget_amount: '400',
    })
    await api.chat('Where am I spending?', 'real', '2026-03', 'session-token')
    await api.categorize({ type: 'expense', description: 'Office supplies' })
    await api.askAssistant('Summarize my records')
    await api.simulate({ month: '2026-03' })

    expect(fetchMock.mock.calls.map(([url, options]) => [
      url.replace(apiBaseUrl, ''),
      options.method || 'GET',
    ])).toEqual([
      ['/api/health', 'GET'],
      ['/api/dashboard?month=2026-03', 'GET'],
      ['/api/budgets/compare', 'POST'],
      ['/api/insights?month=2026-03', 'GET'],
      ['/api/reports/monthly?month=2026-03', 'GET'],
      ['/api/budgets/alerts?month=2026-03', 'GET'],
      ['/api/budgets/categories', 'PUT'],
      ['/api/chat', 'POST'],
      ['/api/ai/categorize', 'POST'],
      ['/api/ai/assistant', 'POST'],
      ['/api/what-if', 'POST'],
    ])
    expect(fetchMock.mock.calls[7][1].headers.Authorization).toBe(
      'Bearer session-token',
    )
  })

  it('surfaces backend validation messages and accepts a no-content delete', async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce({
        ok: false,
        status: 422,
        json: async () => ({ detail: 'Invalid transaction amount.' }),
      })
      .mockResolvedValueOnce({ ok: true, status: 204 })
    vi.stubGlobal('fetch', fetchMock)

    await expect(api.simulate({ extra_expense: '-1' })).rejects.toThrow(
      'Invalid transaction amount.',
    )
    await expect(api.deleteTransaction('txn-1')).resolves.toBeNull()
  })

  it('uses server-provided demo data and evaluation routes without sending credentials', async () => {
    const fetchMock = vi.fn().mockResolvedValue({ ok: true, status: 200, json: async () => ({}) })
    vi.stubGlobal('fetch', fetchMock)
    await api.demoConfig()
    await api.demoOverview('2026-11')
    await api.demoTransactions('2026-11')
    await api.demoDepartments('2026-11')
    await api.demoReport('2026-11')
    await api.forecasts('IT Infrastructure', '2026-11-15')
    await api.anomalies('Engineering', '2026-11', 2)
    await api.predictiveBudget('Engineering', '2026-11-15')
    await api.modelPerformance()
    expect(fetchMock.mock.calls.map(([url]) => url.replace(apiBaseUrl, ''))).toEqual([
      '/api/demo/config',
      '/api/demo/overview?month=2026-11',
      '/api/demo/transactions?month=2026-11',
      '/api/demo/departments?month=2026-11',
      '/api/demo/report?month=2026-11',
      '/api/ml/forecasts?department=IT+Infrastructure&as_of=2026-11-15&data_mode=demo',
      '/api/ml/anomalies?department=Engineering&month=2026-11&limit=2&data_mode=demo',
      '/api/ml/budget-alerts?department=Engineering&as_of=2026-11-15&data_mode=demo',
      '/api/ml/performance',
    ])
    expect(fetchMock.mock.calls.every(([, options]) => !options.headers.Authorization)).toBe(true)
  })

  it('verifies the session and scopes real CRUD using the verified token and organization', async () => {
    const fetchMock = vi.fn().mockResolvedValue({ ok: true, status: 200, json: async () => ({}) })
    vi.stubGlobal('fetch', fetchMock)
    const workspace = { token: 'verified-token', organization: 'test-org' }
    await api.session(workspace.token)
    await api.realTransactions('2026-11', workspace)
    await api.saveRealTransaction(workspace, 'tx-1', { type: 'expense', amount: 10 })
    await api.deleteRealTransaction(workspace, 'tx-1')
    expect(fetchMock.mock.calls[0][1].headers).toEqual({ Authorization: 'Bearer verified-token' })
    for (const [, options] of fetchMock.mock.calls.slice(1)) {
      expect(options.headers).toMatchObject({
        Authorization: 'Bearer verified-token', 'X-FinX-Organization': 'test-org',
      })
    }
    expect(fetchMock.mock.calls[2][1].method).toBe('PUT')
    expect(fetchMock.mock.calls[3][1].method).toBe('DELETE')
  })
})

it('shares one replacement session across parallel demo and ML requests after a restart', async () => {
  const storage = new Map([['finx-demo-session', 'stale']])
  vi.stubGlobal('sessionStorage', {
    getItem: key => storage.get(key),
    setItem: (key, value) => storage.set(key, value),
    removeItem: key => storage.delete(key),
  })
  let openings = 0
  vi.stubGlobal('fetch', vi.fn(async (url, options) => {
    if (url.endsWith('/api/demo/session')) {
      openings++
      return Response.json({token: 'replacement'})
    }
    if (options.headers['X-FinX-Demo-Session'] === 'stale') {
      return Response.json({code: 'demo_session_expired'}, {status: 410})
    }
    return Response.json({session: options.headers['X-FinX-Demo-Session']})
  }))
  const results = await Promise.all([api.demoOverview('2026-11'), api.anomalies('Engineering','2026-11'), api.demoConfig()])
  expect(results).toEqual(Array(3).fill({session: 'replacement'}))
  expect(openings).toBe(1)
  expect(await api.demoConfig()).toEqual({session: 'replacement'})
  expect(openings).toBe(1)
})

it('does not replay an expired demo write into a replacement session', async () => {
  const storage = new Map([['finx-demo-session', 'stale']])
  vi.stubGlobal('sessionStorage', {
    getItem: key => storage.get(key),
    removeItem: key => storage.delete(key),
  })
  const fetchMock = vi.fn(async () => Response.json({
    code: 'demo_session_expired', detail: 'Demo session expired.',
  }, {status: 410}))
  vi.stubGlobal('fetch', fetchMock)
  await expect(api.demoSave(null, {})).rejects.toThrow('Demo session expired.')
  expect(fetchMock).toHaveBeenCalledTimes(1)
})
