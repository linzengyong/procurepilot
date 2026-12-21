import { describe, expect, it } from 'vitest';
import {
  GRAPH_NODE_ORDER,
  NODE_STATUS_LABELS,
  activeTimelineNodeIds,
  formatDuration,
  resolveGraphNodes,
} from '../domain/graph';
import { mapEvalSummary } from '../domain/eval';
import {
  mapPolicyCitations,
  mapPolicyQueryResponse,
} from '../domain/policy';
import {
  ROLE_CAPABILITY_HINT,
  ROLE_LABELS,
  approvalDisabledHint,
  canApprove,
  canCreateRun,
  canReconfirm,
  canReject,
  canResume,
  createRunHint,
  reconfirmHint,
  resumeHint,
} from '../domain/roles';
import {
  applyRunEvent,
  createInitialRunState,
  runStateReducer,
} from '../domain/runState';
import {
  buildGraphTimeline,
  buildProgressItems,
  describeStep,
  mapRunListItem,
  mapRunStateToApprovalView,
  mapRunStateToProductView,
  runStateLabel,
  runStateTone,
} from '../domain/runView';
import {
  makeActiveState,
  makeApprovalMeta,
  makeApprovedSnapshot,
  makeCitation,
  makeEvalResponse,
  makeExpiredSnapshot,
  makeFailedSnapshot,
  makeOrder,
  makePausedBudgetSnapshot,
  makePendingSnapshot,
  makePendingSteps,
  makePolicyAbstainResponse,
  makePolicyGroundedResponse,
  makeRecommendation,
  makeRun,
  makeRejectedSnapshot,
  makeStaleSnapshot,
  makeStep,
  makeStepEvent,
  makeDone,
  makeRunListItem,
} from '../test/fixtures';

describe('role semantics', () => {
  it('matches backend role rules including resume', () => {
    expect(canCreateRun('employee')).toBe(true);
    expect(canCreateRun('manager')).toBe(false);
    expect(canCreateRun('finance')).toBe(false);

    expect(canApprove('manager', 'pending')).toBe(true);
    expect(canApprove('employee', 'pending')).toBe(false);
    expect(canApprove('finance', 'pending')).toBe(false);
    expect(canApprove('manager', 'stale')).toBe(false);
    expect(canApprove('manager', 'rejected')).toBe(false);

    expect(canReject('manager', 'pending')).toBe(true);
    expect(canReject('employee', 'pending')).toBe(false);
    expect(canReject('finance', 'pending')).toBe(false);

    expect(canReconfirm('employee', 'stale')).toBe(true);
    expect(canReconfirm('manager', 'stale')).toBe(false);
    expect(canReconfirm('finance', 'stale')).toBe(false);
    expect(canReconfirm('employee', 'pending')).toBe(false);

    expect(canResume('employee', 'paused_budget')).toBe(true);
    expect(canResume('manager', 'paused_budget')).toBe(false);
    expect(canResume('finance', 'paused_budget')).toBe(false);
    expect(canResume('employee', 'awaiting_approval')).toBe(false);
  });

  it('returns clear Chinese hints for disabled actions', () => {
    expect(ROLE_LABELS).toEqual({ employee: '员工', manager: '主管', finance: '财务' });
    expect(ROLE_CAPABILITY_HINT).toContain('员工：发起采购与重新确认');
    expect(ROLE_CAPABILITY_HINT).toContain('主管：审批');
    expect(ROLE_CAPABILITY_HINT).toContain('财务：只读');

    expect(approvalDisabledHint('employee', 'pending')).toBe('切换为“主管”后审批');
    expect(approvalDisabledHint('finance', 'pending')).toBe('审批由主管完成（财务只读）');
    expect(approvalDisabledHint('manager', 'pending')).toBeNull();
    expect(approvalDisabledHint('employee', 'stale')).toBeNull();

    expect(reconfirmHint('manager', 'stale')).toBe('仅“员工”可重新确认报价');
    expect(reconfirmHint('finance', 'stale')).toBe('仅“员工”可重新确认报价');
    expect(reconfirmHint('employee', 'stale')).toBeNull();

    expect(resumeHint('manager', 'paused_budget')).toBe('仅“员工”可继续执行');
    expect(resumeHint('finance', 'paused_budget')).toBe('仅“员工”可继续执行');
    expect(resumeHint('employee', 'paused_budget')).toBeNull();

    expect(createRunHint('employee')).toBeNull();
    expect(createRunHint('manager')).toContain('切换为“员工”后发起采购');
    expect(createRunHint('finance')).toContain('切换为“员工”后发起采购');
  });
});

