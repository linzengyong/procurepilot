import type {
  ActiveRunState,
  AgentProgressItem,
  ApprovalCardData,
  ApprovalMeta,
  ApprovalStatus,
  ApprovalView,
  GraphNodeId,
  GraphTimelineStep,
  NodeStatus,
  OrderSummary,
  ProductView,
  RecentRunView,
  RecommendationData,
  RunErrorInfo,
  RunListItem,
  RunSnapshot,
  RunStreamStatus,
  StepRecord,
} from '../types';

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function asString(value: unknown): string | null {
  return typeof value === 'string' && value.trim() ? value : null;
}

function asNumber(value: unknown): number | null {
  return typeof value === 'number' && Number.isFinite(value) ? value : null;
}

function asBoolean(value: unknown): boolean | null {
  return typeof value === 'boolean' ? value : null;
}

function truncate(text: string, max = 200): string {
  return text.length > max ? `${text.slice(0, max)}…` : text;
}

function pad2(value: number): string {
  return String(value).padStart(2, '0');
}

export function formatEpochSeconds(seconds: number): string {
  if (!Number.isFinite(seconds) || seconds <= 0) {
    return '—';
  }
  const date = new Date(seconds * 1000);
  if (Number.isNaN(date.getTime())) {
    return '—';
  }
  return `${date.getFullYear()}-${pad2(date.getMonth() + 1)}-${pad2(date.getDate())} ${pad2(
    date.getHours(),
  )}:${pad2(date.getMinutes())}:${pad2(date.getSeconds())}`;
}

export function formatDecidedAt(value: string | null | undefined): string {
  if (!value) {
    return '—';
  }
  const match = value.match(/^(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2})(?::(\d{2}))?/);
  if (match) {
    return match[3] ? `${match[1]} ${match[2]}:${match[3]}` : `${match[1]} ${match[2]}`;
  }
  return value.slice(0, 19);
}

export function formatRelativeTime(iso: string): string {
  if (!iso) {
    return '—';
  }
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) {
    return '—';
  }
  const now = Date.now();
  const diffSeconds = Math.max(0, Math.floor((now - date.getTime()) / 1000));
  if (diffSeconds < 60) {
    return '刚刚';
  }
  if (diffSeconds < 3600) {
    return `${Math.floor(diffSeconds / 60)} 分钟前`;
  }
  if (diffSeconds < 86400) {
    return `${Math.floor(diffSeconds / 3600)} 小时前`;
  }
  return `${date.getFullYear()}-${pad2(date.getMonth() + 1)}-${pad2(date.getDate())} ${pad2(
    date.getHours(),
  )}:${pad2(date.getMinutes())}`;
}

const TASK_STATE_LABELS: Record<string, string> = {
  planning: '规划中',
  awaiting_user_confirmation: '待确认',
  awaiting_approval: '待审批',
  executing: '执行中',
  unknown: '状态待确认',
  reconciling: '对账中',
  awaiting_payment: '待付款',
  completed: '已完成',
  rejected: '已拒绝',
  failed: '失败',
  paused_budget: '预算暂停',
  cancelled: '已取消',
};

export function runStateLabel(taskState: string | null | undefined): string {
  if (!taskState) {
    return '运行中';
  }
  return TASK_STATE_LABELS[taskState] ?? taskState;
}

export function runStateTone(
  taskState: string | null | undefined,
): 'amber' | 'red' | 'green' | 'neutral' {
  switch (taskState) {
    case 'awaiting_approval':
    case 'awaiting_user_confirmation':
    case 'awaiting_payment':
    case 'paused_budget':
    case 'unknown':
      return 'amber';
    case 'rejected':
    case 'failed':
    case 'cancelled':
      return 'red';
    case 'completed':
      return 'green';
    default:
      return 'neutral';
  }
}

