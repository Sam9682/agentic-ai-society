import { approvalGate, type Runtime } from '../runGate'
import { RunningDots } from './RunningDots'

interface ApprovalGateProps {
  runtime: Runtime
  planHash: string | null
  typed: string
  acknowledged: boolean
  onTypedChange: (v: string) => void
  onAcknowledgedChange: (v: boolean) => void
  onApprove: () => void
  busy?: boolean
}

/** Real runs: type the plan hash. Mock runs: a yes. The button stays disabled until the gate opens. */
export function ApprovalGate({
  runtime,
  planHash,
  typed,
  acknowledged,
  onTypedChange,
  onAcknowledgedChange,
  onApprove,
  busy = false,
}: ApprovalGateProps) {
  const gate = approvalGate({ runtime, planHash, typed, acknowledged })
  return (
    <div className="space-y-3" data-testid="approval-gate">
      {gate.kind === 'hash' ? (
        <div>
          <p className="text-sm text-amber-300 mb-2">
            This run spends real budget and cannot be undone.
          </p>
          <label htmlFor="approval-hash" className="block text-xs text-gray-400 mb-1.5">
            Type the plan hash{' '}
            <span className="font-mono text-gray-200 select-all">{planHash ?? '(no plan yet)'}</span> to approve:
          </label>
          <input
            id="approval-hash"
            aria-label="Plan hash"
            type="text"
            autoComplete="off"
            spellCheck={false}
            value={typed}
            onChange={(e) => onTypedChange(e.target.value)}
            className="w-full px-3 py-2 bg-gray-950 border border-gray-700 rounded-lg text-sm text-gray-200 font-mono focus:outline-hidden focus:border-amber-600"
          />
        </div>
      ) : (
        <label className="flex items-center gap-2 text-sm text-gray-300">
          <input
            type="checkbox"
            aria-label="Approve mock run"
            checked={acknowledged}
            onChange={(e) => onAcknowledgedChange(e.target.checked)}
          />
          Yes, run this plan with the mock runtime (results are fictitious).
        </label>
      )}
      <div className="flex items-center gap-3">
        <button
          onClick={onApprove}
          disabled={!gate.ready || busy}
          className="px-4 py-2 rounded-lg text-sm font-medium text-white bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50"
        >
          {busy ? (
            <span className="inline-flex items-center">
              Starting
              <RunningDots label="Starting the run" />
            </span>
          ) : (
            'Approve and run'
          )}
        </button>
        {!gate.ready && gate.reason && <span className="text-xs text-gray-500">{gate.reason}</span>}
      </div>
    </div>
  )
}
