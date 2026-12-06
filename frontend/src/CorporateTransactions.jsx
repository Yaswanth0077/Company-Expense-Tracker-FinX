import { useState } from 'react'
import { api } from './api'
import { EmptyState, ErrorMessage, Loading } from './FinanceApp'
import { mergeDemoTransactions } from './demoTransactions'
import { useFinxRequest } from './useFinxRequest'

const EMPTY = { type: 'expense', category: '', description: '', amount: '', transaction_date: '', department: '' }
const money = new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR', maximumFractionDigits: 2 })

export default function CorporateTransactions({ month, departments, overrides, setOverrides, workspace, onChange, refreshKey }) {
  const [revision, setRevision] = useState(0)
  const result = useFinxRequest(workspace ? api.companyTransactions : api.demoTransactions, month, workspace, revision, refreshKey)
  const [edit, setEdit] = useState(null)
  const [search, setSearch] = useState('')
  const [page, setPage] = useState(0)
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [confirm, setConfirm] = useState(null)
  const source = result.data?.transactions || []
  const rows = workspace ? source : mergeDemoTransactions(source, overrides, month)
  const filtered = rows.filter((row) => [row.description, row.category, row.department, row.type].some(
    (value) => String(value ?? '').toLowerCase().includes(search.toLowerCase()),
  ))
  const size = 16
  const currentPage = Math.min(page, Math.max(0, Math.ceil(filtered.length / size) - 1))

  function change(key, value) {
    setEdit((row) => ({ ...row, [key]: value }))
  }

  async function categorize() {
    setError('')
    setMessage('')
    setBusy(true)
    try {
      const prediction = await api.categorize({ type: edit.type, description: edit.description })
      change('category', prediction.corporate_category || prediction.category)
      setMessage(prediction.manual_review ? 'Review the suggested category before saving.' : 'Local model suggestion applied.')
    } catch (caught) { setError(caught.message) }
    finally { setBusy(false) }
  }

  async function save(event) {
    event.preventDefault()
    setError('')
    setBusy(true)
    try {
      if (workspace) {
        const { type, amount, category, description, transaction_date } = edit
        await api.companySave(workspace, edit.id, { type, amount, category, description, transaction_date,
          department_id: edit.department_id || null, vendor: edit.vendor || null })
        setRevision((value) => value + 1)
        onChange?.()
      } else {
        const id = edit.id || crypto.randomUUID()
        setOverrides((previous) => ({ ...previous, [id]: { ...edit, id, transaction_status: edit.transaction_status || 'posted' } }))
      }
      setEdit(null)
      setMessage(workspace ? 'Transaction saved.' : 'Demo transaction saved in this workspace.')
    } catch (caught) { setError(caught.message) }
    finally { setBusy(false) }
  }

  async function remove() {
    setBusy(true)
    setError('')
    try {
      if (workspace) {
        await api.companyDelete(workspace, confirm)
        setRevision((value) => value + 1)
        onChange?.()
      } else {
        setOverrides((previous) => ({ ...previous, [confirm]: null }))
      }
      setConfirm(null)
    } catch (caught) { setError(caught.message) }
    finally { setBusy(false) }
  }

  return <section className="fx-panel">
    <div className="fx-panel-head">
      <div><h2>Transaction ledger</h2><p>{workspace ? 'Transactions in your authorized organization.' : 'Synthetic records. Edits stay in this browser session and do not change model inputs.'}</p></div>
      <button className="fx-primary" onClick={() => { setEdit({ ...EMPTY, transaction_date: month + '-01', department: departments[0] }); setMessage(''); setError(''); setConfirm(null) }}>＋ Add transaction</button>
    </div>
    <ErrorMessage>{error || result.error}</ErrorMessage>
    {message && <p className="fx-notice" role="status">{message}</p>}
    {edit && <form className="fx-form fx-transaction-form" onSubmit={save}>
      <label className="fx-field">Type<select value={edit.type} onChange={(e) => change('type', e.target.value)}><option value="expense">Expense</option><option value="income">Income</option></select></label>
      <label className="fx-field">Date<input type="date" required value={edit.transaction_date?.slice(0, 10)} onChange={(e) => change('transaction_date', e.target.value)} /></label>
      <label className="fx-field">Amount (INR)<input type="number" min="0.01" step="0.01" required value={edit.amount} onChange={(e) => change('amount', e.target.value)} /></label>
      {!workspace && <label className="fx-field">Department<select value={edit.department} onChange={(e) => change('department', e.target.value)}>{departments.map((item) => <option key={item}>{item}</option>)}</select></label>}
      {workspace && <>
        <label className="fx-field">Department<select value={edit.department_id || ''} onChange={(e) => change('department_id', e.target.value)}><option value="">Unassigned</option>{departments.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label>
        <label className="fx-field">Vendor<input maxLength={160} value={edit.vendor || ''} onChange={(e) => change('vendor', e.target.value)} /></label>
      </>}
      <label className="fx-field wide">Description<input maxLength={500} value={edit.description || ''} onChange={(e) => change('description', e.target.value)} /></label>
      <label className="fx-field">Category<input required maxLength={80} value={edit.category} onChange={(e) => change('category', e.target.value)} /></label>
      <div className="fx-form-actions"><button type="button" className="fx-secondary" disabled={busy || !edit.description?.trim()} onClick={categorize}>Suggest category</button><button className="fx-primary" disabled={busy}>Save</button><button type="button" className="fx-link" onClick={() => setEdit(null)} disabled={busy}>Cancel</button></div>
    </form>}
    {confirm && <div className="fx-notice" role="alert">Remove this transaction? <button className="fx-secondary" onClick={remove} disabled={busy}>Remove</button> <button className="fx-link" onClick={() => setConfirm(null)}>Cancel</button></div>}
    {result.loading ? <Loading>Loading transactions…</Loading> : !result.error && <>
      <label className="fx-field fx-search">Search transactions<input type="search" placeholder="Description, department or category" value={search} onChange={(e) => { setSearch(e.target.value); setPage(0) }} /></label>
      {!filtered.length ? <EmptyState title="No matching transactions" text="Change your search or select another month." /> : <>
        <div className="fx-table-wrap"><table className="fx-table"><thead><tr><th>Transaction</th><th>Category</th><th>Department</th><th>Amount</th><th>Actions</th></tr></thead>
          <tbody>{filtered.slice(currentPage * size, (currentPage + 1) * size).map((row) => <tr key={row.id}>
            <th scope="row">{row.description || row.type}<small>{row.transaction_date.slice(0, 10)}{row.transaction_status ? ' · ' + row.transaction_status : ''}</small></th>
            <td>{row.category}</td><td>{row.department || '—'}</td><td>{money.format(Number(row.amount))}</td>
            <td>{workspace && !row.editable ? 'View only' : <><button className="fx-link" onClick={() => { setEdit(row); setConfirm(null); setMessage('') }}>Edit</button> <button className="fx-link" onClick={() => { setConfirm(row.id); setEdit(null) }}>Remove</button></>}</td>
          </tr>)}</tbody>
        </table></div>
        <div className="fx-pagination"><span>{currentPage * size + 1}–{Math.min((currentPage + 1) * size, filtered.length)} of {filtered.length}</span><button className="fx-secondary" disabled={!currentPage} onClick={() => setPage(currentPage - 1)}>Previous</button><button className="fx-secondary" disabled={(currentPage + 1) * size >= filtered.length} onClick={() => setPage(currentPage + 1)}>Next</button></div>
      </>}
    </>}
  </section>
}
