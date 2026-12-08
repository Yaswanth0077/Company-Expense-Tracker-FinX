import { useEffect, useState } from 'react'
import { api, demoSessionEvents } from './api'
import { ErrorMessage, Loading } from './FinanceApp'
import {
  AnalystPage, AnomaliesPage, DepartmentsPage, ForecastsPage,
  OverviewPage, PerformancePage, ReportsPage,
} from './CorporatePages'
import CorporateTransactions from './CorporateTransactions'
import { useFinxRequest } from './useFinxRequest'
import './CorporateApp.css'

const NAV = [
  ['overview', 'Overview', '▦'], ['transactions', 'Transactions', '↔'],
  ['departments', 'Departments & Budgets', '▤'], ['forecasts', 'Forecasts', '⤴'],
  ['anomalies', 'Anomalies', '◇'], ['analyst', 'FinX Analyst', '✧'],
  ['performance', 'Model Performance', '◫'], ['reports', 'Reports', '▧'],
]
const TITLES = Object.fromEntries(NAV.map(([id, label]) => [id, label]))
const route = () => {
  const value = window.location.hash.slice(1).split('/')[1]
  return Object.hasOwn(TITLES, value) ? value : 'overview'
}

export default function CorporateApp() {
  const [renewed, setRenewed] = useState(false)
  const [revision, setRevision] = useState(0)
  const configRequest = useFinxRequest(api.demoConfig, revision)
  const [page, setPage] = useState(route)
  const [menu, setMenu] = useState(false)
  const [selectedMonth, setSelectedMonth] = useState('')
  const [selectedDepartment, setDepartment] = useState('')
  const config = configRequest.data
  const month = page !== 'transactions' && config && (selectedMonth < config.first_month || selectedMonth > config.last_month) ? config.last_month : selectedMonth || config?.last_month
  const department = selectedDepartment || (config?.departments.includes('Engineering') ? 'Engineering' : config?.departments[0])
  const protectedLabel = 'Synthetic demo'

  useEffect(() => {
    const change = () => { setPage(route()); setMenu(false) }
    const expire = () => { setRenewed(true); setRevision(value => value + 1) }
    window.addEventListener('hashchange', change)
    demoSessionEvents.addEventListener('expired', expire)
    return () => {
      window.removeEventListener('hashchange', change)
      demoSessionEvents.removeEventListener('expired', expire)
    }
  }, [])

  function navigate(next) {
    window.location.hash = 'demo/' + next
    setPage(next)
    setMenu(false)
  }

  const shared = { month, config, navigate, department, setDepartment }
  const Page = {
    overview: OverviewPage, departments: DepartmentsPage, forecasts: ForecastsPage,
    anomalies: AnomaliesPage, analyst: AnalystPage, performance: PerformancePage, reports: ReportsPage,
  }[page]

  return <div className="fx-app">
    <a className="fx-skip" href="#finx-main" onClick={(event) => { event.preventDefault(); document.getElementById('finx-main')?.focus() }}>Skip to main content</a>
    <aside className={'fx-sidebar' + (menu ? ' expanded' : '')}>
      <button className="fx-brand" onClick={() => navigate('overview')} aria-label="FinX overview">
        <span className="fx-brand-mark" aria-hidden="true"><i /><i /><i /></span>
        <span><strong>Fin<span>X</span></strong><small>Predict. Detect. Optimize.</small></span>
      </button>
      <nav aria-label="Workspace navigation" className="fx-nav">
        {NAV.map(([id, label, icon]) => <a key={id} href={'#demo/' + id} aria-current={page === id ? 'page' : undefined}
          onClick={(event) => { event.preventDefault(); navigate(id) }}><span aria-hidden="true">{icon}</span>{label}</a>)}
      </nav>
      <div className="fx-sidebar-foot"><span className="fx-avatar">FX</span><div><strong>FinX Workspace</strong><small>{protectedLabel}</small></div></div>
    </aside>
    <main id="finx-main" tabIndex={-1} className="fx-main">
      <header className="fx-topbar">
        <div className="fx-breadcrumbs"><button className="fx-menu fx-secondary" aria-expanded={menu} aria-label="Toggle navigation" onClick={() => setMenu(!menu)}>☰</button><b className="fx-mobile-brand">FinX</b><span>Workspace</span><span aria-hidden="true">/</span><strong>{TITLES[page] || 'Protected workspace'}</strong></div>
        <div className="fx-top-actions"><span className="fx-pill teal">● {protectedLabel}</span><a href="#dashboard">Company workspace</a></div>
      </header>
      <div className="fx-content">
        <div className="fx-heading">
          <div><h1>{page === 'overview' ? 'Financial Overview' : TITLES[page] || 'Protected workspace'}</h1>
            {page === 'overview' && <p>Corporate financial intelligence and budget management</p>}
          </div>
          {month && !['settings', 'performance', 'workspace'].includes(page) && <label className="fx-field fx-period">Reporting period<input aria-label="Reporting period" type="month" min={page === 'transactions' ? undefined : config.first_month} max={page === 'transactions' ? undefined : config.last_month}
            value={month} onChange={(event) => setSelectedMonth(event.target.value)} /></label>}
        </div>
        {renewed && <p role="status" className="fx-notice">The demo session expired. The dashboard reloads from the synthetic baseline. Review any interrupted edits before submitting again.</p>}
        {configRequest.loading ? <Loading>Opening FinX workspace…</Loading> : configRequest.error ? <ErrorMessage>{configRequest.error}</ErrorMessage> : page === 'performance' ? <PerformancePage /> : page === 'transactions' ? (
          <CorporateTransactions categories={config.categories} selectMonth={setSelectedMonth} month={month} departments={config.departments} onChange={()=>setRevision(n=>n+1)} refreshKey={revision} />
        ) : Page ? <Page key={page === 'reports' ? month : page} {...shared} /> : null}
      </div>
    </main>
  </div>
}
