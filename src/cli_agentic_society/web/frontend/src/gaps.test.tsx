import { afterEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { ApiError, request } from './api'
import { hasActiveJobs, useStore } from './store'
import { StatusBadge } from './components/StatusBadge'
import { ConfirmModal } from './components/ConfirmModal'
import { ApprovalGate } from './components/ApprovalGate'
import { approvalGate, JOB_ACTIVE } from './runGate'
import ExperimentsPage, { ExperimentList } from './pages/ExperimentsPage'
import type { ExperimentRow } from './api'

afterEach(() => vi.unstubAllGlobals())

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status })

describe('api client errors', () => {
  it('stringifies non-string detail', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(json({ detail: [{ msg: 'x' }] }, 422)))
    await expect(request('POST', '/api/x', {})).rejects.toMatchObject({
      status: 422,
      detail: '[{"msg":"x"}]',
    })
  })

  it('falls back to statusText when the body is not JSON', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(new Response('<html>', { status: 502, statusText: 'Bad Gateway' })),
    )
    await expect(request('GET', '/api/x')).rejects.toMatchObject({ status: 502, detail: 'Bad Gateway' })
  })

  it('maps network failures to status 0', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new Error('offline')))
    const err = await request('GET', '/api/x').catch((e) => e)
    expect(err).toBeInstanceOf(ApiError)
    expect(err).toMatchObject({ status: 0, detail: 'offline' })
  })

  it('maps a timeout to status 0', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(
        (_p: string, init: RequestInit) =>
          new Promise((_res, rej) => {
            init.signal?.addEventListener('abort', () => rej(new DOMException('aborted', 'AbortError')))
          }),
      ),
    )
    await expect(request('GET', '/api/x', undefined, 20)).rejects.toMatchObject({
      status: 0,
      detail: 'timeout after 20 ms',
    })
  })

  it('returns undefined for 204 and sends a JSON body', async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response(null, { status: 204 }))
    vi.stubGlobal('fetch', fetchMock)
    await expect(request('POST', '/api/x', { a: 1 })).resolves.toBeUndefined()
    expect(fetchMock.mock.calls[0][1].body).toBe('{"a":1}')
    expect(fetchMock.mock.calls[0][1].headers['Content-Type']).toBe('application/json')
  })
})

describe('store jobs', () => {
  it('hasActiveJobs detects queued, running and pending jobs only', () => {
    expect(hasActiveJobs([{ id: '1', state: 'completed' }])).toBe(false)
    expect(hasActiveJobs([{ id: '1', state: 'completed' }, { id: '2', state: 'running' }])).toBe(true)
  })

  it('fetchJobs accepts {jobs: [...]} and treats 404 as empty', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(json({ jobs: [{ id: 'j', state: 'running' }] })))
    await useStore.getState().fetchJobs()
    expect(useStore.getState().jobs).toHaveLength(1)
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(json({ detail: 'nf' }, 404)))
    await useStore.getState().fetchJobs()
    expect(useStore.getState().jobs).toEqual([])
  })

  it('showSnackbar and hideSnackbar update state', () => {
    useStore.getState().showSnackbar({ type: 'info', message: 'hi' })
    expect(useStore.getState().snackbar?.message).toBe('hi')
    useStore.getState().hideSnackbar()
    expect(useStore.getState().snackbar).toBeNull()
  })
})

describe('StatusBadge', () => {
  it('is case-insensitive and shows Unknown for empty status', () => {
    render(
      <>
        <StatusBadge status="running" />
        <StatusBadge status={null} />
      </>,
    )
    expect(screen.getByText('Running')).toBeInTheDocument()
    expect(screen.getByText('Unknown')).toBeInTheDocument()
  })
})

describe('ConfirmModal', () => {
  it('confirms only with the exact text and cancels on Escape', () => {
    const onConfirm = vi.fn()
    const onCancel = vi.fn()
    render(
      <ConfirmModal open title="t" message="m" confirmationText="abc" onConfirm={onConfirm} onCancel={onCancel} />,
    )
    fireEvent.change(screen.getByLabelText('Confirmation text'), { target: { value: 'abx' } })
    expect(screen.getByRole('button', { name: 'Confirm' })).toBeDisabled()
    fireEvent.change(screen.getByLabelText('Confirmation text'), { target: { value: 'abc' } })
    fireEvent.click(screen.getByRole('button', { name: 'Confirm' }))
    expect(onConfirm).toHaveBeenCalledTimes(1)
    fireEvent.keyDown(window, { key: 'Escape' })
    expect(onCancel).toHaveBeenCalled()
  })

  it('renders nothing when closed and needs no text without confirmationText', () => {
    const { rerender } = render(
      <ConfirmModal open={false} title="t" message="m" onConfirm={() => {}} onCancel={() => {}} />,
    )
    expect(screen.queryByRole('dialog')).toBeNull()
    rerender(<ConfirmModal open title="t" message="m" onConfirm={() => {}} onCancel={() => {}} />)
    expect(screen.getByRole('button', { name: 'Confirm' })).toBeEnabled()
  })
})