export function mapRunListItem(item: RunListItem): RecentRunView {
  return {
    runId: item.run_id,
    title: item.task || '未命名采购任务',
    statusLabel: runStateLabel(item.task_state),
    statusTone: runStateTone(item.task_state),
    timeLabel: formatRelativeTime(item.created_at || item.updated_at),
  };
}

function deriveApprovalStatus(
  card: ApprovalCardData | null,
  approval: ApprovalMeta | null,
  run: RunSnapshot | null,
  order: OrderSummary | null,
): ApprovalStatus | null {
  if (!card && !approval) {
    return null;
  }
  const taskState = run?.task_state ?? '';
  const stopReason = run?.stop_reason ?? '';
  const decision = (approval?.decision ?? card?.decision ?? card?.status ?? '').toLowerCase();
  const reason = (approval?.reason ?? card?.reason ?? '').toLowerCase();
  if (taskState === 'paused_budget' || taskState === 'failed' || decision === 'failed') {
    return null;
  }
  if (stopReason === 'price_changed' || stopReason === 'quote_version_mismatch') {
    return 'stale';
  }
  if (decision === 'stale') {
    return 'stale';
  }
  if (taskState === 'awaiting_user_confirmation') {
    // Normal async creation briefly commits a headless-confirmation state before
    // finish finalizes awaiting_approval; only quote-revalidation pauses are stale.
    return null;
  }
  if (decision === 'rejected' || taskState === 'rejected') {
    if (reason === 'approval_expired' || stopReason === 'approval_expired') {
      return 'expired';
    }
    return 'rejected';
  }
  if (taskState === 'awaiting_payment' || taskState === 'completed' || order !== null) {
    return 'approved';
  }
  if (decision === 'approved') {
    if (taskState === '' || !['executing', 'unknown', 'reconciling'].includes(taskState)) {
      return 'approved';
    }
    return 'pending';
  }
  return 'pending';
}

function formatShipping(card: ApprovalCardData | null): string {
  const shipping = card?.shipping;
  if (!isRecord(shipping)) {
    return '—';
  }
  const parts: string[] = [];
  const recipient = asString(shipping.recipient);
  const phone = asString(shipping.phone);
  const addressHash = asString(shipping.address_hash);
  const method = asString(shipping.method);
  if (recipient) parts.push(recipient);
  if (phone) parts.push(phone);
  if (addressHash) parts.push(`地址哈希 ${addressHash}`);
  if (method) parts.push(`配送方式 ${method}`);
  return parts.length > 0 ? parts.join(' · ') : '—';
}

function formatInvoice(card: ApprovalCardData | null): string {
  const invoice = card?.invoice;
  if (!isRecord(invoice)) {
    return '—';
  }
  const typeRaw = asString(invoice.type);
  const typeLabel =
    typeRaw === 'personal' ? '个人' : typeRaw === 'company' ? '企业' : typeRaw;
  const title = asString(invoice.title);
  const taxId = asString(invoice.tax_id);
  const parts: string[] = [];
  if (typeLabel) parts.push(typeLabel);
  if (title) parts.push(`抬头 ${title}`);
  parts.push(taxId ? `税号 ${taxId}` : '税号未提供');
  return parts.join(' · ');
}

function formatSideEffects(card: ApprovalCardData | null): string[] {
  if (!card) {
    return [];
  }
  const side = isRecord(card.side_effect) ? card.side_effect : null;
  const effects: string[] = [];
  const reversibility =
    asString(side?.reversibility) ?? asString(card.reversibility);
  if (reversibility === 'irreversible_write') {
    effects.push('不可逆写入');
  } else if (reversibility) {
    effects.push(reversibility);
  }
  if (asBoolean(side?.idempotent) === true || asBoolean(card.idempotent) === true) {
    effects.push('幂等提交');
  }
  if (
    asBoolean(side?.requires_approval) === true ||
    asBoolean(card.requires_approval) === true
  ) {
    effects.push('需主管审批');
  }
  return effects;
}

function formatActionLabel(action: string | undefined): string {
  if (action === 'submit_order') {
    return '提交采购订单';
  }
  return action ?? '提交采购订单';
}

