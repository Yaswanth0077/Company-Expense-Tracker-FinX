import { useCallback, useEffect, useState } from 'react'
import { api, apiBaseUrl } from './api'
import './FinanceApp.css'

const CATEGORIES = {
  income: ['salary', 'sales', 'services', 'investments', 'refunds', 'other_income'],
  expense: ['housing', 'utilities', 'food', 'transportation', 'healthcare', 'software', 'payroll', 'marketing', 'supplies', 'taxes', 'travel', 'entertainment', 'other_expense'],
}
const localDate = () => {
  const date = new Date()
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`
}
const currentMonth = () => localDate().slice(0, 7)
const today = localDate
const money = (value) => Number(value || 0).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })
const monthLabel = (month) => new Date(`${month}-01T12:00:00`).toLocaleDateString(undefined, { month: 'long', year: 'numeric' })
const recentMonths = (value) => {
  const [year, month] = value.split('-').map(Number)
  return Array.from({ length: 6 }, (_, index) => {
    const date = new Date(year, month - 1 - (5 - index), 1)
    return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}`
  })
}

function ErrorMessage({ children }) {
  return children ? <p className="error-message" role="alert">{children}</p> : null
}

function Loading({ children = 'Loading…' }) {
  return <div className="loading"><span className="spinner" />{children}</div>
}

function Icon({ children }) {
  return <span className="nav-symbol" aria-hidden="true">{children}</span>
}

function App() {
  const [page, setPage] = useState('Overview')
  const [month, setMonth] = useState(currentMonth)
  const [summary, setSummary] = useState(null)
  const [history, setHistory] = useState([])
  const [transactions, setTransactions] = useState([])
  const [monthlyInsights, setMonthlyInsights] = useState(null)
  const [insightsLoading, setInsightsLoading] = useState(true)
  const [insightsError, setInsightsError] = useState('')
  const [budgetAlerts, setBudgetAlerts] = useState([])
  const [alertsLoading, setAlertsLoading] = useState(true)
  const [alertsError, setAlertsError] = useState('')
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [connected, setConnected] = useState(null)
  const [notice, setNotice] = useState('')
  const [accessToken, setAccessToken] = useState('')
  const [authEmail, setAuthEmail] = useState('')

  const authenticate = (session) => {
    setAccessToken(session.access_token)
    setAuthEmail(session.user?.email || '')
  }
  const signOut = () => {
    setAccessToken('')
    setAuthEmail('')
  }

  const refresh = useCallback(async () => {
    setLoading(true)
    setError('')
    try {
      const months = recentMonths(month)
      const [totals, rows, monthly] = await Promise.all([
        api.dashboard(month),
        api.transactions(month),
        Promise.all(months.map((item) => api.dashboard(item))),
      ])
      setSummary(totals)
      setTransactions(rows)
      setHistory(months.map((item, index) => ({
        month: item,
        income: monthly[index].total_income,
        expenses: monthly[index].total_expenses,
      })))
      setConnected(true)
    } catch (caught) {
      setError(caught.message)
      setConnected(false)
    } finally {
      setLoading(false)
    }
  }, [month])

  const loadInsights = useCallback(async () => {
    setInsightsLoading(true)
    setInsightsError('')
    try {
      setMonthlyInsights(await api.insights(month))
    } catch (caught) {
      setInsightsError(caught.message)
      setMonthlyInsights(null)
    } finally {
      setInsightsLoading(false)
    }
  }, [month])

  const loadBudgetAlerts = useCallback(async () => {
    setAlertsLoading(true)
    setAlertsError('')
    try {
      const response = await api.budgetAlerts(month)
      setBudgetAlerts(response.alerts)
    } catch (caught) {
      setAlertsError(caught.message)
      setBudgetAlerts([])
    } finally {
      setAlertsLoading(false)
    }
  }, [month])

  const refreshAll = useCallback(async () => {
    await Promise.all([refresh(), loadInsights(), loadBudgetAlerts()])
  }, [refresh, loadInsights, loadBudgetAlerts])

  useEffect(() => {
    const timer = window.setTimeout(refreshAll, 0)
    return () => window.clearTimeout(timer)
  }, [refreshAll])
  const notify = (text) => {
    setNotice(text)
    window.setTimeout(() => setNotice(''), 4000)
  }

  return (
    <div className="shell">
      <aside className="sidebar">
        <button className="brand" onClick={() => setPage('Overview')}><span className="brand-icon">f</span><span>finwise<small>FINANCE INSIGHT</small></span></button>
        <p className="nav-caption">WORKSPACE</p>
        <nav aria-label="Main navigation">
          {[['Overview', '▦'], ['Transactions', '⇄'], ['AI Insights', '✳']].map(([label, icon]) => (
            <button type="button" className={`nav-item ${page === label ? 'active' : ''}`} key={label} onClick={() => setPage(label)}>
              <Icon>{icon}</Icon>{label}{label === 'AI Insights' && <span className="ai-tag">AI</span>}
            </button>
          ))}
        </nav>
        <div className="sidebar-bottom">
          <div className="connection"><i className={connected === true ? 'connected' : connected === false ? 'disconnected' : ''} />{connected === true ? 'API connected' : connected === false ? 'API unavailable' : 'Connecting…'}</div>
          <div className="profile"><span className="avatar">F</span><span><b>Finance workspace</b><small>Personal account</small></span></div>
        </div>
      </aside>
      <main className="main">
        <header className="topbar"><div className="mobile-brand"><span className="brand-icon">f</span> finwise</div><div className="top-actions"><label>PERIOD <input aria-label="Dashboard month" type="month" value={month} onChange={(event) => setMonth(event.target.value)} /></label><span className="avatar small-avatar">F</span></div></header>
        <div className="content">
          {error && <div className="error-banner"><ErrorMessage>{error}</ErrorMessage><button onClick={refreshAll}>Retry</button></div>}
          {notice && <div className="notice" role="status">{notice}</div>}
          {page === 'Overview' && <Overview summary={summary} history={history} transactions={transactions} loading={loading} month={month} navigate={setPage} refresh={refreshAll} insights={monthlyInsights} insightsLoading={insightsLoading} insightsError={insightsError} budgetAlerts={budgetAlerts} alertsLoading={alertsLoading} alertsError={alertsError} refreshBudgetAlerts={loadBudgetAlerts} />}
          {page === 'Transactions' && <Transactions month={month} rows={transactions} loading={loading} refresh={refreshAll} notify={notify} accessToken={accessToken} />}
          {page === 'AI Insights' && <Insights month={month} accessToken={accessToken} authEmail={authEmail} onAuthenticated={authenticate} onSignOut={signOut} />}
        </div>
        <footer className="footer"><span>Private financial workspace</span><span>API · {apiBaseUrl}</span></footer>
      </main>
    </div>
  )
}

