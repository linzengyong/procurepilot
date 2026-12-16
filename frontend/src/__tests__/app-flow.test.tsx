import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it } from 'vitest';
import App from '../App';
import { DEFAULT_SAMPLE_TASK } from '../domain/sampleTasks';
import {
  makeApprovalCard,
  makeApprovalMeta,
  makeApprovedSnapshot,
  makeApprovedSteps,
  makeDone,
  makeExpiredSnapshot,
  makePausedBudgetSnapshot,
  makePendingSnapshot,
  makePendingSteps,
  makeRejectedSnapshot,
  makeRun,
  makeRunListItem,
  makeStaleSnapshot,
  makeStep,
  makeStepEvent,
  sseBody,
  stableStream,
} from '../test/fixtures';
import { MockApi, errorResponse, waitFor as waitForCondition } from '../test/mockApi';
import { renderWithProviders } from '../test/utils';

function clickSend() {
  const composer = screen.getByTestId('composer');
  const button = composer.querySelector('.ant-sender-actions-btn');
  if (!button) {
    throw new Error('sender action button not found');
  }
  fireEvent.click(button);
}

function selectRole(label: '员工' | '主管' | '财务') {
  const roleSwitch = screen.getByTestId('role-switch');
  fireEvent.click(within(roleSwitch).getByText(label));
}

