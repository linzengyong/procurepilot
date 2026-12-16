export type DemoRole = 'employee' | 'manager' | 'finance';

export type ViewMode = 'workbench' | 'eval';

export type RightTab = 'graph' | 'policy';

export type ApprovalStatus = 'pending' | 'stale' | 'rejected' | 'expired' | 'approved';

export type RunStreamStatus = 'idle' | 'connecting' | 'streaming' | 'reconnecting' | 'done' | 'error';

export type ActionKind = 'approve' | 'reject' | 'reconfirm' | 'resume';

export type AuditUiStatus = 'loading' | 'valid' | 'invalid' | 'unavailable';

export type HealthUiStatus = 'loading' | 'ok' | 'unavailable';

export type NodeStatus =
  | 'pending'
  | 'running'
  | 'done'
  | 'policy_rejected'
  | 'awaiting_approval'
  | 'failed'
  | 'stale'
  | 'rejected'
  | 'expired'
  | 'paused';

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

export interface PolicyQuestion {
  id: string;
  question: string;
  hint: string;
}

export interface SampleTask {
  id: string;
  title: string;
  prompt: string;
  hint: string;
}

/* ------------------------------------------------------------------ API raw types */
export interface ApiErrorBody {
  error?: {
    error_type?: string;
    message?: string;
    retryable?: boolean;
    suggested_fix?: string;
    [key: string]: unknown;
  };
}

export interface HealthzResponse {
  status: string;
  database: string;
  redis: string;
  fixture: string;
}

export interface AuditVerifyResponse {
  valid: boolean;
  count: number;
  broken_at?: number;
  reason?: string;
}

export interface RunSnapshot {
  run_id: string;
  task: string;
  task_state: string;
  run_status: string;
  stop_reason: string | null;
  policy_version: string;
  created_at: string;
  updated_at: string;
}

export interface StepRecord {
  step_id: string;
  step_no: number;
  node: string;
  action: string;
  status: string;
  duration_ms: number | null;
  created_at: string;
  payload: Record<string, unknown>;
}

export interface ApprovalMeta {
  approval_id: string;
  decision: string;
  approver_id: string | null;
  reason: string | null;
  decided_at: string | null;
  expires_at: number;
  quote_version: number;
  amount: string;
}

export interface ApprovalCardShipping {
  recipient?: string | null;
  phone?: string | null;
  address_hash?: string | null;
  method?: string | null;
}

export interface ApprovalCardInvoice {
  type?: string | null;
  title?: string | null;
  tax_id?: string | null;
}

export interface ApprovalCardData {
  approval_id: string;
  run_id?: string;
  action?: string;
  merchant_id?: string | null;
  merchant_name?: string | null;
  sku?: string | null;
  product_name?: string | null;
  draft_id?: string | null;
  qty?: number | null;
  unit_price?: string | null;
  shipping_fee?: string | null;
  expected_total?: string | null;
  amount?: string | null;
  currency?: string | null;
  quote_version?: number | null;
  shipping?: ApprovalCardShipping | null;
  invoice?: ApprovalCardInvoice | null;
  reversibility?: string | null;
  idempotent?: boolean | null;
  requires_approval?: boolean | null;
  side_effect?: {
    description?: string | null;
    retry_policy?: string | null;
    reversibility?: string | null;
    idempotent?: boolean | null;
    requires_approval?: boolean | null;
  } | null;
  expected_result?: {
    description?: string | null;
    task_state?: string | null;
    auto_payment?: boolean | null;
  } | null;
  expires_at?: number | null;
  created_at?: string | null;
  requested_by?: string | null;
  status?: string | null;
  decision?: string | null;
  approver_id?: string | null;
  decided_at?: string | null;
  reason?: string | null;
  summary?: string | null;
}

export interface RecommendationData {
  merchant_id?: string | null;
  sku?: string | null;
  qty?: number | null;
  rationale?: string | null;
  name?: string | null;
  brand?: string | null;
  price?: string | null;
  stock?: number | null;
  warranty_months?: number | null;
  lead_time_days?: number | null;
  rating?: number | null;
  source_url?: string | null;
  observed_at?: string | null;
  policy_version?: string | null;
}

