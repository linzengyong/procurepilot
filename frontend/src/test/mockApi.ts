import { vi } from 'vitest';
import { makeEvalResponse, makeRunListItem } from './fixtures';

export function jsonResponse(
  body: unknown,
  status = 200,
  headers: Record<string, string> = {},
): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json', ...headers },
  });
}

export function sseResponse(body: string, status = 200): Response {
  return new Response(body, {
    status,
    headers: {
      'Content-Type': 'text/event-stream; charset=utf-8',
      'Cache-Control': 'no-cache, no-transform',
      'X-Accel-Buffering': 'no',
    },
  });
}

export function errorResponse(
  status: number,
  errorType: string,
  extra: Record<string, unknown> = {},
): Response {
  return jsonResponse(
    {
      error: {
        error_type: errorType,
        message: 'error',
        retryable: status === 429 || status >= 500,
        suggested_fix: '',
        ...extra,
      },
    },
    status,
  );
}

export interface RecordedRequest {
  url: string;
  pathname: string;
  method: string;
  headers: Record<string, string>;
  body: unknown;
}

type StreamEntry = string | Response | ((ctx: RecordedRequest) => Response);

function normalizeHeaders(headers: HeadersInit | undefined): Record<string, string> {
  const result: Record<string, string> = {};
  if (!headers) {
    return result;
  }
  if (headers instanceof Headers) {
    headers.forEach((value, key) => {
      result[key.toLowerCase()] = value;
    });
    return result;
  }
  if (Array.isArray(headers)) {
    for (const [key, value] of headers) {
      result[key.toLowerCase()] = value;
    }
    return result;
  }
  for (const [key, value] of Object.entries(headers)) {
    result[key.toLowerCase()] = String(value);
  }
  return result;
}

interface MockActionResult {
  status: number;
  body: unknown;
}

export class MockApi {
  readonly requests: RecordedRequest[] = [];
  readonly streams = new Map<string, StreamEntry[]>();
  readonly eventsRequests: RecordedRequest[] = [];
  health: MockActionResult = {
    status: 200,
    body: { status: 'ok', database: 'ok', redis: 'ok', fixture: 'ok' },
  };
  audit: MockActionResult = { status: 200, body: { valid: true, count: 12 } };
  runsList: MockActionResult = {
    status: 200,
    body: { items: [makeRunListItem()], count: 1 },
  };
  createRun: MockActionResult = {
    status: 202,
    body: {
      run_id: 'run_test_1',
      task_state: 'planning',
      run_status: 'running',
      stop_reason: null,
      events_url: '/api/runs/run_test_1/events',
      created_at: '2026-12-16T05:00:00+00:00',
    },
  };
  getRun: MockActionResult = {
    status: 200,
    body: {
      run: {
        run_id: 'run_test_1',
        task: '',
        task_state: 'rejected',
        run_status: 'failed',
        stop_reason: 'approval_expired',
        policy_version: 'v1',
        created_at: '2026-12-16T05:00:00+00:00',
        updated_at: '2026-12-16T05:06:00+00:00',
      },
      steps: [],
      approval: null,
      approval_card: null,
      order: null,
      policy_citations: [],
    },
  };
  approve: MockActionResult = { status: 200, body: { task_state: 'awaiting_payment' } };
  reject: MockActionResult = { status: 200, body: { task_state: 'rejected' } };
  reconfirm: MockActionResult = { status: 200, body: { task_state: 'awaiting_approval' } };
  resume: MockActionResult = { status: 200, body: { task_state: 'awaiting_approval' } };
  policy:
    | MockActionResult
    | ((question: string) => MockActionResult | Promise<MockActionResult>) = {
    status: 200,
    body: {
      request_id: 'rag_test',
      question: '',
      answerable: false,
      abstained: true,
      abstention_reason: 'no_relevant_policy',
      answer: '',
      citations: [],
      retrieval: { top_k: 5, top_score: null, hit_count: 0 },
    },
  };
  evalSummary: MockActionResult | Promise<MockActionResult> = {
    status: 200,
    body: makeEvalResponse(),
  };
  fetchSpy: ReturnType<typeof vi.fn> | null = null;

  queueStream(runId: string, ...entries: StreamEntry[]): void {
    this.streams.set(runId, [...entries]);
  }

