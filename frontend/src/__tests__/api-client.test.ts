import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  ApiError,
  approveApproval,
  createAgentRunAsync,
  getEvalSummary,
  getRun,
  healthz,
  listRuns,
  normalizeClientError,
  queryPolicy,
  reconfirmRun,
  rejectApproval,
  resumeAgentRun,
  verifyAudit,
} from '../api';

interface Call {
  url: string;
  init: RequestInit;
}

function installFetch(
  handler: (url: string, init: RequestInit) => Response | Promise<Response>,
): Call[] {
  const calls: Call[] = [];
  const spy = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = typeof input === 'string' ? input : input.toString();
    const requestInit = init ?? {};
    calls.push({ url, init: requestInit });
    return handler(url, requestInit);
  });
  Object.defineProperty(globalThis, 'fetch', {
    writable: true,
    configurable: true,
    value: spy,
  });
  return calls;
}

function ok(body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status: 200,
    headers: { 'Content-Type': 'application/json' },
  });
}

function headersOf(init: RequestInit): Record<string, string> {
  const headers = (init.headers ?? {}) as Record<string, string>;
  return headers;
}

afterEach(() => {
  vi.restoreAllMocks();
});

describe('API client requests', () => {
  it('covers every endpoint with method, relative path, role header and body', async () => {
    const calls = installFetch(() => ok({ ok: true }));
    await healthz('employee');
    await verifyAudit('manager');
    await listRuns('finance', 20);
    await createAgentRunAsync('employee', { task: '采购手机' });
    await getRun('employee', 'run_abc');
    await approveApproval('manager', 'apr_abc');
    await rejectApproval('manager', 'apr_abc', '  当前不建议采购  ');
    await rejectApproval('manager', 'apr_abc2');
    await reconfirmRun('employee', 'run_abc');
    await resumeAgentRun('employee', 'run_abc');
    await queryPolicy('finance', '单笔预算上限是多少？');
    await getEvalSummary('employee');

    expect(calls[0]).toMatchObject({ url: '/healthz', init: { method: 'GET' } });
    expect(headersOf(calls[0].init)['X-Demo-User']).toBe('employee');
    expect(headersOf(calls[0].init).Accept).toBe('application/json');
    expect(calls[0].init.credentials).toBe('omit');

    expect(calls[1].url).toBe('/api/audit/verify');
    expect(headersOf(calls[1].init)['X-Demo-User']).toBe('manager');

    expect(calls[2].url).toBe('/api/runs?limit=20');
    expect(headersOf(calls[2].init)['X-Demo-User']).toBe('finance');

    expect(calls[3].url).toBe('/api/agent/runs/async');
    expect(calls[3].init.method).toBe('POST');
    expect(headersOf(calls[3].init)['Content-Type']).toBe('application/json');
    expect(JSON.parse(String(calls[3].init.body))).toEqual({ task: '采购手机' });

    expect(calls[4].url).toBe('/api/runs/run_abc');
    expect(calls[4].init.method).toBe('GET');

    expect(calls[5].url).toBe('/api/approvals/apr_abc/approve');
    expect(calls[5].init.method).toBe('POST');
    expect(calls[5].init.body).toBeUndefined();
    expect(headersOf(calls[5].init)['X-Demo-User']).toBe('manager');

    expect(calls[6].url).toBe('/api/approvals/apr_abc/reject');
    expect(calls[6].init.method).toBe('POST');
    expect(JSON.parse(String(calls[6].init.body))).toEqual({ reason: '当前不建议采购' });
    expect(calls[7].url).toBe('/api/approvals/apr_abc2/reject');
    expect(JSON.parse(String(calls[7].init.body))).toEqual({});

    expect(calls[8].url).toBe('/api/runs/run_abc/reconfirm');
    expect(calls[8].init.method).toBe('POST');
    expect(calls[9].url).toBe('/api/agent/runs/run_abc/resume');
    expect(calls[9].init.method).toBe('POST');
    expect(JSON.parse(String(calls[9].init.body))).toEqual({});
    expect(headersOf(calls[9].init)['X-Demo-User']).toBe('employee');

    expect(calls[10].url).toBe('/api/rag/policy/query');
    expect(calls[10].init.method).toBe('POST');
    expect(JSON.parse(String(calls[10].init.body))).toEqual({
      question: '单笔预算上限是多少？',
      top_k: 5,
    });
    expect(headersOf(calls[10].init)['X-Demo-User']).toBe('finance');

    expect(calls[11].url).toBe('/api/eval/summary');
    expect(calls[11].init.method).toBe('GET');
    expect(headersOf(calls[11].init)['X-Demo-User']).toBe('employee');
  });

  it('changes X-Demo-User with the current role and omits body headers for GET', async () => {
    const calls = installFetch(() => ok({ valid: true, count: 1 }));
    await verifyAudit('employee');
    await verifyAudit('manager');
    await verifyAudit('finance');
    expect(calls.map((call) => headersOf(call.init)['X-Demo-User'])).toEqual([
      'employee',
      'manager',
      'finance',
    ]);
    expect(headersOf(calls[0].init)['Content-Type']).toBeUndefined();
  });
});

