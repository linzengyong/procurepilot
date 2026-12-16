import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it } from 'vitest';
import App from '../App';
import { DEFAULT_SAMPLE_TASK } from '../domain/sampleTasks';
import { makeRunListItem } from '../test/fixtures';
import { MockApi } from '../test/mockApi';
import { renderWithProviders } from '../test/utils';

describe('AppShell with real API status', () => {
  let api: MockApi;

  beforeEach(() => {
    api = new MockApi();
    api.install();
  });

  it('renders brand, policy badge, role/view switches, honest status badges and real recent runs', async () => {
    api.runsList = {
      status: 200,
      body: {
        items: [
          makeRunListItem({ run_id: 'run_one', task: '采购手机一号', task_state: 'awaiting_approval' }),
          makeRunListItem({ run_id: 'run_two', task: '采购手机二号', task_state: 'awaiting_payment' }),
        ],
        count: 2,
      },
    };
    renderWithProviders(<App />);

    expect(screen.getByTestId('topbar')).toHaveTextContent('ProcurePilot');
    expect(screen.getByTestId('topbar')).toHaveTextContent('受控采购 Agent');
    expect(screen.getByTestId('policy-version-badge')).toHaveTextContent('政策 v1');
    expect(screen.queryByTestId('preview-badge')).not.toBeInTheDocument();
    expect(screen.queryByTestId('preview-banner')).not.toBeInTheDocument();
    expect(screen.queryByTestId('preview-state-bar')).not.toBeInTheDocument();
    expect(screen.getByTestId('topbar')).not.toHaveTextContent('界面预览');
    expect(screen.getByTestId('topbar')).not.toHaveTextContent('未连接后端');

    const roleSwitch = screen.getByTestId('role-switch');
    expect(within(roleSwitch).getByText('员工')).toBeInTheDocument();
    expect(within(roleSwitch).getByText('主管')).toBeInTheDocument();
    expect(within(roleSwitch).getByText('财务')).toBeInTheDocument();

    const viewSwitch = screen.getByTestId('view-switch');
    expect(within(viewSwitch).getByText('工作台')).toBeInTheDocument();
    expect(within(viewSwitch).getByText('评测')).toBeInTheDocument();

    const healthBadge = screen.getByTestId('backend-status-badge');
    const auditBadge = screen.getByTestId('audit-status-badge');
    await waitFor(() => expect(healthBadge).toHaveTextContent('后端已连接'));
    await waitFor(() => expect(auditBadge).toHaveTextContent('审计链有效'));

    const sidebar = screen.getByTestId('left-sidebar');
    expect(sidebar).toBeInTheDocument();
    expect(screen.getByTestId('new-purchase')).toHaveTextContent('新建采购');
    expect(screen.getByText('示例任务')).toBeInTheDocument();
    expect(await screen.findByText('最近运行')).toBeInTheDocument();
    expect(await screen.findByTestId('recent-run-run_one')).toHaveTextContent('采购手机一号');
    expect(screen.getByTestId('recent-run-run_two')).toHaveTextContent('采购手机二号');

    expect(screen.getByTestId('right-tab-graph')).toHaveAttribute('aria-selected', 'true');
    expect(screen.getByTestId('right-tab-policy')).toBeInTheDocument();

    const empty = screen.getByTestId('empty-state');
    expect(empty).toHaveTextContent('受控的企业采购 Agent');
    expect(empty).toHaveTextContent('在政策约束下比价、校验、申请审批并创建待付款订单');
    expect(within(empty).getByTestId('use-example-task')).toHaveTextContent('使用示例任务');
    expect(empty).not.toHaveTextContent('查看预览流程');
    expect(empty).toHaveTextContent('将提示词填入输入框');
    expect(screen.getByPlaceholderText(/描述采购需求/)).toHaveValue(DEFAULT_SAMPLE_TASK);
    expect(screen.queryByTestId('local-notice')).not.toBeInTheDocument();
  });

  it('fills the composer from sample tasks and supports sidebar collapse and new purchase reset', async () => {
    renderWithProviders(<App />);
    await screen.findByTestId('empty-state');
    const textarea = screen.getByPlaceholderText(/描述采购需求/);
    fireEvent.click(screen.getByTestId('sample-task-reconfirm'));
    expect((textarea as HTMLTextAreaElement).value).toContain('重新确认');
    expect(api.callsTo('POST', '/api/agent/runs/async')).toHaveLength(0);

    fireEvent.click(screen.getByTestId('sample-task-budget'));
    expect(textarea).toHaveValue(DEFAULT_SAMPLE_TASK);

    const sidebar = screen.getByTestId('left-sidebar');
    expect(sidebar).toHaveAttribute('data-collapsed', 'false');
    fireEvent.click(screen.getByTestId('sidebar-toggle'));
    expect(sidebar).toHaveAttribute('data-collapsed', 'true');
    expect(screen.getByTestId('sidebar-toggle')).toHaveAttribute('aria-label', '展开左栏');

    fireEvent.click(screen.getByTestId('new-purchase'));
    expect(screen.getByTestId('empty-state')).toBeInTheDocument();
    expect(screen.getByPlaceholderText(/描述采购需求/)).toHaveValue(DEFAULT_SAMPLE_TASK);
  });

  it('renders fixed graph nodes in the right panel', async () => {
    renderWithProviders(<App />);
    await screen.findByTestId('empty-state');
    expect(screen.getByTestId('graph-node-observe')).toHaveTextContent('Observe');
    expect(screen.getByTestId('graph-node-plan')).toHaveTextContent('Plan');
    expect(screen.getByTestId('graph-node-validate')).toHaveTextContent('Validate');
    expect(screen.getByTestId('graph-node-act')).toHaveTextContent('Act');
    expect(screen.getByTestId('graph-node-verify')).toHaveTextContent('Verify');
    expect(screen.getByTestId('graph-node-finish')).toHaveTextContent('Finish');
    expect(screen.getByTestId('graph-node-approval_gate')).toHaveTextContent('Approval Gate');
    expect(screen.getByTestId('graph-node-recover')).toHaveTextContent('Recover');
    expect(screen.getByTestId('graph-empty-hint')).toHaveTextContent('固定 LangGraph 流程');
    expect(screen.getByTestId('run-graph')).not.toHaveTextContent(/拖拽|连线/);
  });
});