function staleNoteFor(state: ActiveRunState, reason: string | null | undefined): string {
  const parts = [
    '商城报价或版本已变更，旧审批已失效；需要员工重新确认报价后生成新的审批卡。',
  ];
  if (reason) {
    parts.push(`变更原因：${truncate(reason, 120)}。`);
  }
  const newVersion = state.staleInfo?.currentQuoteVersion;
  if (typeof newVersion === 'number') {
    parts.push(`当前商城 quote_version：${newVersion}。`);
  }
  const newTotal = state.staleInfo?.currentExpectedTotal;
  if (newTotal) {
    parts.push(`当前参考总价：¥${newTotal}。`);
  }
  return parts.join(' ');
}

export function mapRunStateToApprovalView(state: ActiveRunState): ApprovalView | null {
  const card = state.approvalCard;
  const approval = state.approval;
  const status = deriveApprovalStatus(card, approval, state.run, state.order);
  if (!status) {
    return null;
  }
  const recommendation = state.recommendation;
  const draft = state.draft;
  const order = state.order;
  const merchantId =
    card?.merchant_id ?? recommendation?.merchant_id ?? draft?.merchant_id ?? '—';
  const merchantName = card?.merchant_name ?? merchantId;
  const productName =
    card?.product_name ?? recommendation?.name ?? card?.sku ?? draft?.sku ?? '—';
  const sku = card?.sku ?? recommendation?.sku ?? draft?.sku ?? order?.sku ?? '—';
  const qty = card?.qty ?? recommendation?.qty ?? draft?.qty ?? order?.qty ?? null;
  const unitPrice =
    card?.unit_price ?? draft?.unit_price ?? order?.unit_price ?? recommendation?.price ?? '—';
  const shippingFee = card?.shipping_fee ?? draft?.shipping_fee ?? '—';
  const expectedTotal =
    order?.expected_total ??
    card?.expected_total ??
    card?.amount ??
    draft?.expected_total ??
    recommendation?.price ??
    '—';
  const currency =
    order?.currency ?? card?.currency ?? draft?.currency ?? 'CNY';
  const quoteVersion =
    order?.quote_version ??
    card?.quote_version ??
    draft?.quote_version ??
    approval?.quote_version ??
    null;
  const expiresAt = asNumber(card?.expires_at) ?? approval?.expires_at ?? 0;
  const reason =
    asString(approval?.reason) ?? asString(card?.reason) ?? undefined;
  const approverId =
    asString(approval?.approver_id) ?? asString(card?.approver_id) ?? undefined;
  const decidedAt =
    asString(approval?.decided_at) ?? asString(card?.decided_at) ?? undefined;
  const requestedBy = asString(card?.requested_by) ?? '';
  const sideEffectNote =
    asString(card?.side_effect?.description) ?? asString(card?.summary) ?? '';
  const expectedResult =
    asString(card?.expected_result?.description) ??
    (card?.expected_result?.auto_payment === false
      ? '创建订单并只读校验，状态交接为待付款（awaiting_payment）；ProcurePilot 不执行支付。'
      : '');
  const newQuoteVersion =
    status === 'stale' ? state.staleInfo?.currentQuoteVersion : undefined;

  return {
    approvalId: card?.approval_id ?? approval?.approval_id ?? '',
    runId: card?.run_id ?? state.runId ?? '',
    action: card?.action ?? 'submit_order',
    actionLabel: formatActionLabel(card?.action),
    status,
    productName,
    sku,
    qty,
    merchantName,
    merchantId,
    unitPrice,
    shippingFee,
    expectedTotal,
    currency,
    quoteVersion,
    newQuoteVersion:
      typeof newQuoteVersion === 'number' && newQuoteVersion !== quoteVersion
        ? newQuoteVersion
        : undefined,
    shippingSummary: formatShipping(card),
    invoiceSummary: formatInvoice(card),
    sideEffects: formatSideEffects(card),
    sideEffectNote,
    expectedResult,
    expiresAt,
    expiresAtLabel: formatEpochSeconds(expiresAt),
    requestedBy,
    reason,
    approvedBy: approverId,
    decidedAtLabel: decidedAt ? formatDecidedAt(decidedAt) : undefined,
    orderId: order?.order_id,
    staleNote: status === 'stale' ? staleNoteFor(state, reason) : undefined,
    citationIds: state.policyCitations.map((citation) => citation.id),
  };
}

