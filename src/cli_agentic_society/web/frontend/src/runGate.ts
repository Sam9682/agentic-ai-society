export type Runtime = 'mock' | 'real'

export interface GateInput {
  runtime: Runtime
  /** Hash of the plan shown to the operator; null until the plan step has passed. */
  planHash: string | null
  /** Text typed in the hash field (real runs). */
  typed: string
  /** The "yes" confirmation (mock runs) or the prerequisites acknowledgement (real runs). */
  acknowledged: boolean
}

export interface GateResult {
  /** `hash`: the operator types the plan hash. `yes`: a yes/no confirmation. */
  kind: 'hash' | 'yes'
  ready: boolean
  reason: string | null
}

/**
 * Approval gate of the run wizard, same rule as `--confirm` and CLI step 6: a real run needs the
 * exact plan hash typed by the operator (surrounding spaces are ignored, as the API does);
 * a mock run needs a yes. Without a plan hash nothing can be approved.
 */
export function approvalGate({ runtime, planHash, typed, acknowledged }: GateInput): GateResult {
  if (!planHash) {
    return {
      kind: runtime === 'real' ? 'hash' : 'yes',
      ready: false,
      reason: 'no plan yet: run the checks first',
    }
  }
  if (runtime === 'real') {
    const ok = typed.trim() === planHash
    return { kind: 'hash', ready: ok, reason: ok ? null : 'type the plan hash exactly to approve' }
  }
  return { kind: 'yes', ready: acknowledged, reason: acknowledged ? null : 'confirm to continue' }
}

/** True while a job can still change state. */
export const JOB_ACTIVE = new Set(['queued', 'running', 'pending'])