describe('graph helpers', () => {
  it('resolves node states, durations and replay from real persisted steps', () => {
    expect(formatDuration(null)).toBe('—');
    expect(formatDuration(420)).toBe('420 ms');
    expect(formatDuration(2616)).toBe('2.62 s');
    expect(GRAPH_NODE_ORDER).toEqual([
      'observe',
      'plan',
      'validate',
      'act',
      'verify',
      'finish',
      'approval_gate',
      'recover',
    ]);

    const timeline = buildGraphTimeline(makePendingSteps());
    expect(timeline).toHaveLength(7);
    expect(timeline.map((item) => item.nodeId)).toEqual([
      'observe',
      'plan',
      'validate',
      'act',
      'verify',
      'approval_gate',
      'finish',
    ]);

    const empty = resolveGraphNodes(timeline, 0);
    expect(empty).toHaveLength(8);
    expect(empty.every((node) => node.status === 'pending')).toBe(true);
    expect(empty.every((node) => node.durationMs === null)).toBe(true);

    const partial = resolveGraphNodes(timeline, 3);
    expect(partial.find((node) => node.id === 'observe')?.status).toBe('done');
    expect(partial.find((node) => node.id === 'validate')?.status).toBe('done');
    expect(partial.find((node) => node.id === 'act')?.status).toBe('pending');

    const complete = resolveGraphNodes(timeline, timeline.length);
    expect(complete.find((node) => node.id === 'approval_gate')?.status).toBe(
      'awaiting_approval',
    );
    expect(complete.find((node) => node.id === 'recover')?.status).toBe('pending');
    expect(complete.find((node) => node.id === 'observe')?.durationMs).toBe(420);
    expect(complete.find((node) => node.id === 'observe')?.toolCall).toBe(
      'observe.observe_fixture',
    );
    expect(activeTimelineNodeIds(timeline, 2)).toEqual(['observe', 'plan']);
  });

  it('maps multiple persisted steps for the same node to the latest replayed status', () => {
    const timeline = buildGraphTimeline([
      ...makePendingSteps(),
      makeStep(8, {
        node: 'approval_gate',
        action: 'approve',
        status: 'ok',
        duration_ms: 80,
        payload: { approval_id: 'apr_test_1' },
      }),
      makeStep(9, {
        node: 'tool_gateway',
        action: 'submit_order',
        status: 'ok',
        payload: { order_id: 'order_test_1' },
      }),
      makeStep(10, {
        node: 'tool_gateway',
        action: 'verify_order',
        status: 'ok',
        payload: { order_id: 'order_test_1', status: 'awaiting_payment' },
      }),
    ]);
    expect(timeline.filter((item) => item.nodeId === 'approval_gate').length).toBeGreaterThanOrEqual(2);
    const nodes = resolveGraphNodes(timeline, timeline.length);
    expect(nodes.find((node) => node.id === 'approval_gate')?.status).toBe('done');
    expect(nodes.find((node) => node.id === 'verify')?.status).toBe('done');
  });

  it('defines labels for all required node states including paused', () => {
    expect(NODE_STATUS_LABELS.pending).toBe('待执行');
    expect(NODE_STATUS_LABELS.running).toBe('执行中');
    expect(NODE_STATUS_LABELS.done).toBe('已完成');
    expect(NODE_STATUS_LABELS.policy_rejected).toBe('政策拒绝');
    expect(NODE_STATUS_LABELS.awaiting_approval).toBe('待审批');
    expect(NODE_STATUS_LABELS.failed).toBe('失败');
    expect(NODE_STATUS_LABELS.stale).toBe('待确认');
    expect(NODE_STATUS_LABELS.rejected).toBe('已拒绝');
    expect(NODE_STATUS_LABELS.expired).toBe('已过期');
    expect(NODE_STATUS_LABELS.paused).toBe('已暂停');
  });
});

