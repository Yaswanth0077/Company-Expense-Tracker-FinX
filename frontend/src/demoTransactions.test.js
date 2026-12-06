import { describe, expect, it } from 'vitest'
import { mergeDemoTransactions } from './demoTransactions'

describe('synthetic transaction workspace', () => {
  it('applies additions, updates, deletions and month changes without mutating API rows', () => {
    const rows = Object.freeze([
      { id: 'change', amount: 20, transaction_date: '2026-11-03' },
      { id: 'remove', transaction_date: '2026-11-05' },
      { id: 'move', transaction_date: '2026-11-06' },
    ])
    const overrides = {
      change: { ...rows[0], amount: 25 },
      remove: null,
      move: { ...rows[2], transaction_date: '2026-10-01' },
      added: { id: 'added', amount: 30, transaction_date: '2026-11-15' },
    }
    expect(mergeDemoTransactions(rows, overrides, '2026-11')).toEqual([overrides.added, overrides.change])
    expect(mergeDemoTransactions([], overrides, '2026-10')).toEqual([overrides.move])
    expect(rows[0].amount).toBe(20)
  })
})
