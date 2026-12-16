import { useCallback, useEffect, useMemo, useReducer, useRef, useState } from 'react';
import { App as AntdApp, ConfigProvider } from 'antd';
import zhCN from 'antd/locale/zh_CN';
import {
  ApiError,
  approveApproval,
  createAgentRunAsync,
  getEvalSummary,
  getRun,
  healthz,
  listRuns,
  reconfirmRun,
  rejectApproval,
  resumeAgentRun,
  streamRunEvents,
  verifyAudit,
} from './api';
import { EvalView, type EvalViewState } from './components/EvalView';
import { LeftSidebar } from './components/LeftSidebar';
import { RightPanel } from './components/RightPanel';
import { TopBar } from './components/TopBar';
import { Workbench } from './components/Workbench';
import { mapEvalSummary } from './domain/eval';
import { canApprove, canCreateRun, canReconfirm, canReject, canResume } from './domain/roles';
import { createInitialRunState, runStateReducer } from './domain/runState';
import {
  buildGraphTimeline,
  mapRunListItem,
  mapRunStateToApprovalView,
  mapRunStateToProductView,
} from './domain/runView';
import { DEFAULT_SAMPLE_TASK } from './domain/sampleTasks';
import { cx } from './lib/cx';
import { appTheme } from './theme';
import type {
  ActiveRunState,
  AuditUiStatus,
  DemoRole,
  HealthUiStatus,
  RecentRunView,
  RightTab,
  RunEvent,
  RunStreamStatus,
  ViewMode,
} from './types';
import styles from './App.module.css';

function errorMessageOf(error: unknown, fallback: string): string {
  if (error instanceof ApiError) {
    return error.message;
  }
  return fallback;
}

function setRunInUrl(runId: string): void {
  const url = new URL(window.location.href);
  url.searchParams.set('run', runId);
  window.history.replaceState(
    {},
    '',
    `${url.pathname}?${url.searchParams.toString()}${url.hash}`,
  );
}

function clearRunInUrl(): void {
  const url = new URL(window.location.href);
  url.searchParams.delete('run');
  window.history.replaceState({}, '', `${url.pathname}${url.search}${url.hash}`);
}