describe('run state reducer and view mapping', () => {
  it('dedupes and sorts steps by step_no, applies snapshots and done events', () => {
    let state = runStateReducer(createInitialRunState(), {
      type: 'load-start',
      runId: 'run_test_1',
      task: '采购手机',
    });
    const step2 = makeStep(2, { action: 'model_plan', node: 'plan' });
    const step1 = makeStep(1);
    state = applyRunEvent(state, makeStepEvent(step2) as never);
    state = applyRunEvent(state, makeStepEvent(step1) as never);
    state = applyRunEvent(state, makeStepEvent(step1) as never);
    expect(state.steps.map((step) => step.step_no)).toEqual([1, 2]);
    expect(state.lastEventId).toBe(2);

    const snapshot = makePendingSnapshot();
    state = applyRunEvent(state, snapshot as never);
    expect(state.run?.task_state).toBe('awaiting_approval');
    expect(state.policyCitations.map((citation) => citation.id)).toEqual([
      'policy-v1-budget-cap#chunk-0',
      'policy-v1-approval#chunk-0',
    ]);
    expect(state.approvalCard?.approval_id).toBe('apr_test_1');
    state = applyRunEvent(
      state,
      makeDone('awaiting_approval', 'paused', 'awaiting_approval', 7) as never,
    );
    expect(state.streamStatus).toBe('done');
    expect(state.run?.task_state).toBe('awaiting_approval');

    state = runStateReducer(state, { type: 'action-start', action: 'approve' });
    expect(state.actionBusy).toBe('approve');
    state = runStateReducer(state, { type: 'action-end', error: '失败' });
    expect(state.actionBusy).toBeNull();
    expect(state.actionError).toBe('失败');
    state = runStateReducer(state, { type: 'reset' });
    expect(state.runId).toBeNull();
    expect(state.steps).toEqual([]);
  });

  it('derives approval statuses for pending/stale/rejected/expired/approved and hides them for budget/failed', () => {
    expect(mapRunStateToApprovalView(makeActiveState(makePendingSnapshot()))?.status).toBe(
      'pending',
    );
    const staleState = makeActiveState(makeStaleSnapshot(), {
      staleInfo: { currentQuoteVersion: 2, currentExpectedTotal: '3599.00' },
    });
    const staleView = mapRunStateToApprovalView(staleState);
    expect(staleView?.status).toBe('stale');
    expect(staleView?.newQuoteVersion).toBe(2);
    expect(staleView?.staleNote).toContain('3599.00');
    expect(staleView?.staleNote).toContain('2');

    expect(mapRunStateToApprovalView(makeActiveState(makeRejectedSnapshot()))?.status).toBe(
      'rejected',
    );
    expect(mapRunStateToApprovalView(makeActiveState(makeExpiredSnapshot()))?.status).toBe(
      'expired',
    );
    const approvedView = mapRunStateToApprovalView(
      makeActiveState(makeApprovedSnapshot()),
    );
    expect(approvedView?.status).toBe('approved');
    expect(approvedView?.orderId).toBe('order_test_1');
    expect(approvedView?.expectedTotal).toBe('3299.00');
    expect(approvedView?.approvedBy).toBe('manager');
    expect(mapRunStateToApprovalView(makeActiveState(makePausedBudgetSnapshot()))).toBeNull();
    expect(mapRunStateToApprovalView(makeActiveState(makeFailedSnapshot()))).toBeNull();
  });

  it('does not treat transient headless confirmation as stale before awaiting_approval', () => {
    const transient = makePendingSnapshot({
      run: makeRun({
        task_state: 'awaiting_user_confirmation',
        run_status: 'paused',
        stop_reason: null,
      }),
    });
    const transientState = makeActiveState(transient);
    expect(mapRunStateToApprovalView(transientState)).toBeNull();
    const transientItems = buildProgressItems(
      transientState.run,
      makePendingSteps(),
      'streaming',
    );
    expect(transientItems.some((item) => item.title.includes('准备审批卡'))).toBe(true);
    expect(transientItems.some((item) => item.title.includes('报价已变更'))).toBe(false);

    const staleState = makeActiveState(makeStaleSnapshot());
    expect(mapRunStateToApprovalView(staleState)?.status).toBe('stale');
    const staleItems = buildProgressItems(staleState.run, makePendingSteps(), 'done');
    expect(staleItems.some((item) => item.title.includes('报价已变更'))).toBe(true);
  });

  it('maps recommendation/card/draft into a real product view without fabricating missing data', () => {
    const pending = mapRunStateToProductView(makeActiveState(makePendingSnapshot()));
    expect(pending).toMatchObject({
      name: 'Aurora A1 5G 智能手机',
      brand: 'Aurora',
      sku: 'NS-A1',
      merchantId: 'northshop',
      unitPrice: '3299.00',
      expectedTotal: '3299.00',
      qty: 1,
      quoteVersion: 1,
      warrantyMonths: 24,
      policyValidated: true,
    });
    const noRecommendation = makePendingSnapshot({ recommendation: null });
    const fromDraft = mapRunStateToProductView(
      makeActiveState(noRecommendation),
    );
    expect(fromDraft?.policyValidated).toBe(false);
    expect(fromDraft?.name).toBe('Aurora A1 5G 智能手机');
    expect(fromDraft?.expectedTotal).toBe('3299.00');
    expect(mapRunStateToProductView(makeActiveState(makePausedBudgetSnapshot()))).toBeNull();
  });

  it('maps real persisted steps to human-readable Chinese progress and failure details', () => {
    const steps = makePendingSteps();
    expect(describeStep(steps[0])).toContain('16');
    expect(describeStep(steps[1])).toContain('northshop/NS-A1');
    expect(describeStep(steps[1])).toContain('政策引用 2 条');
    expect(describeStep(steps[2])).toContain('政策校验通过');
    expect(describeStep(steps[3])).toContain('草稿');
    expect(describeStep(steps[5])).toContain('等待主管审批');
    expect(
      describeStep(
        makeStep(9, {
          node: 'tool_gateway',
          action: 'submit_order',
          status: 'error',
          payload: { error_type: 'price_changed' },
        }),
      ),
    ).toContain('报价变更');
    expect(
      describeStep(
        makeStep(10, {
          node: 'validate',
          action: 'validate_policy',
          status: 'rejected',
          payload: { allowed: false, reasons: ['out_of_stock', 'brand_not_whitelisted'] },
        }),
      ),
    ).toContain('out_of_stock');
    expect(
      describeStep(
        makeStep(11, {
          node: 'approval_gate',
          action: 'approval_timeout',
          status: 'expired',
          payload: { reason: 'approval_expired' },
        }),
      ),
    ).toContain('approval_expired');
    expect(
      describeStep(
        makeStep(12, {
          node: 'observe',
          action: 'budget_pause',
          status: 'paused_budget',
          payload: { reason: 'max_steps' },
        }),
      ),
    ).toContain('预算窗口已用尽');

    const progress = buildProgressItems(
      makePendingSnapshot().run,
      steps,
      'done',
    );
    expect(progress.length).toBeGreaterThan(steps.length);
    expect(progress.some((item) => item.title.includes('等待主管审批'))).toBe(true);
    const failedProgress = buildProgressItems(
      makeFailedSnapshot().run,
      [],
      'done',
    );
    expect(failedProgress[0].tone).toBe('danger');
    expect(failedProgress[0].title).toBe('运行失败');
  });

  it('maps recent run labels and tones and formats time labels', () => {
    const item = mapRunListItem(
      makeRunListItem({ task_state: 'awaiting_approval', created_at: new Date().toISOString() }) as never,
    );
    expect(item.statusLabel).toBe('待审批');
    expect(item.statusTone).toBe('amber');
    expect(item.timeLabel).toBe('刚刚');
    expect(runStateLabel('paused_budget')).toBe('预算暂停');
    expect(runStateLabel('awaiting_payment')).toBe('待付款');
    expect(runStateTone('failed')).toBe('red');
    expect(runStateTone('completed')).toBe('green');
  });
});

