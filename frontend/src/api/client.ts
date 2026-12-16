import type {
  AuditVerifyResponse,
  CreateRunAsyncResponse,
  DemoRole,
  EvalSummaryResponse,
  HealthzResponse,
  PolicyQueryResponse,
  RunDetailResponse,
  RunListResponse,
} from '../types';

const DEFAULT_TIMEOUT_MS = 60_000;

const SAFE_EXTRA_KEYS = [
  'current_quote_version',
  'current_expected_total',
  'requested_expected_total',
  'existing_order_id',
  'max_quantity',
  'requested_quantity',
  'available_stock',
  'run_id',
  'task_state',
  'run_status',
  'approval_id',
  'decision',
  'approval_decision',
  'reason',
  'expires_at',
  'requester',
  'retry_after_seconds',
  'scope',
  'limit',
  'remaining',
  'field',
  'requested',
  'server_limit',
  'required_role',
  'actual_role',
] as const;

type ExtraValue = string | number | boolean | null;

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function scalar(value: unknown): ExtraValue | undefined {
  if (
    value === null ||
    typeof value === 'string' ||
    typeof value === 'number' ||
    typeof value === 'boolean'
  ) {
    if (typeof value === 'string') {
      return value.slice(0, 300);
    }
    return value;
  }
  return undefined;
}

function friendlyMessage(status: number, errorType: string): string {
  if (
    status === 401 ||
    errorType === 'demo_user_required' ||
    errorType === 'unknown_demo_user'
  ) {
    return '演示身份缺失或无效，请切换角色后重试';
  }
  if (status === 403 || errorType === 'role_forbidden') {
    return '当前角色无权执行此操作，请切换为对应角色后重试';
  }
  if (errorType === 'run_not_found') {
    return '未找到该采购运行，可能已被清理，请新建采购或从最近运行中重新选择';
  }
  if (errorType === 'approval_not_found') {
    return '未找到对应审批单，请刷新运行状态后重试';
  }
  if (errorType === 'quote_version_mismatch' || errorType === 'price_changed') {
    return '报价已变更，旧审批已失效，需要重新确认报价';
  }
  if (errorType === 'approval_expired') {
    return '审批已过期，已按默认拒绝处理';
  }
  if (errorType === 'approval_stale') {
    return '审批已失效，请重新确认报价';
  }
  if (errorType === 'approval_already_decided') {
    return '审批已被处理，请以最新运行状态为准';
  }
  if (errorType === 'approval_failed') {
    return '审批执行失败，请新建采购重新发起';
  }
  if (errorType === 'run_state_conflict') {
    return '当前运行状态不允许此操作，请刷新后重试';
  }
  if (errorType === 'run_dispatch_failed') {
    return '后台执行器暂不可用，运行已标记失败，请稍后重试';
  }
  if (errorType === 'fixture_unavailable') {
    return '商城服务暂时不可用，请稍后重试';
  }
  if (errorType.startsWith('policy_rag_')) {
    return '政策问答服务暂时不可用，请稍后重试';
  }
  if (errorType === 'model_not_configured' || errorType === 'model_auth_error') {
    return '模型服务未配置或鉴权失败，请联系管理员或稍后重试';
  }
  if (errorType === 'budget_exceeds_limit') {
    return '请求预算超过服务端上限，请调低预算后重试';
  }
  if (status === 404) {
    return '未找到请求的资源';
  }
  if (status === 422 || errorType === 'validation_error') {
    return '请求参数校验失败，请检查输入后重试';
  }
  if (status === 429 || errorType === 'rate_limited') {
    return '操作过于频繁，请稍后重试';
  }
  if (status === 400) {
    return '请求无效，请检查输入后重试';
  }
  if (status === 409) {
    return '请求与当前状态冲突，请刷新后重试';
  }
  if (status >= 500) {
    return '后端服务暂时不可用，请稍后重试';
  }
  return '请求失败，请稍后重试';
}

function inferRetryable(status: number, errorType: string): boolean {
  if (status === 429 || status >= 500) {
    return true;
  }
  if (errorType === 'rate_limited' || errorType === 'fixture_unavailable') {
    return true;
  }
  if (errorType === 'network_error' || errorType === 'timeout') {
    return true;
  }
  return false;
}

