import { fireEvent, screen, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { ApprovalCard } from '../components/ApprovalCard';
import { mapRunStateToApprovalView } from '../domain/runView';
import {
  makeActiveState,
  makeApprovedSnapshot,
  makeExpiredSnapshot,
  makePendingSnapshot,
  makeRejectedSnapshot,
  makeStaleSnapshot,
} from '../test/fixtures';
import { renderWithProviders } from '../test/utils';
import type { ApprovalView, DemoRole, PolicyCitation } from '../types';

function viewFromSnapshot(
  snapshot: ReturnType<typeof makePendingSnapshot>,
  overrides: Partial<ReturnType<typeof makeActiveState>> = {},
): ApprovalView {
  const view = mapRunStateToApprovalView(makeActiveState(snapshot, overrides));
  if (!view) {
    throw new Error('expected approval view');
  }
  return view;
}

const CITATIONS: PolicyCitation[] = [
  {
    id: 'policy-v1-budget-cap#chunk-0',
    sourceId: 'policy-v1-budget-cap',
    chunkId: 'policy-v1-budget-cap#chunk-0',
    title: '采购预算上限（v1）',
    version: 'v1',
    status: 'active',
    score: 0.942,
    effectiveDate: '2026-01-01',
    excerpt: '单笔订单的商品价格上限为 4000.00 CNY。',
  },
  {
    id: 'policy-v1-approval#chunk-0',
    sourceId: 'policy-v1-approval',
    chunkId: 'policy-v1-approval#chunk-0',
    title: '审批规则（v1）',
    version: 'v1',
    status: 'active',
    score: 0.918,
    effectiveDate: '2026-01-01',
    excerpt: '所有不可逆采购均必须获得主管审批。',
  },
];

function renderCard(
  approval: ApprovalView,
  options: {
    role?: DemoRole;
    auditStatus?: 'loading' | 'valid' | 'invalid' | 'unavailable';
    auditCount?: number;
    actionBusy?: 'approve' | 'reject' | 'reconfirm' | 'resume' | null;
  } = {},
) {
  const onApprove = vi.fn();
  const onReject = vi.fn();
  const onReconfirm = vi.fn();
  const onNewPurchase = vi.fn();
  const onCitationClick = vi.fn();
  const result = renderWithProviders(
    <ApprovalCard
      approval={approval}
      role={options.role ?? 'employee'}
      citations={CITATIONS}
      highlightedCitationId={null}
      auditStatus={options.auditStatus}
      auditCount={options.auditCount}
      actionBusy={options.actionBusy ?? null}
      onApprove={onApprove}
      onReject={onReject}
      onReconfirm={onReconfirm}
      onNewPurchase={onNewPurchase}
      onCitationClick={onCitationClick}
    />,
  );
  return { ...result, onApprove, onReject, onReconfirm, onNewPurchase, onCitationClick };
}

describe('ApprovalCard real states', () => {
  it('pending card shows real fields, redacted PII, side effects, expiry countdown and citations', () => {
    const approval = viewFromSnapshot(makePendingSnapshot());
    renderCard(approval, { role: 'employee' });

    const card = screen.getByTestId('approval-card');
    expect(card).toHaveAttribute('data-status', 'pending');
    expect(card).toHaveTextContent('需要主管审批');
    expect(card).toHaveTextContent('提交采购订单');
    expect(card).toHaveTextContent('待审批');
    expect(card).toHaveTextContent('Aurora A1 5G 智能手机');
    expect(card).toHaveTextContent('NS-A1');
    expect(card).toHaveTextContent('数量 1');
    expect(card).toHaveTextContent('NorthShop');
    expect(card).toHaveTextContent('¥3299.00');
    expect(card).toHaveTextContent('quote_version 1');
    expect(card).toHaveTextContent('收货信息（已脱敏）');
    expect(card).toHaveTextContent('张*');
    expect(card).toHaveTextContent('138****1234');
    expect(card).toHaveTextContent('sha256:abcdef1234567890');
    expect(card).toHaveTextContent('发票信息（已脱敏）');
    expect(card).toHaveTextContent('不可逆写入');
    expect(card).toHaveTextContent('幂等提交');
    expect(card).toHaveTextContent('需主管审批');
    expect(card).toHaveTextContent('awaiting_payment');
    expect(card).toHaveTextContent('ProcurePilot 不执行支付');
    expect(card).toHaveTextContent(/剩余 \d{2}:\d{2}/);
    expect(card).toHaveTextContent('employee');
    expect(card).not.toHaveTextContent('13800001234');
    expect(card).not.toHaveTextContent('张三');
    expect(within(card).getByTestId('policy-chip-policy-v1-approval#chunk-0')).toHaveTextContent(
      '审批规则 · v1',
    );
    expect(within(card).getByTestId('approve-button')).toBeDisabled();
    expect(within(card).getByTestId('reject-button')).toBeDisabled();
    expect(within(card).getByText('切换为“主管”后审批')).toBeInTheDocument();
    expect(
      within(card)
        .getAllByRole('button')
        .some((button) => /支付|付款/.test(button.textContent ?? '')),
    ).toBe(false);
  });

  it('binds approval/reject buttons to manager and read-only finance roles', () => {
    const approval = viewFromSnapshot(makePendingSnapshot());
    const { rerender, onApprove, onReject } = renderCard(approval, { role: 'manager' });
    let card = screen.getByTestId('approval-card');
    expect(within(card).getByTestId('approve-button')).not.toBeDisabled();
    expect(within(card).getByTestId('reject-button')).not.toBeDisabled();
    fireEvent.click(within(card).getByTestId('approve-button'));
    expect(onApprove).toHaveBeenCalledTimes(1);

    rerender(
      <ApprovalCard
        approval={approval}
        role="finance"
        citations={CITATIONS}
        onApprove={onApprove}
        onReject={onReject}
        onReconfirm={() => undefined}
      />,
    );
    card = screen.getByTestId('approval-card');
    expect(within(card).getByTestId('approve-button')).toBeDisabled();
    expect(within(card).getByTestId('reject-button')).toBeDisabled();
    expect(within(card).getByText('审批由主管完成（财务只读）')).toBeInTheDocument();
  });

  it('shows the expired countdown label when expires_at has passed and expired backend state', () => {
    const snapshot = makePendingSnapshot();
    const past = Math.floor(Date.now() / 1000) - 5;
    const expiredPending = viewFromSnapshot({
      ...snapshot,
      approval_card: { ...snapshot.approval_card!, expires_at: past, status: 'pending', decision: 'pending' },
      approval: { ...snapshot.approval!, expires_at: past },
    });
    renderCard(expiredPending, { role: 'employee' });
    expect(screen.getByTestId('approval-card')).toHaveTextContent('已过期，默认拒绝');
    expect(screen.getByTestId('approval-card')).toHaveTextContent('已过期');
  });

  it('stale card requires reconfirmation, shows quote version hint, and binds role', () => {
    const snapshot = makeStaleSnapshot();
    const approval = viewFromSnapshot(snapshot, {
      staleInfo: { currentQuoteVersion: 2, currentExpectedTotal: '3599.00' },
    });
    const { onReconfirm, rerender } = renderCard(approval, { role: 'employee' });
    let card = screen.getByTestId('approval-card');
    expect(card).toHaveAttribute('data-status', 'stale');
    expect(card).toHaveTextContent('报价已变更，需要重新确认');
    expect(card).toHaveTextContent('quote_version 1 → 2');
    expect(card).toHaveTextContent('重新确认报价');
    expect(card).toHaveTextContent('¥3299.00');
    expect(card).toHaveTextContent('3599.00');
    expect(card).toHaveTextContent('旧审批已失效');
    expect(within(card).getByTestId('reconfirm-button')).not.toBeDisabled();
    expect(screen.queryByTestId('approve-button')).not.toBeInTheDocument();
    expect(screen.queryByTestId('reject-button')).not.toBeInTheDocument();
    fireEvent.click(within(card).getByTestId('reconfirm-button'));
    expect(onReconfirm).toHaveBeenCalledTimes(1);

    rerender(
      <ApprovalCard
        approval={approval}
        role="manager"
        citations={CITATIONS}
        onApprove={() => undefined}
        onReject={() => undefined}
        onReconfirm={onReconfirm}
      />,
    );
    card = screen.getByTestId('approval-card');
    expect(within(card).getByTestId('reconfirm-button')).toBeDisabled();
    expect(within(card).getByText('仅“员工”可重新确认报价')).toBeInTheDocument();
  });

  it('rejected card states no order, shows reason and explicit manual restart', () => {
    const approval = viewFromSnapshot(makeRejectedSnapshot());
    const { onNewPurchase } = renderCard(approval, { role: 'employee' });
    const card = screen.getByTestId('approval-card');
    expect(card).toHaveAttribute('data-status', 'rejected');
    expect(card).toHaveTextContent('已拒绝，未创建订单');
    expect(card).toHaveTextContent('当前需求暂缓，暂不采购。');
    expect(card).toHaveTextContent('不会自动重跑');
    expect(card).toHaveTextContent('请显式点击“新建采购”重新发起');
    expect(card).toHaveTextContent('¥3299.00');
    expect(card).toHaveTextContent('quote_version 1');
    expect(within(card).getByTestId('new-purchase-from-result')).toHaveTextContent('新建采购');
    expect(within(card).queryByTestId('approve-button')).not.toBeInTheDocument();
    fireEvent.click(within(card).getByTestId('new-purchase-from-result'));
    expect(onNewPurchase).toHaveBeenCalledTimes(1);
  });

  it('expired card defaults to rejection and creates no order', () => {
    const approval = viewFromSnapshot(makeExpiredSnapshot());
    renderCard(approval, { role: 'employee' });
    const card = screen.getByTestId('approval-card');
    expect(card).toHaveAttribute('data-status', 'expired');
    expect(card).toHaveTextContent('审批已过期，默认拒绝');
    expect(card).toHaveTextContent('未创建订单');
    expect(card).toHaveTextContent('approval_expired');
    expect(card).toHaveTextContent('¥3299.00');
    expect(card).toHaveTextContent('quote_version 1');
    expect(within(card).queryByTestId('approve-button')).not.toBeInTheDocument();
    expect(within(card).getByTestId('new-purchase-from-result')).toBeInTheDocument();
  });

  it('approved result card uses real order/audit status and never renders a payment button', () => {
    const approval = viewFromSnapshot(makeApprovedSnapshot());
    const { rerender } = renderWithProviders(
      <ApprovalCard
        approval={approval}
        role="employee"
        citations={CITATIONS}
        auditStatus="valid"
        auditCount={12}
        onApprove={() => undefined}
        onReject={() => undefined}
        onReconfirm={() => undefined}
      />,
    );
    let card = screen.getByTestId('result-card');
    expect(card).toHaveAttribute('data-status', 'approved');
    expect(card).toHaveTextContent('订单已创建 · 等待人工付款');
    expect(card).toHaveTextContent('order_test_1');
    expect(card).toHaveTextContent('¥3299.00');
    expect(card).toHaveTextContent('quote_version 1');
    expect(card).toHaveTextContent('审计校验通过');
    expect(card).toHaveTextContent('审计链共 12 条记录');
    expect(card).toHaveTextContent('ProcurePilot 不执行支付');
    expect(card).toHaveTextContent('awaiting_payment');
    expect(card).toHaveTextContent('manager');
    expect(card).toHaveTextContent('employee');
    expect(within(card).queryByTestId('approve-button')).not.toBeInTheDocument();
    expect(within(card).queryByTestId('reject-button')).not.toBeInTheDocument();
    expect(
      within(card)
        .queryAllByRole('button')
        .some((button) => /支付|付款/.test(button.textContent ?? '')),
    ).toBe(false);

    rerender(
      <ApprovalCard
        approval={approval}
        role="employee"
        citations={CITATIONS}
        auditStatus="loading"
        onApprove={() => undefined}
        onReject={() => undefined}
        onReconfirm={() => undefined}
      />,
    );
    card = screen.getByTestId('result-card');
    expect(card).toHaveTextContent('审计待校验');
    expect(card).not.toHaveTextContent('审计校验通过');
    expect(screen.getByTestId('audit-result-line')).toHaveAttribute('data-audit-valid', 'false');

    rerender(
      <ApprovalCard
        approval={approval}
        role="employee"
        citations={CITATIONS}
        auditStatus="invalid"
        onApprove={() => undefined}
        onReject={() => undefined}
        onReconfirm={() => undefined}
      />,
    );
    expect(screen.getByTestId('result-card')).toHaveTextContent('审计校验未通过');
    expect(screen.getByTestId('result-card')).not.toHaveTextContent('审计校验通过');
  });

  it('disables action buttons while an action is busy', () => {
    const approval = viewFromSnapshot(makePendingSnapshot());
    renderWithProviders(
      <ApprovalCard
        approval={approval}
        role="manager"
        citations={CITATIONS}
        actionBusy="approve"
        onApprove={() => undefined}
        onReject={() => undefined}
        onReconfirm={() => undefined}
      />,
    );
    expect(screen.getByTestId('approve-button')).toBeDisabled();
    expect(screen.getByTestId('reject-button')).toBeDisabled();
    expect(screen.getByTestId('approve-button')).toHaveTextContent('正在批准…');
  });
});