export interface DraftSummary {
  draft_id: string;
  merchant_id?: string | null;
  sku?: string | null;
  qty?: number | null;
  unit_price?: string | null;
  shipping_fee?: string | null;
  expected_total?: string | null;
  currency?: string | null;
  quote_version?: number | null;
  status?: string | null;
  created_at?: string | null;
}

export interface OrderSummary {
  order_id: string;
  status?: string | null;
  merchant_id?: string | null;
  sku?: string | null;
  qty?: number | null;
  unit_price?: string | null;
  expected_total?: string | null;
  currency?: string | null;
  quote_version?: number | null;
  created_at?: string | null;
}

export interface RunErrorInfo {
  error_type?: string;
  message?: string;
  retryable?: boolean;
}

export interface StepEventPayload {
  event_id: number;
  type: 'step';
  run_id: string;
  step: StepRecord;
}

export interface SnapshotPayload {
  event_id: number;
  type: 'snapshot';
  run_id: string;
  run: RunSnapshot;
  approval_card: ApprovalCardData | null;
  approval: ApprovalMeta | null;
  recommendation: RecommendationData | null;
  policy_citations: unknown[];
  draft: DraftSummary | null;
  order: OrderSummary | null;
  error: RunErrorInfo | null;
}

export interface DoneEventPayload {
  event_id: number;
  type: 'done';
  run_id: string;
  task_state: string;
  run_status: string;
  stop_reason: string | null;
}

export type RunEvent = StepEventPayload | SnapshotPayload | DoneEventPayload;

export interface CreateRunAsyncResponse {
  run_id: string;
  task_state: string;
  run_status: string;
  stop_reason: string | null;
  events_url: string;
  created_at: string;
}

export interface RunDetailResponse {
  run: RunSnapshot & {
    seed_version?: string;
    budget?: Record<string, unknown>;
    draft?: DraftSummary | null;
    order?: OrderSummary | null;
  };
  steps?: StepRecord[];
  approval?: ApprovalMeta | null;
  approval_card?: ApprovalCardData | null;
  order?: OrderSummary | null;
  policy_citations?: unknown[];
}

export interface RunListItem {
  run_id: string;
  task: string;
  task_state: string;
  run_status: string;
  stop_reason: string | null;
  draft?: DraftSummary | null;
  order?: OrderSummary | null;
  created_at: string;
  updated_at: string;
}

export interface RunListResponse {
  items: RunListItem[];
  count: number;
}

export interface PolicyQueryResponse {
  request_id?: string;
  question?: string;
  answerable?: boolean;
  abstained?: boolean;
  abstention_reason?: string | null;
  answer?: string;
  citations?: unknown[];
  policy_version?: string;
  corpus_version?: string;
  retrieval?: {
    top_k?: number;
    top_score?: number | null;
    hit_count?: number;
  };
  [key: string]: unknown;
}

export interface EvalSummarySectionSource {
  source: 'local_report' | 'snapshot';
  report: string;
  generated_at: string;
}

export interface EvalSummaryResponse {
  schema_version: string;
  source: 'local_reports' | 'snapshot' | 'mixed';
  source_label: string;
  ci: EvalSummarySectionSource & {
    mode: string;
    passed: number;
    total: number;
    gate_passed: boolean;
    by_category: Record<string, { passed: number; total: number }>;
    invariant_violations: number;
  };
  real: EvalSummarySectionSource & {
    mode: string;
    scope: string;
    passed: number;
    total: number;
    gate_passed: boolean;
    by_category: Record<string, { passed: number; total: number }>;
    invariant_violations: number;
  };
  rag: EvalSummarySectionSource & {
    mode: string;
    gate_passed: boolean;
    thresholds_met: boolean;
    recall_at_5: number;
    citation_accuracy: number;
    grounded_rate: number;
    abstention_rate: number;
    n_answerable: number;
    n_unanswerable: number;
    abstained: number;
    embedding: { provider: string; model: string; dimension: number };
    answerer: { provider: string; model: string };
  };
  scenarios: Array<{
    scenario: string;
    category: string;
    result: 'passed' | 'failed';
    duration_ms: number;
    tokens: number | null;
    note: string;
  }>;
  rag_cases: Array<{
    id: string;
    question: string;
    category: string;
    expected_answerable: boolean;
    answerable: boolean;
    abstained: boolean;
    abstention_reason: string | null;
    cited_chunk_ids: string[];
    citation_hit: boolean;
    grounded: boolean | null;
  }>;
}

