import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it } from 'vitest';
import App from '../App';
import { DEFAULT_SAMPLE_TASK } from '../domain/sampleTasks';
import {
  makePendingSnapshot,
  makePendingSteps,
  makeStaleSnapshot,
  stableStream,
} from '../test/fixtures';
import { MockApi, waitFor as waitForCondition } from '../test/mockApi';
import { renderWithProviders } from '../test/utils';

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

describe('role semantics with real API state', () => {
  let api: MockApi;

  beforeEach(() => {
    api = new MockApi();
    api.install();
  });

  it('binds stale reconfirm to employee, disables manager/finance with hints, and never fakes success', async () => {
    const runId = 'run_role_stale';
    const stale = makeStaleSnapshot({ run_id: runId });
    api.queueStream(runId, stableStream(stale, makePendingSteps()));
    window.history.replaceState({}, '', `/?run=${runId}`);
    renderWithProviders(<App />);
    await screen.findByTestId('approval-card');

    expect(screen.getByTestId('reconfirm-button')).not.toBeDisabled();
    selectRole('主管');
    expect(screen.getByTestId('reconfirm-button')).toBeDisabled();
    expect(screen.getByText('仅“员工”可重新确认报价')).toBeInTheDocument();
    selectRole('财务');
    expect(screen.getByTestId('reconfirm-button')).toBeDisabled();
    expect(screen.getByText('仅“员工”可重新确认报价')).toBeInTheDocument();
    expect(api.callsTo('POST', `/api/runs/${runId}/reconfirm`)).toHaveLength(0);

    selectRole('员工');
    expect(screen.getByTestId('reconfirm-button')).not.toBeDisabled();
    expect(screen.queryByText('仅“员工”可重新确认报价')).not.toBeInTheDocument();
  });

  it('disables composer for non-employees and creates a real run with the typed task for employees', async () => {
    const runId = 'run_typed';
    const pending = makePendingSnapshot({
      run_id: runId,
      run: { ...makePendingSnapshot().run, run_id: runId, task: '为新同事采购两台手机' },
    });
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
    api.queueStream(runId, stableStream(pending, makePendingSteps()));
    renderWithProviders(<App />);
    await screen.findByTestId('empty-state');

    selectRole('主管');
    const textarea = screen.getByPlaceholderText(/描述采购需求/);
    expect(textarea).toBeDisabled();
    expect(screen.getByTestId('composer-role-hint')).toHaveTextContent(
      '当前角色为“主管”，切换为“员工”后发起采购',
    );
    clickSend();
    expect(screen.queryByTestId('task-flow')).not.toBeInTheDocument();
    expect(api.callsTo('POST', '/api/agent/runs/async')).toHaveLength(0);

    selectRole('员工');
    expect(screen.getByPlaceholderText(/描述采购需求/)).not.toBeDisabled();
    expect(screen.queryByTestId('composer-role-hint')).not.toBeInTheDocument();
    fireEvent.change(screen.getByPlaceholderText(/描述采购需求/), {
      target: { value: '为新同事采购两台手机' },
    });
    clickSend();

    const flow = await screen.findByTestId('task-flow');
    await waitFor(() => expect(flow).toHaveTextContent('为新同事采购两台手机'));
    expect(api.callsTo('POST', '/api/agent/runs/async')).toHaveLength(1);
    expect(api.callsTo('POST', '/api/agent/runs/async')[0].body).toEqual({
      task: '为新同事采购两台手机',
    });
    await screen.findByTestId('approval-card');
    expect(screen.getByTestId('approve-button')).toBeDisabled();
    expect(screen.getByText('切换为“主管”后审批')).toBeInTheDocument();
    expect(screen.getByPlaceholderText(/描述采购需求/)).toHaveValue('');
  });

  it('non-employee cannot use the empty-state example button', async () => {
    renderWithProviders(<App />);
    await screen.findByTestId('empty-state');
    selectRole('财务');
    expect(screen.getByTestId('use-example-task')).toBeDisabled();
    expect(screen.getByTestId('empty-role-hint')).toHaveTextContent(
      '当前角色为“财务”，切换为“员工”后发起采购',
    );
    expect(screen.getByTestId('use-example-task')).toHaveTextContent('使用示例任务');
    expect(DEFAULT_SAMPLE_TASK.length).toBeGreaterThan(0);
    await waitForCondition(() => expect(api.callsTo('GET', '/api/runs').length).toBeGreaterThan(0));
  });
});
