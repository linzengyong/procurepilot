import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it } from 'vitest';
import App from '../App';
import { ApprovalCard } from '../components/ApprovalCard';
import { GraphListView } from '../components/RunGraph';
import { PolicyPanel } from '../components/PolicyPanel';
import { RecommendationCard } from '../components/RecommendationCard';
import { mapRunStateToApprovalView } from '../domain/runView';
import {
  makeActiveState,
  makePendingSnapshot,
  makePendingSteps,
  makePolicyGroundedResponse,
  makeRejectedSnapshot,
  stableStream,
} from '../test/fixtures';
import { MockApi } from '../test/mockApi';
import { renderWithProviders } from '../test/utils';
import type { PolicyCitation, ProductView } from '../types';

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

const MALICIOUS_CITATIONS: PolicyCitation[] = [
  {
    id: 'policy-v1-xss#chunk-0',
    sourceId: 'policy-v1-xss',
    chunkId: 'policy-v1-xss#chunk-0',
    title: XSS_IMG,
    version: 'v1',
    status: 'active',
    score: 0.9,
    effectiveDate: '2026-01-01',
    excerpt: XSS_SCRIPT,
  },
];

describe('XSS / injection rendering safety', () => {
  beforeEach(() => {
    delete (window as XssWindow).__xss;
  });

  it('renders malicious product and citation fields literally', () => {
    const product: ProductView = {
      name: XSS_IMG,
      brand: XSS_SCRIPT,
      sku: 'NS-A1',
      merchantId: 'northshop',
      merchantName: XSS_SVG,
      sourceLabel: XSS_IMG,
      unitPrice: '3299.00',
      shippingFee: '0.00',
      expectedTotal: '3299.00',
      currency: 'CNY',
      qty: 1,
      quoteVersion: 1,
      rationale: XSS_SCRIPT,
      policyValidated: true,
    };
    const { container } = renderWithProviders(
      <RecommendationCard
        product={product}
        citations={MALICIOUS_CITATIONS}
        citationIds={['policy-v1-xss#chunk-0']}
      />,
    );
    expect(screen.getAllByText(XSS_IMG).length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText(XSS_SCRIPT).length).toBeGreaterThanOrEqual(1);
    expect(container).toHaveTextContent(XSS_SVG);
    assertNoInjectedMarkup(container, true);
  });

  it('renders malicious approval fields, shipping details and rejection reason literally', () => {
    const pending = makePendingSnapshot();
    const pendingView = mapRunStateToApprovalView(makeActiveState(pending))!;
    const { container } = renderWithProviders(
      <ApprovalCard
        approval={{
          ...pendingView,
          productName: XSS_IMG,
          shippingSummary: XSS_SCRIPT,
          expectedResult: XSS_SVG,
          invoiceSummary: XSS_IMG,
          sideEffectNote: XSS_SCRIPT,
        }}
        role="employee"
        citations={MALICIOUS_CITATIONS}
        onApprove={() => undefined}
        onReject={() => undefined}
        onReconfirm={() => undefined}
      />,
    );
    expect(screen.getAllByText(XSS_IMG).length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText(XSS_SCRIPT).length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText(XSS_SVG).length).toBeGreaterThanOrEqual(1);
    assertNoInjectedMarkup(container, true);

    const rejected = makeRejectedSnapshot();
    const rejectedView = mapRunStateToApprovalView(makeActiveState(rejected))!;
    const rejectedRender = renderWithProviders(
      <ApprovalCard
        approval={{
          ...rejectedView,
          reason: `${XSS_IMG} ${XSS_SCRIPT} ${XSS_SVG}`,
        }}
        role="employee"
        citations={MALICIOUS_CITATIONS}
        onApprove={() => undefined}
        onReject={() => undefined}
        onReconfirm={() => undefined}
      />,
    );
    const rejectedCard = within(rejectedRender.container).getByTestId('approval-card');
    expect(rejectedCard).toHaveTextContent(XSS_IMG);
    expect(rejectedCard).toHaveTextContent(XSS_SCRIPT);
    expect(rejectedCard).toHaveTextContent(XSS_SVG);
    assertNoInjectedMarkup(rejectedRender.container);
  });

  it('renders malicious citation and policy answer text literally through the real API', async () => {
    const api = new MockApi();
    api.install();
    api.policy = {
      status: 200,
      body: makePolicyGroundedResponse({
        answer: XSS_SVG,
        citations: [
          {
            source_id: 'policy-v1-xss',
            title: XSS_IMG,
            version: 'v1',
            chunk_id: 'policy-v1-xss#chunk-0',
            chunk_index: 0,
            score: 0.9,
            effective_date: '2026-01-01',
            status: 'active',
            excerpt: XSS_SCRIPT,
          },
        ],
      }),
    };
    const { container } = renderWithProviders(
      <PolicyPanel
        role="employee"
        citations={MALICIOUS_CITATIONS}
        highlightedCitationId={null}
      />,
    );
    expect(screen.getAllByText(XSS_IMG).length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText(XSS_SCRIPT).length).toBeGreaterThanOrEqual(1);
    fireEvent.click(screen.getByTestId('ask-question-budget'));
    const grounded = await screen.findByTestId('policy-ask-grounded');
    expect(grounded).toHaveTextContent(XSS_SVG);
    expect(container.querySelector('img')).toBeNull();
    expect(container.querySelector('script')).toBeNull();
    expect((window as XssWindow).__xss).toBeUndefined();
  });

  it('renders malicious node details and tool calls literally in list view', () => {
    const nodes = [
      {
        id: 'observe' as const,
        name: 'Observe',
        label: '观察',
        description: 'desc',
        status: 'done' as const,
        durationMs: 120,
        toolCall: XSS_SCRIPT,
        summary: XSS_IMG,
      },
    ];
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

  it('renders malicious task/product/citation stream fields literally in the App', async () => {
    const api = new MockApi();
    api.install();
    const snapshot = makePendingSnapshot({
      run: {
        ...makePendingSnapshot().run,
        task: XSS_IMG,
      },
      recommendation: {
        ...makePendingSnapshot().recommendation!,
        name: XSS_SCRIPT,
        rationale: XSS_SVG,
        brand: XSS_IMG,
      },
      policy_citations: [
        {
          source_id: 'policy-v1-xss',
          title: XSS_IMG,
          version: 'v1',
          chunk_id: 'policy-v1-xss#chunk-0',
          chunk_index: 0,
          score: 0.9,
          effective_date: '2026-01-01',
          status: 'active',
          excerpt: XSS_SCRIPT,
        },
      ],
      approval_card: {
        ...makePendingSnapshot().approval_card!,
        product_name: XSS_SVG,
      },
    });
    api.queueStream(snapshot.run_id, stableStream(snapshot, makePendingSteps()));
    window.history.replaceState({}, '', '/?run=run_test_1');
    const { container } = renderWithProviders(<App />);
    await screen.findByTestId('approval-card');
    expect(screen.getByTestId('user-request')).toHaveTextContent(XSS_IMG);
    expect(screen.getAllByText(XSS_SCRIPT).length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText(XSS_SVG).length).toBeGreaterThanOrEqual(1);
    assertNoInjectedMarkup(container);
  });

  it('does not inject raw server error HTML into the UI', async () => {
    const api = new MockApi();
    api.install();
    api.createRun = {
      status: 500,
      body: {
        error: {
          error_type: 'internal_error',
          message: `${XSS_IMG} ${XSS_SCRIPT}`,
          retryable: false,
        },
      },
    };
    const { container } = renderWithProviders(<App />);
    await screen.findByTestId('empty-state');
    fireEvent.click(screen.getByTestId('use-example-task'));
    const error = await screen.findByTestId('action-error');
    expect(error).toHaveTextContent('后端服务暂时不可用，请稍后重试');
    expect(error).not.toHaveTextContent('<img');
    expect(error).not.toHaveTextContent('<script');
    await waitFor(() => expect(container.querySelector('img')).toBeNull());
    assertNoInjectedMarkup(container);
  });
});