function Heading({ eyebrow, title, subtitle, action }) {
  return <div className="page-heading"><div><p className="eyebrow">{eyebrow}</p><h1>{title}</h1><p className="subtitle">{subtitle}</p></div>{action}</div>
}

function Stat({ title, value, note, color, icon, percent = false }) {
  return <article className={`stat ${color}`}><div className="stat-label">{title}<span>{icon}</span></div><strong>{value == null ? '—' : `${money(value)}${percent ? '%' : ''}`}</strong><small>{note}</small></article>
}

function Overview({ summary, history, transactions, loading, month, navigate, refresh, insights, insightsLoading, insightsError, budgetAlerts, alertsLoading, alertsError, refreshBudgetAlerts }) {
  const max = Math.max(1, ...history.flatMap((item) => [Number(item.income), Number(item.expenses)]))
  return <>
    <Heading eyebrow="YOUR FINANCES AT A GLANCE" title="Good to see you." subtitle={`Here’s how your business is doing in ${monthLabel(month)}.`} action={<button className="button primary" onClick={() => navigate('Transactions')}>＋ Add transaction</button>} />
    {loading && !summary ? <Loading>Loading your financial overview…</Loading> : <>
      <section className="stats">
        <Stat title="Total income" value={summary?.total_income} note="For selected month" color="green" icon="↗" />
        <Stat title="Total expenses" value={summary?.total_expenses} note="For selected month" color="rose" icon="↘" />
        <Stat title="Net profit" value={summary?.net_profit} note="Income minus expenses" color="violet" icon="⌁" />
        <Stat title="Profit margin" value={summary?.profit_margin} note="Percent of income retained" color="blue" icon="%" percent />
      </section>
      <section className="overview-grid">
        <article className="card chart-card"><div className="card-heading"><div><h2>Income & expenses</h2><p>Monthly comparison · last 6 months</p></div><div className="legend"><span><i className="income-key" />Income</span><span><i className="expense-key" />Expenses</span></div></div>
          {history.length ? <div className="chart">{history.map((item) => <div className="chart-group" key={item.month}><div className="bars"><span className="bar income-bar" style={{ height: `${Math.max(3, Number(item.income) / max * 100)}%` }} title={`Income ${money(item.income)}`} /><span className="bar expense-bar" style={{ height: `${Math.max(3, Number(item.expenses) / max * 100)}%` }} title={`Expenses ${money(item.expenses)}`} /></div><small>{new Date(`${item.month}-01T12:00:00`).toLocaleDateString(undefined, { month: 'short' })}</small></div>)}</div> : <div className="empty-chart">No transaction history yet.</div>}
        </article>
        <article className="card insight-cta"><div className="sparkle">✳</div><p className="eyebrow">SMART FINANCIAL INSIGHTS</p><h2>Make your next move with clarity.</h2><p>Explore your recorded transactions, compare budgets and simulate what’s next.</p><button className="text-button" onClick={() => navigate('AI Insights')}>Explore AI insights <span>→</span></button></article>
      </section>
      <section className="dashboard-panels">
        <FinancialInsightsPanel data={insights} loading={insightsLoading} error={insightsError} month={month} />
        <BudgetAlertsPanel alerts={budgetAlerts} loading={alertsLoading} error={alertsError} month={month} refresh={refreshBudgetAlerts} />
      </section>
      <section className="card recent-card"><div className="card-heading"><div><h2>Recent transactions</h2><p>Your latest activity for {monthLabel(month)}</p></div><button className="text-button" onClick={() => navigate('Transactions')}>View all →</button></div>
        {loading ? <Loading /> : transactions.length ? <TransactionTable rows={transactions.slice(0, 5)} refresh={refresh} /> : <EmptyState title="No transactions this month" text="Add an income or expense to see your financial picture." />}
      </section>
    </>}
  </>
}