export class ApiError extends Error {
  readonly status: number;
  readonly errorType: string;
  readonly retryable: boolean;
  readonly suggestedFix: string;
  readonly extra: Record<string, ExtraValue>;

  constructor(options: {
    status: number;
    errorType: string;
    message?: string;
    retryable?: boolean;
    suggestedFix?: string;
    extra?: Record<string, ExtraValue>;
  }) {
    super(options.message ?? friendlyMessage(options.status, options.errorType));
    this.name = 'ApiError';
    this.status = options.status;
    this.errorType = options.errorType;
    this.retryable =
      options.retryable ?? inferRetryable(options.status, options.errorType);
    this.suggestedFix = options.suggestedFix ?? '';
    this.extra = options.extra ?? {};
  }
}

export function apiErrorFromBody(status: number, body: unknown): ApiError {
  const root = isRecord(body) ? body : null;
  const error = root && isRecord(root.error) ? root.error : null;
  const errorTypeRaw = error?.error_type;
  const errorType =
    typeof errorTypeRaw === 'string' && errorTypeRaw.trim()
      ? errorTypeRaw.trim().slice(0, 96)
      : `http_${status}`;
  const extra: Record<string, ExtraValue> = {};
  if (error) {
    for (const key of SAFE_EXTRA_KEYS) {
      const value = scalar(error[key]);
      if (value !== undefined) {
        extra[key] = value;
      }
    }
  }
  const retryable =
    typeof error?.retryable === 'boolean'
      ? error.retryable
      : inferRetryable(status, errorType);
  const suggestedFix =
    typeof error?.suggested_fix === 'string' ? error.suggested_fix.slice(0, 300) : '';
  return new ApiError({
    status,
    errorType,
    message: friendlyMessage(status, errorType),
    retryable,
    suggestedFix,
    extra,
  });
}

export async function apiErrorFromResponse(response: Response): Promise<ApiError> {
  let body: unknown = null;
  try {
    const parsed: unknown = await response.json();
    body = parsed;
  } catch {
    body = null;
  }
  return apiErrorFromBody(response.status, body);
}

export function normalizeClientError(error: unknown): ApiError {
  if (error instanceof ApiError) {
    return error;
  }
  const name =
    isRecord(error) && typeof error.name === 'string' ? error.name : '';
  if (name === 'TimeoutError') {
    return new ApiError({
      status: 0,
      errorType: 'timeout',
      message: '请求超时，请稍后重试',
      retryable: true,
    });
  }
  if (name === 'AbortError') {
    return new ApiError({
      status: 0,
      errorType: 'aborted',
      message: '请求已取消',
      retryable: false,
    });
  }
  return new ApiError({
    status: 0,
    errorType: 'network_error',
    message: '无法连接后端服务，请确认后端已启动并稍后重试',
    retryable: true,
  });
}

interface RequestOptions {
  method?: 'GET' | 'POST';
  role?: DemoRole;
  body?: unknown;
  signal?: AbortSignal;
  timeoutMs?: number;
}

async function requestJson<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const method = options.method ?? 'GET';
  const headers: Record<string, string> = {
    Accept: 'application/json',
  };
  if (options.role) {
    headers['X-Demo-User'] = options.role;
  }
  let bodyText: string | undefined;
  if (options.body !== undefined) {
    headers['Content-Type'] = 'application/json';
    bodyText = JSON.stringify(options.body);
  }

  const controller = new AbortController();
  let timedOut = false;
  const timeoutMs = options.timeoutMs ?? DEFAULT_TIMEOUT_MS;
  const timeoutId = window.setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, timeoutMs);
  const externalSignal = options.signal;
  const abortHandler = () => controller.abort();
  if (externalSignal) {
    if (externalSignal.aborted) {
      controller.abort();
    } else {
      externalSignal.addEventListener('abort', abortHandler, { once: true });
    }
  }

  try {
    const response = await fetch(path, {
      method,
      headers,
      body: bodyText,
      credentials: 'omit',
      signal: controller.signal,
    });
    if (!response.ok) {
      throw await apiErrorFromResponse(response);
    }
    if (response.status === 204) {
      return undefined as T;
    }
    try {
      const parsed: unknown = await response.json();
      return parsed as T;
    } catch {
      throw new ApiError({
        status: response.status,
        errorType: 'invalid_response',
        message: '后端返回了无法解析的响应，请稍后重试',
        retryable: true,
      });
    }
  } catch (error) {
    if (error instanceof ApiError) {
      throw error;
    }
    if (timedOut) {
      throw new ApiError({
        status: 0,
        errorType: 'timeout',
        message: '请求超时，请稍后重试',
        retryable: true,
      });
    }
    if (externalSignal?.aborted) {
      throw new ApiError({
        status: 0,
        errorType: 'aborted',
        message: '请求已取消',
        retryable: false,
      });
    }
    throw normalizeClientError(error);
  } finally {
    window.clearTimeout(timeoutId);
    externalSignal?.removeEventListener('abort', abortHandler);
  }
}

