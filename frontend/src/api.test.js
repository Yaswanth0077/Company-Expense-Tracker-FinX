import { afterEach, describe, expect, it, vi } from 'vitest'
import { api, apiBaseUrl } from './api'

afterEach(() => vi.unstubAllGlobals())

describe('backend API client', () => {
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
})