describe('App real run flows', () => {
  let api: MockApi;

  beforeEach(() => {
    api = new MockApi();
    api.install();
  });

  it('creates async run, streams steps/snapshot, binds roles, approves via API, reconnects with Last-Event-ID and shows real result', async () => {
    const runId = 'run_new_1';
    const pending = makePendingSnapshot({
      run_id: runId,
      run: { ...makePendingSnapshot().run, run_id: runId, task: DEFAULT_SAMPLE_TASK },
    });
    const approved = makeApprovedSnapshot({ run_id: runId });
    const newSteps = makeApprovedSteps().slice(7);
    api.createRun = {
      status: 202,
      body: {
        run_id: runId,
        task_state: 'planning',
        run_status: 'running',
        stop_reason: null,
        events_url: `/api/runs/${runId}/events`,
        created_at: '2026-12-16T05:00:00+00:00',
      },
    };
    api.queueStream(
      runId,
      stableStream(pending, makePendingSteps()),
      stableStream(approved, newSteps),
    );
    renderWithProviders(<App />);
    await screen.findByTestId('empty-state');
    await waitForCondition(() => {
      expect(api.callsTo('GET', '/healthz').length).toBeGreaterThan(0);
      expect(api.callsTo('GET', '/api/audit/verify').length).toBeGreaterThan(0);
      expect(api.callsTo('GET', '/api/runs').length).toBeGreaterThan(0);
    });

    fireEvent.click(screen.getByTestId('use-example-task'));
    const flow = await screen.findByTestId('task-flow');
    expect(flow).toHaveTextContent(DEFAULT_SAMPLE_TASK);
    expect(window.location.search).toContain(`run=${runId}`);
    expect(api.callsTo('POST', '/api/agent/runs/async')).toHaveLength(1);
    const createCall = api.callsTo('POST', '/api/agent/runs/async')[0];
    expect(createCall.headers['x-demo-user']).toBe('employee');
    expect(createCall.body).toEqual({ task: DEFAULT_SAMPLE_TASK });

    const recommendation = await screen.findByTestId('recommendation-card');
    expect(recommendation).toHaveTextContent('Aurora A1 5G 智能手机');
    expect(recommendation).toHaveTextContent('NS-A1');
    expect(recommendation).toHaveTextContent('¥3299.00');
    expect(recommendation).toHaveTextContent('保修 24 个月');
    expect(recommendation).toHaveTextContent('推荐理由');
    expect(screen.getByTestId('progress-item-step_1')).toHaveTextContent('16');
    expect(screen.getByTestId('progress-item-step_2')).toHaveTextContent('northshop/NS-A1');

    const card = await screen.findByTestId('approval-card');
    expect(card).toHaveAttribute('data-status', 'pending');
    expect(card).toHaveTextContent('Aurora A1 5G 智能手机');
    expect(card).toHaveTextContent('¥3299.00');
    expect(card).toHaveTextContent('quote_version 1');
    expect(card).toHaveTextContent('138****1234');
    expect(card).toHaveTextContent('employee');
    expect(screen.getByTestId('approve-button')).toBeDisabled();
    expect(screen.getByTestId('reject-button')).toBeDisabled();
    expect(screen.getByText('切换为“主管”后审批')).toBeInTheDocument();

    selectRole('财务');
    expect(screen.getByTestId('approve-button')).toBeDisabled();
    expect(screen.getByTestId('reject-button')).toBeDisabled();
    expect(screen.getByText('审批由主管完成（财务只读）')).toBeInTheDocument();
    expect(screen.getByTestId('composer-role-hint')).toHaveTextContent(
      '当前角色为“财务”，切换为“员工”后发起采购',
    );
    expect(screen.getByPlaceholderText(/描述采购需求/)).toBeDisabled();

    selectRole('主管');
    expect(screen.getByTestId('approve-button')).not.toBeDisabled();
    expect(screen.getByTestId('reject-button')).not.toBeDisabled();
    const eventsBefore = api.eventsRequests.length;
    fireEvent.click(screen.getByTestId('approve-button'));

    const resultCard = await screen.findByTestId('result-card');
    expect(api.callsTo('POST', '/api/approvals/apr_test_1/approve')).toHaveLength(1);
    expect(
      api.callsTo('POST', '/api/approvals/apr_test_1/approve')[0].headers['x-demo-user'],
    ).toBe('manager');
    expect(api.eventsRequests.length).toBe(eventsBefore + 1);
    const reconnect = api.eventsRequests.at(-1);
    expect(reconnect?.headers['last-event-id']).toBe('7');
    expect(reconnect?.headers['x-demo-user']).toBe('manager');
    expect(resultCard).toHaveAttribute('data-status', 'approved');
    expect(resultCard).toHaveTextContent('订单已创建 · 等待人工付款');
    expect(resultCard).toHaveTextContent('order_test_1');
    expect(resultCard).toHaveTextContent('¥3299.00');
    expect(resultCard).toHaveTextContent('审计校验通过');
    expect(resultCard).toHaveTextContent('ProcurePilot 不执行支付');
    expect(resultCard).toHaveTextContent('manager');
    expect(
      within(resultCard)
        .queryAllByRole('button')
        .some((button) => /支付|付款/.test(button.textContent ?? '')),
    ).toBe(false);
    expect(screen.getByTestId('progress-item-step_8')).toHaveTextContent('主管已批准');
    expect(screen.getByTestId('progress-item-step_9')).toHaveTextContent('order_test_1');
    expect(screen.getByTestId('audit-status-badge')).toHaveTextContent('审计链有效');
    expect(screen.queryByTestId('action-error')).not.toBeInTheDocument();
    await waitForCondition(() => {
      expect(api.callsTo('GET', '/api/runs').length).toBeGreaterThanOrEqual(2);
    });
  });

  it('does not optimistically fake a create failure and keeps the input', async () => {
    api.createRun = {
      status: 429,
      body: { error: { error_type: 'rate_limited', message: 'slow down', retryable: true } },
    };
    renderWithProviders(<App />);
    await screen.findByTestId('empty-state');
    const textarea = screen.getByPlaceholderText(/描述采购需求/);
    fireEvent.change(textarea, { target: { value: '自定义采购任务' } });
    clickSend();
    const error = await screen.findByTestId('action-error');
    expect(error).toHaveTextContent('操作过于频繁，请稍后重试');
    expect(error).not.toHaveTextContent('<html>');
    expect(screen.getByTestId('empty-state')).toBeInTheDocument();
    expect(screen.getByPlaceholderText(/描述采购需求/)).toHaveValue('自定义采购任务');
    expect(window.location.search).not.toContain('run=');
    expect(screen.queryByTestId('task-flow')).not.toBeInTheDocument();
    expect(api.eventsRequests).toHaveLength(0);
  });

  it('rejects with reason via real API, shows rejected card, never auto-reruns, and requires explicit new purchase', async () => {
    const runId = 'run_reject_1';
    const pending = makePendingSnapshot({ run_id: runId });
    const rejected = makeRejectedSnapshot({ run_id: runId });
    api.queueStream(
      runId,
      stableStream(pending, makePendingSteps()),
      stableStream(rejected, []),
    );
    window.history.replaceState({}, '', `/?run=${runId}`);
    renderWithProviders(<App />);
    await screen.findByTestId('approval-card');
    selectRole('主管');
    fireEvent.click(screen.getByTestId('reject-button'));
    expect(screen.getByTestId('reject-form')).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText('拒绝理由（可选）'), {
      target: { value: '当前需求暂缓，暂不采购。' },
    });
    fireEvent.click(screen.getByTestId('confirm-reject'));

    const card = await screen.findByTestId('approval-card');
    await waitFor(() => expect(card).toHaveAttribute('data-status', 'rejected'));
    expect(api.callsTo('POST', '/api/approvals/apr_test_1/reject')).toHaveLength(1);
    const rejectCall = api.callsTo('POST', '/api/approvals/apr_test_1/reject')[0];
    expect(rejectCall.headers['x-demo-user']).toBe('manager');
    expect(rejectCall.body).toEqual({ reason: '当前需求暂缓，暂不采购。' });
    expect(card).toHaveTextContent('已拒绝，未创建订单');
    expect(card).toHaveTextContent('当前需求暂缓，暂不采购。');
    expect(card).toHaveTextContent('不会自动重跑');
    expect(card).toHaveTextContent('请显式点击“新建采购”重新发起');
    expect(api.eventsRequests.at(-1)?.headers['last-event-id']).toBe('7');
    expect(api.callsTo('POST', '/api/agent/runs/async')).toHaveLength(0);
    const listCalls = api.callsTo('GET', '/api/runs').length;

    fireEvent.click(within(card).getByTestId('new-purchase-from-result'));
    expect(screen.getByTestId('empty-state')).toBeInTheDocument();
    expect(screen.queryByTestId('task-flow')).not.toBeInTheDocument();
    expect(window.location.search).not.toContain('run=');
    expect(screen.getByPlaceholderText(/描述采购需求/)).toHaveValue(DEFAULT_SAMPLE_TASK);
    expect(api.callsTo('POST', '/api/agent/runs/async')).toHaveLength(0);
    expect(api.callsTo('GET', '/api/runs').length).toBe(listCalls);
  });

  it('treats 409 price_changed as stale flow, lets employee reconfirm, and updates to new pending card', async () => {
    const runId = 'run_stale_1';
    const pending = makePendingSnapshot({ run_id: runId });
    const stale = makeStaleSnapshot({ run_id: runId, event_id: 9 });
    const reconfirmed = makePendingSnapshot({
      run_id: runId,
      event_id: 11,
      approval_card: makeApprovalCard({
        run_id: runId,
        approval_id: 'apr_new',
        expected_total: '3599.00',
        amount: '3599.00',
        unit_price: '3599.00',
        quote_version: 1,
        draft_id: 'draft_new',
      }),
      approval: makeApprovalMeta({
        approval_id: 'apr_new',
        amount: '3599.00',
        quote_version: 1,
      }),
      draft: {
        ...makePendingSnapshot().draft!,
        draft_id: 'draft_new',
        expected_total: '3599.00',
        unit_price: '3599.00',
      },
    });
    api.queueStream(
      runId,
      stableStream(pending, makePendingSteps()),
      stableStream(stale, []),
      stableStream(reconfirmed, []),
    );
    api.approve = {
      status: 409,
      body: {
        error: {
          error_type: 'price_changed',
          message: 'price changed',
          retryable: false,
          current_quote_version: 2,
          current_expected_total: '3599.00',
          approval_decision: 'stale',
        },
      },
    };
    window.history.replaceState({}, '', `/?run=${runId}`);
    renderWithProviders(<App />);
    await screen.findByTestId('approval-card');
    selectRole('主管');
    fireEvent.click(screen.getByTestId('approve-button'));

    const staleCard = await screen.findByTestId('approval-card');
    await waitFor(() => expect(staleCard).toHaveAttribute('data-status', 'stale'));
    expect(staleCard).toHaveTextContent('报价已变更，需要重新确认');
    expect(staleCard).toHaveTextContent('quote_version 1 → 2');
    expect(staleCard).toHaveTextContent('3599.00');
    expect(api.eventsRequests.at(-1)?.headers['last-event-id']).toBe('7');
    expect(screen.queryByTestId('action-error')).not.toBeInTheDocument();
    expect(screen.getByTestId('reconfirm-button')).toBeDisabled();
    expect(screen.getByText('仅“员工”可重新确认报价')).toBeInTheDocument();

    selectRole('员工');
    expect(screen.getByTestId('reconfirm-button')).not.toBeDisabled();
    fireEvent.click(screen.getByTestId('reconfirm-button'));
    await waitFor(() =>
      expect(api.callsTo('POST', `/api/runs/${runId}/reconfirm`)).toHaveLength(1),
    );
    expect(
      api.callsTo('POST', `/api/runs/${runId}/reconfirm`)[0].headers['x-demo-user'],
    ).toBe('employee');
    await waitFor(() => expect(api.eventsRequests.at(-1)?.headers['last-event-id']).toBe('9'));
    const newCard = await screen.findByTestId('approval-card');
    await waitFor(() => expect(newCard).toHaveAttribute('data-status', 'pending'));
    expect(newCard).toHaveTextContent('¥3599.00');
    expect(newCard).toHaveTextContent('quote_version 1');
    expect(newCard).not.toHaveTextContent('报价已变更，需要重新确认');
    expect(screen.getByTestId('approve-button')).toBeDisabled();
  });

  it('keeps the stale card and shows a safe error when reconfirm fails', async () => {
    const runId = 'run_stale_err';
    const stale = makeStaleSnapshot({ run_id: runId });
    api.queueStream(runId, stableStream(stale, []));
    api.reconfirm = { status: 503, body: { error: { error_type: 'fixture_unavailable', message: 'down', retryable: true } } };
    window.history.replaceState({}, '', `/?run=${runId}`);
    renderWithProviders(<App />);
    const staleCard = await screen.findByTestId('approval-card');
    expect(staleCard).toHaveAttribute('data-status', 'stale');
    fireEvent.click(screen.getByTestId('reconfirm-button'));
    const error = await screen.findByTestId('action-error');
    expect(error).toHaveTextContent('商城服务暂时不可用，请稍后重试');
    expect(screen.getByTestId('approval-card')).toHaveAttribute('data-status', 'stale');
    expect(screen.getByTestId('reconfirm-button')).not.toBeDisabled();
    expect(api.eventsRequests).toHaveLength(1);
  });

  it('settles an expired pending approval via GET and reconnects to the expired state', async () => {
    const runId = 'run_expired_1';
    const past = Math.floor(Date.now() / 1000) - 5;
    const pendingExpired = makePendingSnapshot({
      run_id: runId,
      approval_card: makeApprovalCard({ run_id: runId, expires_at: past }),
      approval: makeApprovalMeta({ expires_at: past }),
    });
    const expired = makeExpiredSnapshot({ run_id: runId });
    const timeoutStep = makeStep(8, {
      node: 'approval_gate',
      action: 'approval_timeout',
      status: 'expired',
      payload: { reason: 'approval_expired', expires_at: past },
    });
    api.queueStream(
      runId,
      stableStream(pendingExpired, makePendingSteps()),
      stableStream(expired, [timeoutStep]),
    );
    window.history.replaceState({}, '', `/?run=${runId}`);
    renderWithProviders(<App />);
    await waitFor(() =>
      expect(api.callsTo('GET', `/api/runs/${runId}`).length).toBeGreaterThanOrEqual(1),
    );
    const expiredCard = await screen.findByTestId('approval-card');
    await waitFor(() => expect(expiredCard).toHaveAttribute('data-status', 'expired'));
    expect(expiredCard).toHaveTextContent('审批已过期，默认拒绝');
    expect(expiredCard).toHaveTextContent('approval_expired');
    expect(expiredCard).toHaveTextContent('未创建订单');
    expect(api.eventsRequests.length).toBe(2);
    expect(api.eventsRequests.at(-1)?.headers['last-event-id']).toBe('7');
    expect(screen.getByTestId('progress-item-step_8')).toHaveTextContent('approval_expired');
    expect(api.callsTo('GET', `/api/runs/${runId}`)).toHaveLength(1);
    expect(within(expiredCard).getByTestId('new-purchase-from-result')).toBeInTheDocument();
  });

  it('pauses on budget, binds resume to employee, resumes via API and reconnects to pending approval', async () => {
    const runId = 'run_budget_1';
    const paused = makePausedBudgetSnapshot({ run_id: runId });
    const newPending = makePendingSnapshot({
      run_id: runId,
      event_id: 7,
      approval_card: makeApprovalCard({ run_id: runId, approval_id: 'apr_budget_new' }),
      approval: makeApprovalMeta({ approval_id: 'apr_budget_new' }),
    });
    const pausedSteps = [
      makeStep(1, { node: 'observe', action: 'observe_fixture', status: 'ok' }),
      makeStep(2, {
        node: 'observe',
        action: 'budget_pause',
        status: 'paused_budget',
        payload: { reason: 'max_steps' },
      }),
    ];
    api.queueStream(
      runId,
      stableStream(paused, pausedSteps),
      stableStream(newPending, makePendingSteps().slice(2)),
    );
    window.history.replaceState({}, '', `/?run=${runId}`);
    renderWithProviders(<App />);
    const budgetCard = await screen.findByTestId('budget-paused-card');
    expect(budgetCard).toHaveTextContent('预算窗口已用尽，已暂停');
    expect(budgetCard).toHaveTextContent('budget_exhausted');
    expect(screen.queryByTestId('approval-card')).not.toBeInTheDocument();
    const resume = screen.getByTestId('resume-button');
    expect(resume).not.toBeDisabled();
    selectRole('主管');
    expect(screen.getByTestId('resume-button')).toBeDisabled();
    expect(screen.getByText('仅“员工”可继续执行')).toBeInTheDocument();
    selectRole('员工');
    expect(screen.getByTestId('resume-button')).not.toBeDisabled();
    fireEvent.click(screen.getByTestId('resume-button'));

    await waitFor(() =>
      expect(api.callsTo('POST', `/api/agent/runs/${runId}/resume`)).toHaveLength(1),
    );
    expect(
      api.callsTo('POST', `/api/agent/runs/${runId}/resume`)[0].headers['x-demo-user'],
    ).toBe('employee');
    expect(
      api.callsTo('POST', `/api/agent/runs/${runId}/resume`)[0].body,
    ).toEqual({});
    const card = await screen.findByTestId('approval-card');
    expect(card).toHaveAttribute('data-status', 'pending');
    expect(screen.queryByTestId('budget-paused-card')).not.toBeInTheDocument();
    expect(api.eventsRequests.at(-1)?.headers['last-event-id']).toBe('2');
  });

  it('shows a reconnecting banner on dropped stream and recovers from the last event', async () => {
    const runId = 'run_drop_1';
    const pending = makePendingSnapshot({ run_id: runId });
    const steps = makePendingSteps();
    const first = sseBody([
      ...steps.map((step) => makeStepEvent(step, runId)),
      pending as unknown as Record<string, unknown>,
    ]);
    const second = sseBody([
      makeDone('awaiting_approval', 'paused', 'awaiting_approval', 7, runId) as unknown as Record<string, unknown>,
    ]);
    api.queueStream(runId, first, second);
    window.history.replaceState({}, '', `/?run=${runId}`);
    renderWithProviders(<App />);
    const banner = await screen.findByTestId('reconnect-banner');
    expect(banner).toHaveTextContent('连接中断，正在从上次事件续传…');
    await waitFor(() => expect(api.eventsRequests.length).toBeGreaterThanOrEqual(2), {
      timeout: 3000,
    });
    expect(api.eventsRequests[1].headers['last-event-id']).toBe('7');
    await waitFor(
      () => expect(screen.queryByTestId('reconnect-banner')).not.toBeInTheDocument(),
      { timeout: 3000 },
    );
    expect(screen.getByTestId('approval-card')).toHaveAttribute('data-status', 'pending');
  });

  it('restores a run from ?run=, supports popstate loading, and handles a missing run with new purchase', async () => {
    const runA = 'run_restore_a';
    const runB = 'run_restore_b';
    const snapshotA = makePendingSnapshot({
      run_id: runA,
      run: makeRun({ run_id: runA, task: '恢复任务 A' }),
    });
    const snapshotB = makePendingSnapshot({
      run_id: runB,
      run: makeRun({ run_id: runB, task: '历史任务 B' }),
    });
    api.queueStream(runA, stableStream(snapshotA, makePendingSteps()));
    api.queueStream(runB, stableStream(snapshotB, makePendingSteps()));
    window.history.replaceState({}, '', `/?run=${runA}`);
    renderWithProviders(<App />);
    const flow = await screen.findByTestId('task-flow');
    expect(flow).toHaveTextContent('恢复任务 A');
    expect(screen.getByTestId('approval-card')).toHaveAttribute('data-status', 'pending');
    expect(api.callsTo('POST', '/api/agent/runs/async')).toHaveLength(0);
    expect(api.eventsRequests[0].headers['last-event-id']).toBeUndefined();

    window.history.replaceState({}, '', `/?run=${runB}`);
    window.dispatchEvent(new PopStateEvent('popstate'));
    await waitFor(() => expect(screen.getByTestId('task-flow')).toHaveTextContent('历史任务 B'));
    expect(api.eventsRequests.some((request) => request.pathname === `/api/runs/${runB}/events`)).toBe(true);

    // Missing run -> structured Chinese error and explicit new purchase.
    window.history.replaceState({}, '', '/?run=run_missing_1');
    window.dispatchEvent(new PopStateEvent('popstate'));
    const errorState = await screen.findByTestId('run-error-state');
    expect(errorState).toHaveTextContent('运行无法加载');
    expect(errorState).toHaveTextContent('未找到该采购运行');
    expect(
      api.eventsRequests.filter((request) => request.pathname === '/api/runs/run_missing_1/events'),
    ).toHaveLength(1);
    fireEvent.click(screen.getByTestId('new-purchase-from-error'));
    expect(screen.getByTestId('empty-state')).toBeInTheDocument();
    expect(window.location.search).not.toContain('run=');
    expect(screen.queryByTestId('action-error')).not.toBeInTheDocument();
  });

  it('loads recent runs from the real API, selects one, and new purchase clears the URL', async () => {
    api.runsList = {
      status: 200,
      body: {
        items: [
          makeRunListItem({ run_id: 'run_a', task: '最近的采购 A', task_state: 'awaiting_approval' }),
          makeRunListItem({ run_id: 'run_b', task: '已完成的采购 B', task_state: 'awaiting_payment' }),
        ],
        count: 2,
      },
    };
    const snapshotB = makePendingSnapshot({
      run_id: 'run_b',
      run: makeRun({ run_id: 'run_b', task: '已完成的采购 B' }),
    });
    api.queueStream('run_b', stableStream(snapshotB, makePendingSteps()));
    renderWithProviders(<App />);
    const recentB = await screen.findByTestId('recent-run-run_b');
    expect(recentB).toHaveTextContent('已完成的采购 B');
    expect(recentB).toHaveTextContent('待付款');
    expect(screen.getByTestId('recent-run-run_a')).toHaveTextContent('待审批');
    const listCall = api.callsTo('GET', '/api/runs')[0];
    expect(listCall.url).toBe('/api/runs?limit=20');
    expect(listCall.headers['x-demo-user']).toBe('employee');

    fireEvent.click(recentB);
    const flow = await screen.findByTestId('task-flow');
    expect(flow).toHaveTextContent('已完成的采购 B');
    expect(recentB).toHaveAttribute('aria-current', 'true');
    expect(window.location.search).toContain('run=run_b');

    fireEvent.click(screen.getByTestId('new-purchase'));
    expect(screen.getByTestId('empty-state')).toBeInTheDocument();
    expect(window.location.search).not.toContain('run=');
    expect(screen.getByPlaceholderText(/描述采购需求/)).toHaveValue(DEFAULT_SAMPLE_TASK);
  });

  it('shows honest topbar health/audit badges and only marks audit valid when valid===true', async () => {
    api.audit = {
      status: 200,
      body: { valid: false, count: 5, reason: 'hash does not match' },
    };
    renderWithProviders(<App />);
    const auditBadge = await screen.findByTestId('audit-status-badge');
    await waitFor(() => expect(auditBadge).toHaveAttribute('data-status', 'invalid'));
    expect(auditBadge).toHaveTextContent('审计校验失败');
    expect(auditBadge).not.toHaveTextContent('审计链有效');
    const healthBadge = screen.getByTestId('backend-status-badge');
    await waitFor(() => expect(healthBadge).toHaveAttribute('data-status', 'ok'));
    expect(healthBadge).toHaveTextContent('后端已连接');

    api.audit = { status: 200, body: { valid: true, count: 9 } };
    api.health = {
      status: 503,
      body: { error: { error_type: 'http_503', message: 'down', retryable: true } },
    };
    // Trigger re-check via role switch (updates audit header) and remount for health.
  });

  it('shows backend unavailable when healthz fails and audit pending on audit failure', async () => {
    api.health = {
      status: 503,
      body: { error: { error_type: 'healthy_failed', message: 'down', retryable: true } },
    };
    api.audit = {
      status: 500,
      body: { error: { error_type: 'internal_error', message: 'down', retryable: true } },
    };
    renderWithProviders(<App />);
    await waitFor(() =>
      expect(screen.getByTestId('backend-status-badge')).toHaveTextContent('后端不可用'),
    );
    await waitFor(() =>
      expect(screen.getByTestId('audit-status-badge')).toHaveTextContent('审计待校验'),
    );
    expect(screen.getByTestId('audit-status-badge')).not.toHaveTextContent('审计链有效');
  });

  it('handles 409 approval_expired as expired state without leaking generic failure', async () => {
    const runId = 'run_approve_expired';
    const pending = makePendingSnapshot({ run_id: runId });
    const expired = makeExpiredSnapshot({ run_id: runId });
    api.queueStream(
      runId,
      stableStream(pending, makePendingSteps()),
      stableStream(expired, []),
    );
    api.approve = {
      status: 409,
      body: {
        error: {
          error_type: 'approval_expired',
          message: 'approval window has expired',
          retryable: false,
          approval_decision: 'rejected',
          reason: 'approval_expired',
        },
      },
    };
    window.history.replaceState({}, '', `/?run=${runId}`);
    renderWithProviders(<App />);
    await screen.findByTestId('approval-card');
    selectRole('主管');
    fireEvent.click(screen.getByTestId('approve-button'));
    const expiredCard = await screen.findByTestId('approval-card');
    await waitFor(() => expect(expiredCard).toHaveAttribute('data-status', 'expired'));
    expect(expiredCard).toHaveTextContent('审批已过期，默认拒绝');
    expect(screen.queryByTestId('action-error')).not.toBeInTheDocument();
    expect(api.eventsRequests.at(-1)?.headers['last-event-id']).toBe('7');
  });

  it('shows structured failure card for failed runs with explicit new purchase', async () => {
    const runId = 'run_failed_1';
    const failed = makePendingSnapshot({
      run_id: runId,
      event_id: 4,
      run: makeRun({
        run_id: runId,
        task_state: 'failed',
        run_status: 'failed',
        stop_reason: 'fixture_unavailable',
      }),
      approval_card: null,
      approval: null,
      recommendation: null,
      draft: null,
      order: null,
      policy_citations: [],
      error: {
        error_type: 'fixture_unavailable',
        message: '商城服务暂时不可用，未创建订单',
        retryable: true,
      },
    });
    api.queueStream(runId, stableStream(failed, []));
    window.history.replaceState({}, '', `/?run=${runId}`);
    renderWithProviders(<App />);
    const failedCard = await screen.findByTestId('failed-card');
    expect(failedCard).toHaveTextContent('运行失败，未创建订单');
    expect(failedCard).toHaveTextContent('商城服务暂时不可用，未创建订单');
    expect(failedCard).toHaveTextContent('fixture_unavailable');
    expect(failedCard).toHaveTextContent('可重试：是');
    expect(screen.queryByTestId('approval-card')).not.toBeInTheDocument();
    fireEvent.click(within(failedCard).getByTestId('new-purchase-from-result'));
    expect(screen.getByTestId('empty-state')).toBeInTheDocument();
  });

  it('keeps run data when switching roles and only applies permission changes', async () => {
    const runId = 'run_role_keep';
    const pending = makePendingSnapshot({ run_id: runId });
    api.queueStream(runId, stableStream(pending, makePendingSteps()));
    window.history.replaceState({}, '', `/?run=${runId}`);
    renderWithProviders(<App />);
    await screen.findByTestId('approval-card');
    expect(screen.getByTestId('progress-item-step_1')).toBeInTheDocument();
    selectRole('主管');
    expect(screen.getByTestId('approval-card')).toHaveAttribute('data-status', 'pending');
    expect(screen.getByTestId('progress-item-step_1')).toBeInTheDocument();
    expect(screen.getByTestId('approve-button')).not.toBeDisabled();
    selectRole('财务');
    expect(screen.getByTestId('approval-card')).toHaveAttribute('data-status', 'pending');
    expect(screen.getByTestId('approve-button')).toBeDisabled();
    expect(screen.getByTestId('composer-role-hint')).toBeInTheDocument();
  });

  it('keeps empty-state create disabled for non-employee roles with hints', async () => {
    renderWithProviders(<App />);
    await screen.findByTestId('empty-state');
    selectRole('主管');
    expect(screen.getByTestId('use-example-task')).toBeDisabled();
    expect(screen.getByTestId('empty-role-hint')).toHaveTextContent(
      '当前角色为“主管”，切换为“员工”后发起采购',
    );
    expect(screen.getByPlaceholderText(/描述采购需求/)).toBeDisabled();
    expect(api.callsTo('POST', '/api/agent/runs/async')).toHaveLength(0);

    selectRole('员工');
    expect(screen.getByTestId('use-example-task')).not.toBeDisabled();
    expect(screen.queryByTestId('empty-role-hint')).not.toBeInTheDocument();
  });

  it('uses the shared errorResponse helper for direct error shape checks', () => {
    expect(errorResponse(409, 'quote_version_mismatch').status).toBe(409);
  });
});
