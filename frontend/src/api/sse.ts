import {
  ApiError,
  apiErrorFromResponse,
  normalizeClientError,
} from './client';
import type {
  DemoRole,
  DoneEventPayload,
  RunEvent,
  RunStreamStatus,
  SnapshotPayload,
  StepEventPayload,
} from '../types';

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function isFiniteNumber(value: unknown): value is number {
  return typeof value === 'number' && Number.isFinite(value);
}

function isString(value: unknown): value is string {
  return typeof value === 'string';
}

function isValidStepPayload(value: unknown): value is StepEventPayload {
  if (!isRecord(value)) {
    return false;
  }
  if (value.type !== 'step' || !isFiniteNumber(value.event_id) || !isString(value.run_id)) {
    return false;
  }
  const step = value.step;
  if (!isRecord(step)) {
    return false;
  }
  return (
    isString(step.step_id) &&
    isFiniteNumber(step.step_no) &&
    isString(step.node) &&
    isString(step.action) &&
    isString(step.status) &&
    isRecord(step.payload) &&
    (step.duration_ms === null || isFiniteNumber(step.duration_ms))
  );
}

function isValidSnapshotPayload(value: unknown): value is SnapshotPayload {
  if (!isRecord(value)) {
    return false;
  }
  if (value.type !== 'snapshot' || !isFiniteNumber(value.event_id) || !isString(value.run_id)) {
    return false;
  }
  const run = value.run;
  if (
    !isRecord(run) ||
    !isString(run.run_id) ||
    !isString(run.task_state) ||
    !isString(run.run_status)
  ) {
    return false;
  }
  return (
    (value.approval_card === null || isRecord(value.approval_card)) &&
    (value.approval === null || isRecord(value.approval)) &&
    (value.recommendation === null || isRecord(value.recommendation)) &&
    Array.isArray(value.policy_citations) &&
    (value.draft === null || isRecord(value.draft)) &&
    (value.order === null || isRecord(value.order)) &&
    (value.error === null || isRecord(value.error))
  );
}

function isValidDonePayload(value: unknown): value is DoneEventPayload {
  if (!isRecord(value)) {
    return false;
  }
  return (
    value.type === 'done' &&
    isFiniteNumber(value.event_id) &&
    isString(value.run_id) &&
    isString(value.task_state) &&
    isString(value.run_status) &&
    (value.stop_reason === null || isString(value.stop_reason))
  );
}

export function parseRunEvent(value: unknown, eventName?: string): RunEvent | null {
  let parsed: unknown = value;
  if (isValidStepPayload(parsed)) {
    if (eventName && eventName !== 'step') {
      return null;
    }
    return parsed;
  }
  if (isValidSnapshotPayload(parsed)) {
    if (eventName && eventName !== 'snapshot') {
      return null;
    }
    return parsed;
  }
  if (isValidDonePayload(parsed)) {
    if (eventName && eventName !== 'done') {
      return null;
    }
    return parsed;
  }
  return null;
}

export interface SseParserCallbacks {
  onEvent: (event: RunEvent, eventId: number) => void;
  onComment?: (comment: string) => void;
  onInvalidEvent?: (reason: string) => void;
}

export class SseParser {
  private buffer = '';
  private readonly decoder = new TextDecoder('utf-8');
  private eventName = '';
  private dataLines: string[] = [];
  private eventId: number | null = null;
  private sawEventId = false;

  constructor(private readonly callbacks: SseParserCallbacks) {}

  feed(chunk: Uint8Array | string): void {
    const text =
      typeof chunk === 'string'
        ? chunk
        : this.decoder.decode(chunk, { stream: true });
    this.buffer += text;
    this.drainLines();
  }

  finish(): void {
    const tail = this.decoder.decode();
    if (tail) {
      this.buffer += tail;
    }
    this.drainLines();
    if (this.buffer.length > 0) {
      let line = this.buffer;
      this.buffer = '';
      if (line.endsWith('\r')) {
        line = line.slice(0, -1);
      }
      this.processLine(line);
    }
    this.dispatch();
  }

  private drainLines(): void {
    let newlineIndex = this.buffer.indexOf('\n');
    while (newlineIndex >= 0) {
      let line = this.buffer.slice(0, newlineIndex);
      this.buffer = this.buffer.slice(newlineIndex + 1);
      if (line.endsWith('\r')) {
        line = line.slice(0, -1);
      }
      this.processLine(line);
      newlineIndex = this.buffer.indexOf('\n');
    }
  }

  private processLine(line: string): void {
    if (line === '') {
      this.dispatch();
      return;
    }
    if (line.startsWith(':')) {
      this.callbacks.onComment?.(line);
      return;
    }
    const colon = line.indexOf(':');
    const field = colon === -1 ? line : line.slice(0, colon);
    let value = colon === -1 ? '' : line.slice(colon + 1);
    if (value.startsWith(' ')) {
      value = value.slice(1);
    }
    if (field === 'event') {
      this.eventName = value;
    } else if (field === 'data') {
      this.dataLines.push(value);
    } else if (field === 'id') {
      if (/^\d+$/.test(value)) {
        this.eventId = Number(value);
        this.sawEventId = true;
      }
    }
  }