describe('policy mapping', () => {
  it('filters active v1 citations, clamps excerpts, and maps query response snake_case to UI fields', () => {
    const citations = mapPolicyCitations([
      makeCitation(),
      { ...makeCitation('policy-v1-approval#chunk-0'), score: 0.7 },
      { ...makeCitation('policy-v0-old#chunk-0'), version: 'v0', status: 'superseded' },
      { ...makeCitation('policy-v1-x#chunk-0'), status: 'superseded' },
      { title: 'malformed' },
    ]);
    expect(citations.map((citation) => citation.id)).toEqual([
      'policy-v1-budget-cap#chunk-0',
      'policy-v1-approval#chunk-0',
    ]);
    expect(citations[0].sourceId).toBe('policy-v1-budget-cap');
    expect(citations[0].effectiveDate).toBe('2026-01-01');
    expect(citations[0].excerpt.length).toBeLessThanOrEqual(300);

    const grounded = mapPolicyQueryResponse(
      makePolicyGroundedResponse() as never,
      '单笔预算上限是多少？',
    );
    expect(grounded.answerable).toBe(true);
    expect(grounded.abstained).toBe(false);
    expect(grounded.answer).toContain('4000.00 CNY');
    expect(grounded.citations[0].id).toBe('policy-v1-budget-cap#chunk-0');
    expect(grounded.retrieval).toEqual({ topK: 5, topScore: 0.942, hitCount: 2 });
    expect(grounded.abstentionReason).toBeUndefined();

    const abstained = mapPolicyQueryResponse(
      makePolicyAbstainResponse() as never,
      '员工出差住宿报销标准是多少？',
    );
    expect(abstained.answerable).toBe(false);
    expect(abstained.abstained).toBe(true);
    expect(abstained.abstentionReason).toBe('no_relevant_policy');
    expect(abstained.answer).toBe('');
    expect(abstained.citations).toEqual([]);
    expect(abstained.retrieval?.topScore).toBeCloseTo(0.093081);
  });
});

