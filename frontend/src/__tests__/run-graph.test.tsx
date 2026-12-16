import { act, fireEvent, screen, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { GraphListView, READONLY_FLOW_FLAGS, RunGraph } from '../components/RunGraph';
import { resolveGraphNodes } from '../domain/graph';
import { buildGraphTimeline } from '../domain/runView';
import { makePendingSteps, makeStep } from '../test/fixtures';
import { renderWithProviders } from '../test/utils';
import type { ResolvedGraphNode } from '../types';

describe('RunGraph (read-only run graph)', () => {
  it('shows fixed nodes in the empty state, read-only flags and node hint inspection', () => {
    const { container } = renderWithProviders(
      <RunGraph timeline={null} hasActiveRun={false} />,
    );

    expect(screen.getByTestId('graph-empty-hint')).toHaveTextContent(
      '固定 LangGraph 流程 · 发起采购后将在这里逐步点亮',
    );
    expect(screen.queryByTestId('replay-controls')).not.toBeInTheDocument();

    for (const id of [
      'observe',
      'plan',
      'validate',
      'act',
      'verify',
      'finish',
      'approval_gate',
      'recover',
    ]) {
      const node = screen.getByTestId(`graph-node-${id}`);
      expect(node).toHaveAttribute('data-status', 'pending');
      expect(node).toHaveTextContent('待执行');
    }
    expect(screen.getByTestId('graph-node-approval_gate')).toHaveTextContent('Approval Gate');
    expect(screen.getByTestId('graph-node-recover')).toHaveTextContent('Recover');

    fireEvent.click(screen.getByTestId('graph-node-observe'));
    const detail = screen.getByTestId('node-detail');
    expect(detail).toHaveTextContent('Observe');
    expect(detail).toHaveTextContent('观察');
    expect(detail).toHaveTextContent('待执行');
    expect(detail).toHaveTextContent('未调用');
    expect(detail).toHaveTextContent('只读观察');

    expect(READONLY_FLOW_FLAGS.nodesDraggable).toBe(false);
    expect(READONLY_FLOW_FLAGS.nodesConnectable).toBe(false);
    expect(READONLY_FLOW_FLAGS.elementsSelectable).toBe(false);
    expect(READONLY_FLOW_FLAGS.connectOnClick).toBe(false);
    expect(READONLY_FLOW_FLAGS.panOnDrag).toBe(false);
    expect(READONLY_FLOW_FLAGS.zoomOnScroll).toBe(false);
    expect(container.querySelectorAll('.react-flow__node.draggable')).toHaveLength(0);
    expect(container.querySelectorAll('.react-flow__handle.connectable')).toHaveLength(0);
    expect(screen.getByTestId('run-graph')).not.toHaveTextContent(/拖拽|连线/);
    expect(screen.getByTestId('run-graph')).toHaveTextContent('只读 · 固定流程');
  });

  it('shows node statuses, durations, summaries and replay controls from real persisted steps', () => {
    const timeline = buildGraphTimeline(makePendingSteps());
    renderWithProviders(<RunGraph timeline={timeline} hasActiveRun />);

    expect(screen.getByTestId('replay-step')).toHaveTextContent('步骤 7/7');
    expect(screen.getByTestId('graph-node-observe')).toHaveAttribute('data-status', 'done');
    expect(screen.getByTestId('graph-node-observe')).toHaveTextContent('420 ms');
    expect(screen.getByTestId('graph-node-approval_gate')).toHaveAttribute(
      'data-status',
      'awaiting_approval',
    );
    expect(screen.getByTestId('graph-node-approval_gate')).toHaveTextContent('待审批');
    expect(screen.getByTestId('graph-node-recover')).toHaveAttribute('data-status', 'pending');
    expect(screen.getByTestId('graph-node-recover')).toHaveTextContent('待执行');

    fireEvent.click(screen.getByTestId('graph-node-approval_gate'));
    const detail = screen.getByTestId('node-detail');
    expect(detail).toHaveTextContent('Approval Gate');
    expect(detail).toHaveTextContent('审批门');
    expect(detail).toHaveTextContent('待审批');
    expect(detail).toHaveTextContent('approval_gate.request_approval');
    expect(detail).toHaveTextContent('等待主管审批');

    fireEvent.click(screen.getByTestId('graph-node-observe'));
    expect(screen.getByTestId('node-detail')).toHaveTextContent('Observe');
    expect(screen.getByTestId('node-detail')).toHaveTextContent('已完成');
    expect(screen.getByTestId('node-detail')).toHaveTextContent('420 ms');
    expect(screen.getByTestId('node-detail')).toHaveTextContent('observe.observe_fixture');
    expect(screen.getByTestId('node-detail')).toHaveTextContent('16 个候选');

    fireEvent.click(screen.getByTestId('replay-reset'));
    expect(screen.getByTestId('replay-step')).toHaveTextContent('步骤 0/7');
    expect(screen.getByTestId('graph-node-observe')).toHaveAttribute('data-status', 'pending');
    expect(screen.getByTestId('graph-node-approval_gate')).toHaveAttribute(
      'data-status',
      'pending',
    );
    expect(screen.getByTestId('node-detail')).toHaveTextContent('点击节点查看安全摘要');

    fireEvent.click(screen.getByTestId('replay-next'));
    expect(screen.getByTestId('replay-step')).toHaveTextContent('步骤 1/7');
    expect(screen.getByTestId('graph-node-observe')).toHaveAttribute('data-status', 'done');
    expect(screen.getByTestId('node-detail')).toHaveTextContent('Observe');

    fireEvent.click(screen.getByTestId('replay-prev'));
    expect(screen.getByTestId('replay-step')).toHaveTextContent('步骤 0/7');
  });

  it('plays and pauses replay steps with a timer', () => {
    const timeline = buildGraphTimeline(makePendingSteps());
    renderWithProviders(<RunGraph timeline={timeline} hasActiveRun />);
    vi.useFakeTimers();
    try {
      fireEvent.click(screen.getByTestId('replay-reset'));
      expect(screen.getByTestId('replay-step')).toHaveTextContent('步骤 0/7');

      fireEvent.click(screen.getByTestId('replay-play'));
      expect(screen.getByTestId('replay-play')).toHaveAttribute('aria-label', '暂停');

      act(() => {
        vi.advanceTimersByTime(850);
      });
      expect(screen.getByTestId('replay-step')).toHaveTextContent('步骤 1/7');

      fireEvent.click(screen.getByTestId('replay-play'));
      expect(screen.getByTestId('replay-play')).toHaveAttribute('aria-label', '播放');
      act(() => {
        vi.advanceTimersByTime(2000);
      });
      expect(screen.getByTestId('replay-step')).toHaveTextContent('步骤 1/7');
    } finally {
      vi.useRealTimers();
    }
  });

  it('switches to the ordered list fallback view and selects nodes', () => {
    const timeline = buildGraphTimeline(makePendingSteps());
    renderWithProviders(<RunGraph timeline={timeline} hasActiveRun />);

    fireEvent.click(screen.getByTestId('graph-view-list'));
    expect(screen.getByTestId('graph-view-list')).toHaveAttribute('aria-pressed', 'true');
    const list = screen.getByTestId('graph-list-view');
    expect(within(list).getAllByTestId(/^graph-list-node-/)).toHaveLength(8);
    expect(within(list).getByTestId('graph-list-node-observe')).toHaveTextContent('Observe');
    expect(within(list).getByTestId('graph-list-node-observe')).toHaveTextContent('已完成');
    expect(within(list).getByTestId('graph-list-node-observe')).toHaveTextContent('420 ms');
    expect(within(list).getByTestId('graph-list-node-observe')).toHaveTextContent(
      'observe.observe_fixture',
    );
    expect(within(list).getByTestId('graph-list-node-approval_gate')).toHaveTextContent(
      '待审批',
    );
    expect(within(list).getByTestId('graph-list-node-recover')).toHaveTextContent('旁路');
    expect(within(list).getByTestId('graph-list-node-recover')).toHaveTextContent('待执行');

    fireEvent.click(within(list).getByTestId('graph-list-node-plan'));
    expect(screen.getByTestId('node-detail')).toHaveTextContent('Plan');
    expect(screen.getByTestId('node-detail')).toHaveTextContent('680 ms');

    fireEvent.click(screen.getByTestId('graph-view-graph'));
    expect(screen.getByTestId('graph-canvas')).toBeInTheDocument();
  });

  it('renders running, paused, policy-rejected and failed node statuses', () => {
    const timeline = buildGraphTimeline([
      makeStep(1, {
        node: 'observe',
        action: 'budget_pause',
        status: 'paused_budget',
        payload: { reason: 'max_steps' },
      }),
    ]);
    const base = resolveGraphNodes(
      buildGraphTimeline(makePendingSteps()),
      makePendingSteps().length,
    );
    const nodes: ResolvedGraphNode[] = base.map((node) => {
      if (node.id === 'observe') {
        return { ...node, status: 'running' };
      }
      if (node.id === 'validate') {
        return { ...node, status: 'policy_rejected' };
      }
      if (node.id === 'verify') {
        return { ...node, status: 'failed' };
      }
      if (node.id === 'finish') {
        return { ...node, status: 'paused' };
      }
      return node;
    });
    renderWithProviders(
      <>
        <GraphListView nodes={nodes} />
        <RunGraph timeline={timeline} hasActiveRun />
      </>,
    );
    expect(screen.getByTestId('graph-list-node-observe')).toHaveTextContent('执行中');
    expect(screen.getByTestId('graph-list-node-validate')).toHaveTextContent('政策拒绝');
    expect(screen.getByTestId('graph-list-node-verify')).toHaveTextContent('失败');
    expect(screen.getByTestId('graph-list-node-finish')).toHaveTextContent('已暂停');
    expect(screen.getByTestId('graph-node-observe')).toHaveAttribute('data-status', 'paused');
  });

  it('exports a standalone list fallback with ordered nodes and summaries', () => {
    const timeline = buildGraphTimeline(makePendingSteps());
    const nodes = resolveGraphNodes(timeline, timeline.length);
    renderWithProviders(
      <GraphListView nodes={nodes} currentId="approval_gate" />,
    );
    const list = screen.getByTestId('graph-list-view');
    const items = within(list).getAllByRole('button');
    expect(items).toHaveLength(8);
    expect(items[0]).toHaveTextContent('Observe');
    expect(items[6]).toHaveTextContent('Approval Gate');
    expect(items[6]).toHaveTextContent('待审批');
    expect(items[7]).toHaveTextContent('Recover');
    expect(items[7]).toHaveTextContent('旁路');
  });
});