  install(): void {
    const spy = vi.fn(
      async (input: RequestInfo | URL, init?: RequestInit): Promise<Response> => {
        const url = typeof input === 'string' ? input : input.toString();
        const parsed = new URL(url, 'http://localhost:3000');
        const method = (init?.method ?? 'GET').toUpperCase();
        const headers = normalizeHeaders(init?.headers);
        let body: unknown = null;
        if (typeof init?.body === 'string') {
          try {
            body = JSON.parse(init.body);
          } catch {
            body = init.body;
          }
        }
        const ctx: RecordedRequest = {
          url,
          pathname: parsed.pathname,
          method,
          headers,
          body,
        };
        this.requests.push(ctx);
        return this.handle(ctx);
      },
    );
    this.fetchSpy = spy;
    Object.defineProperty(globalThis, 'fetch', {
      writable: true,
      configurable: true,
      value: spy,
    });
  }

  private action(result: MockActionResult): Response {
    return jsonResponse(result.body, result.status);
  }

  private async handle(ctx: RecordedRequest): Promise<Response> {
    const { pathname, method } = ctx;
    if (method === 'GET' && pathname === '/healthz') {
      return this.action(this.health);
    }
    if (method === 'GET' && pathname === '/api/audit/verify') {
      return this.action(this.audit);
    }
    if (method === 'GET' && pathname === '/api/runs') {
      return this.action(this.runsList);
    }
    if (method === 'POST' && pathname === '/api/agent/runs/async') {
      return this.action(this.createRun);
    }
    if (method === 'POST' && pathname === '/api/rag/policy/query') {
      const question =
        bodyString((ctx.body as Record<string, unknown> | null)?.question) ?? '';
      const result =
        typeof this.policy === 'function' ? this.policy(question) : this.policy;
      return this.action(await result);
    }
    if (method === 'GET' && pathname === '/api/eval/summary') {
      return this.action(await this.evalSummary);
    }
    let match = pathname.match(/^\/api\/runs\/([^/]+)\/events$/);
    if (method === 'GET' && match) {
      const runId = decodeURIComponent(match[1]);
      this.eventsRequests.push(ctx);
      const entries = this.streams.get(runId);
      if (!entries || entries.length === 0) {
        return errorResponse(404, 'run_not_found');
      }
      const entry = entries.length > 1 ? entries.shift()! : entries[0];
      if (typeof entry === 'string') {
        return sseResponse(entry);
      }
      if (typeof entry === 'function') {
        return entry(ctx);
      }
      return entry;
    }
    match = pathname.match(/^\/api\/approvals\/([^/]+)\/approve$/);
    if (method === 'POST' && match) {
      return this.action(this.approve);
    }
    match = pathname.match(/^\/api\/approvals\/([^/]+)\/reject$/);
    if (method === 'POST' && match) {
      return this.action(this.reject);
    }
    match = pathname.match(/^\/api\/runs\/([^/]+)\/reconfirm$/);
    if (method === 'POST' && match) {
      return this.action(this.reconfirm);
    }
    match = pathname.match(/^\/api\/agent\/runs\/([^/]+)\/resume$/);
    if (method === 'POST' && match) {
      return this.action(this.resume);
    }
    match = pathname.match(/^\/api\/runs\/([^/]+)$/);
    if (method === 'GET' && match) {
      return this.action(this.getRun);
    }
    return errorResponse(404, 'route_not_found');
  }

  callsTo(method: string, pathname: string): RecordedRequest[] {
    return this.requests.filter(
      (item) => item.method === method && item.pathname === pathname,
    );
  }

  findPath(method: string, pathname: string): RecordedRequest | undefined {
    return this.requests.find(
      (item) => item.method === method && item.pathname === pathname,
    );
  }
}

function bodyString(value: unknown): string | null {
  return typeof value === 'string' ? value : null;
}

export async function waitFor(assertion: () => void, timeoutMs = 2000): Promise<void> {
  const deadline = Date.now() + timeoutMs;
  let lastError: unknown;
  while (Date.now() < deadline) {
    try {
      assertion();
      return;
    } catch (error) {
      lastError = error;
      await new Promise((resolve) => window.setTimeout(resolve, 10));
    }
  }
  throw lastError;
}
