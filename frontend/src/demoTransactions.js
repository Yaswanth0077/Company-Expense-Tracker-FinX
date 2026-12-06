export function mergeDemoTransactions(serverRows, overrides, month) {
  const rows = new Map(serverRows.map((row) => [row.id, row]))
  for (const [id, row] of Object.entries(overrides)) {
    if (row?.transaction_date.startsWith(month)) rows.set(id, row)
    else rows.delete(id)
  }
  return [...rows.values()].sort((a, b) => b.transaction_date.localeCompare(a.transaction_date))
}