function FinancialInsightsPanel({ data, loading, error, month }) {
  return <section className="card dashboard-panel">
    <div className="card-heading"><div><h2>AI financial insights</h2><p>Calculated from {monthLabel(month)} transactions</p></div><span className="tool-icon">✳</span></div>
    {loading ? <Loading>Analyzing actual transactions…</Loading> : error ? <ErrorMessage>{error}</ErrorMessage> : !data?.transaction_count ? <EmptyState title="No transactions to analyze" text="Add transactions for this month to generate grounded insights." /> : <>
      <div className="insight-metrics"><span>Income <b>{money(data.total_income)}</b></span><span>Expenses <b>{money(data.total_expenses)}</b></span><span>Profit <b>{money(data.net_profit)}</b></span></div>
      {data.top_spending_categories?.length > 0 && <p className="top-category">Highest spending: <b>{data.top_spending_categories[0].category}</b> · {money(data.top_spending_categories[0].percent_of_expenses)}% of expenses</p>}
      {data.insights?.length ? <div className="insight-list">{data.insights.slice(0, 3).map((item, index) => <article key={`${item.category}-${index}`}><b>{item.category || 'Overall'}</b><p>{item.observation}</p><small>Next step: {item.recommendation}</small></article>)}</div> : <p className="form-hint">{data.ai_status === 'unavailable' ? 'Add the Groq API key to enable narrative insights.' : 'AI narrative is currently unavailable; calculated metrics are shown.'}</p>}
    </>}
  </section>
}

