import exportCsv from './exportCsv'
import { useEffect, useState } from 'react'
import { api } from './api'
import AnalystConversation from './AnalystConversation'
import { EmptyState, ErrorMessage, Loading } from './FinanceApp'
import { useFinxRequest } from './useFinxRequest'

const number = new Intl.NumberFormat('en-IN', { maximumFractionDigits: 2 })
const amount = (value) => value == null ? '—' : '₹' + number.format(Number(value))
const percent = (value) => value == null ? '—' : number.format(Number(value)) + '%'
const score = (value) => value == null ? '—' : Number(value).toFixed(3)
const titleMonth = (value) => new Date(value + '-01T12:00:00').toLocaleDateString('en', { month: 'short', year: '2-digit' })
const dateOnly = (value) => String(value).slice(0, 10)

function Resource({ result, children }) {
  if (result.loading) return <Loading>Loading FinX data…</Loading>
  if (result.error) return <div className="fx-error"><ErrorMessage>{result.error}</ErrorMessage></div>
  return children(result.data)
}

function Panel({ title, subtitle, children, action }) {
  return <section className="fx-panel">
    <div className="fx-panel-head"><div><h2>{title}</h2>{subtitle && <p>{subtitle}</p>}</div>{action}</div>
    {children}
  </section>
}

function MoneyChart({ history }) {
  const maximum = Math.max(1, ...history.flatMap((row) => [Number(row.income), Number(row.expenses)]))
  const million = Math.max(1000000, Math.ceil(maximum / 4000000) * 1000000)
  const ceiling = million * 4
  return <div className="fx-chart" aria-label="Monthly posted revenue and expenses">
    <div className="fx-gridlines" aria-hidden="true">
      {[4, 3, 2, 1, 0].map((step) => <div key={step}><span>{step * million / 1000000}M</span></div>)}
    </div>
    <div className="fx-bar-groups">
      {history.map((row) => <div className="fx-bar-group" key={row.month}>
        <div className="fx-bar-pair" role="img" aria-label={titleMonth(row.month) + ': revenue ' + amount(row.income) + ', expenses ' + amount(row.expenses)}>
          <i className="fx-bar revenue" title={amount(row.income)} style={{ height: Number(row.income) / ceiling * 100 + '%' }} />
          <i className="fx-bar expense" title={amount(row.expenses)} style={{ height: Number(row.expenses) / ceiling * 100 + '%' }} />
        </div>
        <small>{titleMonth(row.month)}</small>
      </div>)}
    </div>
  </div>
}

function DashboardAlerts({ month, department, navigate }) {
  const anomaly = useFinxRequest(api.anomalies, department, month, 2)
  const budget = useFinxRequest(api.predictiveBudget, department, month + '-15')
  return <Panel title="AI alerts" subtitle={department + ' · Synthetic demo'} action={<span className="fx-signal">●</span>}>
    <div className="fx-alerts">
      <Resource result={budget}>{(item) => <article className="fx-alert">
        <span className="fx-icon amber" aria-hidden="true">◴</span><div><h3>{item.risk_status}</h3>
          <p>Day-15 projection: {amount(item.projected_expenses_inr)} against {amount(item.allocated_budget_inr)} allocated.</p>
          <button className="fx-link" onClick={() => navigate('departments')}>Review budget →</button></div>
      </article>}</Resource>
      <Resource result={anomaly}>{(item) => <article className="fx-alert">
        <span className="fx-icon purple" aria-hidden="true">◇</span><div><h3>{item.flagged} {item.flagged === 1 ? 'expense' : 'expenses'} flagged</h3>
          <p>{item.scored} posted expenses scored in {titleMonth(month)}.</p>
          <button className="fx-link" onClick={() => navigate('anomalies')}>Review anomalies →</button></div>
      </article>}</Resource>
    </div>
  </Panel>
}

