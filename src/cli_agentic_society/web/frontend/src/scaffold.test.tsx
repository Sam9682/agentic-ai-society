import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, render, screen, fireEvent } from '@testing-library/react'
import { captureTokenFromLocation, getToken, setToken } from './auth'
import { ApiError, request } from './api'
import { useStore } from './store'
import { MockBanner } from './components/MockBanner'
import { ConfirmModal } from './components/ConfirmModal'

describe('token handling', () => {
  beforeEach(() => {
    sessionStorage.clear()
    history.replaceState(null, '', '/')
  })

  it('reads #token=, stores it and clears the address bar', () => {
    history.replaceState(null, '', '/#token=abc123')
    expect(captureTokenFromLocation()).toBe('abc123')
    expect(getToken()).toBe('abc123')
    expect(location.hash).toBe('')
  })

  it('falls back to ?token=', () => {
    history.replaceState(null, '', '/?token=qq')
    expect(captureTokenFromLocation()).toBe('qq')
    expect(location.search).toBe('')
  })
})

describe('request', () => {
  afterEach(() => vi.unstubAllGlobals())

  it('sends X-CAS-Token and raises ApiError with the server detail', async () => {
    setToken('tok')
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ detail: 'nope' }), { status: 403 }),
    )
    vi.stubGlobal('fetch', fetchMock)
    await expect(request('GET', '/api/x')).rejects.toMatchObject({ status: 403, detail: 'nope' })
    expect(fetchMock.mock.calls[0][1].headers['X-CAS-Token']).toBe('tok')
    await expect(request('GET', '/api/x')).rejects.toBeInstanceOf(ApiError)
  })
})

describe('MockBanner', () => {
  it('shows only for the mock runtime', () => {
    useStore.setState({ session: null })
    const { rerender } = render(<MockBanner />)
    expect(screen.queryByTestId('mock-banner')).toBeNull()
    act(() => {
      useStore.setState({
        session: {
          version: '0',
          runtime: { mode: 'mock', source: 'override', reason: null },
          workspace: '/w',
          token_set: true,
        },
      })
    })
    rerender(<MockBanner />)
    expect(screen.getByTestId('mock-banner')).toHaveTextContent(/fictitious/i)
  })
})

describe('ConfirmModal', () => {
  it('keeps confirm disabled until the text matches', () => {
    const onConfirm = vi.fn()
    render(
      <ConfirmModal open title="t" message="m" confirmationText="abc" onConfirm={onConfirm} onCancel={() => {}} />,
    )
    const confirm = screen.getByRole('button', { name: 'Confirm' })
    expect(confirm).toBeDisabled()
    fireEvent.change(screen.getByLabelText('Confirmation text'), { target: { value: 'abc' } })
    expect(confirm).toBeEnabled()
  })
})
