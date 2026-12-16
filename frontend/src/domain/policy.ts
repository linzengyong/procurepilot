import { ApiError } from '../api/client';
import type {
  PolicyAskResult,
  PolicyCitation,
  PolicyQueryResponse,
} from '../types';

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function isString(value: unknown): value is string {
  return typeof value === 'string';
}

function isFiniteNumber(value: unknown): value is number {
  return typeof value === 'number' && Number.isFinite(value);
}

export function mapPolicyCitation(raw: unknown): PolicyCitation | null {
  if (!isRecord(raw)) {
    return null;
  }
  const sourceId = raw.source_id;
  const chunkId = raw.chunk_id;
  const title = raw.title;
  const version = raw.version;
  const status = raw.status;
  if (!isString(sourceId) || !sourceId) {
    return null;
  }
  if (!isString(chunkId) || !chunkId) {
    return null;
  }
  if (!isString(title)) {
    return null;
  }
  if (version !== 'v1' || status !== 'active') {
    return null;
  }
  const score = isFiniteNumber(raw.score) ? raw.score : 0;
  const effectiveDate = isString(raw.effective_date) ? raw.effective_date : '';
  const excerpt = isString(raw.excerpt) ? raw.excerpt.slice(0, 300) : '';
  return {
    id: chunkId,
    sourceId,
    chunkId,
    title: title.slice(0, 300),
    version: 'v1',
    status: 'active',
    score,
    effectiveDate,
    excerpt,
  };
}

export function mapPolicyCitations(raw: unknown): PolicyCitation[] {
  if (!Array.isArray(raw)) {
    return [];
  }
  const seen = new Set<string>();
  const result: PolicyCitation[] = [];
  for (const item of raw) {
    const mapped = mapPolicyCitation(item);
    if (!mapped || seen.has(mapped.id)) {
      continue;
    }
    seen.add(mapped.id);
    result.push(mapped);
  }
  return result;
}

export function mapPolicyQueryResponse(
  raw: PolicyQueryResponse,
  question: string,
): PolicyAskResult {
  const citations = mapPolicyCitations(raw.citations);
  const retrievalRaw = isRecord(raw.retrieval) ? raw.retrieval : null;
  const topK = retrievalRaw && isFiniteNumber(retrievalRaw.top_k) ? retrievalRaw.top_k : 5;
  const hitCount =
    retrievalRaw && isFiniteNumber(retrievalRaw.hit_count)
      ? retrievalRaw.hit_count
      : 0;
  const topScore =
    retrievalRaw &&
    (retrievalRaw.top_score === null || isFiniteNumber(retrievalRaw.top_score))
      ? (retrievalRaw.top_score as number | null)
      : null;
  const abstentionReason = isString(raw.abstention_reason)
    ? raw.abstention_reason
    : undefined;
  return {
    question: isString(raw.question) && raw.question.trim() ? raw.question : question,
    answerable: raw.answerable === true,
    abstained: raw.abstained === true,
    abstentionReason,
    answer: isString(raw.answer) ? raw.answer : '',
    citations,
    retrieval: {
      topK,
      topScore,
      hitCount,
    },
  };
}

export function policyErrorMessage(error: ApiError): string {
  if (error.status === 429) {
    return '提问过于频繁，请稍后重试';
  }
  if (error.status === 401) {
    return '演示身份缺失或无效，请切换角色后重试';
  }
  if (error.status === 502) {
    return '政策问答模型调用失败，请稍后重试';
  }
  if (error.status === 503) {
    return '政策检索服务暂时不可用，请稍后重试';
  }
  return error.message;
}