export function OverviewPage({ month, config, navigate }) {
  const overview = useFinxRequest(api.demoOverview, month)
  const departments = useFinxRequest(api.demoDepartments, month)
  const spotlight = config.departments.includes('Engineering') ? 'Engineering' : config.departments[0]
  return <Resource result={overview}>{(data) => <>
    <div className="fx-stats">
      {[
        ['Revenue', amount(data.summary.total_income), 'Posted income', '↗', 'teal'],
        ['Expenses', amount(data.summary.total_expenses), 'Posted expenses', '↘', 'purple'],
        ['Operating surplus', amount(data.summary.net_profit), 'Revenue less expenses', '≋', 'indigo'],
        ['Budget utilization', percent(data.budget_utilization_pct), amount(data.allocated_budget_inr) + ' allocated', '◴', 'amber'],
      ].map(([label, value, note, glyph, color]) => <article className="fx-stat" key={label}>
        <div className="fx-stat-top"><span>{label}</span><i className={'fx-icon ' + color} aria-hidden="true">{glyph}</i></div>
        <strong>{value}</strong><small>{note}</small>
      </article>)}
    </div>
    <div className="fx-overview-grid">
      <Panel title="Revenue and expenses" subtitle="Posted amounts in INR" action={<div className="fx-legend"><span>Revenue</span><span>Expenses</span></div>}>
        <MoneyChart history={data.history} />
      </Panel>
      <DashboardAlerts month={month} department={spotlight} navigate={navigate} />
    </div>
    <Panel title="Department spending" subtitle={titleMonth(month)} action={<button className="fx-link" onClick={() => navigate('departments')}>View departments →</button>}>
      <Resource result={departments}>{(result) => <DepartmentTable rows={result.departments.slice().sort((a, b) => b.actual_expenses_inr - a.actual_expenses_inr).slice(0, 4)} />}</Resource>
    </Panel>
  </>}</Resource>
}

function DepartmentTable({ rows }) {
  if (!rows.length) return <EmptyState title="No department budgets" text="Select another month." />
  return <div className="fx-table-wrap"><table className="fx-table"><thead><tr><th>Department</th><th>Posted expenses</th><th>Allocation</th><th>Utilization</th></tr></thead>
    <tbody>{rows.map((row) => {
      const utilization = row.allocated_budget_inr ? 100 * row.actual_expenses_inr / row.allocated_budget_inr : null
      return <tr key={row.department}><th scope="row">{row.department}</th><td>{amount(row.actual_expenses_inr)}</td><td>{amount(row.allocated_budget_inr)}</td>
        <td><div className="fx-util"><span><i className={utilization > 100 ? 'over' : ''} style={{ width: Math.min(100, utilization ?? 0) + '%' }} /></span>{percent(utilization)}</div></td></tr>
    })}</tbody></table></div>
}

function DepartmentSelect({ departments, department, onChange }) {
  return <label className="fx-field">Department<select value={department} onChange={(event) => onChange(event.target.value)}>
    {departments.map((name) => <option key={name}>{name}</option>)}
  </select></label>
}

export function DepartmentsPage({ month, config, department, setDepartment }) {
  const result = useFinxRequest(api.demoDepartments, month)
  const prediction = useFinxRequest(api.predictiveBudget, department, month + '-15')
  return <>
    <Panel title="Department allocations" subtitle="Posted spending against monthly budgets">
      <Resource result={result}>{(data) => <DepartmentTable rows={data.departments} />}</Resource>
    </Panel>
    <Panel title="Predictive overspending" subtitle="Month-end projection using spending posted through day 15" action={<DepartmentSelect departments={config.departments} department={department} onChange={setDepartment} />}>
      <Resource result={prediction}>{(item) => <>
        <dl className="fx-details"><div><dt>Actual to date</dt><dd>{amount(item.actual_to_date_inr)}</dd></div><div><dt>Forecast remaining</dt><dd>{amount(item.forecast_remaining_inr)}</dd></div><div><dt>Projected utilization</dt><dd>{percent(item.projected_utilization_pct)}</dd></div><div><dt>Projected overspend</dt><dd>{amount(item.projected_overspend_inr)}</dd></div></dl>
        <p className="fx-notice"><strong>{item.risk_status}.</strong> {item.recommended_action}</p>
      </>}</Resource>
    </Panel>
  </>
}