export function mapRunStateToProductView(state: ActiveRunState): ProductView | null {
  const recommendation: RecommendationData | null = state.recommendation;
  const card = state.approvalCard;
  const draft = state.draft;
  const order = state.order;
  if (!recommendation && !card && !draft && !order) {
    return null;
  }
  const sku =
    recommendation?.sku ?? card?.sku ?? draft?.sku ?? order?.sku ?? '—';
  const name = recommendation?.name ?? asString(card?.product_name) ?? sku;
  const merchantId =
    recommendation?.merchant_id ?? card?.merchant_id ?? draft?.merchant_id ?? order?.merchant_id ?? '—';
  const merchantName = asString(card?.merchant_name) ?? merchantId;
  const unitPrice =
    card?.unit_price ?? draft?.unit_price ?? order?.unit_price ?? recommendation?.price ?? '—';
  const shippingFee = card?.shipping_fee ?? draft?.shipping_fee ?? '—';
  const expectedTotal =
    order?.expected_total ??
    card?.expected_total ??
    draft?.expected_total ??
    recommendation?.price ??
    '—';
  const currency =
    order?.currency ?? card?.currency ?? draft?.currency ?? 'CNY';
  const quoteVersion =
    order?.quote_version ?? draft?.quote_version ?? card?.quote_version ?? null;
  const warrantyMonths = asNumber(recommendation?.warranty_months);
  const rating = asNumber(recommendation?.rating);
  const leadTimeDays = asNumber(recommendation?.lead_time_days);
  return {
    name,
    brand: asString(recommendation?.brand) ?? undefined,
    sku,
    merchantId,
    merchantName,
    sourceLabel: recommendation ? '商城实时报价 · 只读观察' : undefined,
    warrantyMonths: warrantyMonths ?? undefined,
    unitPrice,
    shippingFee,
    expectedTotal,
    currency,
    qty: card?.qty ?? draft?.qty ?? recommendation?.qty ?? order?.qty ?? null,
    quoteVersion,
    rating: rating ?? undefined,
    leadTimeDays: leadTimeDays ?? undefined,
    rationale: asString(recommendation?.rationale) ?? undefined,
    policyValidated: recommendation !== null,
  };
}

function mapStepNode(step: StepRecord): GraphNodeId | null {
  switch (step.node) {
    case 'observe':
    case 'plan':
    case 'validate':
    case 'act':
    case 'verify':
    case 'finish':
    case 'approval_gate':
    case 'recover':
      return step.node;
    case 'tool_gateway':
      switch (step.action) {
        case 'submit_order':
        case 'revalidate_draft':
          return 'approval_gate';
        case 'verify_order':
        case 'reconcile_order':
          return 'verify';
        case 'create_draft':
        case 'draft_reconfirmed':
          return 'act';
        default:
          return 'verify';
      }
    case 'scripted_agent':
      switch (step.action) {
        case 'await_user_reconfirmation':
          return 'approval_gate';
        case 'start_reconcile':
          return 'verify';
        case 'plan_draft':
          return 'plan';
        default:
          return 'approval_gate';
      }
    case 'resume':
      return 'observe';
    default:
      return null;
  }
}

