import { useEffect, useState } from 'react'
import { api } from './api'
import { ErrorMessage, Loading } from './FinanceApp'
import CorporateApp from './CorporateApp'
import CompanyWorkspace from './CompanyWorkspace'
import {
  authRoute, clearSession, finishLink, forgotPassword, passwordError, refreshSession,
  register, rememberSession, resetPassword, signIn, signOut, storedSession,
} from './auth'
import './AuthApp.css'

const go = (page) => { location.hash = page }
const nearExpiry = (session) => session.expires_at * 1000 < Date.now() + 60_000
let bootPromise

async function loadAccount(session) {
  let tokens = session
  if (nearExpiry(tokens)) tokens = rememberSession(await refreshSession(tokens))
  const profile = await api.account(tokens.access_token)
  return { tokens, profile }
}

function bootstrap() {
  if (bootPromise) return bootPromise
  bootPromise = (async () => {
    const search = new URLSearchParams(location.search)
    const flow = search.get('auth')
    if (['verify', 'recovery'].includes(flow)) {
      const code = search.get('code')
      history.replaceState(null, '', location.pathname + (flow === 'recovery' ? '#reset' : '#login'))
      if (flow === 'recovery') clearSession()
      if (!code) throw new Error('This email link is invalid or expired.')
      const session = await finishLink(flow, code)
      if (flow === 'recovery') return { recovery: session.access_token }
      return { account: await loadAccount(rememberSession(session)) }
    }
    const session = storedSession()
    return session ? { account: await loadAccount(session) } : {}
  })()
  return bootPromise
}

function Brand() {
  return <span className="fx-auth-brand"><span className="fx-brand-mark" aria-hidden="true"><i /><i /><i /></span><strong>Fin<span>X</span></strong></span>
}

function PasswordField({ label, name, current }) {
  const [shown, setShown] = useState(false)
  return <label className="fx-field">{label}
    <span className="fx-password">
      <input name={name} type={shown ? 'text' : 'password'} autoComplete={current ? 'current-password' : 'new-password'} required />
      <button type="button" className="fx-link" aria-label={(shown ? 'Hide ' : 'Show ') + label.toLowerCase()}
        aria-pressed={shown} onClick={() => setShown(!shown)}>{shown ? 'Hide' : 'Show'}</button>
    </span>
  </label>
}

function AuthForm({ page, onLogin, recovery, finishReset, banner }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  async function submit(event) {
    event.preventDefault()
    setBusy(true)
    setError('')
    setNotice('')
    const form = event.currentTarget
    const values = Object.fromEntries(new FormData(form))
    try {
      if (page === 'register') {
        await register(values)
        setNotice('If this address can be registered, check your inbox for a verification link. Existing users can sign in or reset their password.')
        form.reset()
      } else if (page === 'forgot') {
        await forgotPassword(values.email)
        setNotice('If an account exists, Supabase will send a reset link. Open it in this browser.')
        form.reset()
      } else if (page === 'reset') {
        const problem = passwordError(values.password) || (values.password !== values.confirmation ? 'Passwords do not match.' : '')
        if (problem) throw new Error(problem)
        await resetPassword(recovery, values.password)
        await finishReset()
      } else {
        await onLogin(await signIn(values.email, values.password))
      }
    } catch (failure) { setError(failure.message) }
    finally { setBusy(false) }
  }
  const titles = { login: 'Sign in to FinX', register: 'Create your account', forgot: 'Forgot your password?', reset: 'Set a new password' }
  return <main className="fx-auth">
    <aside className="fx-auth-side">
      <Brand />
      <div><p>Predict. Detect. Optimize.</p><h2>Financial clarity for your company.</h2></div>
    </aside>
    <div className="fx-auth-content">
      <div className="fx-auth-card">
        <Brand />
        <h1>{titles[page]}</h1>
        {page === 'register' && <p>Your verified account starts with an empty company workspace.</p>}
        {page === 'forgot' && <p>Enter your account email to request a reset link.</p>}
        {banner && <p className="fx-notice" role="status">{banner}</p>}
        <ErrorMessage>{error}</ErrorMessage>
        {notice && <p className="fx-notice" role="status">{notice}</p>}
        {page === 'reset' && !recovery ? <p>Request a new reset email to continue.</p> : <form className="fx-auth-form" onSubmit={submit}>
          {page === 'register' && <>
            <label className="fx-field">Full name<input name="fullName" autoComplete="name" maxLength={100} required /></label>
            <label className="fx-field">Company name<input name="companyName" autoComplete="organization" maxLength={120} required /></label>
          </>}
          {page !== 'reset' && <label className="fx-field">Email<input name="email" type="email" autoComplete="email" maxLength={254} required /></label>}
          {page !== 'forgot' && <PasswordField label={page === 'reset' ? 'New password' : 'Password'} name="password" current={page === 'login'} />}
          {['register', 'reset'].includes(page) && <PasswordField label="Confirm password" name="confirmation" />}
          {page === 'login' && <a href="#forgot">Forgot password?</a>}
          <button className="fx-primary" disabled={busy}>{busy ? 'Working…' : {
            login: 'Sign in', register: 'Register', forgot: 'Send reset email', reset: 'Save new password',
          }[page]}</button>
        </form>}
        <div className="fx-auth-links">
          {page === 'login' ? <a href="#register">Create an account</a> : <a href="#login">Back to sign in</a>}
          <a href="#demo">Explore Demo</a>
        </div>
      </div>
    </div>
  </main>
}

