const TOKEN_KEY = 'regime_token'
const ROLE_KEY = 'regime_role'
const LABEL_KEY = 'regime_role_label'

export function authHeaders(extra = {}) {
  const token = sessionStorage.getItem(TOKEN_KEY)
  const headers = { ...extra }
  if (token) headers.Authorization = `Bearer ${token}`
  return headers
}

export function currentToken() {
  return sessionStorage.getItem(TOKEN_KEY) || ''
}

export function currentRoleLabel() {
  return sessionStorage.getItem(LABEL_KEY) || sessionStorage.getItem(ROLE_KEY) || ''
}

export function saveSession(token, roleLabel) {
  sessionStorage.setItem(TOKEN_KEY, token)
  if (roleLabel) sessionStorage.setItem(LABEL_KEY, roleLabel)
  sessionStorage.removeItem(ROLE_KEY)
}

export function clearSession() {
  sessionStorage.removeItem(TOKEN_KEY)
  sessionStorage.removeItem(LABEL_KEY)
  sessionStorage.removeItem(ROLE_KEY)
}

export async function api(url, options = {}) {
  const headers = authHeaders(options.headers || {})
  if (options.body && !headers['Content-Type'] && !headers['content-type']) {
    headers['Content-Type'] = 'application/json'
  }
  const res = await fetch(url, { ...options, headers })
  if (res.status === 401 && !String(url).includes('/auth/login')) {
    clearSession()
    window.dispatchEvent(new Event('regime-auth-lost'))
  }
  return res
}

export async function apiJson(url, options) {
  const res = await api(url, options)
  const body = await res.json().catch(() => ({}))
  if (!res.ok) {
    const err = new Error(body.detail || `HTTP ${res.status}`)
    err.status = res.status
    err.body = body
    throw err
  }
  return body
}