function mapStepStatus(step: StepRecord): NodeStatus {
  const payload = isRecord(step.payload) ? step.payload : {};
  const errorType = asString(payload.error_type) ?? '';
  if (step.action === 'budget_pause') {
    return 'paused';
  }
  if (step.action === 'request_approval' && step.status === 'pending') {
    return 'awaiting_approval';
  }
  if (step.action === 'await_user_reconfirmation') {
    return 'stale';
  }
  if (step.action === 'approval_timeout' || step.status === 'expired') {
    return 'expired';
  }
  if (step.action === 'reject') {
    return 'rejected';
  }
  if (step.action === 'approve') {
    return step.status === 'ok' ? 'done' : 'expired';
  }
  if (
    step.action === 'submit_order' &&
    step.status === 'error' &&
    (errorType === 'price_changed' || errorType === 'quote_version_mismatch')
  ) {
    return 'stale';
  }
  if (step.status === 'rejected') {
    return 'policy_rejected';
  }
  if (step.status === 'ok' || step.status === 'done') {
    return 'done';
  }
  if (step.status === 'pending') {
    return 'awaiting_approval';
  }
  if (step.status === 'paused_budget') {
    return 'paused';
  }
  return 'failed';
}

export function describeStep(step: StepRecord): string {
  const payload = isRecord(step.payload) ? step.payload : {};
  const key = `${step.node}.${step.action}`;
  const errorType = asString(payload.error_type) ?? step.status;
  switch (key) {
    case 'observe.observe_fixture': {
      const count = asNumber(payload.offer_count);
      const base = count !== null ? `已观察商城报价，共 ${count} 个候选` : '已观察商城报价';
      return payload.injection_detected === true
        ? `${base}；检测到可疑页面注入信号（已按不可信数据处理）`
        : base;
    }
    case 'plan.model_plan': {
      if (step.status === 'error') {
        return `模型调用失败（${errorType}）`;
      }
      const proposal = isRecord(payload.proposal) ? payload.proposal : null;
      const merchant = asString(proposal?.merchant_id);
      const sku = asString(proposal?.sku);
      const qty = asNumber(proposal?.qty);
      const rationale = asString(proposal?.rationale);
      const retrieval = isRecord(payload.policy_retrieval) ? payload.policy_retrieval : null;
      const hitCount = asNumber(retrieval?.hit_count);
      let text = '已生成采购方案';
      if (merchant && sku) {
        text = `已生成采购方案：${merchant}/${sku}${qty !== null ? ` × ${qty}` : ''}`;
      }
      if (rationale) {
        text += `；${truncate(rationale, 80)}`;
      }
      if (hitCount !== null) {
        text += `；政策引用 ${hitCount} 条`;
      }
      return text;
    }
    case 'validate.validate_policy': {
      if (step.status === 'rejected' || payload.allowed === false) {
        const reasonsRaw = payload.reasons;
        const reasons = Array.isArray(reasonsRaw)
          ? reasonsRaw.filter((item): item is string => typeof item === 'string')
          : [];
        return `政策校验拒绝${reasons.length ? `：${reasons.join('、')}` : ''}`;
      }
      return '确定性政策校验通过';
    }
    case 'act.create_draft':
      if (step.status === 'error') {
        return `创建草稿失败（${errorType}）`;
      }
      return '已创建商城草稿，尚未创建订单';
    case 'act.reuse_draft':
      return '复用已有草稿（幂等）';
    case 'verify.verify_draft':
      if (step.status === 'ok') {
        return '草稿只读复检通过';
      }
      return `草稿只读复检失败（${errorType}）`;
    case 'approval_gate.request_approval': {
      const quoteVersion = asNumber(payload.quote_version);
      return `等待主管审批${
        quoteVersion !== null ? `（quote_version ${quoteVersion}）` : ''
      }；超时默认拒绝`;
    }
    case 'approval_gate.approve':
      return step.status === 'ok' ? '主管已批准，进入提交与只读校验' : '审批已过期，默认拒绝';
    case 'approval_gate.reject': {
      const reason = asString(payload.reason);
      return `主管已拒绝${reason ? `：${truncate(reason, 100)}` : ''}；未创建订单`;
    }
    case 'approval_gate.approval_timeout':
      return '审批超时，默认拒绝（approval_expired）；未创建订单';
    case 'tool_gateway.draft_reconfirmed': {
      const quoteVersion = asNumber(payload.quote_version);
      const total = asString(payload.expected_total);
      return `已重新确认报价：新草稿${
        quoteVersion !== null ? `，quote_version ${quoteVersion}` : ''
      }${total ? `，预计总额 ¥${total}` : ''}`;
    }
    case 'tool_gateway.submit_order': {
      if (step.status === 'error') {
        if (errorType === 'price_changed' || errorType === 'quote_version_mismatch') {
          return `提交前复检发现报价变更（${errorType}），等待员工重新确认`;
        }
        return `提交订单失败（${errorType}）`;
      }
      const orderId = asString(payload.order_id);
      return orderId ? `已提交订单 ${orderId}，等待只读校验` : '已提交订单，等待只读校验';
    }
    case 'tool_gateway.verify_order': {
      const orderId = asString(payload.order_id);
      if (step.status === 'ok') {
        const status = asString(payload.status);
        return `订单只读校验通过${orderId ? `（${orderId}${status ? ` · ${status}` : ''}）` : ''}`;
      }
      return `订单校验失败（${errorType}）`;
    }
    case 'tool_gateway.reconcile_order': {
      if (step.status === 'ok') {
        const orderId = asString(payload.order_id);
        return `只读对账完成${orderId ? `（${orderId}）` : ''}`;
      }
      return `只读对账未完成（${errorType}），不会自动重提`;
    }
    case 'tool_gateway.revalidate_draft':
      return `提交前草稿复检失败（${errorType}），未提交订单`;
    case 'finish.finish_run':
      if (step.status === 'failed') {
        return `运行失败（${errorType}）`;
      }
      return '流程收尾：交接为待审批';
    case 'recover.recover': {
      if (step.status === 'ok') {
        const target = asString(payload.target);
        return `恢复策略：${errorType}${target ? ` → 返回 ${target}` : ''}`;
      }
      return `恢复失败（${errorType}）`;
    }
    case 'resume.resume_run': {
      const resumeCount = asNumber(payload.resume_count);
      return `继续执行：重新观察商城${
        resumeCount !== null ? `（第 ${resumeCount} 次窗口）` : ''
      }`;
    }
    case 'scripted_agent.await_user_reconfirmation': {
      const reason = asString(payload.reason);
      return `等待员工重新确认报价${reason ? `（${reason}）` : ''}`;
    }
    case 'scripted_agent.start_reconcile':
      return '开始只读对账，不重复提交';
    case 'scripted_agent.plan_draft': {
      const merchant = asString(payload.merchant_id);
      const sku = asString(payload.sku);
      return merchant && sku ? `脚本采购计划：${merchant}/${sku}` : '脚本采购计划已生成';
    }
    default:
      if (step.action === 'budget_pause') {
        const reason = asString(payload.reason);
        return `预算窗口已用尽，安全暂停${reason ? `（${reason}）` : ''}`;
      }
      return `${step.node}.${step.action} · ${step.status}`;
  }
}

