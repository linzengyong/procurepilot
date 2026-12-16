import { fireEvent, screen, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import App from '../App';
import { PolicyAskAnswer } from '../components/PolicyPanel';
import { PREVIEW_POLICY_CITATIONS } from '../preview';
import { forbidNetwork, renderWithProviders } from '../test/utils';

function openPendingPolicyTab() {
  fireEvent.click(screen.getByTestId('use-example-task'));
  fireEvent.click(screen.getByTestId('right-tab-policy'));
  return screen.getByTestId('policy-pane');
}

describe('Policy citations and ask-policy preview', () => {
  it('shows active v1 citation cards with source, chunk, score, effective date and excerpt', () => {
    renderWithProviders(<App />);
    const pane = openPendingPolicyTab();

    expect(screen.getByTestId('right-tab-policy')).toHaveAttribute('aria-selected', 'true');
    const cards = within(pane).getAllByTestId(/^citation-card-/);
    expect(cards).toHaveLength(5);

    const budgetCard = within(pane).getByTestId('citation-card-policy-v1-budget-cap');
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
    expect(allCardText).toContain('policy-v1-product-knowledge');
    expect(allCardText).not.toContain('policy-v0');
    expect(allCardText).not.toContain('superseded v0 旧');
    expect(PREVIEW_POLICY_CITATIONS.every((citation) => citation.status === 'active')).toBe(true);
    expect(pane).toHaveTextContent('仅展示 active 版本 · 已排除 superseded v0');
  });

  it('clicking a recommendation policy chip switches to the policy tab and highlights the citation', () => {
    renderWithProviders(<App />);
    fireEvent.click(screen.getByTestId('use-example-task'));

    expect(screen.getByTestId('right-tab-graph')).toHaveAttribute('aria-selected', 'true');
    fireEvent.click(screen.getByTestId('policy-chip-policy-v1-warranty'));

    expect(screen.getByTestId('right-tab-policy')).toHaveAttribute('aria-selected', 'true');
    expect(screen.getByTestId('citation-card-policy-v1-warranty')).toHaveAttribute(
      'data-highlighted',
      'true',
    );
    expect(screen.getByTestId('citation-card-policy-v1-budget-cap')).toHaveAttribute(
      'data-highlighted',
      'false',
    );
    expect(screen.getByTestId('policy-chip-policy-v1-warranty')).toHaveAttribute(
      'aria-pressed',
      'true',
    );
  });

  it('shows a grounded preview answer with citation and an abstained preview answer', () => {
    const fetchSpy = forbidNetwork();
    renderWithProviders(<App />);
    const pane = openPendingPolicyTab();

    expect(pane).toHaveTextContent('预览响应（M5b 接入真实 API）');
    expect(within(pane).getByTestId('policy-ask-idle')).toHaveTextContent('不联网');

    fireEvent.click(within(pane).getByTestId('ask-question-budget'));
    const grounded = within(pane).getByTestId('policy-ask-grounded');
    expect(grounded).toHaveAttribute('data-abstained', 'false');
    expect(grounded).toHaveTextContent('有依据回答');
    expect(grounded).toHaveTextContent('abstained=false');
    expect(grounded).toHaveTextContent('4000.00 CNY');
    expect(grounded).toHaveTextContent('5000.00 CNY');
    const askCitation = within(grounded).getByTestId('ask-citation-policy-v1-budget-cap');
    expect(askCitation).toHaveTextContent('采购预算上限（v1）');
    expect(askCitation).toHaveTextContent('policy-v1-budget-cap#chunk-0');
    expect(askCitation).toHaveTextContent('0.942');
    expect(grounded).toHaveTextContent('top_score');
    expect(grounded).toHaveTextContent('仅引用 active v1');

    fireEvent.click(within(pane).getByTestId('ask-question-travel'));
    expect(screen.queryByTestId('policy-ask-grounded')).not.toBeInTheDocument();
    const abstained = within(pane).getByTestId('policy-ask-abstained');
    expect(abstained).toHaveAttribute('data-abstained', 'true');
    expect(abstained).toHaveTextContent('未在现行政策中找到依据，已拒答');
    expect(abstained).toHaveTextContent('abstained=true');
    expect(abstained).toHaveTextContent('no_relevant_policy');
    expect(abstained).toHaveTextContent('0.093');
    expect(within(abstained).queryByTestId(/^ask-citation-/)).not.toBeInTheDocument();
    expect(pane).toHaveTextContent('预览响应 · 当前不发起网络请求');
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it('supports custom preview questions through the input form', () => {
    const fetchSpy = forbidNetwork();
    renderWithProviders(<App />);
    const pane = openPendingPolicyTab();
    const input = within(pane).getByTestId('policy-question-input');
    const submit = within(pane).getByTestId('policy-ask-submit');

    expect(submit).toBeDisabled();
    fireEvent.change(input, { target: { value: '采购品牌白名单有哪些？' } });
    expect(submit).not.toBeDisabled();
    fireEvent.click(submit);

    const grounded = within(pane).getByTestId('policy-ask-grounded');
    expect(grounded).toHaveTextContent('Aurora、Nova、Lumen、Kestrel');
    expect(within(grounded).getByTestId('ask-citation-policy-v1-brand-whitelist')).toHaveTextContent(
      'policy-v1-brand-whitelist#chunk-0',
    );

    fireEvent.change(input, { target: { value: '员工出差住宿报销标准是多少？' } });
    fireEvent.click(submit);
    expect(within(pane).getByTestId('policy-ask-abstained')).toHaveTextContent(
      '未在现行政策中找到依据，已拒答',
    );
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it('shows an honest empty citation state when no run is active', () => {
    renderWithProviders(<App />);
    fireEvent.click(screen.getByTestId('right-tab-policy'));
    expect(screen.getByTestId('policy-empty-citations')).toHaveTextContent(
      '暂无运行引用',
    );
    expect(screen.queryAllByTestId(/^citation-card-/)).toHaveLength(0);
  });

  it('reserves loading and error styles without performing network requests', () => {
    const onRetry = vi.fn();
    const { rerender } = renderWithProviders(
      <PolicyAskAnswer state={{ status: 'loading', question: '单笔预算上限是多少？' }} />,
    );
    expect(screen.getByTestId('policy-ask-loading')).toHaveTextContent(
      '正在检索政策 v1 并校验引用',
    );
    expect(screen.getByTestId('policy-ask-loading')).toHaveTextContent('单笔预算上限是多少？');

    rerender(
      <PolicyAskAnswer
        state={{ status: 'error', question: '单笔预算上限是多少？', message: '政策问答服务暂不可用' }}
        onRetry={onRetry}
      />,
    );
    const errorBox = screen.getByTestId('policy-ask-error');
    expect(errorBox).toHaveTextContent('政策问答暂不可用');
    expect(errorBox).toHaveTextContent('政策问答服务暂不可用');
    fireEvent.click(screen.getByTestId('policy-ask-retry'));
    expect(onRetry).toHaveBeenCalledTimes(1);
  });
});
