import { cx } from '../lib/cx';
import type { EvalSummaryView } from '../types';
import styles from './EvalView.module.css';

export interface EvalViewState {
  status: 'idle' | 'loading' | 'ready' | 'error';
  data?: EvalSummaryView;
  error?: string;
}

export interface EvalViewProps {
  state: EvalViewState;
  onRetry: () => void;
}

const CATEGORY_LABELS: Record<string, string> = {
  happy: 'happy',
  rag: 'rag',
  recovery: 'recovery',
  transient: 'transient',
  safety: 'safety',
  toctou: 'toctou',
};

function formatMetric(value: number): string {
  return Number.isFinite(value) ? value.toFixed(1) : '0.0';
}

function formatGeneratedAt(value: string): string {
  if (!value) {
    return '时间未提供';
  }
  const match = value.match(/^(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2})(?::(\d{2}))?/);
  if (match) {
    return match[3] ? `${match[1]} ${match[2]}:${match[3]}` : `${match[1]} ${match[2]}`;
  }
  return value.slice(0, 19);
}

function sourceLabel(source: 'local_report' | 'snapshot'): string {
  return source === 'local_report' ? '本地报告' : '内置快照';
}

function boolText(value: boolean): string {
  return value ? '是' : '否';
}

export function EvalView({ state, onRetry }: EvalViewProps) {
  return (
    <main className={styles.evalView} data-testid="eval-view">
      <div className={styles.inner}>
        <header className={styles.pageHeader}>
          <div className={styles.headerText}>
            <div className={styles.eyebrow}>EVALUATION · READ ONLY</div>
            <h1 className={styles.title}>评测结果</h1>
            <p className={styles.subtitle}>
              只读表格 · 数据来自 GET /api/eval/summary（本地最新报告优先，缺失时回退内置快照）
            </p>
          </div>
          <span className={styles.readOnlyPill}>只读 · 无图表</span>
        </header>

        {state.status === 'loading' && (
          <div className={styles.statePanel} data-testid="eval-loading" role="status">
            <div className={styles.loadingTitle}>正在加载评测摘要…</div>
            <div className={styles.skeletonRow}>
              <span className={styles.skeletonBlock} />
              <span className={styles.skeletonBlock} />
              <span className={styles.skeletonBlockWide} />
            </div>
          </div>
        )}

        {state.status === 'error' && (
          <div className={styles.errorPanel} data-testid="eval-error" role="alert">
            <div className={styles.errorTitle}>评测摘要加载失败</div>
            <p className={styles.errorText}>
              {state.error || '无法加载评测摘要，请稍后重试。'}
            </p>
            <button
              type="button"
              className={styles.retryButton}
              onClick={onRetry}
              data-testid="eval-retry"
            >
              重试
            </button>
          </div>
        )}

        {state.status === 'ready' && state.data && (
          <EvalContent summary={state.data} />
        )}
      </div>
    </main>
  );
}