function Dashboard({ account, logout }) {
  const { profile, tokens } = account
  const [organization, setOrganization] = useState('')
  const [month, setMonth] = useState(() => new Date().toISOString().slice(0, 7))
  const selected = profile.organizations.find((company) => company.id === organization) || profile.organizations[0]
  return <div className="fx-app fx-account-app">
    <main className="fx-main">
      <header className="fx-topbar">
        <Brand />
        <div className="fx-top-actions">
          {selected && profile.real_data_enabled && <a href="#demo">Explore Demo</a>}
          <details><summary>Profile · {profile.full_name}</summary><p>{profile.email}</p><button className="fx-secondary" onClick={logout}>Sign out</button></details>
        </div>
      </header>
      <div className="fx-content">
        <div className="fx-heading">
          <div><h1>{selected?.name || 'Company dashboard'}</h1><p>Signed in as {profile.full_name}</p></div>
          {selected && profile.real_data_enabled && <label className="fx-field">Reporting period<input type="month" value={month} onChange={(event) => setMonth(event.target.value)} /></label>}
        </div>
        {profile.organizations.length > 1 && <label className="fx-field">Company<select value={selected.id} onChange={(event) => setOrganization(event.target.value)}>
          {profile.organizations.map((company) => <option key={company.id} value={company.id}>{company.name}</option>)}
        </select></label>}
        {selected && profile.real_data_enabled
          ? month && <CompanyWorkspace key={selected.id + month} month={month} workspace={{ token: tokens.access_token, organization: selected.id }} />
          : <>
            <section className="fx-panel fx-demo-launch" aria-labelledby="demo-launch-title">
              <span className="fx-pill teal">Synthetic data</span>
              <h2 id="demo-launch-title">Explore the FinX demo</h2>
              <p>Use a fictional company’s transactions and budgets to explore the dashboard, forecasts, anomaly detection, FinX Analyst and the What-If Simulator. Demo activity is separate from your company workspace.</p>
              <a className="fx-primary" href="#demo/overview">Launch demo dashboard</a>
            </section>
            <p className="fx-notice">{!selected ? 'Your account has no company membership.' : 'Company financial access is disabled pending tenant-isolation verification.'}</p>
          </>}
      </div>
    </main>
  </div>
}

export default function AuthApp() {
  const [hash, setHash] = useState(() => location.hash)
  const [state, setState] = useState({ loading: true })
  const page = authRoute(hash, Boolean(state.account))

  useEffect(() => {
    let current = true
    const routeChanged = () => setHash(location.hash)
    addEventListener('hashchange', routeChanged)
    bootstrap().then(
      (result) => { if (current) { routeChanged(); setState(result); if (result.account && !location.hash.startsWith('#demo')) go('dashboard') } },
      (error) => { if (current) { clearSession(); routeChanged(); setState({ banner: error.message }) } },
    )
    return () => { current = false; removeEventListener('hashchange', routeChanged) }
  }, [])

  useEffect(() => {
    if (!state.account) return
    let current = true
    const tokens = state.account.tokens
    const timeout = setTimeout(async () => {
      try {
        const next = await refreshSession(tokens)
        if (!current) return
        const renewed = rememberSession(next)
        const profile = await api.account(renewed.access_token)
        if (current) setState({ account: { tokens: renewed, profile } })
      } catch {
        if (current) { clearSession(); setState({ banner: 'Your session ended. Sign in again.' }); go('login') }
      }
    }, Math.max(0, tokens.expires_at * 1000 - Date.now() - 60_000))
    return () => { current = false; clearTimeout(timeout) }
  }, [state.account])

  async function login(tokens) {
    try {
      setState({ account: await loadAccount(rememberSession(tokens)) })
      go('dashboard')
    } catch (error) { clearSession(); throw error }
  }

  async function logout() {
    const token = state.account.tokens.access_token
    clearSession()
    setState({})
    go('login')
    try { await signOut(token) }
    catch { setState({ banner: 'You are signed out on this device. Supabase could not revoke the session.' }) }
  }

  async function finishReset() {
    try { await signOut(state.recovery) } catch { clearSession() }
    setState({ banner: 'Password updated. Sign in using your new password.' })
    go('login')
  }

  if (state.loading) return <Loading>Checking your session…</Loading>
  if (page === 'demo') return <CorporateApp />
  if (page === 'dashboard') return <Dashboard account={state.account} logout={logout} />
  return <AuthForm key={page} page={page} banner={state.banner} recovery={state.recovery} onLogin={login} finishReset={finishReset} />
}