function ForecastChart({ data }) {
  const [selected, setSelected] = useState(null)
  const rows = [...data.history, ...data.forecasts]
  const maximum = Math.max(1, ...rows.map(row => row.actual_inr ?? row.forecast_inr))
  const detail = rows.find(row => row.week_start === selected) || rows.at(-1)
  return <figure className="forecast-chart">
    <figcaption>Weekly expenses · INR</figcaption>
    <p><span className="forecast-key actual">Actual posted</span><span className="forecast-key predicted">Forecast</span></p>
    <div className="forecast-bars">{rows.map(row => {
      const actual = row.actual_inr != null
      const value = row.actual_inr ?? row.forecast_inr
      return <button key={row.week_start} type="button" className={actual ? 'actual' : 'predicted'}
        aria-label={row.week_start + ' ' + (actual ? 'actual ' : 'forecast ') + amount(value)}
        aria-pressed={row === detail} title={row.week_start + ' · ' + amount(value)}
        onClick={() => setSelected(row.week_start)} style={{height: Math.max(3,value/maximum*100)+'%'}} />
    })}</div>
    <div className="forecast-axis"><span>{rows[0].week_start}</span><span>{rows.at(-1).week_end}</span></div>
    <p aria-live="polite">{detail.week_start} to {detail.week_end} · {detail.actual_inr != null ? 'Actual' : 'Forecast'} {amount(detail.actual_inr ?? detail.forecast_inr)}</p>
  </figure>
}

