const project = (import.meta.env.VITE_SUPABASE_URL || '').replace(/\/+$/, '')
const publicKey = import.meta.env.VITE_SUPABASE_ANON_KEY || ''
const SESSION = 'finx.supabase.session'
const PKCE = 'finx.supabase.pkce.'

async function request(path, body, token, method = 'POST') {
  if (!project || !publicKey) throw new Error('Supabase sign-in is not configured.')
  let response
  try {
    response = await fetch(project + '/auth/v1' + path, {
      method, headers: { apikey: publicKey, 'Content-Type': 'application/json',
        ...(token ? { Authorization: 'Bearer ' + token } : {}) },
      ...(body === undefined ? {} : { body: JSON.stringify(body) }),
    })
  } catch { throw new Error('Unable to reach Supabase Auth. Try again.') }
  if (response.status === 204) return null
  const data = await response.json().catch(() => null)
  if (!response.ok) {
    const code = [data?.error_code, data?.code].find((value) => typeof value === 'string' && /^[a-z][a-z0-9_]{1,63}$/i.test(value))
    const messages = {
      invalid_credentials: 'Email or password is incorrect.',
      email_not_confirmed: 'Verify your email before signing in.',
      weak_password: 'Choose a stronger password.',
      otp_expired: 'This link expired. Request a new email.',
      same_password: 'Choose a password different from your current password.',
      over_email_send_rate_limit: 'The project reached its verification-email limit. Wait before retrying, or ask the administrator to configure SMTP.',
      email_address_not_authorized: 'The project’s email provider cannot send to this address. Ask the administrator to configure SMTP.',
      email_address_invalid: 'Supabase cannot accept this email address. Use an address that can receive verification mail.',
      signup_disabled: 'Account registration is disabled for this project.',
      email_provider_disabled: 'Email-based authentication is disabled for this project.',
      bad_code_verifier: 'This link does not match the request from this browser. Request a new link here.',
    }
    const message = Object.hasOwn(messages, code) ? messages[code] : null
    const action = path.startsWith('/signup') ? 'Registration' : path.startsWith('/recover') ? 'Password recovery' : 'Authentication'
    const fallback = response.status === 429 ? 'Too many requests. Try again shortly.'
      : response.status >= 500 ? action + ' is temporarily unavailable. Ask the administrator to check Supabase Auth logs.'
        : action + ' was rejected by Supabase.'
    const failure = new Error((message || fallback) + ' [HTTP ' + response.status + (code ? ' · ' + code : '') + ']')
    throw Object.assign(failure, { code, status: response.status })
  }
  return data
}

export function passwordError(password) {
  return password.length >= 12 && new TextEncoder().encode(password).length <= 72 &&
    /[A-Z]/.test(password) && /[a-z]/.test(password) && /\d/.test(password) && /[^A-Za-z0-9\s]/.test(password)
    ? '' : 'Use at least 12 characters with uppercase, lowercase, a number, and a symbol (maximum 72 bytes).'
}

export function registrationError({ fullName, companyName, email, password, confirmation }) {
  if (fullName.trim().length < 2 || fullName.trim().length > 100) return 'Enter a full name of 2 to 100 characters.'
  if (companyName.trim().length < 2 || companyName.trim().length > 120) return 'Enter a company name of 2 to 120 characters.'
  if (email.trim().length > 254 || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email.trim())) return 'Enter a valid email address.'
  return passwordError(password) || (password !== confirmation ? 'Passwords do not match.' : '')
}

const base64url = (bytes) => btoa(String.fromCharCode(...bytes)).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '')

async function pkce(flow) {
  const verifier = base64url(crypto.getRandomValues(new Uint8Array(48)))
  const challenge = base64url(new Uint8Array(await crypto.subtle.digest('SHA-256', new TextEncoder().encode(verifier))))
  localStorage.setItem(PKCE + flow, verifier)
  const url = new URL('/', location.origin)
  url.searchParams.set('auth', flow)
  return { query: '?redirect_to=' + encodeURIComponent(url.href), code_challenge: challenge, code_challenge_method: 's256' }
}

export async function register(details) {
  const error = registrationError(details)
  if (error) throw new Error(error)
  const { query, ...challenge } = await pkce('verify')
  try {
    await request('/signup' + query, {
      email: details.email.trim(), password: details.password, ...challenge,
      data: { full_name: details.fullName.trim(), company_name: details.companyName.trim(), finx_signup: true },
    })
  } catch (failure) {
    if (!['user_already_exists', 'email_exists'].includes(failure.code)) throw failure
  }
}

export const signIn = (email, password) => request('/token?grant_type=password', { email: email.trim(), password })

export async function forgotPassword(email) {
  const { query, ...challenge } = await pkce('recovery')
  await request('/recover' + query, { email: email.trim(), ...challenge })
}

export async function finishLink(flow, code) {
  const verifier = localStorage.getItem(PKCE + flow)
  if (!verifier) throw new Error('Open the link in the browser that requested it, or request a new email.')
  try {
    return await request('/token?grant_type=pkce', { auth_code: code, code_verifier: verifier })
  } finally { localStorage.removeItem(PKCE + flow) }
}

export function resetPassword(token, password) {
  const error = passwordError(password)
  if (error) throw new Error(error)
  return request('/user', { password }, token, 'PUT')
}

export async function signOut(token) {
  clearSession()
  if (token) await request('/logout?scope=local', undefined, token)
}

export function clearSession() { localStorage.removeItem(SESSION) }

export function rememberSession(auth) {
  if (!auth?.access_token || !auth?.refresh_token) throw new Error('Supabase did not return a complete session.')
  const session = { access_token: auth.access_token, refresh_token: auth.refresh_token,
    expires_at: Number(auth.expires_at) || Math.floor(Date.now() / 1000) + Number(auth.expires_in || 3600) }
  localStorage.setItem(SESSION, JSON.stringify(session))
  return session
}

export function storedSession() {
  try { return JSON.parse(localStorage.getItem(SESSION)) } catch { return null }
}

export function refreshSession(session) {
  return request('/token?grant_type=refresh_token', { refresh_token: session.refresh_token })
}

export function authRoute(hash, authenticated) {
  const value = hash.replace(/^#/, '')
  if (value === 'demo' || value.startsWith('demo/')) return 'demo'
  if (authenticated && value !== 'reset') return 'dashboard'
  if (['login', 'register', 'forgot', 'reset'].includes(value)) return value
  return authenticated ? 'dashboard' : 'login'
}
