import { useState } from 'react'
import { api } from './api'
import { ErrorMessage, Loading } from './FinanceApp'
import AnalystConversation from './AnalystConversation'
import CorporateTransactions from './CorporateTransactions'
import { useFinxRequest } from './useFinxRequest'

const money = new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR' })
const amount = (value) => value == null ? '—' : money.format(Number(value))

function CsvImport({ workspace, refresh }) {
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
      setPreview(await api.companyImportPreview(workspace, source))
      setContent(source)
    } catch (e) { setError(e.message) }
    finally { setWorking(false) }
  }
  async function confirm() {
    setWorking(true)
    setError('')
    try {
      const result = await api.companyImportConfirm(workspace, content, preview.confirmation)
      setPreview(null)
      setMessage('Imported ' + result.imported + '; skipped ' + result.duplicates + ' duplicates.')
      refresh()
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

function Activity({ workspace, month, departments, role }) {
  const [revision, setRevision] = useState(0)
  const refresh = () => setRevision((value) => value + 1)
  const overview = useFinxRequest(api.companyOverview, workspace, month, revision)
  const report = useFinxRequest(api.companyReport, workspace, month, revision)
  const [output, setOutput] = useState({})
  const [pending, setPending] = useState({})
  async function run(name, callback) {
    if (pending[name]) return
    setPending((old) => ({ ...old, [name]: true }))
    setOutput((old) => ({ ...old, [name]: null }))
    try {
      const value = await callback()
      setOutput((old) => ({ ...old, [name]: { value, revision } }))
    } catch (error) { setOutput((old) => ({ ...old, [name]: { error: error.message } })) }
    finally { setPending((old) => ({ ...old, [name]: false })) }
  }
  const submit = (name, callback) => (event) => {
    event.preventDefault()
    const data = Object.fromEntries(new FormData(event.currentTarget))
    run(name, () => callback(data))
  }
  function status(name) {
    return pending[name] ? <Loading>Working…</Loading> : <ErrorMessage>{output[name]?.error}</ErrorMessage>
  }
  const value = (name) => output[name]?.revision === revision ? output[name]?.value : null
  const budget = value('predictions')?.budget_prediction
  return <>
    <section className="fx-panel">
      <h2>Actual company results · {month}</h2>
      {overview.loading && <Loading />}
      <ErrorMessage>{overview.error}</ErrorMessage>
      {overview.data && <>
        <dl className="fx-details">
          <div><dt>Revenue</dt><dd>{amount(overview.data.summary.total_income)}</dd></div>
          <div><dt>Expenses</dt><dd>{amount(overview.data.summary.total_expenses)}</dd></div>
          <div><dt>Operating surplus</dt><dd>{amount(overview.data.summary.net_profit)}</dd></div>
        </dl>
        <h3>Planned allocations and actual spending</h3>
        <div className="fx-table-wrap"><table className="fx-table"><thead><tr><th>Scope</th><th>Planned</th><th>Actual</th><th>Balance</th><th>Alert</th></tr></thead>
          <tbody>{overview.data.budgets.map((row) => <tr key={row.department_id || 'company'}><th scope="row">{row.department}</th><td>{amount(row.allocated_budget_inr)}</td><td>{amount(row.actual_expenses_inr)}</td><td>{amount(row.remaining_inr)}</td><td>{row.status}</td></tr>)}</tbody>
        </table></div>
      </>}
      {['manager', 'owner'].includes(role) && <form className="fx-form" onSubmit={submit('budget', async (data) => {
        await api.companyBudget(workspace, { month, department_id: data.department_id || null, allocated_budget: data.allocated_budget })
        refresh()
      })}>
        <label className="fx-field">Budget scope<select name="department_id"><option value="">Company</option>{departments.map(({ id, name }) => <option key={id} value={id}>{name}</option>)}</select></label>
        <label className="fx-field">Monthly allocation (INR)<input name="allocated_budget" type="number" min="0" step="0.01" required /></label>
        <button className="fx-primary" disabled={pending.budget}>Save allocation</button>
      </form>}
      {status('budget')}
    </section>
    <CorporateTransactions month={month} departments={departments} workspace={workspace} onChange={refresh} refreshKey={revision} />
    <CsvImport workspace={workspace} refresh={refresh} />
    <section className="fx-panel">
      <h2>Company forecast and anomaly review</h2>
      {!departments.length ? <p>Provision a department to use department predictions.</p> : <form className="fx-form" onSubmit={submit('predictions', (data) => api.companyPredictions(workspace, month, data.department_id))}>
        <label className="fx-field">Department<select name="department_id">{departments.map(({ id, name }) => <option key={id} value={id}>{name}</option>)}</select></label>
        <button className="fx-primary" disabled={pending.predictions}>Calculate predictions</button>
      </form>}
      {status('predictions')}
      {value('predictions') && <div>
        <p>{value('predictions').limitation}</p>
        {value('predictions').reason && <p>{value('predictions').reason}</p>}
        {(value('predictions').forecast || []).map((row) => <p key={row.week_start}>{row.week_start.slice(0, 10)} · Forecast {amount(row.forecast_inr)}</p>)}
        <p>{value('predictions').forecast_unavailable}</p>
        {budget && <p>{budget.risk_status} · Projected expense {amount(budget.projected_expenses_inr)}</p>}
        <p>{value('predictions').anomalies_unavailable || (value('predictions').anomalies ? value('predictions').anomalies.length + ' expenses flagged' : '')}</p>
        {(value('predictions').anomalies || []).map((row) => <p key={row.id}>{row.date} · {row.risk_level} ({row.anomaly_score.toFixed(3)}) · {row.supporting_indicators.join(' ') || row.recommended_review_action}</p>)}
      </div>}
    </section>
    <section className="fx-panel">
      <h2>Monthly report</h2>
      {report.loading && <Loading />}
      <ErrorMessage>{report.error}</ErrorMessage>
      {report.data && <><p>{report.data.ai_explanation || 'No transactions recorded this month.'}</p>
        <ul>{report.data.category_breakdown.map((row) => <li key={row.category}>{row.category} · {amount(row.amount)}</li>)}</ul></>}
    </section>
    <AnalystConversation month={month} workspace={workspace} />
    <section className="fx-panel">
      <h2>What-if simulator</h2>
      <p>Scenario only. Activity and budgets are unchanged.</p>
      <form className="fx-form" onSubmit={submit('scenario', (data) => api.companyScenario(workspace, { month, ...data }))}>
        <label className="fx-field">Revenue change (%)<input name="income_change_percent" type="number" min="-100" max="1000" step="0.01" defaultValue="0" required /></label>
        <label className="fx-field">Expense change (%)<input name="expense_change_percent" type="number" min="-100" max="1000" step="0.01" defaultValue="0" required /></label>
        <label className="fx-field">Extra expense (INR)<input name="extra_expense" type="number" min="0" step="0.01" defaultValue="0" required /></label>
        <button className="fx-primary" disabled={pending.scenario}>Simulate</button>
      </form>
      {status('scenario')}
      {value('scenario') && <p role="status">Simulated surplus {amount(value('scenario').projected_profit)}. {value('scenario').explanation}</p>}
    </section>
  </>
}

export default function CompanyWorkspace({ workspace, month }) {
  const config = useFinxRequest(api.companyConfig, workspace)
  if (config.loading) return <Loading />
  if (config.error) return <ErrorMessage>{config.error}</ErrorMessage>
  return <Activity key={month} workspace={workspace} month={month} {...config.data} />
}
