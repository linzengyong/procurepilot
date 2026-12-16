import { fireEvent, screen, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import App from '../App';
import { forbidNetwork, renderWithProviders } from '../test/utils';

function selectRole(label: '员工' | '主管' | '财务') {
  const roleSwitch = screen.getByTestId('role-switch');
  fireEvent.click(within(roleSwitch).getByText(label));
}

function clickSend() {
  const composer = screen.getByTestId('composer');
  const button = composer.querySelector('.ant-sender-actions-btn');
  if (!button) {
    throw new Error('sender action button not found');
  }
  fireEvent.click(button);
}

describe('role semantics and local approval interactions', () => {
  it('defaults to employee: approval buttons are disabled with a clear hint', () => {
    renderWithProviders(<App />);
    fireEvent.click(screen.getByTestId('use-example-task'));

    const approve = screen.getByTestId('approve-button');
    const reject = screen.getByTestId('reject-button');
    expect(approve).toBeDisabled();
    expect(reject).toBeDisabled();
    expect(screen.getByText('切换为“主管”后审批')).toBeInTheDocument();

    const textarea = screen.getByPlaceholderText(/描述采购需求/);
    expect(textarea).not.toBeDisabled();
    expect(screen.queryByTestId('composer-role-hint')).not.toBeInTheDocument();
  });

  it('lets manager approve locally with no network and a non-payment result card', () => {
    const fetchSpy = forbidNetwork();
    renderWithProviders(<App />);
    fireEvent.click(screen.getByTestId('use-example-task'));
    selectRole('主管');

    const approve = screen.getByTestId('approve-button');
    const reject = screen.getByTestId('reject-button');
    expect(approve).not.toBeDisabled();
    expect(reject).not.toBeDisabled();
    expect(screen.queryByText('切换为“主管”后审批')).not.toBeInTheDocument();

    fireEvent.click(approve);

    const resultCard = screen.getByTestId('result-card');
    expect(resultCard).toHaveAttribute('data-status', 'approved');
    expect(resultCard).toHaveTextContent('订单已创建 · 等待人工付款');
    expect(resultCard).toHaveTextContent('ORD-20261216-0001');
    expect(resultCard).toHaveTextContent('¥3,299.00');
    expect(resultCard).toHaveTextContent('审计校验通过');
    expect(resultCard).toHaveTextContent('ProcurePilot 不执行支付');
    expect(resultCard).toHaveTextContent('awaiting_payment');
    expect(screen.getByTestId('local-notice')).toHaveTextContent('已批准（本地预览）');

    const buttons = screen.getAllByRole('button');
    expect(
      buttons.some((button) => /支付|付款/.test(button.textContent ?? '')),
    ).toBe(false);
    expect(screen.queryByTestId('approve-button')).not.toBeInTheDocument();
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it('lets manager reject with optional reason, does not auto-rerun, and keeps local state only', () => {
    const fetchSpy = forbidNetwork();
    renderWithProviders(<App />);
    fireEvent.click(screen.getByTestId('use-example-task'));
    selectRole('主管');

    fireEvent.click(screen.getByTestId('reject-button'));
    expect(screen.getByTestId('reject-form')).toBeInTheDocument();
    const reasonInput = screen.getByLabelText('拒绝理由（可选）');
    fireEvent.change(reasonInput, { target: { value: '当前需求暂缓，暂不采购。' } });

    fireEvent.click(screen.getByTestId('cancel-reject'));
    expect(screen.queryByTestId('reject-form')).not.toBeInTheDocument();
    expect(screen.getByTestId('approval-card')).toHaveAttribute('data-status', 'pending');

    fireEvent.click(screen.getByTestId('reject-button'));
    fireEvent.change(screen.getByLabelText('拒绝理由（可选）'), {
      target: { value: '当前需求暂缓，暂不采购。' },
    });
    fireEvent.click(screen.getByTestId('confirm-reject'));

    const card = screen.getByTestId('approval-card');
    expect(card).toHaveAttribute('data-status', 'rejected');
    expect(card).toHaveTextContent('已拒绝，未创建订单');
    expect(card).toHaveTextContent('当前需求暂缓，暂不采购。');
    expect(card).toHaveTextContent('不会自动重跑');
    expect(card).toHaveTextContent('新建采购');
    expect(card).not.toHaveTextContent('等待主管审批');
    expect(screen.getByTestId('local-notice')).toHaveTextContent('已拒绝（本地预览）');
    expect(screen.queryByTestId('approve-button')).not.toBeInTheDocument();
    expect(screen.queryByTestId('reject-button')).not.toBeInTheDocument();
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it('allows rejecting without a reason', () => {
    renderWithProviders(<App />);
    fireEvent.click(screen.getByTestId('use-example-task'));
    selectRole('主管');
    fireEvent.click(screen.getByTestId('reject-button'));
    fireEvent.click(screen.getByTestId('confirm-reject'));
    expect(screen.getByTestId('approval-card')).toHaveAttribute('data-status', 'rejected');
    expect(screen.getByTestId('approval-card')).toHaveTextContent('未填写拒绝理由');
  });

  it('finance role is read-only for approvals and composer', () => {
    renderWithProviders(<App />);
    fireEvent.click(screen.getByTestId('use-example-task'));
    selectRole('财务');

    expect(screen.getByTestId('approve-button')).toBeDisabled();
    expect(screen.getByTestId('reject-button')).toBeDisabled();
    expect(screen.getByText('审批由主管完成（财务只读）')).toBeInTheDocument();

    const textarea = screen.getByPlaceholderText(/描述采购需求/);
    expect(textarea).toBeDisabled();
    expect(screen.getByTestId('composer-role-hint')).toHaveTextContent(
      '当前角色为“财务”，切换为“员工”后发起采购',
    );
  });

  it('employee can reconfirm a stale quote; manager and finance cannot', () => {
    const fetchSpy = forbidNetwork();
    renderWithProviders(<App />);
    fireEvent.click(screen.getByTestId('sample-task-stale'));

    expect(screen.getByTestId('reconfirm-button')).not.toBeDisabled();
    expect(screen.queryByTestId('approve-button')).not.toBeInTheDocument();
    expect(screen.queryByTestId('reject-button')).not.toBeInTheDocument();

    selectRole('主管');
    expect(screen.getByTestId('reconfirm-button')).toBeDisabled();
    expect(screen.getByText('仅“员工”可重新确认报价')).toBeInTheDocument();

    selectRole('财务');
    expect(screen.getByTestId('reconfirm-button')).toBeDisabled();
    expect(screen.getByText('仅“员工”可重新确认报价')).toBeInTheDocument();

    selectRole('员工');
    expect(screen.getByTestId('reconfirm-button')).not.toBeDisabled();
    expect(screen.queryByText('仅“员工”可重新确认报价')).not.toBeInTheDocument();

    fireEvent.click(screen.getByTestId('reconfirm-button'));
    const card = screen.getByTestId('approval-card');
    expect(card).toHaveAttribute('data-status', 'pending');
    expect(card).toHaveTextContent('quote_version 2');
    expect(screen.getByTestId('local-notice')).toHaveTextContent('已重新确认报价（本地预览）');
    expect(screen.getByTestId('approve-button')).toBeDisabled();
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it('disables composer for non-employees and loads pending preview for employees', () => {
    const fetchSpy = forbidNetwork();
    renderWithProviders(<App />);

    selectRole('主管');
    const textarea = screen.getByPlaceholderText(/描述采购需求/);
    expect(textarea).toBeDisabled();
    expect(screen.getByTestId('composer-role-hint')).toHaveTextContent(
      '当前角色为“主管”，切换为“员工”后发起采购',
    );
    clickSend();
    expect(screen.queryByTestId('task-flow')).not.toBeInTheDocument();

    selectRole('员工');
    expect(screen.getByPlaceholderText(/描述采购需求/)).not.toBeDisabled();
    expect(screen.queryByTestId('composer-role-hint')).not.toBeInTheDocument();

    fireEvent.change(screen.getByPlaceholderText(/描述采购需求/), {
      target: { value: '为新同事采购两台手机' },
    });
    clickSend();

    expect(screen.getByTestId('task-flow')).toBeInTheDocument();
    expect(screen.getByTestId('user-request')).toHaveTextContent('为新同事采购两台手机');
    expect(screen.getByTestId('approval-card')).toHaveAttribute('data-status', 'pending');
    expect(fetchSpy).not.toHaveBeenCalled();
  });
});
