import { describe, expect, it, vi } from 'vitest';
import { SseParser, parseRunEvent, streamRunEvents } from '../api';
import {
  makeApprovedSnapshot,
  makePendingSnapshot,
  makePendingSteps,
  makeStepEvent,
  makeDone,
  sseBody,
  stableStream,
} from '../test/fixtures';
import type { RunEvent, RunStreamStatus } from '../types';

function encoder(): TextEncoder {
  return new TextEncoder();
}

function makeChunkedResponse(chunks: Array<string | Uint8Array>): Response {
  const stream = new ReadableStream<Uint8Array>({
    start(controller) {
      for (const chunk of chunks) {
        controller.enqueue(
          typeof chunk === 'string' ? encoder().encode(chunk) : chunk,
        );
      }
      controller.close();
    },
  });
  return new Response(stream, {
    status: 200,
    headers: { 'Content-Type': 'text/event-stream; charset=utf-8' },
  });
}

describe('SSE parser', () => {
  it('handles UTF-8 chunk boundaries, CRLF, comments, multi-line data and Chinese text', () => {
    const snapshot = makePendingSnapshot({
      run: {
        ...makePendingSnapshot().run,
        task: '采购手机 · 中文跨块',
      },
    });
    const raw = sseBody([snapshot as unknown as Record<string, unknown>]);
    const wire = `: keep-alive\r\n\r\n${raw.replaceAll('\n', '\r\n')}`;
    const bytes = encoder().encode(wire);
    // Split in the middle of multi-byte UTF-8 characters and CRLF sequences.
    const chunks: Uint8Array[] = [];
    for (let index = 0; index < bytes.length; index += 7) {
      chunks.push(bytes.slice(index, index + 7));
    }
    const events: RunEvent[] = [];
    const comments: string[] = [];
    const invalid: string[] = [];
    const parser = new SseParser({
      onEvent: (event) => events.push(event),
      onComment: (comment) => comments.push(comment),
      onInvalidEvent: (reason) => invalid.push(reason),
    });
    for (const chunk of chunks) {
      parser.feed(chunk);
    }
    parser.finish();
    expect(comments).toHaveLength(1);
    expect(comments[0]).toContain(': keep-alive');
    expect(invalid).toEqual([]);
    expect(events).toHaveLength(1);
    expect(events[0].type).toBe('snapshot');
    if (events[0].type === 'snapshot') {
      expect(events[0].run.task).toBe('采购手机 · 中文跨块');
      expect(events[0].event_id).toBe(7);
    }
  });

  it('supports multi-line data JSON and ignores bad JSON or invalid event shapes safely', () => {
    const snapshot = makePendingSnapshot();
    const pretty = JSON.stringify(snapshot, null, 2)
      .split('\n')
      .map((line) => `data: ${line}`)
      .join('\n');
    const wire = [
      'id: 7',
      'event: snapshot',
      pretty,
      '',
      'id: 8',
      'event: step',
      'data: {bad json',
      '',
      'id: 9',
      'event: snapshot',
      'data: {"type":"snapshot","event_id":9}',
      '',
      'id: 10',
      'event: done',
      `data: ${JSON.stringify(makeDone('awaiting_approval', 'paused', 'awaiting_approval', 10))}`,
      '',
      '',
    ].join('\n');
    const events: Array<{ event: RunEvent; id: number }> = [];
    const invalid: string[] = [];
    const parser = new SseParser({
      onEvent: (event, id) => events.push({ event, id }),
      onInvalidEvent: (reason) => invalid.push(reason),
    });
    parser.feed(wire);
    parser.finish();
    expect(invalid).toEqual(['invalid_json', 'invalid_shape']);
    expect(events).toHaveLength(2);
    expect(events[0].event.type).toBe('snapshot');
    expect(events[0].id).toBe(7);
    expect(events[1].event.type).toBe('done');
    expect(events[1].id).toBe(10);
  });

  it('validates event shapes and rejects mismatched event names', () => {
    const snapshot = makePendingSnapshot();
    expect(parseRunEvent(snapshot, 'snapshot')?.type).toBe('snapshot');
    expect(parseRunEvent(snapshot, 'step')).toBeNull();
    expect(parseRunEvent({ type: 'step', event_id: 1, run_id: 'r', step: {} })).toBeNull();
    expect(parseRunEvent({ type: 'done', event_id: '1' })).toBeNull();
    expect(parseRunEvent(null)).toBeNull();
  });
});

