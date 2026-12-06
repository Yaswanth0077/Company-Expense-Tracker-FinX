import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

let auth, fetchMock, memory
beforeEach(async () => {
  vi.resetModules()
  vi.stubEnv('VITE_SUPABASE_URL', 'https://auth.example.invalid')
  vi.stubEnv('VITE_SUPABASE_ANON_KEY', 'fixture-public-key')
  memory = new Map()
  vi.stubGlobal('localStorage', {
    getItem: (key) => memory.get(key) ?? null,
    setItem: (key, value) => memory.set(key, value),
    removeItem: (key) => memory.delete(key),
  })
  vi.stubGlobal('location', { origin: 'http://127.0.0.1:5173' })
  fetchMock = vi.fn()
  vi.stubGlobal('fetch', fetchMock)
  auth = await import('./auth')
})
afterEach(() => { vi.unstubAllGlobals(); vi.unstubAllEnvs() })

const details = { fullName: 'FinX Fixture', companyName: 'Example company', email: 'fixture@example.invalid',
  password: 'Fixture!Secret123', confirmation: 'Fixture!Secret123' }

function response(data, status = 200) {
  return { ok: status < 400, status, json: async () => data }
}

describe('Supabase Auth lifecycle', () => {
  it('identifies verification email limits and preserves safe diagnostics', async () => {
    fetchMock.mockResolvedValueOnce(response({ code: 429, error_code: 'over_email_send_rate_limit',
      msg: 'email rate limit exceeded' }, 429))
    await expect(auth.register(details)).rejects.toMatchObject({
      status: 429, code: 'over_email_send_rate_limit', message: expect.stringContaining('verification-email limit'),
    })
    fetchMock.mockResolvedValueOnce(response({ error_code: 'unexpected_failure', msg: 'private provider detail' }, 500))
    await expect(auth.register(details)).rejects.toMatchObject({
      status: 500, message: 'Registration is temporarily unavailable. Ask the administrator to check Supabase Auth logs. [HTTP 500 · unexpected_failure]',
    })
  })
  it('validates registration before sending, sends PKCE metadata, and handles duplicates without enumeration', async () => {
    await expect(auth.register({ ...details, confirmation: 'wrong' })).rejects.toThrow('do not match')
    await expect(auth.register({ ...details, password: 'short', confirmation: 'short' })).rejects.toThrow('at least 12')
    expect(fetchMock).not.toHaveBeenCalled()
    fetchMock.mockResolvedValueOnce(response({ user: { id: 'new-user' } }))
      .mockResolvedValueOnce(response({ code: 'user_already_exists' }, 422))
    await auth.register(details)
    await expect(auth.register(details)).resolves.toBeUndefined()
    const [url, options] = fetchMock.mock.calls[0]
    expect(new URL(url).searchParams.get('redirect_to')).toBe('http://127.0.0.1:5173/?auth=verify')
    const body = JSON.parse(options.body)
    expect(body.data).toEqual({ full_name: details.fullName, company_name: details.companyName, finx_signup: true })
    expect(body.code_challenge_method).toBe('s256')
    expect([...memory.values()].join('')).not.toContain(details.password)
    expect(auth.storedSession()).toBeNull()
  })

  it('supports existing login, rejects wrong credentials, restores and clears stored tokens on logout', async () => {
    fetchMock.mockResolvedValueOnce(response({ code: 'invalid_credentials' }, 400))
      .mockResolvedValueOnce(response({ access_token: 'access', refresh_token: 'refresh', expires_in: 3600 }))
      .mockResolvedValueOnce(response({ access_token: 'updated', refresh_token: 'rotated', expires_in: 3600 }))
      .mockResolvedValueOnce(response(null, 204))
    await expect(auth.signIn(details.email, 'incorrect')).rejects.toThrow('incorrect')
    const session = auth.rememberSession(await auth.signIn(details.email, details.password))
    vi.resetModules()
    const reloaded = await import('./auth')
    expect(reloaded.storedSession()).toEqual(session)
    const rotated = reloaded.rememberSession(await reloaded.refreshSession(session))
    expect(rotated.refresh_token).toBe('rotated')
    await reloaded.signOut(rotated.access_token)
    expect(reloaded.storedSession()).toBeNull()
    expect(fetchMock.mock.calls[3][1].headers.Authorization).toBe('Bearer updated')
  })

  it('exchanges recovery codes and delegates password updates to Supabase Auth', async () => {
    fetchMock.mockResolvedValueOnce(response({}))
      .mockResolvedValueOnce(response({ access_token: 'recovery-token' }))
      .mockResolvedValueOnce(response({ id: 'existing-user' }))
    await auth.forgotPassword(details.email)
    const result = await auth.finishLink('recovery', 'fixture-code')
    await auth.resetPassword(result.access_token, details.password)
    expect(fetchMock.mock.calls[1][0]).toContain('grant_type=pkce')
    expect(fetchMock.mock.calls[2][1]).toMatchObject({ method: 'PUT', headers: { Authorization: 'Bearer recovery-token' } })
    expect(auth.storedSession()).toBeNull()
    await expect(auth.finishLink('recovery', 'replay')).rejects.toThrow('browser that requested')
  })

  it('keeps direct financial links behind login and demo explicit', () => {
    expect(auth.authRoute('', false)).toBe('login')
    expect(auth.authRoute('#dashboard', false)).toBe('login')
    expect(auth.authRoute('#workspace', false)).toBe('login')
    expect(auth.authRoute('#demo/analyst', false)).toBe('demo')
    expect(auth.authRoute('', true)).toBe('dashboard')
    expect(auth.authRoute('#login', true)).toBe('dashboard')
  })
})
