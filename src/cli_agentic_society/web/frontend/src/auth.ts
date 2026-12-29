// Per-start token hand-off (see web/server.py): `cas web` prints `/#token=<token>`.
// Read the hash first, fall back to ?token=, keep it in sessionStorage, and clear the address bar.
const KEY = 'cas.token'

export function getToken(): string | null {
  try {
    return sessionStorage.getItem(KEY)
  } catch {
    return null
  }
}

export function setToken(token: string | null): void {
  try {
    if (token) sessionStorage.setItem(KEY, token)
    else sessionStorage.removeItem(KEY)
  } catch {
    /* storage unavailable: the token is simply not kept */
  }
}

export function captureTokenFromLocation(): string | null {
  const fromHash = new URLSearchParams(location.hash.replace(/^#/, '')).get('token')
  const url = new URL(location.href)
  const fromQuery = url.searchParams.get('token')
  const found = fromHash || fromQuery
  if (!found) return getToken()
  setToken(found)
  // Remove the token from the address bar and the history entry.
  url.searchParams.delete('token')
  const hash = new URLSearchParams(location.hash.replace(/^#/, ''))
  hash.delete('token')
  const rest = hash.toString()
  history.replaceState(null, '', url.pathname + url.search + (rest ? `#${rest}` : ''))
  return found
}
