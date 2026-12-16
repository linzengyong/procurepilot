import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it } from 'vitest';
import App from '../App';
import { PolicyAskAnswer } from '../components/PolicyPanel';
import {
  makePendingSnapshot,
  makePendingSteps,
  makePolicyAbstainResponse,
  makePolicyGroundedResponse,
  stableStream,
} from '../test/fixtures';
import { MockApi, errorResponse } from '../test/mockApi';
import { renderWithProviders } from '../test/utils';

async function openRunPolicyTab(api: MockApi) {
  const snapshot = makePendingSnapshot();
  api.queueStream(snapshot.run_id, stableStream(snapshot, makePendingSteps()));
  window.history.replaceState({}, '', '/?run=run_test_1');
  renderWithProviders(<App />);
  await screen.findByTestId('approval-card');
  fireEvent.click(screen.getByTestId('right-tab-policy'));
  return screen.getByTestId('policy-pane');
}

describe('Policy citations and real policy QA', () => {
  let api: MockApi;

  beforeEach(() => {
    api = new MockApi();
    api.install();
  });

  it('shows active v1 citation cards from the real run snapshot', async () => {
    const pane = await openRunPolicyTab(api);

    expect(screen.getByTestId('right-tab-policy')).toHaveAttribute('aria-selected', 'true');
    const cards = within(pane).getAllByTestId(/^citation-card-/);
    expect(cards).toHaveLength(2);

    const budgetCard = within(pane).getByTestId(
      'citation-card-policy-v1-budget-cap#chunk-0',
    );
    expect(budgetCard).toHaveTextContent('采购预算上限（v1）');
    expect(budgetCard).toHaveTextContent('v1');
    expect(budgetCard).toHaveTextContent('active');
    expect(budgetCard).toHaveTextContent('policy-v1-budget-cap');
    expect(budgetCard).toHaveTextContent('policy-v1-budget-cap#chunk-0');
    expect(budgetCard).toHaveTextContent('0.942');
    expect(budgetCard).toHaveTextContent('2026-01-01');
    expect(budgetCard).toHaveTextContent('4000.00 CNY');
    expect(budgetCard).toHaveAttribute('data-highlighted', 'false');

    const allCardText = cards.map((card) => card.textContent ?? '').join('\n');
    expect(allCardText).toContain('policy-v1-approval');
    expect(allCardText).not.toContain('policy-v0');
    expect(allCardText).not.toContain('superseded v0 旧');
    expect(pane).toHaveTextContent('仅展示 active 版本 · 已排除 superseded v0');
    expect(pane).not.toHaveTextContent('预览响应');
    expect(pane).not.toHaveTextContent('不联网');
    expect(pane).not.toHaveTextContent('M5b');
  });

  it('clicking a recommendation policy chip switches to the policy tab and highlights the citation', async () => {
    const snapshot = makePendingSnapshot();
    api.queueStream(snapshot.run_id, stableStream(snapshot, makePendingSteps()));
    window.history.replaceState({}, '', '/?run=run_test_1');
    renderWithProviders(<App />);
    await screen.findByTestId('approval-card');

    expect(screen.getByTestId('right-tab-graph')).toHaveAttribute('aria-selected', 'true');
    const approvalChips = screen.getAllByTestId('policy-chip-policy-v1-approval#chunk-0');
    expect(approvalChips.length).toBeGreaterThanOrEqual(1);
    fireEvent.click(approvalChips[0]);

    expect(screen.getByTestId('right-tab-policy')).toHaveAttribute('aria-selected', 'true');
    expect(
      screen.getByTestId('citation-card-policy-v1-approval#chunk-0'),
    ).toHaveAttribute('data-highlighted', 'true');
    expect(
      screen.getByTestId('citation-card-policy-v1-budget-cap#chunk-0'),
    ).toHaveAttribute('data-highlighted', 'false');
    for (const chip of approvalChips) {
      expect(chip).toHaveAttribute('aria-pressed', 'true');
    }
  });

  it('calls POST /api/rag/policy/query for grounded and abstained answers', async () => {
    api.policy = (question) =>
      question.includes('预算')
        ? { status: 200, body: makePolicyGroundedResponse({ question }) }
        : { status: 200, body: makePolicyAbstainResponse({ question }) };
    const pane = await openRunPolicyTab(api);
    expect(within(pane).getByTestId('policy-ask-idle')).toHaveTextContent(
      '向政策服务提问',
    );

    fireEvent.click(within(pane).getByTestId('ask-question-budget'));
    const grounded = await within(pane).findByTestId('policy-ask-grounded');
    expect(grounded).toHaveAttribute('data-abstained', 'false');
    expect(grounded).toHaveTextContent('有依据回答');
    expect(grounded).toHaveTextContent('4000.00 CNY');
    const askCitation = within(grounded).getByTestId(
      'ask-citation-policy-v1-budget-cap#chunk-0',
    );
    expect(askCitation).toHaveTextContent('采购预算上限（v1）');
    expect(askCitation).toHaveTextContent('policy-v1-budget-cap#chunk-0');
    expect(askCitation).toHaveTextContent('0.942');
    expect(grounded).toHaveTextContent('top_score');
    expect(grounded).toHaveTextContent('0.942');
    expect(grounded).toHaveTextContent('hits');
    expect(grounded).toHaveTextContent('2');
    expect(grounded).toHaveTextContent('top_k');
    expect(grounded).toHaveTextContent('仅引用 active v1');

    const groundedCall = api.callsTo('POST', '/api/rag/policy/query').at(-1);
    expect(groundedCall?.headers['x-demo-user']).toBe('employee');
    expect(groundedCall?.body).toEqual({
      question: '单笔预算上限是多少？',
      top_k: 5,
    });

    fireEvent.click(within(pane).getByTestId('ask-question-travel'));
    const abstained = await within(pane).findByTestId('policy-ask-abstained');
    expect(abstained).toHaveAttribute('data-abstained', 'true');
    expect(abstained).toHaveTextContent('未在现行政策中找到依据，已拒答');
    expect(abstained).toHaveTextContent('abstained=true');
    expect(abstained).toHaveTextContent('no_relevant_policy');
    expect(abstained).toHaveTextContent('0.093');
    expect(abstained).toHaveTextContent('hits');
    expect(abstained).toHaveTextContent('0');
    expect(abstained).toHaveTextContent('top_k');
    expect(within(abstained).queryByTestId(/^ask-citation-/)).not.toBeInTheDocument();
    const abstainCall = api.callsTo('POST', '/api/rag/policy/query').at(-1);
    expect(abstainCall?.body).toEqual({
      question: '员工出差住宿报销标准是多少？',
      top_k: 5,
    });
  });

  it('supports custom question submit with blank guard, loading state, current role header, and abstain', async () => {
    let resolveQuery: ((result: { status: number; body: unknown }) => void) | null = null;
    api.policy = (question) => {
      if (question.includes('预算')) {
        return new Promise((resolve) => {
          resolveQuery = resolve;
        });
      }
      return { status: 200, body: makePolicyAbstainResponse({ question }) };
    };
    const pane = await openRunPolicyTab(api);
    const input = within(pane).getByTestId('policy-question-input');
    const submit = within(pane).getByTestId('policy-ask-submit');

    expect(submit).toBeDisabled();
    fireEvent.change(input, { target: { value: '   ' } });
    expect(submit).toBeDisabled();
    fireEvent.change(input, { target: { value: '单笔预算上限是多少？' } });
    expect(submit).not.toBeDisabled();

    const roleSwitch = screen.getByTestId('role-switch');
    fireEvent.click(within(roleSwitch).getByText('主管'));
    fireEvent.click(submit);

    const loading = await within(pane).findByTestId('policy-ask-loading');
    expect(loading).toHaveTextContent('正在检索政策 v1 并校验引用');
    expect(loading).toHaveTextContent('单笔预算上限是多少？');
    expect(within(pane).getByTestId('policy-ask-submit')).toBeDisabled();
    expect(within(pane).getByTestId('policy-question-input')).toBeDisabled();
    expect(within(pane).getByTestId('ask-question-budget')).toBeDisabled();
    const call = api.callsTo('POST', '/api/rag/policy/query').at(-1);
    expect(call?.headers['x-demo-user']).toBe('manager');
    expect(call?.body).toEqual({ question: '单笔预算上限是多少？', top_k: 5 });
    expect(resolveQuery).not.toBeNull();
    resolveQuery!({ status: 200, body: makePolicyGroundedResponse() });
    const grounded = await within(pane).findByTestId('policy-ask-grounded');
    expect(grounded).toHaveTextContent('4000.00 CNY');

    fireEvent.change(input, { target: { value: '员工出差住宿报销标准是多少？' } });
    fireEvent.click(submit);
    const abstained = await within(pane).findByTestId('policy-ask-abstained');
    expect(abstained).toHaveTextContent('未在现行政策中找到依据，已拒答');
  });

  it('shows structured safe errors and retries the real API', async () => {
    let fail = true;
    api.policy = () => {
      if (fail) {
        return { status: 503, body: { error: { error_type: 'policy_rag_unavailable', message: 'down', retryable: true } } };
      }
      return { status: 200, body: makePolicyGroundedResponse() };
    };
    const pane = await openRunPolicyTab(api);
    fireEvent.change(within(pane).getByTestId('policy-question-input'), {
      target: { value: '单笔预算上限是多少？' },
    });
    fireEvent.click(within(pane).getByTestId('policy-ask-submit'));
    const errorBox = await within(pane).findByTestId('policy-ask-error');
    expect(errorBox).toHaveTextContent('政策问答暂不可用');
    expect(errorBox).toHaveTextContent('政策检索服务暂时不可用，请稍后重试');
    expect(errorBox).not.toHaveTextContent('<html>');
    expect(api.callsTo('POST', '/api/rag/policy/query')).toHaveLength(1);

    fail = false;
    fireEvent.click(within(pane).getByTestId('policy-ask-retry'));
    const grounded = await within(pane).findByTestId('policy-ask-grounded');
    expect(grounded).toHaveTextContent('4000.00 CNY');
    expect(api.callsTo('POST', '/api/rag/policy/query')).toHaveLength(2);
  });

  it('shows an honest empty citation state when no run is active', async () => {
    renderWithProviders(<App />);
    await waitFor(() => expect(api.requests.length).toBeGreaterThan(0));
    fireEvent.click(screen.getByTestId('right-tab-policy'));
    expect(screen.getByTestId('policy-empty-citations')).toHaveTextContent(
      '暂无运行引用',
    );
    expect(screen.queryAllByTestId(/^citation-card-/)).toHaveLength(0);
  });

  it('renders loading and error answer states with retry', async () => {
    let onRetryCalls = 0;
    const { rerender } = renderWithProviders(
      <PolicyAskAnswer state={{ status: 'loading', question: '单笔预算上限是多少？' }} />,
    );
    expect(screen.getByTestId('policy-ask-loading')).toHaveTextContent(
      '正在检索政策 v1 并校验引用',
    );
    expect(screen.getByTestId('policy-ask-loading')).toHaveTextContent('单笔预算上限是多少？');

    rerender(
      <PolicyAskAnswer
        state={{
          status: 'error',
          question: '单笔预算上限是多少？',
          message: '政策问答服务暂不可用',
        }}
        onRetry={() => {
          onRetryCalls += 1;
        }}
      />,
    );
    const errorBox = screen.getByTestId('policy-ask-error');
    expect(errorBox).toHaveTextContent('政策问答暂不可用');
    expect(errorBox).toHaveTextContent('政策问答服务暂不可用');
    fireEvent.click(screen.getByTestId('policy-ask-retry'));
    expect(onRetryCalls).toBe(1);

    // Keep the shared error helper referenced for direct policy 429 mapping.
    expect(errorResponse(429, 'rate_limited').status).toBe(429);
  });
});