export async function healthz(role: DemoRole = 'employee'): Promise<HealthzResponse> {
  return requestJson<HealthzResponse>('/healthz', { method: 'GET', role });
}

export async function verifyAudit(role: DemoRole): Promise<AuditVerifyResponse> {
  return requestJson<AuditVerifyResponse>('/api/audit/verify', {
    method: 'GET',
    role,
  });
}

export async function listRuns(role: DemoRole, limit = 20): Promise<RunListResponse> {
  const bounded = Math.min(200, Math.max(1, Math.trunc(limit)));
  return requestJson<RunListResponse>(`/api/runs?limit=${bounded}`, {
    method: 'GET',
    role,
  });
}

export interface CreateRunInput {
  task: string;
  shipping?: Record<string, string>;
  invoice?: Record<string, string | null>;
  budget?: Record<string, number>;
}

export async function createAgentRunAsync(
  role: DemoRole,
  input: CreateRunInput,
): Promise<CreateRunAsyncResponse> {
  return requestJson<CreateRunAsyncResponse>('/api/agent/runs/async', {
    method: 'POST',
    role,
    body: { task: input.task, ...(input.shipping ? { shipping: input.shipping } : {}), ...(input.invoice ? { invoice: input.invoice } : {}), ...(input.budget ? { budget: input.budget } : {}) },
  });
}

export async function getRun(role: DemoRole, runId: string): Promise<RunDetailResponse> {
  return requestJson<RunDetailResponse>(
    `/api/runs/${encodeURIComponent(runId)}`,
    { method: 'GET', role },
  );
}

export async function approveApproval(
  role: DemoRole,
  approvalId: string,
): Promise<Record<string, unknown>> {
  return requestJson<Record<string, unknown>>(
    `/api/approvals/${encodeURIComponent(approvalId)}/approve`,
    { method: 'POST', role },
  );
}

export async function rejectApproval(
  role: DemoRole,
  approvalId: string,
  reason?: string,
): Promise<Record<string, unknown>> {
  const cleaned = typeof reason === 'string' ? reason.trim() : '';
  return requestJson<Record<string, unknown>>(
    `/api/approvals/${encodeURIComponent(approvalId)}/reject`,
    {
      method: 'POST',
      role,
      body: cleaned ? { reason: cleaned } : {},
    },
  );
}

export async function reconfirmRun(
  role: DemoRole,
  runId: string,
): Promise<Record<string, unknown>> {
  return requestJson<Record<string, unknown>>(
    `/api/runs/${encodeURIComponent(runId)}/reconfirm`,
    { method: 'POST', role },
  );
}

export async function resumeAgentRun(
  role: DemoRole,
  runId: string,
): Promise<Record<string, unknown>> {
  return requestJson<Record<string, unknown>>(
    `/api/agent/runs/${encodeURIComponent(runId)}/resume`,
    { method: 'POST', role, body: {} },
  );
}

export async function queryPolicy(
  role: DemoRole,
  question: string,
  topK = 5,
): Promise<PolicyQueryResponse> {
  return requestJson<PolicyQueryResponse>('/api/rag/policy/query', {
    method: 'POST',
    role,
    body: { question, top_k: topK },
  });
}

export async function getEvalSummary(role: DemoRole): Promise<EvalSummaryResponse> {
  return requestJson<EvalSummaryResponse>('/api/eval/summary', {
    method: 'GET',
    role,
  });
}