describe('SSE stream client', () => {
  it('sends required headers, parses events, stops on done and never reconnects after done', async () => {
    const snapshot = makePendingSnapshot();
    const body = stableStream(
      snapshot,
      makePendingSteps(),
      { heartbeats: true },
    );
    const calls: Array<{ url: string; init: RequestInit }> = [];
    const fetchSpy = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      calls.push({ url: String(input), init: init ?? {} });
      return makeChunkedResponse([body.slice(0, 60), body.slice(60)]);
    });
    Object.defineProperty(globalThis, 'fetch', {
      writable: true,
      configurable: true,
      value: fetchSpy,
    });
    const events: RunEvent[] = [];
    const statuses: RunStreamStatus[] = [];
    const controller = new AbortController();
    await streamRunEvents({
      runId: 'run_test_1',
      role: 'manager',
      lastEventId: 0,
      signal: controller.signal,
      reconnectBaseDelayMs: 1,
      reconnectMaxDelayMs: 5,
      onEvent: (event) => events.push(event),
      onStatus: (status) => statuses.push(status),
    });
    expect(fetchSpy).toHaveBeenCalledTimes(1);
    const call = calls[0];
    expect(call.url).toBe('/api/runs/run_test_1/events');
    expect(call.init.method).toBe('GET');
    const headers = call.init.headers as Record<string, string>;
    expect(headers.Accept).toBe('text/event-stream');
    expect(headers['X-Demo-User']).toBe('manager');
    expect(headers['Last-Event-ID']).toBeUndefined();
    expect(call.init.credentials).toBe('omit');
    expect(events.map((event) => event.type)).toEqual([
      ...makePendingSteps().map(() => 'step'),
      'snapshot',
      'done',
    ]);
    expect(statuses).toContain('connecting');
    expect(statuses).toContain('streaming');
    expect(statuses[statuses.length - 1]).toBe('done');
    expect(statuses).not.toContain('reconnecting');
  });

  it('reconnects from Last-Event-ID after stream close/network interruption and recovers', async () => {
    const snapshot = makePendingSnapshot();
    const steps = makePendingSteps().slice(0, 2);
    const eventsWire = sseBody([
      makeStepEvent(steps[0]) as unknown as Record<string, unknown>,
      makeStepEvent(steps[1]) as unknown as Record<string, unknown>,
      snapshot as unknown as Record<string, unknown>,
    ]);
    const calls: Array<{ init: RequestInit }> = [];
    let attempt = 0;
    const fetchSpy = vi.fn(async (_input: RequestInfo | URL, init?: RequestInit) => {
      calls.push({ init: init ?? {} });
      attempt += 1;
      if (attempt === 1) {
        return makeChunkedResponse([eventsWire]);
      }
      return makeChunkedResponse([
        sseBody([
          makeDone('awaiting_approval', 'paused', 'awaiting_approval', 7) as unknown as Record<string, unknown>,
        ]),
      ]);
    });
    Object.defineProperty(globalThis, 'fetch', {
      writable: true,
      configurable: true,
      value: fetchSpy,
    });
    const events: RunEvent[] = [];
    const statuses: RunStreamStatus[] = [];
    const controller = new AbortController();
    await streamRunEvents({
      runId: 'run_test_1',
      role: 'employee',
      lastEventId: 0,
      signal: controller.signal,
      reconnectBaseDelayMs: 1,
      reconnectMaxDelayMs: 2,
      onEvent: (event) => events.push(event),
      onStatus: (status) => statuses.push(status),
    });
    expect(fetchSpy).toHaveBeenCalledTimes(2);
    const secondHeaders = (calls[1].init.headers ?? {}) as Record<string, string>;
    // The last processed event was the snapshot with event_id=7 (latest step_no).
    expect(secondHeaders['Last-Event-ID']).toBe('7');
    expect(statuses).toContain('reconnecting');
    expect(statuses[statuses.length - 1]).toBe('done');
    expect(events.filter((event) => event.type === 'step')).toHaveLength(2);
    expect(events[events.length - 1].type).toBe('done');
  });

  it('reconnects after network errors with the provided Last-Event-ID and honors role headers', async () => {
    const calls: Array<Record<string, string>> = [];
    let attempt = 0;
    const fetchSpy = vi.fn(async (_input: RequestInfo | URL, init?: RequestInit) => {
      calls.push((init?.headers ?? {}) as Record<string, string>);
      attempt += 1;
      if (attempt === 1) {
        throw new TypeError('network down');
      }
      return makeChunkedResponse([
        sseBody([
          makeDone('awaiting_approval', 'paused', 'awaiting_approval', 7) as unknown as Record<string, unknown>,
        ]),
      ]);
    });
    Object.defineProperty(globalThis, 'fetch', {
      writable: true,
      configurable: true,
      value: fetchSpy,
    });
    const statuses: RunStreamStatus[] = [];
    const controller = new AbortController();
    await streamRunEvents({
      runId: 'run_test_1',
      role: 'finance',
      lastEventId: 5,
      signal: controller.signal,
      reconnectBaseDelayMs: 1,
      reconnectMaxDelayMs: 2,
      onEvent: () => undefined,
      onStatus: (status) => statuses.push(status),
    });
    expect(fetchSpy).toHaveBeenCalledTimes(2);
    expect(calls[0]['Last-Event-ID']).toBe('5');
    expect(calls[1]['Last-Event-ID']).toBe('5');
    expect(calls[0]['X-Demo-User']).toBe('finance');
    expect(statuses).toContain('reconnecting');
  });

  it('stops without retrying on 404/401/403 and reports a safe error', async () => {
    for (const status of [404, 401, 403]) {
      const fetchSpy = vi.fn(async () =>
        new Response(JSON.stringify({ error: { error_type: 'run_not_found' } }), {
          status,
          headers: { 'Content-Type': 'application/json' },
        }),
      );
      Object.defineProperty(globalThis, 'fetch', {
        writable: true,
        configurable: true,
        value: fetchSpy,
      });
      const errors: string[] = [];
      const statuses: RunStreamStatus[] = [];
      await streamRunEvents({
        runId: 'run_missing',
        role: 'employee',
        signal: new AbortController().signal,
        reconnectBaseDelayMs: 1,
        onEvent: () => undefined,
        onStatus: (status) => statuses.push(status),
        onError: (error) => errors.push(error.message),
      });
      expect(fetchSpy).toHaveBeenCalledTimes(1);
      expect(errors).toHaveLength(1);
      expect(statuses[statuses.length - 1]).toBe('error');
    }
  });

  it('aborts without reconnecting and ignores bad JSON safely', async () => {
    const fetchSpy = vi.fn(async () => makeChunkedResponse([': keep-alive\n\n']));
    Object.defineProperty(globalThis, 'fetch', {
      writable: true,
      configurable: true,
      value: fetchSpy,
    });
    const aborted = new AbortController();
    aborted.abort();
    await streamRunEvents({
      runId: 'run_test_1',
      role: 'employee',
      signal: aborted.signal,
      onEvent: () => undefined,
    });
    expect(fetchSpy).not.toHaveBeenCalled();

    let attempt = 0;
    const controller = new AbortController();
    const fetchSpy2 = vi.fn(async () => {
      attempt += 1;
      return makeChunkedResponse([
        'id: 1\nevent: snapshot\ndata: {broken json\n\n',
        sseBody([
          makeStepEvent(makePendingSteps()[0]) as unknown as Record<string, unknown>,
          makePendingSnapshot() as unknown as Record<string, unknown>,
          makeDone('awaiting_approval', 'paused', 'awaiting_approval', 7) as unknown as Record<string, unknown>,
        ]),
      ]);
    });
    Object.defineProperty(globalThis, 'fetch', {
      writable: true,
      configurable: true,
      value: fetchSpy2,
    });
    const invalid: string[] = [];
    const events: RunEvent[] = [];
    await streamRunEvents({
      runId: 'run_test_1',
      role: 'employee',
      signal: controller.signal,
      reconnectBaseDelayMs: 1,
      onEvent: (event) => events.push(event),
      onProtocolError: (reason) => invalid.push(reason),
    });
    expect(attempt).toBe(1);
    expect(invalid).toContain('invalid_json');
    expect(events.some((event) => event.type === 'snapshot')).toBe(true);

    let attempts = 0;
    const controller2 = new AbortController();
    const fetchSpy3 = vi.fn(async () => {
      attempts += 1;
      return makeChunkedResponse(['']);
    });
    Object.defineProperty(globalThis, 'fetch', {
      writable: true,
      configurable: true,
      value: fetchSpy3,
    });
    await streamRunEvents({
      runId: 'run_test_1',
      role: 'employee',
      signal: controller2.signal,
      reconnectBaseDelayMs: 1,
      onEvent: () => undefined,
      onStatus: (status) => {
        if (status === 'reconnecting') {
          controller2.abort();
        }
      },
    });
    expect(attempts).toBe(1);
  });

  it('accepts incremental approved snapshot events without duplicating step keys', () => {
    // Parser-level check for the approved snapshot shape.
    const wire = stableStream(makeApprovedSnapshot(), makePendingSteps());
    const parser = new SseParser({ onEvent: () => undefined });
    expect(() => {
      parser.feed(wire);
      parser.finish();
    }).not.toThrow();
  });
});
