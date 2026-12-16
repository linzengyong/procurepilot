import { describe, expect, it } from 'vitest';
import {
  PREVIEW_EVAL_RAG_ROWS,
  PREVIEW_EVAL_SCENARIOS,
  PREVIEW_EVAL_SUMMARY,
  PREVIEW_POLICY_CITATIONS,
  PREVIEW_POLICY_QUESTIONS,
  PREVIEW_PRODUCT,
  PREVIEW_RECENT_RUNS,
  PREVIEW_SAMPLE_TASKS,
  PREVIEW_SCENARIOS,
  buildPreviewPolicyAnswer,
} from '../preview';
import {
  GRAPH_NODE_ORDER,
  NODE_STATUS_LABELS,
  activeTimelineNodeIds,
  formatDuration,
  resolveGraphNodes,
} from '../domain/graph';
import {
  ROLE_CAPABILITY_HINT,
  ROLE_LABELS,
  approvalDisabledHint,
  canApprove,
  canCreateRun,
  canReconfirm,
  canReject,
  createRunHint,
  reconfirmHint,
} from '../domain/roles';

describe('role semantics', () => {
  it('defaults capabilities to backend role rules', () => {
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

    expect(createRunHint('employee')).toBeNull();
    expect(createRunHint('manager')).toContain('切换为“员工”后发起采购');
    expect(createRunHint('finance')).toContain('切换为“员工”后发起采购');
  });
});

describe('graph helpers', () => {
  it('formats durations and resolves node states by replay step', () => {
    expect(formatDuration(null)).toBe('—');
    expect(formatDuration(420)).toBe('420 ms');
    expect(formatDuration(2616)).toBe('2.62 s');

    const timeline = PREVIEW_SCENARIOS.pending.timeline;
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
    expect(activeTimelineNodeIds(timeline, 2)).toEqual(['observe', 'plan']);
  });

  it('defines labels for all required node states', () => {
    expect(NODE_STATUS_LABELS.pending).toBe('待执行');
    expect(NODE_STATUS_LABELS.running).toBe('执行中');
    expect(NODE_STATUS_LABELS.done).toBe('已完成');
    expect(NODE_STATUS_LABELS.policy_rejected).toBe('政策拒绝');
    expect(NODE_STATUS_LABELS.awaiting_approval).toBe('待审批');
    expect(NODE_STATUS_LABELS.failed).toBe('失败');
  });
});

describe('preview data consistency', () => {
  it('uses active v1 citations with bounded excerpts and verified facts', () => {
    expect(PREVIEW_POLICY_CITATIONS.length).toBeGreaterThanOrEqual(3);
    expect(
      PREVIEW_POLICY_CITATIONS.every(
        (citation) =>
          citation.status === 'active' &&
          citation.version === 'v1' &&
          citation.excerpt.length <= 300 &&
          citation.effectiveDate === '2026-01-01',
      ),
    ).toBe(true);
    const ids = PREVIEW_POLICY_CITATIONS.map((citation) => citation.id);
    expect(ids).toContain('policy-v1-budget-cap');
    expect(ids).toContain('policy-v1-approval');
    expect(ids).toContain('policy-v1-product-knowledge');
    const budget = PREVIEW_POLICY_CITATIONS.find(
      (citation) => citation.id === 'policy-v1-budget-cap',
    );
    expect(budget?.excerpt).toContain('4000.00 CNY');
    expect(budget?.chunkId).toBe('policy-v1-budget-cap#chunk-0');

    expect(PREVIEW_PRODUCT.name).toBe('Aurora A1 5G 智能手机');
    expect(PREVIEW_PRODUCT.expectedTotal).toBe('3,299.00');
    expect(PREVIEW_PRODUCT.qty).toBe(1);
    expect(PREVIEW_PRODUCT.quoteVersion).toBe(1);
    expect(PREVIEW_PRODUCT.warrantyPolicyMinimumMonths).toBe(12);
    expect(PREVIEW_PRODUCT.warrantyMonths).toBeGreaterThanOrEqual(12);
  });

  it('offers sample tasks, recent runs and preview answers', () => {
    expect(PREVIEW_SAMPLE_TASKS).toHaveLength(3);
    expect(PREVIEW_RECENT_RUNS.map((run) => run.id)).toEqual([
      'pending',
      'stale',
      'rejected',
      'approved',
    ]);
    expect(PREVIEW_POLICY_QUESTIONS.map((item) => item.id)).toEqual(['budget', 'travel']);

    const grounded = buildPreviewPolicyAnswer('单笔预算上限是多少？');
    expect(grounded.answerable).toBe(true);
    expect(grounded.abstained).toBe(false);
    expect(grounded.answer).toContain('4000.00 CNY');
    expect(grounded.citations.map((citation) => citation.id)).toEqual(['policy-v1-budget-cap']);

    const abstained = buildPreviewPolicyAnswer('员工出差住宿报销标准是多少？');
    expect(abstained.answerable).toBe(false);
    expect(abstained.abstained).toBe(true);
    expect(abstained.answer).toBe('');
    expect(abstained.citations).toEqual([]);
    expect(abstained.abstentionReason).toBe('no_relevant_policy');
  });

  it('defines representative eval snapshot rows and metrics', () => {
    expect(PREVIEW_EVAL_SUMMARY.ciPassed).toBe(21);
    expect(PREVIEW_EVAL_SUMMARY.ciTotal).toBe(21);
    expect(PREVIEW_EVAL_SUMMARY.realAcceptancePassed).toBe(2);
    expect(PREVIEW_EVAL_SUMMARY.realAcceptanceTotal).toBe(2);
    expect(PREVIEW_EVAL_SUMMARY.ragAbstentionPassed).toBe(3);
    expect(PREVIEW_EVAL_SUMMARY.ragAbstentionTotal).toBe(3);

    expect(PREVIEW_EVAL_SCENARIOS.length).toBeGreaterThanOrEqual(8);
    const categories = new Set(PREVIEW_EVAL_SCENARIOS.map((row) => row.category));
    expect(categories).toEqual(
      new Set(['happy', 'rag', 'recovery', 'transient', 'safety', 'toctou']),
    );
    expect(
      PREVIEW_EVAL_SCENARIOS.some((row) => row.scenario === 'rag_runtime_policy_citations'),
    ).toBe(true);
    expect(PREVIEW_EVAL_SCENARIOS.every((row) => row.result === 'passed')).toBe(true);

    expect(PREVIEW_EVAL_RAG_ROWS).toHaveLength(13);
    const unanswerable = PREVIEW_EVAL_RAG_ROWS.filter((row) => !row.answerable);
    expect(unanswerable).toHaveLength(3);
    expect(unanswerable.every((row) => row.abstained && row.citationHit === null)).toBe(true);
  });
});
