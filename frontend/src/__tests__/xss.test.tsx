import { fireEvent, screen, within } from '@testing-library/react';
import { beforeEach, describe, expect, it } from 'vitest';
import App from '../App';
import { ApprovalCard } from '../components/ApprovalCard';
import { GraphListView } from '../components/RunGraph';
import { PolicyPanel } from '../components/PolicyPanel';
import { RecommendationCard } from '../components/RecommendationCard';
import { PREVIEW_POLICY_CITATIONS, PREVIEW_PRODUCT, PREVIEW_SCENARIOS } from '../preview';
import { resolveGraphNodes } from '../domain/graph';
import { renderWithProviders } from '../test/utils';
import type { PolicyAskResult, PolicyCitation } from '../types';

const XSS_IMG = '<img src=x onerror="window.__xss=1">';
const XSS_SCRIPT = '<script>window.__xss=1</script>';
const XSS_SVG = '<svg onload="window.__xss=1">';

type XssWindow = Window & { __xss?: number };

function assertNoInjectedMarkup(container: HTMLElement, strictSvg = false) {
  expect(container.querySelector('img')).toBeNull();
  expect(container.querySelector('script')).toBeNull();
  expect(container.querySelector('[onerror]')).toBeNull();
  expect(container.querySelector('[onload]')).toBeNull();
  if (strictSvg) {
    const svgs = Array.from(container.querySelectorAll('svg'));
    expect(svgs.every((svg) => svg.hasAttribute('data-icon'))).toBe(true);
  }
  expect((window as XssWindow).__xss).toBeUndefined();
}

describe('XSS / injection rendering safety', () => {
  beforeEach(() => {
    delete (window as XssWindow).__xss;
  });

  it('renders malicious product names and specs literally', () => {
    const { container } = renderWithProviders(
      <RecommendationCard
        product={{ ...PREVIEW_PRODUCT, name: XSS_IMG, specs: [XSS_SCRIPT] }}
        citations={PREVIEW_POLICY_CITATIONS}
        citationIds={['policy-v1-budget-cap']}
      />,
    );

    expect(screen.getByText(XSS_IMG)).toBeInTheDocument();
    expect(screen.getByText(XSS_SCRIPT)).toBeInTheDocument();
    assertNoInjectedMarkup(container, true);
  });

  it('renders malicious approval fields and shipping details literally', () => {
    const approval = {
      ...PREVIEW_SCENARIOS.pending.approval,
      productName: XSS_IMG,
      shippingSummary: XSS_SCRIPT,
      expectedResult: XSS_SVG,
    };
    const { container } = renderWithProviders(
      <ApprovalCard
        approval={approval}
        role="employee"
        citations={PREVIEW_POLICY_CITATIONS}
        onApprove={() => undefined}
        onReject={() => undefined}
        onReconfirm={() => undefined}
      />,
    );

    expect(screen.getByText(XSS_IMG)).toBeInTheDocument();
    expect(screen.getByText(XSS_SCRIPT)).toBeInTheDocument();
    expect(screen.getByText(XSS_SVG)).toBeInTheDocument();
    assertNoInjectedMarkup(container, true);
  });

  it('renders malicious citation and policy answer text literally', () => {
    const maliciousCitation: PolicyCitation = {
      ...PREVIEW_POLICY_CITATIONS[0],
      title: XSS_IMG,
      excerpt: XSS_SCRIPT,
    };
    const result: PolicyAskResult = {
      question: '注入问题',
      answerable: true,
      abstained: false,
      answer: XSS_SVG,
      citations: [maliciousCitation],
      retrieval: { topK: 5, topScore: 0.9, hitCount: 1 },
    };
    const { container } = renderWithProviders(
      <PolicyPanel
        citations={[maliciousCitation]}
        highlightedCitationId={null}
        resolveAnswer={() => result}
      />,
    );

    expect(screen.getAllByText(XSS_IMG).length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText(XSS_SCRIPT).length).toBeGreaterThanOrEqual(1);
    fireEvent.click(screen.getByTestId('ask-question-budget'));
    expect(screen.getByTestId('policy-ask-grounded')).toHaveTextContent(XSS_SVG);
    assertNoInjectedMarkup(container, true);
  });

  it('renders malicious node details and tool calls literally in list view', () => {
    const nodes = resolveGraphNodes(
      PREVIEW_SCENARIOS.pending.timeline,
      PREVIEW_SCENARIOS.pending.timeline.length,
    ).map((node) =>
      node.id === 'observe'
        ? { ...node, summary: XSS_IMG, toolCall: XSS_SCRIPT }
        : node,
    );
    const { container } = renderWithProviders(
      <GraphListView nodes={nodes} currentId="observe" selectedNodeId="observe" />,
    );

    expect(screen.getByText(XSS_IMG)).toBeInTheDocument();
    expect(screen.getByText(XSS_SCRIPT)).toBeInTheDocument();
    expect(container.querySelector('svg')).toBeNull();
    expect(container.querySelector('img')).toBeNull();
    expect(container.querySelector('script')).toBeNull();
    expect((window as XssWindow).__xss).toBeUndefined();
  });

  it('renders an injected rejection reason literally through the approval flow', () => {
    const { container } = renderWithProviders(<App />);
    fireEvent.click(screen.getByTestId('use-example-task'));
    const roleSwitch = screen.getByTestId('role-switch');
    fireEvent.click(within(roleSwitch).getByText('主管'));
    fireEvent.click(screen.getByTestId('reject-button'));
    fireEvent.change(screen.getByLabelText('拒绝理由（可选）'), {
      target: { value: `${XSS_IMG} ${XSS_SCRIPT} ${XSS_SVG}` },
    });
    fireEvent.click(screen.getByTestId('confirm-reject'));

    const card = screen.getByTestId('approval-card');
    expect(card).toHaveTextContent(XSS_IMG);
    expect(card).toHaveTextContent(XSS_SCRIPT);
    expect(card).toHaveTextContent(XSS_SVG);
    assertNoInjectedMarkup(container);
  });
});
