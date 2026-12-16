import { fireEvent, screen, within } from '@testing-library/react';
import { beforeEach, describe, expect, it } from 'vitest';
import App from '../App';
import {
  makeEvalResponse,
  makePendingSnapshot,
  makePendingSteps,
  stableStream,
} from '../test/fixtures';
import { MockApi } from '../test/mockApi';
import { renderWithProviders } from '../test/utils';

function switchView(label: '工作台' | '评测') {
  const viewSwitch = screen.getByTestId('view-switch');
  fireEvent.click(within(viewSwitch).getByText(label));
}

describe('EvalView real summary', () => {
  let api: MockApi;

  beforeEach(() => {
    api = new MockApi();
    api.install();
  });

  it('fetches GET /api/eval/summary with loading state, renders 30 scenario rows and 13 RAG rows without charts', async () => {
    let resolveSummary: ((result: { status: number; body: unknown }) => void) | null = null;
    api.evalSummary = new Promise((resolve) => {
      resolveSummary = resolve;
    });
    renderWithProviders(<App />);
    await screen.findByTestId('empty-state');
    switchView('评测');

    const loading = await screen.findByTestId('eval-loading');
    expect(loading).toHaveTextContent('正在加载评测摘要');
    const evalCall = api.callsTo('GET', '/api/eval/summary').at(-1);
    expect(evalCall?.headers['x-demo-user']).toBe('employee');
    expect(evalCall?.method).toBe('GET');
    expect(resolveSummary).not.toBeNull();
    resolveSummary!({ status: 200, body: makeEvalResponse() });

    const evalView = await screen.findByTestId('eval-view');
    await within(evalView).findByTestId('eval-summary');
    expect(evalView).toHaveTextContent('评测结果');
    expect(evalView).toHaveTextContent('GET /api/eval/summary');
    expect(evalView).not.toHaveTextContent('M5b');
    expect(evalView).not.toHaveTextContent('示例快照（M5 后续接入真实报告）');
    expect(evalView).not.toHaveTextContent('本页不发起任何网络请求');

    const summary = within(evalView).getByTestId('eval-summary');
    expect(summary).toHaveTextContent('CI 场景通过');
    expect(summary).toHaveTextContent('30/30');
    expect(summary).toHaveTextContent('Real acceptance');
    expect(summary).toHaveTextContent('2/2');
    expect(summary).toHaveTextContent('recall@5');
    expect(summary).toHaveTextContent('citation_accuracy');
    expect(summary).toHaveTextContent('grounded');
    expect(summary).toHaveTextContent('abstention');
    expect(summary).toHaveTextContent('1.0');
    expect(summary).toHaveTextContent('3/3');
    expect(summary).toHaveTextContent('invariant_violations 0');
    expect(summary).toHaveTextContent('scope acceptance_subset');
    expect(summary).toHaveTextContent('BAAI/bge-m3');
    expect(evalView).toHaveTextContent('已验证结果摘要');
    expect(evalView).not.toHaveTextContent('M4 已验证结果摘要');

    const source = within(evalView).getByTestId('eval-source');
    expect(source).toHaveTextContent('内置示例快照');
    expect(source).toHaveTextContent('CI：内置快照');
    expect(source).toHaveTextContent('Real：内置快照');
    expect(source).toHaveTextContent('RAG：内置快照');

    const scenarioRows = within(evalView).getAllByTestId('scenario-row');
    expect(scenarioRows).toHaveLength(30);
    const scenarioText = scenarioRows.map((row) => row.textContent ?? '').join('\n');
    for (const category of ['happy', 'rag', 'recovery', 'transient', 'safety', 'toctou']) {
      expect(scenarioText).toContain(category);
    }
    expect(scenarioText).toContain('rag_runtime_policy_citations');
    expect(scenarioText).toContain('happy_approved_order');
    expect(scenarioText).toContain('happy_runtime_starmall_lumen_approve');
    expect(scenarioText).toContain('happy_runtime_budget_override_approved');
    expect(scenarioText).toContain('transient_model_parse_error_recover');
    expect(scenarioText).toContain('transient_model_server_error_recover_approved');
    expect(scenarioText).toContain('recovery_budget_resume_role_guard_approved');
    expect(scenarioText).toContain('happy_runtime_shipping_invoice_approved');
    expect(scenarioText).toContain('transient_model_rate_limit_recover_approved');
    expect(scenarioText).toContain('transient_model_invalid_schema_recover_approved');
    expect(scenarioText).toContain('recovery_duplicate_submit_idempotent');
    expect(scenarioText).toContain('692 ms');
    expect(scenarioText).toContain('通过');
    expect(scenarioRows[0]).toHaveTextContent('—');

    const ragRows = within(evalView).getAllByTestId('rag-row');
    expect(ragRows).toHaveLength(13);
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
      expect(row).toHaveTextContent('是');
    }

    expect(evalView.querySelectorAll('canvas')).toHaveLength(0);
    expect(evalView.querySelectorAll('svg')).toHaveLength(0);
    expect(evalView).toHaveTextContent('只读 · 无图表');
    expect(evalView).toHaveTextContent('不展示图表或原始报告内容');
    expect(screen.queryByTestId('left-sidebar')).not.toBeInTheDocument();
    expect(screen.queryByTestId('right-panel')).not.toBeInTheDocument();
  });

  it('renders local report labels and mixed source labels from the API response', async () => {
    api.evalSummary = {
      status: 200,
      body: makeEvalResponse({
        source: 'local_reports',
        source_label: '本地最新评测报告',
        ci: {
          ...makeEvalResponse().ci,
          source: 'local_report',
          report: 'report.json',
          generated_at: '2026-06-01T00:00:00+00:00',
        },
        real: {
          ...makeEvalResponse().real,
          source: 'local_report',
          report: 'report.json',
          generated_at: '2026-05-01T00:00:00+00:00',
        },
        rag: {
          ...makeEvalResponse().rag,
          source: 'local_report',
          report: 'report.json',
          generated_at: '2026-07-01T00:00:00+00:00',
        },
      }),
    };
    renderWithProviders(<App />);
    await screen.findByTestId('empty-state');
    switchView('评测');
    const evalView = await screen.findByTestId('eval-view');
    await within(evalView).findByTestId('eval-summary');
    const source = within(evalView).getByTestId('eval-source');
    expect(source).toHaveTextContent('本地最新评测报告');
    expect(source).toHaveTextContent('CI：本地报告');
    expect(source).toHaveTextContent('Real：本地报告');
    expect(source).toHaveTextContent('RAG：本地报告');
    expect(evalView).toHaveTextContent('report.json');
    expect(evalView).not.toHaveTextContent('C:\\');
  });

  it('shows error state and retries the real API', async () => {
    api.evalSummary = {
      status: 503,
      body: { error: { error_type: 'internal_error', message: 'down', retryable: true } },
    };
    renderWithProviders(<App />);
    await screen.findByTestId('empty-state');
    switchView('评测');
    const error = await screen.findByTestId('eval-error');
    expect(error).toHaveTextContent('评测摘要加载失败');
    expect(error).toHaveTextContent('后端服务暂时不可用，请稍后重试');
    expect(error).not.toHaveTextContent('<html>');

    api.evalSummary = { status: 200, body: makeEvalResponse() };
    fireEvent.click(screen.getByTestId('eval-retry'));
    const evalView = await screen.findByTestId('eval-view');
    await within(evalView).findByTestId('eval-summary');
    expect(within(evalView).getByTestId('eval-summary')).toHaveTextContent('30/30');
    expect(api.callsTo('GET', '/api/eval/summary')).toHaveLength(2);
  });

  it('renders honest empty states when the API returns no rows', async () => {
    api.evalSummary = {
      status: 200,
      body: makeEvalResponse({ scenarios: [], rag_cases: [] }),
    };
    renderWithProviders(<App />);
    await screen.findByTestId('empty-state');
    switchView('评测');
    const evalView = await screen.findByTestId('eval-view');
    await within(evalView).findByTestId('eval-summary');
    expect(within(evalView).queryAllByTestId('scenario-row')).toHaveLength(0);
    expect(within(evalView).queryAllByTestId('rag-row')).toHaveLength(0);
    expect(within(evalView).getByTestId('scenario-empty')).toHaveTextContent('暂无场景结果');
    expect(within(evalView).getByTestId('rag-empty')).toHaveTextContent('暂无 RAG QA 结果');
  });

  it('preserves role and workbench run state when switching between views', async () => {
    const snapshot = makePendingSnapshot();
    api.queueStream(snapshot.run_id, stableStream(snapshot, makePendingSteps()));
    window.history.replaceState({}, '', '/?run=run_test_1');
    renderWithProviders(<App />);
    await screen.findByTestId('approval-card');
    const roleSwitch = screen.getByTestId('role-switch');
    fireEvent.click(within(roleSwitch).getByText('主管'));
    expect(screen.getByTestId('approve-button')).not.toBeDisabled();

    switchView('评测');
    const evalView = await screen.findByTestId('eval-view');
    await within(evalView).findByTestId('eval-summary');
    expect(screen.queryByTestId('task-flow')).not.toBeInTheDocument();
    const evalCall = api.callsTo('GET', '/api/eval/summary').at(-1);
    expect(evalCall?.headers['x-demo-user']).toBe('manager');

    switchView('工作台');
    expect(await screen.findByTestId('task-flow')).toBeInTheDocument();
    expect(screen.getByTestId('approval-card')).toHaveAttribute('data-status', 'pending');
    expect(screen.getByTestId('approve-button')).not.toBeDisabled();
    expect(screen.getByTestId('reject-button')).not.toBeDisabled();
  });
});