describe('approvalGate', () => {
  const base = { planHash: 'abc123', typed: '', acknowledged: false }

  it('blocks everything without a plan hash', () => {
    expect(approvalGate({ ...base, runtime: 'real', planHash: null, typed: 'x' }).ready).toBe(false)
    expect(approvalGate({ ...base, runtime: 'mock', planHash: null, acknowledged: true }).ready).toBe(false)
  })

  it('real run needs the exact hash, ignoring surrounding spaces', () => {
    expect(approvalGate({ ...base, runtime: 'real', typed: 'abc12' }).ready).toBe(false)
    expect(approvalGate({ ...base, runtime: 'real', typed: 'ABC123' }).ready).toBe(false)
    const ok = approvalGate({ ...base, runtime: 'real', typed: '  abc123 ' })
    expect(ok).toMatchObject({ kind: 'hash', ready: true, reason: null })
    // acknowledging does not replace the hash
    expect(approvalGate({ ...base, runtime: 'real', acknowledged: true }).ready).toBe(false)
  })

  it('mock run needs a yes', () => {
    expect(approvalGate({ ...base, runtime: 'mock' })).toMatchObject({ kind: 'yes', ready: false })
    expect(approvalGate({ ...base, runtime: 'mock', acknowledged: true }).ready).toBe(true)
  })

  it('JOB_ACTIVE covers active states', () => {
    expect(JOB_ACTIVE.has('running')).toBe(true)
    expect(JOB_ACTIVE.has('completed')).toBe(false)
  })
})

describe('ApprovalGate component', () => {
  const props = {
    planHash: 'h4sh',
    acknowledged: false,
    onTypedChange: () => {},
    onAcknowledgedChange: () => {},
  }

  it('real: button disabled until the hash is typed, then calls onApprove', () => {
    const onApprove = vi.fn()
    const { rerender } = render(<ApprovalGate {...props} runtime="real" typed="" onApprove={onApprove} />)
    const btn = screen.getByRole('button', { name: 'Approve and run' })
    expect(btn).toBeDisabled()
    rerender(<ApprovalGate {...props} runtime="real" typed="h4sh" onApprove={onApprove} />)
    expect(btn).toBeEnabled()
    fireEvent.click(btn)
    expect(onApprove).toHaveBeenCalledTimes(1)
  })

  it('real: stays disabled while busy even with the right hash', () => {
    render(<ApprovalGate {...props} runtime="real" typed="h4sh" busy onApprove={() => {}} />)
    expect(screen.getByRole('button', { name: 'Approve and run' })).toBeDisabled()
  })

  it('mock: shows a checkbox and no hash field', () => {
    const onAck = vi.fn()
    render(
      <ApprovalGate {...props} runtime="mock" typed="" onApprove={() => {}} onAcknowledgedChange={onAck} />,
    )
    expect(screen.queryByLabelText('Plan hash')).toBeNull()
    fireEvent.click(screen.getByLabelText('Approve mock run'))
    expect(onAck).toHaveBeenCalledWith(true)
  })
})

describe('experiments list', () => {
  const rows: ExperimentRow[] = [
    {
      experiment_id: 'exp-1',
      name: 'smoke',
      state: 'COMPLETED',
      runtime_mode: 'mock',
      fictitious: true,
      created_at: '2025-01-01',
      runs: { succeeded: 2, failed: 1 },
      runs_total: 3,
    },
    {
      experiment_id: 'exp-2',
      name: 'empty',
      state: 'PLANNED',
      runtime_mode: 'real',
      fictitious: false,
      created_at: '2025-01-02',
      runs: {},
      runs_total: 0,
    },
  ]

  it('renders rows with state badge, run counts and fictitious label, and opens on click', () => {
    const onOpen = vi.fn()
    render(<ExperimentList rows={rows} onOpen={onOpen} />)
    expect(screen.getByText('Completed')).toBeInTheDocument()
    expect(screen.getByText('Planned')).toBeInTheDocument()
    expect(screen.getByText('succeeded: 2, failed: 1')).toBeInTheDocument()
    expect(screen.getByText('no runs')).toBeInTheDocument()
    expect(screen.getAllByText('(fictitious data)')).toHaveLength(1)
    fireEvent.click(screen.getByText('exp-2'))
    expect(onOpen).toHaveBeenCalledWith('exp-2')
  })

  it('page shows the server message for an empty store', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(json({ experiments: [], message: 'No store yet' })))
    render(<ExperimentsPage />)
    expect(await screen.findByText('No store yet')).toBeInTheDocument()
  })

  it('page shows the table when the API returns experiments', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(json({ experiments: rows })))
    render(<ExperimentsPage />)
    await waitFor(() => expect(screen.getByTestId('experiments-table')).toBeInTheDocument())
    expect(screen.getByText('exp-1')).toBeInTheDocument()
  })

  it('page shows an alert when the API fails', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(json({ detail: 'boom' }, 500)))
    render(<ExperimentsPage />)
    expect(await screen.findByRole('alert')).toHaveTextContent('boom')
  })
})
