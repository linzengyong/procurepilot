import { mapPolicyCitations } from './policy';
import type {
  ActionKind,
  ActiveRunState,
  DoneEventPayload,
  RunEvent,
  RunStreamStatus,
  SnapshotPayload,
  StepRecord,
} from '../types';

export function createInitialRunState(): ActiveRunState {
  return {
    runId: null,
    task: '',
    run: null,
    steps: [],
    approvalCard: null,
    approval: null,
    recommendation: null,
    policyCitations: [],
    draft: null,
    order: null,
    error: null,
    streamStatus: 'idle',
    lastEventId: 0,
    actionBusy: null,
    actionError: null,
    loadError: null,
    staleInfo: null,
  };
}

export type RunStateAction =
  | { type: 'reset' }
  | { type: 'load-start'; runId: string; task?: string }
  | { type: 'stream-status'; status: RunStreamStatus }
  | { type: 'apply-step'; step: StepRecord }
  | { type: 'apply-snapshot'; event: SnapshotPayload }
  | { type: 'apply-done'; event: DoneEventPayload }
  | { type: 'stream-fatal'; message: string }
  | { type: 'action-start'; action: ActionKind }
  | { type: 'action-end'; error?: string | null }
  | { type: 'action-error'; message: string | null }
  | { type: 'stale-info'; info: ActiveRunState['staleInfo'] };

function applyStep(state: ActiveRunState, step: StepRecord): ActiveRunState {
  if (state.steps.some((existing) => existing.step_no === step.step_no)) {
    return {
      ...state,
      lastEventId: Math.max(state.lastEventId, step.step_no),
    };
  }
  const steps = [...state.steps, step].sort((a, b) => a.step_no - b.step_no);
  return {
    ...state,
    steps,
    lastEventId: Math.max(state.lastEventId, step.step_no),
  };
}

function snapshotIsStale(event: SnapshotPayload): boolean {
  const decision = event.approval?.decision ?? event.approval_card?.decision ?? event.approval_card?.status;
  const stopReason = event.run.stop_reason;
  return (
    decision === 'stale' ||
    event.run.task_state === 'awaiting_user_confirmation' ||
    stopReason === 'price_changed' ||
    stopReason === 'quote_version_mismatch'
  );
}

function applySnapshot(state: ActiveRunState, event: SnapshotPayload): ActiveRunState {
  return {
    ...state,
    runId: event.run_id,
    task: event.run.task || state.task,
    run: event.run,
    approvalCard: event.approval_card,
    approval: event.approval,
    recommendation: event.recommendation,
    policyCitations: mapPolicyCitations(event.policy_citations),
    draft: event.draft,
    order: event.order,
    error: event.error,
    lastEventId: Math.max(state.lastEventId, event.event_id),
    staleInfo: snapshotIsStale(event) ? state.staleInfo : null,
  };
}

function applyDone(state: ActiveRunState, event: DoneEventPayload): ActiveRunState {
  return {
    ...state,
    run: state.run
      ? {
          ...state.run,
          task_state: event.task_state,
          run_status: event.run_status,
          stop_reason: event.stop_reason,
        }
      : state.run,
    streamStatus: 'done',
    lastEventId: Math.max(state.lastEventId, event.event_id),
  };
}

export function runStateReducer(
  state: ActiveRunState,
  action: RunStateAction,
): ActiveRunState {
  switch (action.type) {
    case 'reset':
      return createInitialRunState();
    case 'load-start':
      return {
        ...createInitialRunState(),
        runId: action.runId,
        task: action.task ?? '',
        streamStatus: 'connecting',
      };
    case 'stream-status':
      return { ...state, streamStatus: action.status };
    case 'apply-step':
      return applyStep(state, action.step);
    case 'apply-snapshot':
      return applySnapshot(state, action.event);
    case 'apply-done':
      return applyDone(state, action.event);
    case 'stream-fatal':
      return {
        ...state,
        streamStatus: 'error',
        loadError: action.message,
      };
    case 'action-start':
      return {
        ...state,
        actionBusy: action.action,
        actionError: null,
      };
    case 'action-end':
      return {
        ...state,
        actionBusy: null,
        actionError: action.error ?? null,
      };
    case 'action-error':
      return { ...state, actionError: action.message };
    case 'stale-info':
      return { ...state, staleInfo: action.info };
    default:
      return state;
  }
}

export function applyRunEvent(
  state: ActiveRunState,
  event: RunEvent,
): ActiveRunState {
  if (event.type === 'step') {
    return runStateReducer(state, { type: 'apply-step', step: event.step });
  }
  if (event.type === 'snapshot') {
    return runStateReducer(state, { type: 'apply-snapshot', event });
  }
  return runStateReducer(state, { type: 'apply-done', event });
}
