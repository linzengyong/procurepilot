import { fireEvent, screen, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import App from '../App';
import { renderWithProviders } from '../test/utils';

function openScenario(state: 'pending' | 'stale' | 'rejected' | 'expired' | 'approved') {
  fireEvent.click(screen.getByTestId('use-example-task'));
  if (state !== 'pending') {
    fireEvent.click(screen.getByTestId(`preview-state-${state}`));
  }
}

describe('ApprovalCard states', () => {
  it('pending card shows all key fields, side effects, expiry and citation', () => {
    renderWithProviders(<App />);
    openScenario('pending');

    const card = screen.getByTestId('approval-card');
    expect(card).toHaveAttribute('data-status', 'pending');
    expect(card).toHaveTextContent('需要主管审批');
    expect(card).toHaveTextContent('提交采购订单');
    expect(card).toHaveTextContent('待审批');
    expect(card).toHaveTextContent('Aurora A1 5G 智能手机');
    expect(card).toHaveTextContent('NS-A1');
    expect(card).toHaveTextContent('数量 1');
    expect(card).toHaveTextContent('NorthShop');
    expect(card).toHaveTextContent('¥3,299.00');
    expect(card).toHaveTextContent('quote_version 1');
    expect(card).toHaveTextContent('收货信息（已脱敏）');
    expect(card).toHaveTextContent('张*');
    expect(card).toHaveTextContent('138****5620');
    expect(card).toHaveTextContent('sha256:4f2a9c1b7e8d3a06');
    expect(card).toHaveTextContent('发票信息（已脱敏）');
    expect(card).toHaveTextContent('不可逆写入');
    expect(card).toHaveTextContent('幂等提交');
    expect(card).toHaveTextContent('需主管审批');
    expect(card).toHaveTextContent('awaiting_payment');
    expect(card).toHaveTextContent('ProcurePilot 不执行支付');
    expect(card).toHaveTextContent('2026-12-16 14:32');
    expect(card).toHaveTextContent('剩余 04:58');
    expect(card).toHaveTextContent('demo:employee');
    expect(within(card).getByTestId('policy-chip-policy-v1-approval')).toHaveTextContent(
      '审批规则 · v1',
    );
    expect(within(card).getByTestId('approve-button')).toBeDisabled();
    expect(within(card).getByTestId('reject-button')).toBeDisabled();
    expect(
      within(card)
        .getAllByRole('button')
        .some((button) => /支付|付款/.test(button.textContent ?? '')),
    ).toBe(false);
  });

  it('stale card requires reconfirmation and shows quote version change', () => {
    renderWithProviders(<App />);
    openScenario('stale');

    const card = screen.getByTestId('approval-card');
    expect(card).toHaveAttribute('data-status', 'stale');
    expect(card).toHaveTextContent('报价已变更，需要重新确认');
    expect(card).toHaveTextContent('quote_version 1 → 2');
    expect(card).toHaveTextContent('重新确认报价');
    expect(card).toHaveTextContent('¥3,299.00');
    expect(card).toHaveTextContent('旧审批已失效');
    expect(within(card).getByTestId('reconfirm-button')).not.toBeDisabled();
    expect(screen.queryByTestId('approve-button')).not.toBeInTheDocument();
    expect(screen.queryByTestId('reject-button')).not.toBeInTheDocument();
  });

  it('rejected card states no order, shows reason and explicit manual restart', () => {
    renderWithProviders(<App />);
    openScenario('rejected');

    const card = screen.getByTestId('approval-card');
    expect(card).toHaveAttribute('data-status', 'rejected');
    expect(card).toHaveTextContent('已拒绝，未创建订单');
    expect(card).toHaveTextContent('当前批次需求暂缓，暂不采购。');
    expect(card).toHaveTextContent('不会自动重跑');
    expect(card).toHaveTextContent('请显式点击“新建采购”重新发起');
    expect(card).toHaveTextContent('¥3,299.00');
    expect(card).toHaveTextContent('quote_version 1');
    expect(within(card).getByTestId('new-purchase-from-result')).toHaveTextContent('新建采购');
    expect(within(card).queryByTestId('approve-button')).not.toBeInTheDocument();

    fireEvent.click(within(card).getByTestId('new-purchase-from-result'));
    expect(screen.getByTestId('empty-state')).toBeInTheDocument();
  });

  it('expired card defaults to rejection and creates no order', () => {
    renderWithProviders(<App />);
    openScenario('expired');

    const card = screen.getByTestId('approval-card');
    expect(card).toHaveAttribute('data-status', 'expired');
    expect(card).toHaveTextContent('审批已过期，默认拒绝');
    expect(card).toHaveTextContent('未创建订单');
    expect(card).toHaveTextContent('approval_expired');
    expect(card).toHaveTextContent('2026-12-16 12:05');
    expect(card).toHaveTextContent('¥3,299.00');
    expect(card).toHaveTextContent('quote_version 1');
    expect(within(card).queryByTestId('approve-button')).not.toBeInTheDocument();
  });

  it('approved result card highlights awaiting payment and never renders a payment button', () => {
    renderWithProviders(<App />);
    openScenario('approved');

    const card = screen.getByTestId('result-card');
    expect(card).toHaveAttribute('data-status', 'approved');
    expect(card).toHaveTextContent('订单已创建 · 等待人工付款');
    expect(card).toHaveTextContent('ORD-20261216-0001');
    expect(card).toHaveTextContent('¥3,299.00');
    expect(card).toHaveTextContent('quote_version 1');
    expect(card).toHaveTextContent('审计校验通过');
    expect(card).toHaveTextContent('ProcurePilot 不执行支付');
    expect(card).toHaveTextContent('awaiting_payment');
    expect(card).toHaveTextContent('demo:manager');
    expect(within(card).queryByTestId('approve-button')).not.toBeInTheDocument();
    expect(within(card).queryByTestId('reject-button')).not.toBeInTheDocument();
    expect(
      within(card)
        .queryAllByRole('button')
        .some((button) => /支付|付款/.test(button.textContent ?? '')),
    ).toBe(false);
  });
});