describe('API client error normalization', () => {
  it.each([
    [401, 'demo_user_required', '演示身份缺失或无效'],
    [403, 'role_forbidden', '当前角色无权执行此操作'],
    [404, 'run_not_found', '未找到该采购运行'],
    [409, 'quote_version_mismatch', '报价已变更'],
    [422, 'validation_error', '请求参数校验失败'],
    [429, 'rate_limited', '操作过于频繁'],
    [500, 'internal_error', '后端服务暂时不可用'],
  ])('maps %i %s to a safe Chinese ApiError', async (status, errorType, fragment) => {
    installFetch(
      () =>
        new Response(
          JSON.stringify({
            error: {
              error_type: errorType,
              message: 'raw <html>stack trace /secret/key</html>',
              retryable: status === 429 || status >= 500,
              suggested_fix: 'fix it',
              current_quote_version: 2,
              current_expected_total: '3599.00',
            },
          }),
          { status, headers: { 'Content-Type': 'application/json' } },
        ),
    );
    await expect(getRun('employee', 'run_x')).rejects.toMatchObject({
      name: 'ApiError',
      status,
      errorType,
    });
    try {
      await getRun('employee', 'run_x');
    } catch (error) {
      expect(error).toBeInstanceOf(ApiError);
      const apiError = error as ApiError;
      expect(apiError.message).toContain(fragment);
      expect(apiError.message).not.toContain('<html>');
      expect(apiError.message).not.toContain('stack trace');
      expect(apiError.message).not.toContain('/secret/key');
      if (status === 409) {
        expect(apiError.extra.current_quote_version).toBe(2);
        expect(apiError.extra.current_expected_total).toBe('3599.00');
      }
    }
  });

  it('handles non-JSON error bodies without exposing HTML or stack traces', async () => {
    installFetch(
      () =>
        new Response('<html><body>Proxy error at /secret/path</body></html>', {
          status: 502,
          headers: { 'Content-Type': 'text/html' },
        }),
    );
    await expect(getEvalSummary('employee')).rejects.toMatchObject({
      status: 502,
      errorType: 'http_502',
    });
    try {
      await getEvalSummary('employee');
    } catch (error) {
      const apiError = error as ApiError;
      expect(apiError.message).toContain('后端服务暂时不可用');
      expect(apiError.message).not.toContain('Proxy error');
      expect(apiError.message).not.toContain('/secret/path');
      expect(apiError.retryable).toBe(true);
    }
  });

  it('normalizes network, timeout, abort and invalid JSON responses', async () => {
    installFetch(() => {
      throw new TypeError('fetch failed ECONNREFUSED');
    });
    await expect(healthz('employee')).rejects.toMatchObject({
      status: 0,
      errorType: 'network_error',
      retryable: true,
    });

    installFetch(() => {
      throw { name: 'TimeoutError' };
    });
    await expect(healthz('employee')).rejects.toMatchObject({
      status: 0,
      errorType: 'timeout',
      message: '请求超时，请稍后重试',
    });

    installFetch(() => {
      throw { name: 'AbortError' };
    });
    await expect(healthz('employee')).rejects.toMatchObject({
      status: 0,
      errorType: 'aborted',
    });

    installFetch(
      () =>
        new Response('not json at all', {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        }),
    );
    await expect(healthz('employee')).rejects.toMatchObject({
      errorType: 'invalid_response',
    });

    const normalized = normalizeClientError({ name: 'TimeoutError' });
    expect(normalized.errorType).toBe('timeout');
    expect(normalizeClientError(new TypeError('failed')).errorType).toBe(
      'network_error',
    );
  });

  it('preserves validation error details safely but not raw HTML', async () => {
    installFetch(
      () =>
        new Response(
          JSON.stringify({
            error: {
              error_type: 'validation_error',
              message: 'request validation failed',
              retryable: false,
              suggested_fix: 'fix request fields',
              details: [{ msg: '<script>alert(1)</script>' }],
            },
          }),
          { status: 422 },
        ),
    );
    try {
      await createAgentRunAsync('employee', { task: '' });
      throw new Error('should fail');
    } catch (error) {
      const apiError = error as ApiError;
      expect(apiError.message).toBe('请求参数校验失败，请检查输入后重试');
      expect(JSON.stringify(apiError)).not.toContain('<script>');
    }
  });
});
