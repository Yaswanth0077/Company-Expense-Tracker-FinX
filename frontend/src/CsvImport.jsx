import { useState } from 'react'
import { api } from './api'
import { ErrorMessage, Loading } from './FinanceApp'
export default function CsvImport({ workspace, refresh, previewDemo, confirmDemo }) {
  const [preview, setPreview] = useState(null)
  const [content, setContent] = useState('')
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  const [working, setWorking] = useState(false)
  async function read(event) {
    const file = event.target.files[0]
    setPreview(null)
    setError('')
    setMessage('')
    if (!file) return
    if (file.size > 300000) { setError('Choose a CSV file under 300 KB.'); return }
    setWorking(true)
    try {
      const source = await file.text()
      setPreview(workspace ? await api.companyImportPreview(workspace, source) : await previewDemo(source))
      setContent(source)
    } catch (e) { setError(e.message) }
    finally { setWorking(false) }
  }
  async function confirm() {
    setWorking(true)
    setError('')
    try {
      const result = workspace ? await api.companyImportConfirm(workspace, content, preview.confirmation) : await confirmDemo(content)
      setPreview(null)
      setMessage('Imported ' + result.imported + '; skipped ' + result.duplicates + ' duplicates.')
      refresh?.()
    } catch (e) { setError(e.message) }
    finally { setWorking(false) }
  }
  return <section className="fx-panel">
    <h2>Bulk transactions</h2>
    <p><a href={api.companyImportTemplate()} download>Download CSV template</a></p>
    <label className="fx-field">Preview CSV<input type="file" accept=".csv,text/csv" disabled={working} onChange={read} /></label>
    <ErrorMessage>{error}</ErrorMessage>
    {working && <Loading>Processing CSV…</Loading>}
    {message && <p role="status">{message}</p>}
    {preview && <>
      <div className="fx-table-wrap"><table className="fx-table">
        <thead><tr><th>Row</th><th>Status</th><th>Date</th><th>Amount</th><th>Details</th></tr></thead>
        <tbody>{preview.rows.map((row) => <tr key={row.row}><td>{row.row}</td><td>{row.status}</td><td>{row.transaction_date}</td><td>{row.amount}</td><td>{row.error || row.description || row.category}</td></tr>)}</tbody>
      </table></div>
      <button className="fx-primary" disabled={working || !preview.ready || preview.rows.some((row) => row.status === 'invalid')} onClick={confirm}>Confirm {preview.ready} transactions</button>
    </>}
  </section>
}