function ProcurePilotApp() {
  const [role, setRole] = useState<DemoRole>('employee');
  const roleRef = useRef<DemoRole>(role);
  useEffect(() => {
    roleRef.current = role;
  }, [role]);

  const [view, setView] = useState<ViewMode>('workbench');
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const [rightPanelOpen, setRightPanelOpen] = useState(false);
  const [rightTab, setRightTab] = useState<RightTab>('graph');
  const [highlightedCitationId, setHighlightedCitationId] = useState<string | null>(null);
  const [composerValue, setComposerValue] = useState<string>(DEFAULT_SAMPLE_TASK);
  const [creating, setCreating] = useState(false);
  const creatingRef = useRef(false);
  const [createError, setCreateError] = useState<string | null>(null);

  const [runState, dispatch] = useReducer(runStateReducer, undefined, createInitialRunState);
  const runStateRef = useRef<ActiveRunState>(runState);
  useEffect(() => {
    runStateRef.current = runState;
  }, [runState]);
  const lastEventIdRef = useRef(0);
  const expiryAttemptRef = useRef<string | null>(null);
  const streamAbortRef = useRef<AbortController | null>(null);

  const [recentRuns, setRecentRuns] = useState<RecentRunView[]>([]);
  const [recentRunsStatus, setRecentRunsStatus] = useState<'loading' | 'ready' | 'error'>('loading');
  const [healthStatus, setHealthStatus] = useState<HealthUiStatus>('loading');
  const [healthDetail, setHealthDetail] = useState('');
  const [auditStatus, setAuditStatus] = useState<AuditUiStatus>('loading');
  const [auditCount, setAuditCount] = useState<number | undefined>(undefined);
  const [auditReason, setAuditReason] = useState<string | undefined>(undefined);
  const [evalState, setEvalState] = useState<EvalViewState>({ status: 'idle' });

  const stopStream = useCallback(() => {
    const controller = streamAbortRef.current;
    streamAbortRef.current = null;
    if (controller) {
      controller.abort();
    }
  }, []);

  const refreshHealth = useCallback(async () => {
    try {
      const data = await healthz(roleRef.current);
      if (
        data.status === 'ok' &&
        data.database === 'ok' &&
        data.redis === 'ok' &&
        data.fixture === 'ok'
      ) {
        setHealthStatus('ok');
        setHealthDetail('后端 /healthz 正常（数据库、Redis、fixture 均可用）');
      } else {
        setHealthStatus('unavailable');
        setHealthDetail(
          `后端服务降级：database=${data.database || 'error'} · redis=${data.redis || 'error'} · fixture=${data.fixture || 'error'}`,
        );
      }
    } catch (error) {
      setHealthStatus('unavailable');
      setHealthDetail(errorMessageOf(error, '后端 /healthz 不可用'));
    }
  }, []);

  const refreshAudit = useCallback(async (roleOverride?: DemoRole) => {
    const targetRole = roleOverride ?? roleRef.current;
    try {
      const data = await verifyAudit(targetRole);
      setAuditCount(typeof data.count === 'number' ? data.count : undefined);
      if (data.valid === true) {
        setAuditStatus('valid');
        setAuditReason(undefined);
      } else {
        setAuditStatus('invalid');
        setAuditReason(typeof data.reason === 'string' ? data.reason : undefined);
      }
    } catch {
      setAuditStatus('unavailable');
      setAuditReason(undefined);
    }
  }, []);

  const refreshRecentRuns = useCallback(async () => {
    try {
      const data = await listRuns(roleRef.current, 20);
      const items = Array.isArray(data.items) ? data.items : [];
      setRecentRuns(items.map(mapRunListItem));
      setRecentRunsStatus('ready');
    } catch {
      setRecentRunsStatus('error');
    }
  }, []);

  const loadEval = useCallback(async () => {
    setEvalState({ status: 'loading' });
    try {
      const raw = await getEvalSummary(roleRef.current);
      setEvalState({ status: 'ready', data: mapEvalSummary(raw) });
    } catch (error) {
      setEvalState({
        status: 'error',
        error: errorMessageOf(error, '无法加载评测摘要，请稍后重试。'),
      });
    }
  }, []);

  const startStream = useCallback(
    (runId: string, initialLastEventId: number) => {
      const previous = streamAbortRef.current;
      streamAbortRef.current = null;
      if (previous) {
        previous.abort();
      }
      const controller = new AbortController();
      streamAbortRef.current = controller;
      dispatch({ type: 'stream-status', status: 'connecting' });
      void streamRunEvents({
        runId,
        role: roleRef.current,
        lastEventId: initialLastEventId,
        signal: controller.signal,
        reconnectBaseDelayMs: 250,
        reconnectMaxDelayMs: 1200,
        onStatus: (status: RunStreamStatus) => {
          if (streamAbortRef.current !== controller) {
            return;
          }
          dispatch({ type: 'stream-status', status });
        },
        onEvent: (event: RunEvent) => {
          if (streamAbortRef.current !== controller) {
            return;
          }
          if (event.run_id !== runId) {
            return;
          }
          lastEventIdRef.current = Math.max(lastEventIdRef.current, event.event_id);
          if (event.type === 'step') {
            lastEventIdRef.current = Math.max(lastEventIdRef.current, event.step.step_no);
            dispatch({ type: 'apply-step', step: event.step });
          } else if (event.type === 'snapshot') {
            dispatch({ type: 'apply-snapshot', event });
          } else {
            dispatch({ type: 'apply-done', event });
            void refreshAudit();
            void refreshRecentRuns();
          }
        },
        onError: (error: ApiError) => {
          if (streamAbortRef.current !== controller) {
            return;
          }
          dispatch({ type: 'stream-fatal', message: error.message });
          void refreshAudit();
        },
      });
    },
    [refreshAudit, refreshRecentRuns],
  );

  const reconnectFromLastEvent = useCallback(() => {
    const runId = runStateRef.current.runId;
    if (!runId) {
      return;
    }
    startStream(runId, lastEventIdRef.current);
  }, [startStream]);

  const loadRunById = useCallback(
    (runId: string) => {
      stopStream();
      lastEventIdRef.current = 0;
      expiryAttemptRef.current = null;
      dispatch({ type: 'reset' });
      setCreateError(null);
      setHighlightedCitationId(null);
      setRightTab('graph');
      setRightPanelOpen(false);
      setRunInUrl(runId);
      dispatch({ type: 'load-start', runId });
      startStream(runId, 0);
    },
    [startStream, stopStream],
  );

  const handleNewPurchase = useCallback(() => {
    stopStream();
    lastEventIdRef.current = 0;
    expiryAttemptRef.current = null;
    creatingRef.current = false;
    setCreating(false);
    dispatch({ type: 'reset' });
    setCreateError(null);
    setHighlightedCitationId(null);
    setRightTab('graph');
    setRightPanelOpen(false);
    setComposerValue(DEFAULT_SAMPLE_TASK);
    clearRunInUrl();
  }, [stopStream]);

  const handleSend = useCallback(
    async (value: string) => {
      if (!canCreateRun(roleRef.current) || creatingRef.current) {
        return;
      }
      const task = value.trim() || DEFAULT_SAMPLE_TASK;
      stopStream();
      creatingRef.current = true;
      setCreating(true);
      setCreateError(null);
      try {
        const created = await createAgentRunAsync(roleRef.current, { task });
        lastEventIdRef.current = 0;
        expiryAttemptRef.current = null;
        setRunInUrl(created.run_id);
        dispatch({ type: 'reset' });
        dispatch({ type: 'load-start', runId: created.run_id, task });
        setComposerValue('');
        setHighlightedCitationId(null);
        setRightTab('graph');
        startStream(created.run_id, 0);
        void refreshRecentRuns();
        void refreshAudit();
      } catch (error) {
        setCreateError(errorMessageOf(error, '创建采购运行失败，请稍后重试'));
      } finally {
        creatingRef.current = false;
        setCreating(false);
      }
    },
    [refreshAudit, refreshRecentRuns, startStream, stopStream],
  );

  const handleUseExample = useCallback(() => {
    if (!canCreateRun(roleRef.current) || creatingRef.current) {
      return;
    }
    void handleSend(DEFAULT_SAMPLE_TASK);
  }, [handleSend]);

  const handleRoleChange = useCallback(
    (nextRole: DemoRole) => {
      setRole(nextRole);
      roleRef.current = nextRole;
      void refreshAudit(nextRole);
    },
    [refreshAudit],
  );

  const handleCitationClick = useCallback((citationId: string) => {
    setHighlightedCitationId(citationId);
    setRightTab('policy');
    setRightPanelOpen(true);
  }, []);

  const approvalView = useMemo(() => mapRunStateToApprovalView(runState), [runState]);
  const productView = useMemo(() => mapRunStateToProductView(runState), [runState]);
  const timeline = useMemo(() => buildGraphTimeline(runState.steps), [runState.steps]);

  const settleExpiredApproval = useCallback(
    async (runId: string, approvalId: string, expiresAt: number) => {
      const key = `${runId}:${approvalId}:${expiresAt}`;
      if (expiryAttemptRef.current === key) {
        return;
      }
      expiryAttemptRef.current = key;
      try {
        await getRun(roleRef.current, runId);
      } catch (error) {
        dispatch({
          type: 'action-error',
          message: errorMessageOf(error, '审批过期状态刷新失败，请稍后重试'),
        });
      }
      if (runStateRef.current.runId !== runId) {
        return;
      }
      startStream(runId, lastEventIdRef.current);
      void refreshAudit();
    },
    [refreshAudit, startStream],
  );

  useEffect(() => {
    if (
      !approvalView ||
      approvalView.status !== 'pending' ||
      !runState.runId ||
      !approvalView.expiresAt
    ) {
      return;
    }
    const runId = runState.runId;
    const approvalId = approvalView.approvalId;
    const expiresAt = approvalView.expiresAt;
    const expiresMs = expiresAt * 1000;
    const check = () => {
      if (Date.now() >= expiresMs) {
        void settleExpiredApproval(runId, approvalId, expiresAt);
      }
    };
    check();
    const timer = window.setInterval(check, 1000);
    return () => window.clearInterval(timer);
  }, [
    approvalView,
    runState.runId,
    settleExpiredApproval,
  ]);

  const handleApprove = useCallback(async () => {
    const state = runStateRef.current;
    const view = mapRunStateToApprovalView(state);
    if (
      !state.runId ||
      !view ||
      !view.approvalId ||
      !canApprove(roleRef.current, view.status) ||
      state.actionBusy !== null
    ) {
      return;
    }
    dispatch({ type: 'action-start', action: 'approve' });
    try {
      await approveApproval(roleRef.current, view.approvalId);
      dispatch({ type: 'action-end', error: null });
      reconnectFromLastEvent();
      void refreshAudit();
      void refreshRecentRuns();
    } catch (error) {
      const apiError = error instanceof ApiError ? error : null;
      if (
        apiError &&
        (apiError.errorType === 'quote_version_mismatch' ||
          apiError.errorType === 'price_changed')
      ) {
        const version =
          typeof apiError.extra.current_quote_version === 'number'
            ? apiError.extra.current_quote_version
            : undefined;
        const total =
          typeof apiError.extra.current_expected_total === 'string'
            ? apiError.extra.current_expected_total
            : undefined;
        dispatch({
          type: 'stale-info',
          info: { currentQuoteVersion: version, currentExpectedTotal: total },
        });
        dispatch({ type: 'action-end', error: null });
        reconnectFromLastEvent();
        void refreshAudit();
        void refreshRecentRuns();
        return;
      }
      if (apiError && apiError.errorType === 'approval_expired') {
        dispatch({ type: 'action-end', error: null });
        reconnectFromLastEvent();
        void refreshAudit();
        void refreshRecentRuns();
        return;
      }
      dispatch({
        type: 'action-end',
        error: errorMessageOf(error, '批准失败，请稍后重试'),
      });
      reconnectFromLastEvent();
      void refreshAudit();
      void refreshRecentRuns();
    }
  }, [reconnectFromLastEvent, refreshAudit, refreshRecentRuns]);

  const handleReject = useCallback(
    async (reason: string) => {
      const state = runStateRef.current;
      const view = mapRunStateToApprovalView(state);
      if (
        !state.runId ||
        !view ||
        !view.approvalId ||
        !canReject(roleRef.current, view.status) ||
        state.actionBusy !== null
      ) {
        return;
      }
      dispatch({ type: 'action-start', action: 'reject' });
      try {
        await rejectApproval(roleRef.current, view.approvalId, reason);
        dispatch({ type: 'action-end', error: null });
        reconnectFromLastEvent();
        void refreshAudit();
        void refreshRecentRuns();
      } catch (error) {
        const apiError = error instanceof ApiError ? error : null;
        if (apiError && apiError.errorType === 'approval_expired') {
          dispatch({ type: 'action-end', error: null });
        } else {
          dispatch({
            type: 'action-end',
            error: errorMessageOf(error, '拒绝失败，请稍后重试'),
          });
        }
        reconnectFromLastEvent();
        void refreshAudit();
        void refreshRecentRuns();
      }
    },
    [reconnectFromLastEvent, refreshAudit, refreshRecentRuns],
  );

  const handleReconfirm = useCallback(async () => {
    const state = runStateRef.current;
    const view = mapRunStateToApprovalView(state);
    if (
      !state.runId ||
      !view ||
      !canReconfirm(roleRef.current, view.status) ||
      state.actionBusy !== null
    ) {
      return;
    }
    dispatch({ type: 'action-start', action: 'reconfirm' });
    try {
      await reconfirmRun(roleRef.current, state.runId);
      dispatch({ type: 'action-end', error: null });
      reconnectFromLastEvent();
      void refreshAudit();
      void refreshRecentRuns();
    } catch (error) {
      dispatch({
        type: 'action-end',
        error: errorMessageOf(error, '重新确认报价失败，请稍后重试'),
      });
    }
  }, [reconnectFromLastEvent, refreshAudit, refreshRecentRuns]);

  const handleResume = useCallback(async () => {
    const state = runStateRef.current;
    if (
      !state.runId ||
      !canResume(roleRef.current, state.run?.task_state ?? '') ||
      state.actionBusy !== null
    ) {
      return;
    }
    dispatch({ type: 'action-start', action: 'resume' });
    try {
      await resumeAgentRun(roleRef.current, state.runId);
      dispatch({ type: 'action-end', error: null });
      reconnectFromLastEvent();
      void refreshAudit();
      void refreshRecentRuns();
    } catch (error) {
      dispatch({
        type: 'action-end',
        error: errorMessageOf(error, '继续执行失败，请稍后重试'),
      });
    }
  }, [reconnectFromLastEvent, refreshAudit, refreshRecentRuns]);

  const handleSelectRecentRun = useCallback(
    (runId: string) => {
      loadRunById(runId);
    },
    [loadRunById],
  );

  useEffect(() => {
    void refreshHealth();
    void refreshAudit();
    void refreshRecentRuns();
    const initialRun = new URLSearchParams(window.location.search).get('run');
    if (initialRun) {
      loadRunById(initialRun);
    }
    const onPopState = () => {
      const nextRun = new URLSearchParams(window.location.search).get('run');
      if (nextRun) {
        if (nextRun !== runStateRef.current.runId) {
          loadRunById(nextRun);
        }
      } else if (runStateRef.current.runId) {
        handleNewPurchase();
      }
    };
    window.addEventListener('popstate', onPopState);
    return () => {
      window.removeEventListener('popstate', onPopState);
      stopStream();
    };
  }, [
    handleNewPurchase,
    loadRunById,
    refreshAudit,
    refreshHealth,
    refreshRecentRuns,
    stopStream,
  ]);

  useEffect(() => {
    if (view === 'eval') {
      void loadEval();
    }
  }, [view, role, loadEval]);

  const handleViewChange = useCallback((nextView: ViewMode) => {
    setView(nextView);
  }, []);

  const handleComposerChange = useCallback((value: string) => {
    setComposerValue(value);
  }, []);

  const handleFillSampleTask = useCallback((prompt: string) => {
    setComposerValue(prompt);
    setCreateError(null);
  }, []);

  const handleToggleSidebar = useCallback(() => {
    setSidebarCollapsed((value) => !value);
  }, []);

  const handleOpenRightPanel = useCallback(() => {
    setRightPanelOpen(true);
  }, []);

  const handleCloseRightPanel = useCallback(() => {
    setRightPanelOpen(false);
  }, []);

  return (
    <div className={styles.app}>
      <TopBar
        role={role}
        view={view}
        healthStatus={healthStatus}
        healthDetail={healthDetail}
        auditStatus={auditStatus}
        auditCount={auditCount}
        auditReason={auditReason}
        onRoleChange={handleRoleChange}
        onViewChange={handleViewChange}
        onOpenRightPanel={handleOpenRightPanel}
      />

      {view === 'eval' ? (
        <EvalView
          state={evalState}
          onRetry={() => {
            void loadEval();
          }}
        />
      ) : (
        <div className={styles.workbenchBody}>
          <div
            className={cx(styles.workbenchGrid, sidebarCollapsed && styles.sidebarCollapsed)}
            data-testid="workbench-grid"
          >
            <LeftSidebar
              collapsed={sidebarCollapsed}
              activeRunId={runState.runId}
              recentRuns={recentRuns}
              recentRunsStatus={recentRunsStatus}
              onToggleCollapsed={handleToggleSidebar}
              onNewPurchase={handleNewPurchase}
              onFillSampleTask={handleFillSampleTask}
              onSelectRecentRun={handleSelectRecentRun}
            />
            <Workbench
              role={role}
              runId={runState.runId}
              task={runState.task}
              run={runState.run}
              steps={runState.steps}
              approval={approvalView}
              product={productView}
              citations={runState.policyCitations}
              highlightedCitationId={highlightedCitationId}
              streamStatus={runState.streamStatus}
              runError={runState.error}
              actionBusy={runState.actionBusy}
              actionError={runState.actionError}
              createError={createError}
              loadError={runState.loadError}
              creating={creating}
              composerValue={composerValue}
              auditStatus={auditStatus}
              auditCount={auditCount}
              onComposerChange={handleComposerChange}
              onSend={(value) => {
                void handleSend(value);
              }}
              onUseExample={handleUseExample}
              onApprove={() => {
                void handleApprove();
              }}
              onReject={(reason) => {
                void handleReject(reason);
              }}
              onReconfirm={() => {
                void handleReconfirm();
              }}
              onResume={() => {
                void handleResume();
              }}
              onNewPurchase={handleNewPurchase}
              onCitationClick={handleCitationClick}
            />
            {rightPanelOpen && (
              <div
                className={styles.backdrop}
                onClick={handleCloseRightPanel}
                data-testid="right-backdrop"
                aria-hidden="true"
              />
            )}
            <RightPanel
              role={role}
              tab={rightTab}
              open={rightPanelOpen}
              timeline={timeline}
              hasActiveRun={runState.runId !== null}
              citations={runState.policyCitations}
              highlightedCitationId={highlightedCitationId}
              onTabChange={setRightTab}
              onClose={handleCloseRightPanel}
            />
          </div>
        </div>
      )}
    </div>
  );
}

export default function App() {
  return (
    <ConfigProvider theme={appTheme} locale={zhCN}>
      <AntdApp>
        <ProcurePilotApp />
      </AntdApp>
    </ConfigProvider>
  );
}