function BudgetAlertsPanel({ alerts, loading, error, month, refresh }) {
  const [category, setCategory] = useState(CATEGORIES.expense[0])
  const [amount, setAmount] = useState('')
  const [saving, setSaving] = useState(false)
  const [saveError, setSaveError] = useState('')

  const save = async (event) => {
    event.preventDefault()
    setSaving(true); setSaveError('')
    try {
      await api.saveCategoryBudget({ month, category, budget_amount: amount })
      setAmount('')
      await refresh()
    } catch (caught) {
      setSaveError(caught.message)
    } finally {
      setSaving(false)
    }
  }

  return <section className="card dashboard-panel">
    <div className="card-heading"><div><h2>Category budget alerts</h2><p>Warnings start at eighty percent of budget</p></div><span className="tool-icon">◎</span></div>
    {loading ? <Loading>Checking monthly budgets…</Loading> : error ? <ErrorMessage>{error} Apply the updated backend/schema.sql in Supabase if the category_budgets table is missing.</ErrorMessage> : alerts.length ? <div className="alert-list">{alerts.map((alert) => <div className={`budget-alert ${alert.status}`} key={alert.category}>
      <div className="alert-top"><b>{alert.category}</b><span className={`alert-status ${alert.status}`}>{alert.status.replace('_', ' ')}</span></div>
      <div className="alert-amounts"><span>{money(alert.actual_spending)} spent</span><span>of {money(alert.budget_amount)}</span></div>
      <div className="progress"><i className={alert.status} style={{ width: `${alert.percent_used == null ? 100 : Math.min(Number(alert.percent_used), 100)}%` }} /></div>
      <small>{alert.percent_used == null ? 'Budget is zero; any spending exceeds it.' : `${money(alert.percent_used)}% used`} · {alert.remaining < 0 ? `${money(Math.abs(Number(alert.remaining)))} over` : `${money(alert.remaining)} remaining`}</small>
    </div>)}</div> : <EmptyState title="No category budgets saved" text="Set monthly category limits to receive spending alerts." />}
    {!error && <form className="budget-form" onSubmit={save}>
      <label>Category<select value={category} onChange={(event) => setCategory(event.target.value)}>{[...CATEGORIES.expense, 'Uncategorized'].map((item) => <option key={item} value={item}>{item.replaceAll('_', ' ')}</option>)}</select></label>
      <label>Monthly limit<input required type="number" min="0" step="0.01" value={amount} onChange={(event) => setAmount(event.target.value)} placeholder="0.00" /></label>
      <button className="button secondary compact" disabled={saving || !amount}>{saving ? 'Saving…' : 'Save limit'}</button>
      <ErrorMessage>{saveError}</ErrorMessage>
    </form>}
  </section>
}

function EmptyState({ title, text }) {
  return <div className="empty-state"><span>⌁</span><b>{title}</b><p>{text}</p></div>
}

function TransactionTable({ rows, refresh }) {
  const [error, setError] = useState('')
  const [deleting, setDeleting] = useState('')
  const remove = async (id) => {
    setDeleting(id)
    setError('')
    try { await api.deleteTransaction(id); await refresh() }
    catch (caught) { setError(caught.message) }
    finally { setDeleting('') }
  }
  return <>
    <ErrorMessage>{error}</ErrorMessage>
    <div className="table-scroll"><table><thead><tr><th>TRANSACTION</th><th>CATEGORY</th><th>DATE</th><th>AMOUNT</th><th /></tr></thead><tbody>
      {rows.map((row) => <tr key={row.id}><td><span className={`transaction-icon ${row.type}`}>{row.type === 'income' ? '↗' : '↘'}</span>{row.description || row.category}</td><td><span className="pill">{row.category}</span></td><td className="muted">{row.transaction_date}</td><td className={row.type === 'income' ? 'positive' : 'negative'}>{row.type === 'income' ? '+' : '−'}{money(row.amount)}</td><td><button className="delete" type="button" disabled={deleting === row.id} aria-label={`Delete ${row.description || row.type} transaction`} onClick={() => remove(row.id)}>{deleting === row.id ? '…' : '×'}</button></td></tr>)}
    </tbody></table></div>
  </>
}