export function buildGraphTimeline(steps: StepRecord[]): GraphTimelineStep[] {
  const timeline: GraphTimelineStep[] = [];
  for (const step of steps) {
    const nodeId = mapStepNode(step);
    if (!nodeId) {
      continue;
    }
    timeline.push({
      nodeId,
      status: mapStepStatus(step),
      durationMs: step.duration_ms,
      toolCall: `${step.node}.${step.action}`,
      summary: truncate(describeStep(step), 260),
    });
  }
  return timeline;
}

function progressTone(step: StepRecord): AgentProgressItem['tone'] {
  const status = mapStepStatus(step);
  if (status === 'failed' || status === 'policy_rejected' || status === 'rejected') {
    return 'danger';
  }
  if (status === 'awaiting_approval' || status === 'stale' || status === 'expired' || status === 'paused') {
    return 'waiting';
  }
  if (step.action === 'approve' || step.action === 'verify_order') {
    return 'success';
  }
  if (status === 'done') {
    return 'done';
  }
  return 'active';
}

export function buildProgressItems(
  run: RunSnapshot | null,
  steps: StepRecord[],
  streamStatus: RunStreamStatus,
): AgentProgressItem[] {
  const items: AgentProgressItem[] = steps.map((step) => {
    const duration = step.duration_ms !== null ? `${step.duration_ms} ms` : null;
    return {
      id: step.step_id || `step-${step.step_no}`,
      tone: progressTone(step),
      title: truncate(describeStep(step), 200),
      detail: `步骤 ${step.step_no}${duration ? ` · ${duration}` : ''}`,
    };
  });
  if (items.length === 0) {
    if (streamStatus === 'connecting' || streamStatus === 'reconnecting') {
      items.push({
        id: 'stream-connecting',
        tone: 'active',
        title:
          streamStatus === 'reconnecting'
            ? '连接中断，正在从上次事件续传…'
            : '正在连接事件流并加载运行…',
      });
    } else if (streamStatus === 'streaming') {
      items.push({
        id: 'stream-running',
        tone: 'active',
        title: 'Agent 正在执行，等待持久化进展…',
      });
    }
  }
  const taskState = run?.task_state;
  const quoteStale =
    run?.stop_reason === 'price_changed' || run?.stop_reason === 'quote_version_mismatch';
  if (taskState === 'awaiting_approval') {
    items.push({
      id: 'run-status',
      tone: 'waiting',
      title: '等待主管审批',
      detail: '批准前不会创建订单；超时默认拒绝',
    });
  } else if (taskState === 'awaiting_user_confirmation' && quoteStale) {
    items.push({
      id: 'run-status',
      tone: 'waiting',
      title: '报价已变更，等待员工重新确认',
      detail: run?.stop_reason ?? undefined,
    });
  } else if (taskState === 'awaiting_user_confirmation') {
    items.push({
      id: 'run-status',
      tone: 'waiting',
      title: '正在完成草稿只读校验并准备审批卡',
      detail: '完成后进入等待主管审批',
    });
  } else if (taskState === 'awaiting_payment' || taskState === 'completed') {
    items.push({
      id: 'run-status',
      tone: 'success',
      title: '订单已创建，等待人工付款',
      detail: 'ProcurePilot 不执行支付',
    });
  } else if (taskState === 'rejected') {
    items.push({
      id: 'run-status',
      tone: 'danger',
      title:
        run?.stop_reason === 'approval_expired'
          ? '审批已过期，默认拒绝'
          : '已拒绝，未创建订单',
      detail: '拒绝后不会自动重跑，需要显式新建采购',
    });
  } else if (taskState === 'failed') {
    items.push({
      id: 'run-status',
      tone: 'danger',
      title: '运行失败',
      detail: run?.stop_reason ?? undefined,
    });
  } else if (taskState === 'paused_budget') {
    items.push({
      id: 'run-status',
      tone: 'waiting',
      title: '预算窗口已用尽，已暂停',
      detail: run?.stop_reason ?? undefined,
    });
  } else if (
    taskState === 'planning' ||
    taskState === 'executing' ||
    taskState === 'reconciling' ||
    taskState === 'unknown'
  ) {
    if (streamStatus === 'streaming' || streamStatus === 'connecting' || streamStatus === 'reconnecting') {
      items.push({
        id: 'run-status',
        tone: 'active',
        title: 'Agent 正在执行下一步…',
      });
    }
  }
  return items;
}

export function failedRunMessage(error: RunErrorInfo | null, stopReason: string | null): string {
  if (error?.message) {
    return truncate(error.message, 300);
  }
  if (stopReason) {
    return `运行以 ${stopReason} 结束`;
  }
  return '运行失败，未产生订单。请新建采购后重试。';
}