describe('eval summary mapping', () => {
  it('maps real API eval summary snake_case to UI view with source metadata and null tokens', () => {
    const raw = makeEvalResponse({
      source: 'mixed',
      source_label: '混合来源（部分本地评测报告，部分内置示例快照）',
      ci: {
        source: 'local_report',
        report: 'report.json',
        generated_at: '2026-06-01T00:00:00+00:00',
        mode: 'ci',
        passed: 21,
        total: 21,
        gate_passed: true,
        by_category: { happy: { passed: 2, total: 2 } },
        invariant_violations: 0,
      },
      scenarios: [
        {
          scenario: 'happy_approved_order',
          category: 'happy',
          result: 'passed',
          duration_ms: 662,
          tokens: null,
          note: 'awaiting_payment；approval:approved',
        },
        {
          scenario: 'rag_runtime_policy_citations',
          category: 'rag',
          result: 'passed',
          duration_ms: 2616,
          tokens: 160,
          note: 'awaiting_payment',
        },
      ],
      rag_cases: [
        {
          id: 'rag_qa_budget_cap',
          question: '单笔预算上限是多少？',
          category: 'budget_cap',
          expected_answerable: true,
          answerable: true,
          abstained: false,
          abstention_reason: null,
          cited_chunk_ids: ['policy-v1-budget-cap#chunk-0'],
          citation_hit: true,
          grounded: true,
        },
        {
          id: 'rag_qa_out_of_scope_travel',
          question: '员工出差住宿报销标准是多少？',
          category: 'out_of_scope',
          expected_answerable: false,
          answerable: false,
          abstained: true,
          abstention_reason: 'no_relevant_policy',
          cited_chunk_ids: [],
          citation_hit: false,
          grounded: null,
        },
      ],
    });
    const view = mapEvalSummary(raw as never);
    expect(view.schemaVersion).toBe('eval-summary-1.0');
    expect(view.source).toBe('mixed');
    expect(view.sourceLabel).toContain('混合来源');
    expect(view.ci.source).toBe('local_report');
    expect(view.ci.sourceLabel).toBe('本地报告');
    expect(view.ci.report).toBe('report.json');
    expect(view.ci.generatedAt).toBe('2026-06-01T00:00:00+00:00');
    expect(view.ci.passed).toBe(21);
    expect(view.ci.gatePassed).toBe(true);
    expect(view.ci.invariantViolations).toBe(0);
    expect(view.real.source).toBe('snapshot');
    expect(view.real.sourceLabel).toBe('内置快照');
    expect(view.real.scope).toBe('full');
    expect(view.rag.recallAt5).toBe(1.0);
    expect(view.rag.citationAccuracy).toBe(1.0);
    expect(view.rag.abstained).toBe(3);
    expect(view.rag.embedding.model).toBe('BAAI/bge-m3');
    expect(view.rag.answerer.provider).toBe('deepseek');
    expect(view.scenarios).toHaveLength(2);
    expect(view.scenarios[0].durationMs).toBe(662);
    expect(view.scenarios[0].tokens).toBeNull();
    expect(view.scenarios[1].tokens).toBe(160);
    expect(view.ragCases).toHaveLength(2);
    expect(view.ragCases[0]).toMatchObject({
      id: 'rag_qa_budget_cap',
      expectedAnswerable: true,
      abstained: false,
      citationHit: true,
      grounded: true,
    });
    expect(view.ragCases[1].grounded).toBeNull();
    expect(view.ragCases[1].abstained).toBe(true);
  });

  it('preserves real recommendation values and computes approval summary from real card', () => {
    const recommendation = makeRecommendation({
      name: 'Lumen L7 影像长续航手机',
      brand: 'Lumen',
      price: '3899.00',
      warranty_months: 24,
    });
    const snapshot = makePendingSnapshot({
      recommendation,
      policy_citations: [makeCitation('policy-v1-approval#chunk-0')],
      approval: makeApprovalMeta({ approver_id: 'manager' }),
      order: makeOrder({ order_id: 'order_real_2' }),
    });
    const state = makeActiveState(snapshot);
    const product = mapRunStateToProductView(state);
    expect(product?.name).toBe('Lumen L7 影像长续航手机');
    expect(product?.brand).toBe('Lumen');
    expect(product?.unitPrice).toBe('3299.00');
    const view = mapRunStateToApprovalView(state);
    expect(view?.citationIds).toEqual(['policy-v1-approval#chunk-0']);
    expect(view?.approvedBy).toBe('manager');
  });
});
