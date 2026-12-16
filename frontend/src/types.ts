export type DemoRole = 'employee' | 'manager' | 'finance';

export type ViewMode = 'workbench' | 'eval';

export type RightTab = 'graph' | 'policy';

export type ApprovalStatus = 'pending' | 'stale' | 'rejected' | 'expired' | 'approved';

export type PreviewScenarioId = 'pending' | 'stale' | 'rejected' | 'expired' | 'approved';

export type NodeStatus =
  | 'pending'
  | 'running'
  | 'done'
  | 'policy_rejected'
  | 'awaiting_approval'
  | 'failed'
  | 'stale'
  | 'rejected'
  | 'expired';

export type GraphNodeId =
  | 'observe'
  | 'plan'
  | 'validate'
  | 'act'
  | 'verify'
  | 'finish'
  | 'approval_gate'
  | 'recover';

export interface PolicyCitation {
  id: string;
  sourceId: string;
  chunkId: string;
  title: string;
  version: string;
  status: 'active';
  score: number;
  effectiveDate: string;
  excerpt: string;
}

export interface PolicyAskResult {
  question: string;
  answerable: boolean;
  abstained: boolean;
  abstentionReason?: string;
  answer: string;
  citations: PolicyCitation[];
  retrieval?: {
    topK: number;
    topScore: number | null;
    hitCount: number;
  };
}

export interface PreviewPolicyQuestion {
  id: string;
  question: string;
  hint: string;
}

export interface PreviewProduct {
  name: string;
  brand: string;
  sku: string;
  merchantId: string;
  merchantName: string;
  sourceLabel: string;
  specs: string[];
  warrantyMonths: number;
  warrantyPolicyMinimumMonths: number;
  unitPrice: string;
  shippingFee: string;
  expectedTotal: string;
  currency: string;
  qty: number;
  quoteVersion: number;
}

export interface PreviewApproval {
  approvalId: string;
  runId: string;
  action: string;
  actionLabel: string;
  status: ApprovalStatus;
  productName: string;
  sku: string;
  qty: number;
  merchantName: string;
  merchantId: string;
  unitPrice: string;
  shippingFee: string;
  expectedTotal: string;
  currency: string;
  quoteVersion: number;
  shippingSummary: string;
  invoiceSummary: string;
  sideEffects: string[];
  sideEffectNote: string;
  expectedResult: string;
  expiresAtLabel: string;
  remainingLabel: string;
  requestedBy: string;
  reason?: string;
  approvedBy?: string;
  decidedAtLabel?: string;
  orderId?: string;
  staleNote?: string;
  newQuoteVersion?: number;
  citationIds: string[];
}

export interface AgentProgressItem {
  id: string;
  tone: 'done' | 'active' | 'waiting' | 'danger' | 'success';
  title: string;
  detail?: string;
}

export interface GraphTimelineStep {
  nodeId: GraphNodeId;
  status: NodeStatus;
  durationMs: number | null;
  toolCall: string;
  summary: string;
}

export interface PreviewScenario {
  id: PreviewScenarioId;
  title: string;
  relativeTime: string;
  statusLabel: string;
  statusTone: 'amber' | 'red' | 'green' | 'neutral';
  requestText: string;
  progress: AgentProgressItem[];
  approval: PreviewApproval;
  citationIds: string[];
  timeline: GraphTimelineStep[];
}

export interface PreviewSampleTask {
  id: PreviewScenarioId;
  title: string;
  hint: string;
}

export interface PreviewRecentRun {
  id: PreviewScenarioId;
  title: string;
  statusLabel: string;
  statusTone: 'amber' | 'red' | 'green' | 'neutral';
  timeLabel: string;
}

export interface GraphNodeMeta {
  id: GraphNodeId;
  name: string;
  label: string;
  description: string;
}

export interface ResolvedGraphNode extends GraphNodeMeta {
  status: NodeStatus;
  durationMs: number | null;
  toolCall: string;
  summary: string;
}

export interface EvalScenarioRow {
  scenario: string;
  category: 'happy' | 'rag' | 'recovery' | 'transient' | 'safety' | 'toctou';
  result: 'passed' | 'failed';
  durationMs: number;
  tokens: number | null;
  note: string;
}

export interface EvalRagRow {
  question: string;
  category: string;
  answerable: boolean;
  abstained: boolean;
  citationHit: string | null;
  grounded: boolean | null;
}

export interface EvalSummary {
  ciPassed: number;
  ciTotal: number;
  realAcceptancePassed: number;
  realAcceptanceTotal: number;
  ragRecallAt5: number;
  ragCitationAccuracy: number;
  ragGrounded: number;
  ragAbstention: number;
  ragAbstentionPassed: number;
  ragAbstentionTotal: number;
  ragSampleSize: string;
  sourceLabel: string;
}
