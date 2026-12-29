import { afterEach, describe, expect, it, vi } from 'vitest'
import { act, render, screen } from '@testing-library/react'
import { useStore } from './store'
import { MockBanner } from './components/MockBanner'
import { StatusBadge } from './components/StatusBadge'
import { ErrorBoundary } from './components/ErrorBoundary'

describe('MockBanner from session payload', () => {
  it('shows the example-config warning and note without mock mode', () => {
    act(() => {
      useStore.setState({
        session: {
          version: '0',
          runtime: {
            mode: 'real',
            source: 'config',
            reason: null,
            config_is_example: true,
            note: 'edit config',
          },
          workspace: '/w',
          token_set: true,
        },
      })
    })
    render(<MockBanner />)
    expect(screen.getByTestId('mock-banner')).toHaveTextContent(/example/i)
    expect(screen.getByTestId('mock-banner')).toHaveTextContent('edit config')
  })
})

describe('StatusBadge', () => {
  it('renders known and unknown statuses', () => {
    render(
      <>
        <StatusBadge status="failed" />
        <StatusBadge status="weird" />
      </>,
    )
    expect(screen.getByText('Failed')).toBeInTheDocument()
    expect(screen.getByText('weird')).toBeInTheDocument()
  })
})

describe('ErrorBoundary', () => {
  it('shows a fallback when a child throws', () => {
    const spy = vi.spyOn(console, 'error').mockImplementation(() => {})
    const Boom = () => {
      throw new Error('x')
    }
    render(
      <ErrorBoundary>
        <Boom />
      </ErrorBoundary>,
    )
    expect(screen.getByText('Something went wrong')).toBeInTheDocument()
    spy.mockRestore()
  })
})

describe('store', () => {
  afterEach(() => vi.unstubAllGlobals())
  it('fetchSession stores the session and sets connected', async () => {
    const session = {
      version: '1',
      runtime: { mode: 'mock', source: 'override', reason: null },
      workspace: '/w',
      token_set: false,
    }
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify(session), { status: 200 })))
    await useStore.getState().fetchSession()
    expect(useStore.getState().connected).toBe(true)
    expect(useStore.getState().session?.version).toBe('1')
  })
  it('fetchSession records the error detail when the API fails', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(new Response(JSON.stringify({ detail: 'bad' }), { status: 500 })),
    )
    await useStore.getState().fetchSession()
    expect(useStore.getState().connected).toBe(false)
    expect(useStore.getState().sessionError).toBe('bad')
  })
})
