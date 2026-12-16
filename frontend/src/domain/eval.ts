import type {
  EvalRagRow,
  EvalScenarioRow,
  EvalSectionMeta,
  EvalSummaryResponse,
  EvalSummaryView,
} from '../types';

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function asString(value: unknown, fallback = ''): string {
  return typeof value === 'string' ? value : fallback;
}

function asNumber(value: unknown, fallback = 0): number {
  return typeof value === 'number' && Number.isFinite(value) ? value : fallback;
}

function asBool(value: unknown): boolean {
  return value === true;
}

function mapSectionMeta(raw: unknown): EvalSectionMeta {
  const record = isRecord(raw) ? raw : {};
  const source = record.source === 'local_report' ? 'local_report' : 'snapshot';
  return {
    source,
    sourceLabel: source === 'local_report' ? '本地报告' : '内置快照',
    report: asString(record.report, '—'),
    generatedAt: asString(record.generated_at, ''),
  };
}

function mapByCategory(raw: unknown): Record<string, { passed: number; total: number }> {
  if (!isRecord(raw)) {
    return {};
  }
  const out: Record<string, { passed: number; total: number }> = {};
  for (const [key, value] of Object.entries(raw)) {
    if (!isRecord(value)) {
      continue;
    }
    out[key] = {
      passed: asNumber(value.passed),
      total: asNumber(value.total),
    };
  }
  return out;
}

function mapScenarios(raw: unknown): EvalScenarioRow[] {
  if (!Array.isArray(raw)) {
    return [];
  }
  const rows: EvalScenarioRow[] = [];
  for (const item of raw) {
    if (!isRecord(item)) {
      continue;
    }
    const scenario = asString(item.scenario);
    if (!scenario) {
      continue;
    }
    const result = item.result === 'passed' ? 'passed' : 'failed';
    rows.push({
      scenario,
      category: asString(item.category, 'unknown'),
      result,
      durationMs: asNumber(item.duration_ms),
      tokens: typeof item.tokens === 'number' && Number.isFinite(item.tokens) ? item.tokens : null,
      note: asString(item.note),
    });
  }
  return rows;
}

function mapRagCases(raw: unknown): EvalRagRow[] {
  if (!Array.isArray(raw)) {
    return [];
  }
  const rows: EvalRagRow[] = [];
  for (const item of raw) {
    if (!isRecord(item)) {
      continue;
    }
    const id = asString(item.id);
    const question = asString(item.question);
    if (!id || !question) {
      continue;
    }
    const cited = Array.isArray(item.cited_chunk_ids)
      ? item.cited_chunk_ids.filter((chunk): chunk is string => typeof chunk === 'string')
      : [];
    rows.push({
      id,
      question,
      category: asString(item.category, 'unknown'),
      expectedAnswerable: asBool(item.expected_answerable),
      answerable: asBool(item.answerable),
      abstained: asBool(item.abstained),
      abstentionReason:
        typeof item.abstention_reason === 'string' && item.abstention_reason
          ? item.abstention_reason
          : null,
      citedChunkIds: cited,
      citationHit: asBool(item.citation_hit),
      grounded: typeof item.grounded === 'boolean' ? item.grounded : null,
    });
  }
  return rows;
}

export function mapEvalSummary(raw: EvalSummaryResponse): EvalSummaryView {
  const rawCi: Record<string, unknown> = isRecord(raw.ci) ? raw.ci : {};
  const rawReal: Record<string, unknown> = isRecord(raw.real) ? raw.real : {};
  const rawRag: Record<string, unknown> = isRecord(raw.rag) ? raw.rag : {};
  const embeddingRaw: Record<string, unknown> = isRecord(rawRag.embedding)
    ? rawRag.embedding
    : {};
  const answererRaw: Record<string, unknown> = isRecord(rawRag.answerer)
    ? rawRag.answerer
    : {};
  const source =
    raw.source === 'local_reports' || raw.source === 'snapshot' || raw.source === 'mixed'
      ? raw.source
      : 'snapshot';
  return {
    schemaVersion: asString(raw.schema_version, 'eval-summary-1.0'),
    source,
    sourceLabel: asString(raw.source_label, ''),
    ci: {
      ...mapSectionMeta(rawCi),
      mode: asString(rawCi.mode, 'ci'),
      passed: asNumber(rawCi.passed),
      total: asNumber(rawCi.total),
      gatePassed: asBool(rawCi.gate_passed),
      byCategory: mapByCategory(rawCi.by_category),
      invariantViolations: asNumber(rawCi.invariant_violations),
    },
    real: {
      ...mapSectionMeta(rawReal),
      mode: asString(rawReal.mode, 'real'),
      scope: asString(rawReal.scope, ''),
      passed: asNumber(rawReal.passed),
      total: asNumber(rawReal.total),
      gatePassed: asBool(rawReal.gate_passed),
      byCategory: mapByCategory(rawReal.by_category),
      invariantViolations: asNumber(rawReal.invariant_violations),
    },
    rag: {
      ...mapSectionMeta(rawRag),
      mode: asString(rawRag.mode, ''),
      gatePassed: asBool(rawRag.gate_passed),
      thresholdsMet: asBool(rawRag.thresholds_met),
      recallAt5: asNumber(rawRag.recall_at_5),
      citationAccuracy: asNumber(rawRag.citation_accuracy),
      groundedRate: asNumber(rawRag.grounded_rate),
      abstentionRate: asNumber(rawRag.abstention_rate),
      nAnswerable: asNumber(rawRag.n_answerable),
      nUnanswerable: asNumber(rawRag.n_unanswerable),
      abstained: asNumber(rawRag.abstained),
      embedding: {
        provider: asString(embeddingRaw.provider, 'unknown'),
        model: asString(embeddingRaw.model, 'unknown'),
        dimension: asNumber(embeddingRaw.dimension),
      },
      answerer: {
        provider: asString(answererRaw.provider, 'unknown'),
        model: asString(answererRaw.model, 'unknown'),
      },
    },
    scenarios: mapScenarios(raw.scenarios),
    ragCases: mapRagCases(raw.rag_cases),
  };
}