  private dispatch(): void {
    const rawData = this.dataLines.join('\n');
    const eventName = this.eventName;
    const eventId = this.eventId;
    const hasId = this.sawEventId;
    this.eventName = '';
    this.dataLines = [];
    this.eventId = null;
    this.sawEventId = false;
    if (!rawData) {
      return;
    }
    let parsed: unknown;
    try {
      parsed = JSON.parse(rawData);
    } catch {
      this.callbacks.onInvalidEvent?.('invalid_json');
      return;
    }
    const event = parseRunEvent(parsed, eventName);
    if (!event) {
      this.callbacks.onInvalidEvent?.('invalid_shape');
      return;
    }
    const resolvedId = hasId && eventId !== null ? eventId : event.event_id;
    this.callbacks.onEvent(event, resolvedId);
  }
}

function isAbortError(error: unknown): boolean {
  return isRecord(error) && error.name === 'AbortError';
}

function isRetryableStreamError(error: ApiError): boolean {
  if (error.errorType === 'aborted') {
    return false;
  }
  if (error.status === 429 || error.status >= 500 || error.status === 0) {
    return true;
  }
  return error.status === 408;
}

function sleep(ms: number, signal: AbortSignal): Promise<void> {
  return new Promise((resolve) => {
    if (signal.aborted) {
      resolve();
      return;
    }
    const timer = window.setTimeout(() => {
      signal.removeEventListener('abort', onAbort);
      resolve();
    }, ms);
    const onAbort = () => {
      window.clearTimeout(timer);
      resolve();
    };
    signal.addEventListener('abort', onAbort, { once: true });
  });
}

async function consumeBody(
  response: Response,
  parser: SseParser,
  signal: AbortSignal,
  shouldStop: () => boolean,
): Promise<void> {
  if (!response.body) {
    const text = await response.text();
    if (!signal.aborted && !shouldStop()) {
      parser.feed(text);
    }
    return;
  }
  const reader = response.body.getReader();
  try {
    while (!signal.aborted && !shouldStop()) {
      const { done, value } = await reader.read();
      if (done) {
        break;
      }
      if (value) {
        parser.feed(value);
      }
    }
  } finally {
    if (signal.aborted || shouldStop()) {
      try {
        await reader.cancel();
      } catch {
        // The stream may already be closed/cancelled.
      }
    }
    try {
      reader.releaseLock();
    } catch {
      // Ignore lock release errors on already-closed streams.
    }
  }
}

export interface StreamRunEventsOptions {
  runId: string;
  role: DemoRole;
  lastEventId?: number;
  signal: AbortSignal;
  onEvent: (event: RunEvent) => void;
  onStatus?: (status: RunStreamStatus) => void;
  onError?: (error: ApiError) => void;
  onProtocolError?: (reason: string) => void;
  reconnectBaseDelayMs?: number;
  reconnectMaxDelayMs?: number;
}

export async function streamRunEvents(
  options: StreamRunEventsOptions,
): Promise<void> {
  const {
    runId,
    role,
    signal,
    onEvent,
    onStatus,
    onError,
    onProtocolError,
  } = options;
  let lastId = Math.max(0, Math.trunc(options.lastEventId ?? 0));
  let attempt = 0;
  let everConnected = false;
  let finished = false;
  const baseDelay = options.reconnectBaseDelayMs ?? 300;
  const maxDelay = options.reconnectMaxDelayMs ?? 1500;

  while (!signal.aborted && !finished) {
    onStatus?.(everConnected ? 'reconnecting' : 'connecting');
    try {
      const headers: Record<string, string> = {
        Accept: 'text/event-stream',
        'X-Demo-User': role,
      };
      if (lastId > 0) {
        headers['Last-Event-ID'] = String(lastId);
      }
      const response = await fetch(
        `/api/runs/${encodeURIComponent(runId)}/events`,
        {
          method: 'GET',
          headers,
          credentials: 'omit',
          cache: 'no-store',
          signal,
        },
      );
      if (!response.ok) {
        throw await apiErrorFromResponse(response);
      }
      everConnected = true;
      attempt = 0;
      onStatus?.('streaming');
      const parser = new SseParser({
        onEvent: (event, eventId) => {
          if (finished) {
            return;
          }
          lastId = Math.max(lastId, eventId, event.event_id);
          if (event.type === 'done') {
            finished = true;
            onEvent(event);
            onStatus?.('done');
            return;
          }
          onEvent(event);
        },
        onInvalidEvent: (reason) => onProtocolError?.(reason),
      });
      await consumeBody(response, parser, signal, () => finished);
      parser.finish();
      if (signal.aborted) {
        return;
      }
      if (finished) {
        return;
      }
      // Server closed without a done event (for example max stream duration);
      // reconnect with Last-Event-ID from the last processed event.
    } catch (error) {
      if (signal.aborted || isAbortError(error)) {
        return;
      }
      const apiError: ApiError =
        error instanceof ApiError ? error : normalizeClientError(error);
      if (!isRetryableStreamError(apiError)) {
        onError?.(apiError);
        onStatus?.('error');
        return;
      }
      if (apiError.errorType === 'aborted') {
        return;
      }
    }
    if (signal.aborted || finished) {
      return;
    }
    attempt += 1;
    onStatus?.('reconnecting');
    const delay = Math.min(maxDelay, baseDelay * 2 ** Math.min(attempt - 1, 5));
    await sleep(delay, signal);
  }
}