function Transactions({ month, rows, loading, refresh, notify, accessToken }) {
  const [type, setType] = useState('expense')
  const [amount, setAmount] = useState('')
  const [description, setDescription] = useState('')
  const [category, setCategory] = useState('food')
  const [date, setDate] = useState(today)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const submit = async (event) => {
    event.preventDefault()
    setSaving(true); setError('')
    try {
      await api.createTransaction({ type, amount, description: description.trim() || null, category, transaction_date: date }, accessToken)
      setAmount(''); setDescription(''); setDate(today())
      notify('Transaction added successfully.')
      await refresh()
    } catch (caught) { setError(caught.message) }
    finally { setSaving(false) }
  }
  return <>
    <Heading eyebrow="YOUR ACTIVITY" title="Transactions" subtitle="Track income and expenses in one place." />
    <div className="transaction-layout">
      <section className="card form-card"><div className="card-heading"><div><h2>Add transaction</h2><p>Record a new income or expense.</p></div></div>
        <form className="form" onSubmit={submit}>
          <div className="switch"><button type="button" className={type === 'expense' ? 'selected expense' : ''} onClick={() => { setType('expense'); setCategory(CATEGORIES.expense[0]) }}>↘ Expense</button><button type="button" className={type === 'income' ? 'selected income' : ''} onClick={() => { setType('income'); setCategory(CATEGORIES.income[0]) }}>↗ Income</button></div>
          <label>Amount<input required type="number" min="0.01" step="0.01" inputMode="decimal" placeholder="0.00" value={amount} onChange={(event) => setAmount(event.target.value)} /></label>
          <label>Description<input maxLength="500" placeholder="e.g. Monthly cloud hosting" value={description} onChange={(event) => setDescription(event.target.value)} /></label>
          <label>Category<select value={category} onChange={(event) => setCategory(event.target.value)}>{[...CATEGORIES[type], 'Uncategorized'].map((value) => <option key={value} value={value}>{value.replaceAll('_', ' ')}</option>)}</select></label>
          <label>Date<input required type="date" value={date} onChange={(event) => setDate(event.target.value)} /></label>
          <ErrorMessage>{error}</ErrorMessage>
          <button className="button primary full" disabled={saving}>{saving ? 'Saving…' : 'Save transaction'}</button>
        </form>
      </section>
      <section className="card list-card"><div className="card-heading"><div><h2>Monthly activity</h2><p>{rows.length} transaction{rows.length === 1 ? '' : 's'} · {monthLabel(month)}</p></div><button className="button secondary compact" onClick={refresh} disabled={loading}>{loading ? 'Refreshing…' : 'Refresh'}</button></div>
        {loading ? <Loading /> : rows.length ? <TransactionTable rows={rows} refresh={refresh} /> : <EmptyState title="Nothing to show yet" text="Transactions you add for this period will appear here." />}
      </section>
    </div>
  </>
}

