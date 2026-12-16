import { fireEvent, screen, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import App from '../App';
import { PREVIEW_EVAL_RAG_ROWS, PREVIEW_EVAL_SCENARIOS } from '../preview';
import { renderWithProviders } from '../test/utils';

function switchView(label: '工作台' | '评测') {
  const viewSwitch = screen.getByTestId('view-switch');
  fireEvent.click(within(viewSwitch).getByText(label));
}

describe('EvalView (read-only tables)', () => {
  it('renders summary metrics, scenario rows and RAG QA rows without charts', () => {
    renderWithProviders(<App />);
    switchView('评测');

    const evalView = screen.getByTestId('eval-view');
    expect(evalView).toHaveTextContent('评测结果');
    expect(evalView).toHaveTextContent('只读表格 · 示例快照（M5 后续接入真实报告）');

    const summary = within(evalView).getByTestId('eval-summary');
    expect(summary).toHaveTextContent('CI 场景通过');
    expect(summary).toHaveTextContent('21/21');
    expect(summary).toHaveTextContent('Real acceptance');
    expect(summary).toHaveTextContent('2/2');
    expect(summary).toHaveTextContent('recall@5');
    expect(summary).toHaveTextContent('citation_accuracy');
    expect(summary).toHaveTextContent('grounded');
    expect(summary).toHaveTextContent('abstention');
    expect(summary).toHaveTextContent('1.0');
    expect(summary).toHaveTextContent('3/3');
    expect(evalView).toHaveTextContent('M4 已验证结果摘要 · 示例快照');

    const scenarioRows = within(evalView).getAllByTestId('scenario-row');
    expect(scenarioRows.length).toBeGreaterThanOrEqual(8);
    expect(scenarioRows).toHaveLength(PREVIEW_EVAL_SCENARIOS.length);
    const scenarioText = scenarioRows.map((row) => row.textContent ?? '').join('\n');
    for (const category of ['happy', 'rag', 'recovery', 'transient', 'safety', 'toctou']) {
      expect(scenarioText).toContain(category);
    }
    expect(scenarioText).toContain('rag_runtime_policy_citations');
    expect(scenarioText).toContain('happy_approved_order');
    expect(scenarioText).toContain('662 ms');
    expect(scenarioText).toContain('通过');

    const ragRows = within(evalView).getAllByTestId('rag-row');
    expect(ragRows).toHaveLength(13);
    expect(ragRows).toHaveLength(PREVIEW_EVAL_RAG_ROWS.length);
    const ragText = ragRows.map((row) => row.textContent ?? '').join('\n');
    expect(ragText).toContain('policy-v1-budget-cap#chunk-0');
    expect(ragText).toContain('out_of_scope');
    for (const question of [
      '员工出差住宿报销标准是多少？',
      '供应商付款账期是多少天？',
      '办公电脑的折旧年限是几年？',
    ]) {
      const row = ragRows.find((item) => item.textContent?.includes(question));
      expect(row).toBeDefined();
      expect(row).toHaveTextContent('out_of_scope');
      expect(row).toHaveTextContent('否');
      expect(row).toHaveTextContent('是');
    }

    expect(evalView.querySelectorAll('canvas')).toHaveLength(0);
    expect(evalView.querySelectorAll('svg')).toHaveLength(0);
    expect(evalView).toHaveTextContent('只读 · 无图表');
    expect(screen.queryByTestId('left-sidebar')).not.toBeInTheDocument();
    expect(screen.queryByTestId('right-panel')).not.toBeInTheDocument();
  });

  it('preserves role and workbench state when switching between views', () => {
    renderWithProviders(<App />);
    fireEvent.click(screen.getByTestId('use-example-task'));
    const roleSwitch = screen.getByTestId('role-switch');
    fireEvent.click(within(roleSwitch).getByText('主管'));
    expect(screen.getByTestId('approve-button')).not.toBeDisabled();

    switchView('评测');
    expect(screen.getByTestId('eval-view')).toBeInTheDocument();
    expect(screen.queryByTestId('task-flow')).not.toBeInTheDocument();

    switchView('工作台');
    expect(screen.getByTestId('task-flow')).toBeInTheDocument();
    expect(screen.getByTestId('approval-card')).toHaveAttribute('data-status', 'pending');
    expect(screen.getByTestId('approve-button')).not.toBeDisabled();
    expect(screen.getByTestId('reject-button')).not.toBeDisabled();
  });
});