export function ForecastsPage({ month, config }) {
  const [scope, setScope] = useState('company')
  const [date, setDate] = useState('')
  const cutoff = date.startsWith(month + '-') ? date : month + '-15'
  const result = useFinxRequest(api.forecastDashboard, scope, cutoff)
  const [analysis, setAnalysis] = useState(null)
  const key = scope + cutoff
  async function explain() {
    setAnalysis({key, loading:true})
    try { setAnalysis({key, data:await api.forecastDashboard(scope, cutoff, true)}) }
    catch (error) { setAnalysis({key, error:error.message}) }
  }
  return <Panel title="Expense forecasting" subtitle="Synthetic demo · Point-in-time projections" action={<div className="fx-controls">
    <label className="fx-field">Scope<select value={scope} onChange={e=>setScope(e.target.value)}><option value="company">Company-wide</option>{config.departments.map(name=><option key={name}>{name}</option>)}</select></label>
    <label className="fx-field">Forecast date<input type="date" value={cutoff} min={month+'-01'} max={new Date(Number(month.slice(0,4)),Number(month.slice(5)),0).getDate().toString().padStart(2,'0').replace(/^/,month+'-')} onChange={e=>setDate(e.target.value)} /></label>
    <a href="#demo/reports/what-if">Open What-If Simulator</a>
  </div>}>
    <Resource result={result}>{data => {
      const budget = data.budget
      const rows = data.forecasts.map((row,index) => {
        const prior = index ? data.forecasts[index-1].forecast_inr : data.history.at(-1)?.actual_inr
        return [row.week_start,row.week_end,row.forecast_inr,prior == null ? null : Math.round((row.forecast_inr-prior)*100)/100]
      })
      const columns = ['Week starts','Week ends','Forecast (INR)','Change from previous forecast or last actual (INR)']
      return <>
        <div className="ledger-kpis">{[['Four-week forecast',amount(data.forecast_total_inr)],['Weekly average',amount(data.average_inr)],['Peak week · '+data.peak.week_start,amount(data.peak.forecast_inr)],['Monthly budget risk',budget?.risk || 'Budget unavailable']].map(([label,value])=><div key={label}><small>{label}</small><strong>{value}</strong></div>)}</div>
        <ForecastChart data={data}/>
        <h3>Weekly forecast details</h3>
        <button className="fx-secondary" onClick={()=>exportCsv({columns,rows},'finx-forecast.csv')}>Export CSV</button>
        <div className="fx-table-wrap"><table className="fx-table"><thead><tr>{columns.map(label=><th scope="col" key={label}>{label}</th>)}</tr></thead><tbody>{rows.map(row=><tr key={row[0]}>{row.map((value,i)=><td key={i}>{i>1?amount(value):value}</td>)}</tr>)}</tbody></table></div>
        <section className="forecast-section"><h3>Calendar-month budget · {month}</h3>{budget?
          <dl className="fx-details">{[['Allocated',amount(budget.allocated_budget_inr)],['Posted through cutoff',amount(budget.actual_to_date_inr)],['Forecast remaining',amount(budget.forecast_remaining_inr)],['Projected month end',amount(budget.projected_expenses_inr)],['Projected utilization',percent(budget.utilization)],['Projected overspend',amount(budget.overspend)]].map(([label,value])=><div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}</dl>:<p>Budget coverage is incomplete for the selected scope.</p>}</section>
        <section className="forecast-section"><h3>Forecast interpretation</h3>
          <p>Review commitments for the week of {data.peak.week_start}, the highest projected week. {budget?.overspend>0?'Review upcoming commitments against the projected monthly overspend.':'Track weekly actuals against the projections.'}</p>
          <button className="fx-secondary" disabled={analysis?.loading} onClick={explain}>{analysis?.loading?'Analyzing…':'Generate interpretation'}</button>
          {analysis?.key===key && analysis.data && <p><strong>{analysis.data.provider==='groq'?'Groq':'Local analysis'}</strong> · {analysis.data.observation} {analysis.data.recommendation}</p>}
          {analysis?.key===key && <ErrorMessage>{analysis.error}</ErrorMessage>}
        </section>
        <section className="forecast-section"><h3>Model evaluation</h3><p>{data.model || 'Evaluation unavailable'} · Trained on synthetic expenses through {dateOnly(data.training_end)}.</p>
          {data.test_metrics && <p>Held-out department-week MAE {amount(data.test_metrics.mae_inr)} · RMSE {amount(data.test_metrics.rmse_inr)} · R² {number.format(data.test_metrics.r2)}</p>}
          <p>Point forecasts only. Monthly remaining spend prorates weekly projections across calendar days. Company forecasts sum department projections.</p></section>
      </>
    }}</Resource>
  </Panel>
}

export function AnomaliesPage({ month, config, department, setDepartment }) {
  const result = useFinxRequest(api.anomalies, department, month, 50)
  return <Panel title="Anomaly review" subtitle="Model scores prioritize invoice review." action={<DepartmentSelect departments={config.departments} department={department} onChange={setDepartment} />}>
    <Resource result={result}>{(data) => <>
      <p className="fx-notice">{data.flagged} flagged out of {data.scored} posted expenses. Showing {data.transactions.length}.</p>
      {!data.transactions.length ? <EmptyState title="No expenses flagged" text="Try another department or month." /> : <div className="fx-table-wrap"><table className="fx-table">
        <thead><tr><th>Transaction</th><th>Amount</th><th>Risk / score</th><th>Supporting indicators</th></tr></thead>
        <tbody>{data.transactions.map((row) => <tr key={row.transaction_id}>
          <th scope="row">{row.category}<small>{row.transaction_id} · {dateOnly(row.date)}</small></th><td>{amount(row.amount_inr)}</td>
          <td><span className="fx-pill amber">{row.risk_level}</span> {score(row.anomaly_score)}</td>
          <td>{row.supporting_indicators.length ? row.supporting_indicators.join(' ') : row.recommended_review_action}</td>
        </tr>)}</tbody>
      </table></div>}
    </>}</Resource>
  </Panel>
}

const MODEL_LABELS = {
  expense_classifier: 'Expense classification',
  anomaly_detector: 'Isolation Forest',
  expense_forecaster: 'Expense forecasting',
  intent_classifier: 'FinX Analyst intent',
}
const MODEL_METRICS = {
  expense_classifier: [['Accuracy', 'accuracy'], ['Macro F1', 'macro_f1'], ['Macro recall', 'macro_recall']],
  anomaly_detector: [['Precision', 'precision'], ['Recall', 'recall'], ['ROC-AUC', 'roc_auc'], ['Average precision', 'average_precision']],
  expense_forecaster: [['MAE', 'mae_inr'], ['RMSE', 'rmse_inr'], ['R²', 'r2']],
  intent_classifier: [['Accuracy', 'accuracy'], ['Macro F1', 'macro_f1']],
}
export function PerformancePage() {
  const result = useFinxRequest(api.modelPerformance)
  return <Resource result={result}>{(data) => <div className="fx-model-grid">{Object.entries(data.models).map(([key, model]) =>
    <Panel key={key} title={MODEL_LABELS[key] || key} subtitle="Held-out synthetic evaluation" action={<span className={'fx-pill ' + (model.model_available ? 'teal' : 'amber')}>{model.model_available ? 'Loaded' : 'Unavailable'}</span>}>
      {!model.metrics_available ? <EmptyState title="Evaluation unavailable" text="This deployment did not load a matching evaluation report." /> : <>
        <dl className="fx-details">{MODEL_METRICS[key].map(([label, field]) =>
          <div key={field}><dt>{label}</dt><dd>{field.endsWith('_inr') ? amount(model.metrics.test[field]) : score(model.metrics.test[field])}</dd></div>
        )}</dl>
        <p className="fx-meta">Model {model.metrics.model_version} · Dataset {model.metrics.dataset_version}</p>
        {model.metrics.test.fallback && <p className="fx-meta">{model.metrics.test.fallback.abstained} held-out questions routed to clarification.</p>}
      </>}
    </Panel>)}</div>}</Resource>
}

export function AnalystPage({ month }) {
  return <AnalystConversation month={month} />
}

export function ReportsPage({ month }) {
  const [period, setPeriod] = useState("month")
  const report = useFinxRequest(api.demoReport, month, period)
  const [scenario, setScenario] = useState(null)
  useEffect(() => { if (location.hash.endsWith('/what-if')) document.getElementById('what-if-simulator')?.focus() }, [])
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  async function simulate(event) {
    event.preventDefault()
    const values = Object.fromEntries(new FormData(event.currentTarget))
    setBusy(true)
    setError('')
    setScenario(null)
    try { setScenario(await api.demoScenario({ month, ...values })) }
    catch (caught) { setError(caught.message) }
    finally { setBusy(false) }
  }
  return <>
    <Panel title="Financial report" subtitle={titleMonth(month)} action={<label className="fx-field">Report period<select value={period} onChange={e=>setPeriod(e.target.value)}><option value="month">Monthly</option><option value="quarter">Quarterly</option><option value="year">Yearly</option></select></label>}>
      <Resource result={report}>{(data) => <>
        <p>{data.ai_explanation || 'No financial activity was recorded.'}</p>
        <dl className="fx-details"><div><dt>Revenue</dt><dd>{amount(data.total_income)}</dd></div><div><dt>Expenses</dt><dd>{amount(data.total_expenses)}</dd></div><div><dt>Operating surplus</dt><dd>{amount(data.net_profit)}</dd></div><div><dt>Profit margin</dt><dd>{percent(data.profit_margin)}</dd></div></dl>
        <button className="fx-secondary" onClick={() => exportCsv({
          columns: ['Line item', 'Amount (INR)'],
          rows: [['Revenue', data.total_income], ['Expenses', data.total_expenses],
            ['Operating surplus', data.net_profit], ...data.category_breakdown.map(row => [row.category, row.amount])],
        }, 'finx-' + period + '-report-' + month + '.csv')}>Export report CSV</button>
        {data.category_breakdown.length > 0 && <div className="fx-table-wrap"><table className="fx-table"><thead><tr><th>Category</th><th>Amount</th><th>Share of expenses</th></tr></thead>
          <tbody>{data.category_breakdown.map((row) => <tr key={row.category}><th scope="row">{row.category}</th><td>{amount(row.amount)}</td><td>{percent(row.percent_of_expenses)}</td></tr>)}</tbody></table></div>}
      </>}</Resource>
    </Panel>
    <div id="what-if-simulator" tabIndex={-1}><Panel title="What-if analysis" subtitle="Apply planned changes to the posted monthly totals.">
      <form className="fx-form" onSubmit={simulate}>
        <label className="fx-field">Revenue change (%)<input name="income_change_percent" type="number" min="-100" max="1000" step="0.01" defaultValue="0" required /></label>
        <label className="fx-field">Expense change (%)<input name="expense_change_percent" type="number" min="-100" max="1000" step="0.01" defaultValue="0" required /></label>
        <label className="fx-field">Additional expense (INR)<input name="extra_expense" type="number" min="0" step="0.01" defaultValue="0" required /></label>
        <label className="fx-field">Hiring cost (INR)<input name="hiring_cost" type="number" min="0" step="0.01" defaultValue="0" required /></label>
        <button className="fx-primary" disabled={busy}>{busy ? 'Calculating…' : 'Run scenario'}</button>
      </form>
      <ErrorMessage>{error}</ErrorMessage>
      {scenario && <p className="fx-notice"><strong>Projected surplus {amount(scenario.projected_profit)}.</strong> {scenario.explanation}</p>}
    </Panel></div>
  </>
}

export function SettingsPage({ session, onSignIn, onSignOut, protectedRoute = false, navigate }) {
  const [status, setStatus] = useState({ busy: false })
  async function signIn(event) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    setStatus({ busy: true })
    try {
      const credentials = await api.signIn(form.get('email'), form.get('password'))
      const verified = await api.session(credentials.access_token)
      onSignIn({ email: credentials.user?.email ?? form.get('email'), token: credentials.access_token, ...verified })
      setStatus({ busy: false })
    } catch (error) { setStatus({ busy: false, error: error.message }) }
  }
  return <Panel title={protectedRoute ? 'Protected workspace' : 'Account and workspace'} subtitle="Supabase email and password authentication">
    {session ? <>
      <p>Signed in as <strong>{session.email}</strong>.</p>
      <p className="fx-notice">{session.real_data_enabled ? 'Real transaction access requires an authorized organization.' : 'Real data is disabled until tenant isolation is verified.'}</p>
      <button className="fx-secondary" onClick={onSignOut}>Sign out</button>
    </> : <>
      {protectedRoute && <p className="fx-notice">Sign in to open the protected workspace.</p>}
      <form className="fx-form" onSubmit={signIn}>
        <label className="fx-field">Email<input type="email" name="email" autoComplete="email" required /></label>
        <label className="fx-field">Password<input type="password" name="password" autoComplete="current-password" required /></label>
        <button className="fx-primary" disabled={status.busy}>{status.busy ? 'Verifying…' : 'Sign in'}</button>
      </form>
      <ErrorMessage>{status.error}</ErrorMessage>
    </>}
    <div className="fx-settings-footer"><button className="fx-link" onClick={() => navigate(protectedRoute ? 'settings' : 'workspace')}>{protectedRoute ? 'Back to settings' : 'Open protected workspace'} →</button></div>
  </Panel>
}