function Insights({ month, accessToken, authEmail, onAuthenticated, onSignOut }) {
  const [messages, setMessages] = useState([])
  const [question, setQuestion] = useState('')
  const [dataMode, setDataMode] = useState('demo')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [authBusy, setAuthBusy] = useState(false)
  const [authError, setAuthError] = useState('')
  const [chatBusy, setChatBusy] = useState(false)
  const [chatError, setChatError] = useState('')
  const [type, setType] = useState('expense')
  const [description, setDescription] = useState('')
  const [category, setCategory] = useState('')
  const [categoryBusy, setCategoryBusy] = useState(false)
  const [categoryError, setCategoryError] = useState('')
  const [incomeChange, setIncomeChange] = useState('0')
  const [expenseChange, setExpenseChange] = useState('0')
  const [extraExpense, setExtraExpense] = useState('')
  const [hiringCost, setHiringCost] = useState('')
  const [projection, setProjection] = useState(null)
  const [scenarioError, setScenarioError] = useState('')
  const [scenarioBusy, setScenarioBusy] = useState(false)
  const [incomeBudget, setIncomeBudget] = useState('')
  const [expenseBudget, setExpenseBudget] = useState('')
  const [comparison, setComparison] = useState(null)
  const [budgetError, setBudgetError] = useState('')
  const [budgetBusy, setBudgetBusy] = useState(false)
  const [monthlyReport, setMonthlyReport] = useState(null)
  const [reportError, setReportError] = useState('')
  const [reportBusy, setReportBusy] = useState(false)

  const changeDataMode = (mode) => {
    setDataMode(mode)
    setMessages([])
    setChatError('')
  }

  const authenticate = async (event) => {
    event.preventDefault()
    setAuthBusy(true); setAuthError('')
    try {
      onAuthenticated(await api.signIn(email.trim(), password))
      setPassword('')
      setMessages([])
    } catch (caught) { setAuthError(caught.message) }
    finally { setAuthBusy(false) }
  }

  const ask = async (event) => {
    event.preventDefault()
    const text = question.trim()
    if (!text || chatBusy) return
    if (dataMode === 'real' && !accessToken) {
      setChatError('Sign in before using real transaction data.')
      return
    }
    const history = messages.slice(-6).map((item) => `${item.role}: ${item.content}`).join('\n')
    const contextLimit = Math.max(0, 2000 - text.length - 30)
    const context = contextLimit ? history.slice(-contextLimit) : ''
    setMessages((items) => [...items, { role: 'user', content: text }])
    setQuestion(''); setChatBusy(true); setChatError('')
    try {
      const message = context ? `Conversation:\n${context}\n\nNew question: ${text}` : text
      const result = await api.chat(message, dataMode, dataMode === 'demo' ? '2026-11' : month, accessToken)
      setMessages((items) => [...items, {
        role: 'assistant',
        content: result.answer,
        summary: result.summary,
        categories: result.category_breakdown,
        dataSource: result.data_source,
        month: result.month,
      }])
    } catch (caught) { setChatError(caught.message) }
    finally { setChatBusy(false) }
  }

  const categorize = async (event) => {
    event.preventDefault()
    setCategoryBusy(true); setCategoryError(''); setCategory('')
    try { setCategory((await api.categorize({ type, description })).category) }
    catch (caught) { setCategoryError(caught.message) }
    finally { setCategoryBusy(false) }
  }

  const runScenario = async (event) => {
    event.preventDefault()
    setScenarioBusy(true); setScenarioError('')
    try {
      setProjection(await api.simulate({ month, income_change_percent: incomeChange, expense_change_percent: expenseChange, extra_expense: extraExpense || '0', hiring_cost: hiringCost || '0' }))
    } catch (caught) { setScenarioError(caught.message); setProjection(null) }
    finally { setScenarioBusy(false) }
  }

  const compareBudget = async (event) => {
    event.preventDefault()
    setBudgetBusy(true); setBudgetError('')
    try { setComparison(await api.compareBudget({ month, income_budget: incomeBudget || '0', expense_budget: expenseBudget || '0' })) }
    catch (caught) { setBudgetError(caught.message); setComparison(null) }
    finally { setBudgetBusy(false) }
  }

  const createMonthlyReport = async () => {
    setReportBusy(true); setReportError('')
    try { setMonthlyReport(await api.monthlyReport(month)) }
    catch (caught) { setReportError(caught.message); setMonthlyReport(null) }
    finally { setReportBusy(false) }
  }

  return <>
    <Heading eyebrow="YOUR AI FINANCE COPILOT" title="AI Insights" subtitle="Grounded in your real transaction history. No invented numbers." action={<button className="button secondary" onClick={createMonthlyReport} disabled={reportBusy}>{reportBusy ? 'Generating…' : 'Generate monthly report'}</button>} />
    {(reportBusy || reportError || monthlyReport) && <MonthlyReport report={monthlyReport} loading={reportBusy} error={reportError} month={month} />}
    <div className="insights-layout">
      <section className="card assistant">
        <div className="card-heading"><div><h2><span className="assistant-mark">✳</span> Finance assistant</h2><p>Ask questions about one month of financial activity.</p></div><span className="ready">● Ready</span></div>
        <div className="mode-switch" role="group" aria-label="Financial data source">
          <button type="button" className={dataMode === 'demo' ? 'selected' : ''} aria-pressed={dataMode === 'demo'} onClick={() => changeDataMode('demo')}>Demo data</button>
          <button type="button" className={dataMode === 'real' ? 'selected' : ''} aria-pressed={dataMode === 'real'} onClick={() => changeDataMode('real')}>Real transactions</button>
        </div>
        <div className={`source-indicator ${dataMode}`} role="status">
          {dataMode === 'demo' ? 'Sample data · November 2026' : `Authenticated Supabase data · ${monthLabel(month)}`}
        </div>
        {dataMode === 'real' && (accessToken
          ? <div className="auth-state"><span>Signed in{authEmail ? ` as ${authEmail}` : ''}</span><button type="button" className="text-button" onClick={() => { onSignOut(); setMessages([]) }}>Sign out</button></div>
          : <form className="form auth-form" onSubmit={authenticate}>
            <label>Email<input type="email" autoComplete="username" required value={email} onChange={(event) => setEmail(event.target.value)} /></label>
            <label>Password<input type="password" autoComplete="current-password" required value={password} onChange={(event) => setPassword(event.target.value)} /></label>
            <ErrorMessage>{authError}</ErrorMessage>
            <button className="button secondary full" disabled={authBusy}>{authBusy ? 'Signing in…' : 'Sign in with Supabase'}</button>
            <p className="form-hint">The access token stays in memory and is sent only to this backend for real-mode requests.</p>
          </form>
        )}
        <div className="chat-log" aria-live="polite">
          {!messages.length && <div className="welcome"><span>✳</span><b>Ask about your finances.</b><p>{dataMode === 'demo' ? 'Explore clearly labeled sample transactions for November 2026.' : 'Sign in to ask about your authenticated transactions.'}</p>{['Where am I spending the most?', 'How much did I earn after expenses?', 'What are my largest expense categories?'].map((value) => <button key={value} onClick={() => setQuestion(value)}>{value} <span>↗</span></button>)}</div>}
          {messages.map((item, index) => <div className={`chat-message ${item.role}`} key={`${item.role}-${index}`}><span>{item.role === 'assistant' ? '✳' : 'Y'}</span><div><small>{item.role === 'assistant' ? 'Finance assistant' : 'You'}</small><p>{item.content}</p>{item.summary && <ChatFacts summary={item.summary} categories={item.categories} dataSource={item.dataSource} month={item.month} />}</div></div>)}
          {chatBusy && <Loading>Checking your transactions…</Loading>}
        </div>
        <ErrorMessage>{chatError}</ErrorMessage>
        <form className="chat-input" onSubmit={ask}><input aria-label="Ask the financial assistant" maxLength="2000" placeholder="Ask a question about your finances…" value={question} onChange={(event) => setQuestion(event.target.value)} /><button disabled={!question.trim() || chatBusy || (dataMode === 'real' && !accessToken)} aria-label="Send message">↑</button></form>
        <small className="disclaimer">Verified figures are calculated in Python. Chat text is sent to the configured Groq API. Not financial advice.</small>
      </section>

      <section className="card tool-card">
        <div className="card-heading"><div><h2>Smart categorization</h2><p>Get a structured category suggestion.</p></div><span className="tool-icon">✳</span></div>
        <form className="form compact-form" onSubmit={categorize}>
          <label>Transaction type<select value={type} onChange={(event) => setType(event.target.value)}><option value="expense">Expense</option><option value="income">Income</option></select></label>
          <label>Description<textarea required maxLength="500" rows="3" placeholder="e.g. Monthly cloud hosting invoice" value={description} onChange={(event) => setDescription(event.target.value)} /></label>
          <ErrorMessage>{categoryError}</ErrorMessage>
          {category && <div className="category-result"><small>SUGGESTED CATEGORY</small><b>{category.replaceAll('_', ' ')}</b></div>}
          <button className="button secondary full" disabled={categoryBusy || !description.trim()}>{categoryBusy ? 'Categorizing…' : 'Suggest category ✳'}</button>
        </form>
      </section>

      <section className="card tool-card">
        <div className="card-heading"><div><h2>What-if simulator</h2><p>Model possible changes to monthly profit.</p></div><span className="tool-icon">↗</span></div>
        <form className="form compact-form" onSubmit={runScenario}>
          <div className="fields"><label>Revenue change (%)<input type="number" min="-100" max="1000" step="0.1" value={incomeChange} onChange={(event) => setIncomeChange(event.target.value)} /></label><label>Recurring expense change (%)<input type="number" min="-100" max="1000" step="0.1" value={expenseChange} onChange={(event) => setExpenseChange(event.target.value)} /></label></div>
          <div className="fields"><label>Additional expense<input type="number" min="0" step="0.01" placeholder="0.00" value={extraExpense} onChange={(event) => setExtraExpense(event.target.value)} /></label><label>One-time hiring cost<input type="number" min="0" step="0.01" placeholder="0.00" value={hiringCost} onChange={(event) => setHiringCost(event.target.value)} /></label></div>
          <p className="form-hint">Based on {monthLabel(month)}. Python calculates; AI only explains.</p><ErrorMessage>{scenarioError}</ErrorMessage>
          <button className="button primary full" disabled={scenarioBusy}>{scenarioBusy ? 'Calculating…' : 'Run simulation →'}</button>
        </form>
        {projection && <div className="projection"><small>PROJECTED NET PROFIT</small><strong>{money(projection.projected_profit)}</strong><div><span>Baseline profit</span><b>{money(projection.baseline_profit)}</b></div><div><span>Projected income</span><b>{money(projection.projected_income)}</b></div><div><span>Projected expenses</span><b>{money(projection.projected_expenses)}</b></div>
          {projection.explanation && <p>{projection.explanation}</p>}
          {projection.explanation_status !== 'available' && <p className="form-hint">{projection.explanation_status === 'llm_unavailable' ? 'LLM explanation unavailable; Python projection is shown.' : 'LLM explanation failed; Python projection is shown.'}</p>}
        </div>}
      </section>

      <section className="card tool-card">
        <div className="card-heading"><div><h2>Budget comparison</h2><p>Compare your planned targets with actuals.</p></div><span className="tool-icon">◎</span></div>
        <form className="form compact-form" onSubmit={compareBudget}>
          <div className="fields"><label>Income target<input type="number" min="0" step="0.01" placeholder="0.00" value={incomeBudget} onChange={(event) => setIncomeBudget(event.target.value)} /></label><label>Expense limit<input type="number" min="0" step="0.01" placeholder="0.00" value={expenseBudget} onChange={(event) => setExpenseBudget(event.target.value)} /></label></div>
          <p className="form-hint">Actuals from {monthLabel(month)} transaction records.</p><ErrorMessage>{budgetError}</ErrorMessage>
          <button className="button secondary full" disabled={budgetBusy}>{budgetBusy ? 'Comparing…' : 'Compare budget →'}</button>
        </form>
        {comparison && <div className="budget-results"><BudgetResult label="Income" data={comparison.income} /><BudgetResult label="Expenses" data={comparison.expenses} /></div>}
      </section>
    </div>
  </>
}