/* ------------------------------------------------------------------ UI view models */
export interface ApprovalView {
  approvalId: string;
  runId: string;
  action: string;
  actionLabel: string;
  status: ApprovalStatus;
  productName: string;
  sku: string;
  qty: number | null;
  merchantName: string;
  merchantId: string;
  unitPrice: string;
  shippingFee: string;
  expectedTotal: string;
  currency: string;
  quoteVersion: number | null;
  newQuoteVersion?: number;
  shippingSummary: string;
  invoiceSummary: string;
  sideEffects: string[];
  sideEffectNote: string;
  expectedResult: string;
  expiresAt: number;
  expiresAtLabel: string;
  requestedBy: string;
  reason?: string;
  approvedBy?: string;
  decidedAtLabel?: string;
  orderId?: string;
  staleNote?: string;
  citationIds: string[];
}

export interface ProductView {
  name: string;
  brand?: string;
  sku: string;
  merchantId: string;
  merchantName: string;
  sourceLabel?: string;
  warrantyMonths?: number;
  unitPrice: string;
  shippingFee: string;
  expectedTotal: string;
  currency: string;
  qty: number | null;
  quoteVersion: number | null;
  rating?: number;
  leadTimeDays?: number;
  rationale?: string;
  policyValidated: boolean;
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

export interface ActiveRunState {
  runId: string | null;
  task: string;
  run: RunSnapshot | null;
  steps: StepRecord[];
  approvalCard: ApprovalCardData | null;
  approval: ApprovalMeta | null;
  recommendation: RecommendationData | null;
  policyCitations: PolicyCitation[];
  draft: DraftSummary | null;
  order: OrderSummary | null;
  error: RunErrorInfo | null;
  streamStatus: RunStreamStatus;
  lastEventId: number;
  actionBusy: ActionKind | null;
  actionError: string | null;
  loadError: string | null;
  staleInfo: {
    currentQuoteVersion?: number;
    currentExpectedTotal?: string;
  } | null;
}

export interface EvalScenarioRow {
  scenario: string;
  category: string;
  result: 'passed' | 'failed';
  durationMs: number;
  tokens: number | null;
  note: string;
}

export interface EvalRagRow {
  id: string;
  question: string;
  category: string;
  expectedAnswerable: boolean;
  answerable: boolean;
  abstained: boolean;
  abstentionReason: string | null;
  citedChunkIds: string[];
  citationHit: boolean;
  grounded: boolean | null;
}

export interface EvalSectionMeta {
  source: 'local_report' | 'snapshot';
  sourceLabel: string;
  report: string;
  generatedAt: string;
}

export interface EvalSummaryView {
  schemaVersion: string;
  source: 'local_reports' | 'snapshot' | 'mixed';
  sourceLabel: string;
  ci: EvalSectionMeta & {
    mode: string;
    passed: number;
    total: number;
    gatePassed: boolean;
    byCategory: Record<string, { passed: number; total: number }>;
    invariantViolations: number;
  };
  real: EvalSectionMeta & {
    mode: string;
    scope: string;
    passed: number;
    total: number;
    gatePassed: boolean;
    byCategory: Record<string, { passed: number; total: number }>;
    invariantViolations: number;
  };
  rag: EvalSectionMeta & {
    mode: string;
    gatePassed: boolean;
    thresholdsMet: boolean;
    recallAt5: number;
    citationAccuracy: number;
    groundedRate: number;
    abstentionRate: number;
    nAnswerable: number;
    nUnanswerable: number;
    abstained: number;
    embedding: { provider: string; model: string; dimension: number };
    answerer: { provider: string; model: string };
  };
  scenarios: EvalScenarioRow[];
  ragCases: EvalRagRow[];
}

export interface RecentRunView {
  runId: string;
  title: string;
  statusLabel: string;
  statusTone: 'amber' | 'red' | 'green' | 'neutral';
  timeLabel: string;
}
