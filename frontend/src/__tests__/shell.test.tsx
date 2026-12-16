import { fireEvent, screen, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import App from '../App';
import { PREVIEW_DEFAULT_TASK } from '../preview';
import { forbidNetwork, renderWithProviders } from '../test/utils';

describe('AppShell', () => {
  it('renders brand, policy badge, role switch, view switch, honest preview labels and empty state', () => {
    renderWithProviders(<App />);

    expect(screen.getByTestId('topbar')).toHaveTextContent('ProcurePilot');
    expect(screen.getByTestId('topbar')).toHaveTextContent('受控采购 Agent');
    expect(screen.getByTestId('policy-version-badge')).toHaveTextContent('政策 v1');
    expect(screen.getByTestId('preview-badge')).toHaveTextContent('界面预览');

    const roleSwitch = screen.getByTestId('role-switch');
    expect(within(roleSwitch).getByText('员工')).toBeInTheDocument();
    expect(within(roleSwitch).getByText('主管')).toBeInTheDocument();
    expect(within(roleSwitch).getByText('财务')).toBeInTheDocument();

    const viewSwitch = screen.getByTestId('view-switch');
    expect(within(viewSwitch).getByText('工作台')).toBeInTheDocument();
    expect(within(viewSwitch).getByText('评测')).toBeInTheDocument();

    expect(screen.getByTestId('preview-banner')).toHaveTextContent(
      '界面预览 · 样式骨架，未连接后端',
    );
    expect(screen.getByTestId('left-sidebar')).toBeInTheDocument();
    expect(screen.getByTestId('new-purchase')).toHaveTextContent('新建采购');
    expect(screen.getByText('示例任务')).toBeInTheDocument();
    expect(screen.getByText('最近运行')).toBeInTheDocument();
    expect(screen.getAllByTestId(/^recent-run-/)).toHaveLength(4);

    expect(screen.getByTestId('right-tab-graph')).toHaveAttribute('aria-selected', 'true');
    expect(screen.getByTestId('right-tab-policy')).toBeInTheDocument();

    const empty = screen.getByTestId('empty-state');
    expect(empty).toHaveTextContent('受控的企业采购 Agent');
    expect(empty).toHaveTextContent('在政策约束下比价、校验、申请审批并创建待付款订单');
    expect(within(empty).getByTestId('use-example-task')).toHaveTextContent('使用示例任务');

    const textarea = screen.getByPlaceholderText(/描述采购需求/);
    expect(textarea).toHaveValue(PREVIEW_DEFAULT_TASK);
  });

  it('loads sample tasks and recent runs, and new purchase returns to the empty state', () => {
    renderWithProviders(<App />);

    fireEvent.click(screen.getByTestId('sample-task-stale'));
    expect(screen.getByTestId('task-flow')).toBeInTheDocument();
    expect(screen.getByText('报价已变更，需要重新确认')).toBeInTheDocument();
    expect(screen.getByTestId('recent-run-stale')).toHaveAttribute('aria-current', 'true');

    fireEvent.click(screen.getByTestId('recent-run-approved'));
    expect(screen.getByTestId('result-card')).toHaveTextContent('订单已创建 · 等待人工付款');

    fireEvent.click(screen.getByTestId('sample-task-pending'));
    expect(screen.getByTestId('approval-card')).toHaveAttribute('data-status', 'pending');

    fireEvent.click(screen.getByTestId('new-purchase'));
    expect(screen.getByTestId('empty-state')).toBeInTheDocument();
    expect(screen.queryByTestId('task-flow')).not.toBeInTheDocument();
    expect(screen.getByPlaceholderText(/描述采购需求/)).toHaveValue(PREVIEW_DEFAULT_TASK);
  });

  it('renders default empty state fixed graph nodes and sidebar collapse', () => {
    renderWithProviders(<App />);

    expect(screen.getByTestId('graph-node-observe')).toHaveTextContent('Observe');
    expect(screen.getByTestId('graph-node-plan')).toHaveTextContent('Plan');
    expect(screen.getByTestId('graph-node-validate')).toHaveTextContent('Validate');
    expect(screen.getByTestId('graph-node-act')).toHaveTextContent('Act');
    expect(screen.getByTestId('graph-node-verify')).toHaveTextContent('Verify');
    expect(screen.getByTestId('graph-node-finish')).toHaveTextContent('Finish');
    expect(screen.getByTestId('graph-node-approval_gate')).toHaveTextContent('Approval Gate');
    expect(screen.getByTestId('graph-node-recover')).toHaveTextContent('Recover');
    expect(screen.getByTestId('graph-empty-hint')).toHaveTextContent('固定 LangGraph 流程');

    const sidebar = screen.getByTestId('left-sidebar');
    expect(sidebar).toHaveAttribute('data-collapsed', 'false');
    fireEvent.click(screen.getByTestId('sidebar-toggle'));
    expect(sidebar).toHaveAttribute('data-collapsed', 'true');
    expect(screen.getByTestId('sidebar-toggle')).toHaveAttribute('aria-label', '展开左栏');
  });

  it('uses local preview state with zero network requests', () => {
    const fetchSpy = forbidNetwork();
    renderWithProviders(<App />);

    fireEvent.click(screen.getByTestId('use-example-task'));
    fireEvent.click(screen.getByTestId('preview-state-stale'));
    fireEvent.click(screen.getByTestId('preview-state-expired'));
    fireEvent.click(screen.getByTestId('preview-state-approved'));
    fireEvent.click(screen.getByTestId('right-tab-policy'));
    fireEvent.click(screen.getByTestId('ask-question-budget'));
    expect(fetchSpy).not.toHaveBeenCalled();
  });
});