function MonthlyReport({ report, loading, error, month }) {
  const reportMonth = report?.month || month
  return <section className="card monthly-report">
    <div className="card-heading"><div><h2>{monthLabel(reportMonth)} financial report</h2><p>Verified calculations from saved transactions</p></div><span className="tool-icon">▤</span></div>
    {loading ? <Loading>Preparing the monthly report…</Loading> : error ? <ErrorMessage>{error}</ErrorMessage> : <>
      <div className="report-metrics">
        <div><small>INCOME</small><b>{money(report.summary.total_income)}</b></div>
        <div><small>EXPENSES</small><b>{money(report.summary.total_expenses)}</b></div>
        <div><small>NET PROFIT</small><b>{money(report.summary.net_profit)}</b></div>
        <div><small>PROFIT MARGIN</small><b>{money(report.summary.profit_margin)}%</b></div>
      </div>
      <p className="form-hint">{report.summary.transaction_count} recorded transaction{report.summary.transaction_count === 1 ? '' : 's'}</p>
      {report.ai_explanation ? <p className="report-explanation">{report.ai_explanation}</p> : <p className="form-hint">{report.ai_status === 'unavailable' ? 'LLM explanation unavailable; verified calculations and category breakdown are still available.' : report.ai_status === 'no_data' ? 'No transactions were recorded in this month.' : 'AI explanation unavailable; verified calculations and category breakdown are still available.'}</p>}
      {report.category_breakdown.length > 0 && <div className="report-breakdown"><h3>Expense categories</h3>{report.category_breakdown.map((item) => <div className="report-category" key={item.category}><span>{item.category}</span><b>{money(item.amount)}</b><span>{money(item.percent_of_expenses)}%</span></div>)}</div>}
      {report.recommendations.length > 0 && <div className="report-recommendations"><h3>Recommendations</h3><ul>{report.recommendations.map((item, index) => <li key={`${index}-${item}`}>{item}</li>)}</ul></div>}
    </>}
  </section>
}