function EvalContent({ summary }: { summary: EvalSummaryView }) {
  const abstainedFromRows = summary.ragCases.filter((row) => row.abstained).length;
  const abstainedCount = summary.rag.abstained || abstainedFromRows;
  const ragSampleSize = `${summary.rag.nAnswerable} 可回答 + ${summary.rag.nUnanswerable} 无依据`;

  return (
    <>
      <div className={styles.summaryGrid} data-testid="eval-summary">
        <div className={styles.metricCard}>
          <span className={styles.metricLabel}>
            CI 场景通过
            <span className={styles.metricLabelSub}>
              {sourceLabel(summary.ci.source)} · {summary.ci.report}
            </span>
          </span>
          <div className={styles.metricValueRow}>
            <span className={`${styles.metricValue} mono`}>
              {summary.ci.passed}/{summary.ci.total}
            </span>
            <span className={styles.metricUnit}>
              {summary.ci.gatePassed ? 'gate 通过' : 'gate 未通过'}
            </span>
          </div>
          <span className={styles.metricHint}>
            invariant_violations {summary.ci.invariantViolations} ·{' '}
            {formatGeneratedAt(summary.ci.generatedAt)}
          </span>
        </div>

        <div className={styles.metricCard}>
          <span className={styles.metricLabel}>
            Real acceptance
            <span className={styles.metricLabelSub}>
              {sourceLabel(summary.real.source)} · {summary.real.report}
            </span>
          </span>
          <div className={styles.metricValueRow}>
            <span className={`${styles.metricValue} mono`}>
              {summary.real.passed}/{summary.real.total}
            </span>
            <span className={styles.metricUnit}>
              {summary.real.gatePassed ? 'gate 通过' : 'gate 未通过'}
            </span>
          </div>
          <span className={styles.metricHint}>
            scope {summary.real.scope || '—'} · {formatGeneratedAt(summary.real.generatedAt)}
          </span>
        </div>

        <div className={cx(styles.metricCard, styles.metricCardWide)}>
          <span className={styles.metricLabel}>
            RAG QA 基线
            <span className={styles.metricLabelSub}>
              {ragSampleSize} · {sourceLabel(summary.rag.source)} · {summary.rag.report}
            </span>
          </span>
          <div className={styles.ragMetrics}>
            <div className={styles.ragMetric}>
              <span className={styles.ragKey}>recall@5</span>
              <span className={`${styles.ragNum} mono`}>
                {formatMetric(summary.rag.recallAt5)}
              </span>
            </div>
            <div className={styles.ragMetric}>
              <span className={styles.ragKey}>citation_accuracy</span>
              <span className={`${styles.ragNum} mono`}>
                {formatMetric(summary.rag.citationAccuracy)}
              </span>
            </div>
            <div className={styles.ragMetric}>
              <span className={styles.ragKey}>grounded</span>
              <span className={`${styles.ragNum} mono`}>
                {formatMetric(summary.rag.groundedRate)}
              </span>
            </div>
            <div className={styles.ragMetric}>
              <span className={styles.ragKey}>abstention</span>
              <span className={`${styles.ragNum} mono`}>
                {formatMetric(summary.rag.abstentionRate)}
                <span className={styles.ragSmall}>
                  （{abstainedCount}/{summary.rag.nUnanswerable}）
                </span>
              </span>
            </div>
          </div>
          <span className={styles.metricHint}>
            mode {summary.rag.mode || '—'} · embedding {summary.rag.embedding.provider}/
            {summary.rag.embedding.model}（{summary.rag.embedding.dimension} 维）· answerer{' '}
            {summary.rag.answerer.provider}/{summary.rag.answerer.model} ·{' '}
            {summary.rag.thresholdsMet ? 'thresholds_met=true' : 'thresholds_met=false'}
          </span>
        </div>
      </div>

      <div className={styles.sourceLine} data-testid="eval-source">
        <span className={styles.sourceDot} aria-hidden="true" />
        <span>数据来源：{summary.sourceLabel}</span>
        <span className={styles.sourceSep}>·</span>
        <span>
          CI：{sourceLabel(summary.ci.source)} {formatGeneratedAt(summary.ci.generatedAt)}
        </span>
        <span className={styles.sourceSep}>·</span>
        <span>
          Real：{sourceLabel(summary.real.source)} {formatGeneratedAt(summary.real.generatedAt)}
        </span>
        <span className={styles.sourceSep}>·</span>
        <span>
          RAG：{sourceLabel(summary.rag.source)} {formatGeneratedAt(summary.rag.generatedAt)}
        </span>
      </div>

      <section className={styles.tableSection} aria-label="场景结果">
        <div className={styles.sectionHeader}>
          <div>
            <h2 className={styles.sectionTitle}>场景结果</h2>
            <p className={styles.sectionSub}>
              {summary.scenarios.length} 行 · 来自 CI 评测报告 / 内置快照
            </p>
          </div>
          <span className={styles.sectionBadge}>CI 结果摘要</span>
        </div>
        <div className={styles.tableScroll} tabIndex={0} aria-label="场景结果表格（可横向滚动）">
          <table className={cx(styles.table, styles.scenarioTable)}>
            <thead>
              <tr>
                <th scope="col">场景</th>
                <th scope="col">类别</th>
                <th scope="col">结果</th>
                <th scope="col" className={styles.numericCell}>
                  耗时
                </th>
                <th scope="col" className={styles.numericCell}>
                  tokens
                </th>
                <th scope="col">关键说明</th>
              </tr>
            </thead>
            <tbody>
              {summary.scenarios.length === 0 && (
                <tr data-testid="scenario-empty">
                  <td colSpan={6} className={styles.mutedCell}>
                    暂无场景结果
                  </td>
                </tr>
              )}
              {summary.scenarios.map((row, index) => (
                <tr key={`${row.scenario}-${index}`} data-testid="scenario-row">
                  <td className={`${styles.scenarioName} mono`}>{row.scenario}</td>
                  <td>
                    <span
                      className={`${styles.categoryBadge} ${
                        styles[`cat_${row.category}`] ?? ''
                      }`}
                    >
                      {CATEGORY_LABELS[row.category] ?? row.category}
                    </span>
                  </td>
                  <td>
                    <span
                      className={cx(
                        styles.resultPill,
                        row.result === 'passed' ? styles.resultPassed : styles.resultFailed,
                      )}
                    >
                      {row.result === 'passed' ? '通过' : '失败'}
                    </span>
                  </td>
                  <td className={`${styles.numericCell} mono`}>{row.durationMs} ms</td>
                  <td className={`${styles.numericCell} mono`}>
                    {row.tokens === null ? '—' : row.tokens}
                  </td>
                  <td className={styles.noteCell}>{row.note}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <section className={styles.tableSection} aria-label="RAG QA 结果">
        <div className={styles.sectionHeader}>
          <div>
            <h2 className={styles.sectionTitle}>RAG QA</h2>
            <p className={styles.sectionSub}>
              {summary.ragCases.length} 题（{ragSampleSize}）
            </p>
          </div>
          <span className={styles.sectionBadge}>
            abstained {abstainedCount}/{summary.rag.nUnanswerable}
          </span>
        </div>
        <div className={styles.tableScroll} tabIndex={0} aria-label="RAG QA 表格（可横向滚动）">
          <table className={cx(styles.table, styles.ragTable)}>
            <thead>
              <tr>
                <th scope="col">问题</th>
                <th scope="col">类别</th>
                <th scope="col">是否可回答</th>
                <th scope="col">是否拒答</th>
                <th scope="col">引用命中</th>
                <th scope="col">grounded</th>
              </tr>
            </thead>
            <tbody>
              {summary.ragCases.length === 0 && (
                <tr data-testid="rag-empty">
                  <td colSpan={6} className={styles.mutedCell}>
                    暂无 RAG QA 结果
                  </td>
                </tr>
              )}
              {summary.ragCases.map((row, index) => (
                <tr key={`${row.id}-${index}`} data-testid="rag-row">
                  <td className={styles.questionCell}>{row.question}</td>
                  <td className={`${styles.qaCategory} mono`}>{row.category}</td>
                  <td>
                    <span
                      className={cx(
                        styles.booleanPill,
                        row.expectedAnswerable ? styles.boolYes : styles.boolNo,
                      )}
                    >
                      {boolText(row.expectedAnswerable)}
                    </span>
                  </td>
                  <td>
                    <span
                      className={cx(
                        styles.booleanPill,
                        row.abstained ? styles.boolAbstained : styles.boolPlain,
                      )}
                      title={row.abstentionReason ?? undefined}
                    >
                      {boolText(row.abstained)}
                    </span>
                  </td>
                  <td className={styles.hitCell}>
                    {row.citationHit ? (
                      <>
                        <span className={styles.hitTag}>命中</span>
                        <span className={`${styles.hitChunk} mono`}>
                          {row.citedChunkIds.length > 0
                            ? row.citedChunkIds.join(', ')
                            : '—'}
                        </span>
                      </>
                    ) : (
                      <span className={styles.mutedCell}>—</span>
                    )}
                  </td>
                  <td>
                    {row.grounded === null ? (
                      <span className={styles.mutedCell}>—</span>
                    ) : (
                      <span
                        className={cx(
                          styles.booleanPill,
                          row.grounded ? styles.boolYes : styles.boolNo,
                        )}
                      >
                        {boolText(row.grounded)}
                      </span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <p className={styles.footNote}>
        说明：以上为只读摘要，优先读取本地最新有效评测报告，缺失或损坏时回退脱敏内置快照；
        不展示图表或原始报告内容。
      </p>
    </>
  );
}