function ChatFacts({ summary, categories, dataSource, month }) {
  return <div className="chat-facts">
    <small>{dataSource} · {monthLabel(month)}</small>
    <div><span>Income <b>{money(summary.total_income)}</b></span><span>Expenses <b>{money(summary.total_expenses)}</b></span><span>Net savings <b>{money(summary.net_savings)}</b></span></div>
    {categories?.length > 0 && <p>Top expense category: <b>{categories[0].category}</b> · {money(categories[0].amount)} ({money(categories[0].percent_of_expenses)}%)</p>}
  </div>
}

function BudgetResult({ label, data }) {
  const remaining = Number(data.budget) - Number(data.actual)
  const percent = Number(data.budget) > 0 ? Math.min(Number(data.actual) / Number(data.budget) * 100, 100) : Number(data.actual) > 0 ? 100 : 0
  return <div className="budget-result"><div><span>{label}</span><b>{money(data.actual)} <small>of {money(data.budget)}</small></b></div><div className="progress"><i className={remaining < 0 ? 'over' : ''} style={{ width: `${percent}%` }} /></div><small className={remaining < 0 ? 'over-text' : ''}>{remaining < 0 ? `${money(Math.abs(remaining))} over target` : `${money(remaining)} remaining`}</small></div>
}

export default App
