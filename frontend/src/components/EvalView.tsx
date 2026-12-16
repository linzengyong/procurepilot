import {
  PREVIEW_EVAL_RAG_ROWS,
  PREVIEW_EVAL_SCENARIOS,
  PREVIEW_EVAL_SUMMARY,
} from '../preview';
import { cx } from '../lib/cx';
import styles from './EvalView.module.css';

const CATEGORY_LABELS: Record<string, string> = {
  happy: 'happy',
  rag: 'rag',
  recovery: 'recovery',
  transient: 'transient',
  safety: 'safety',
  toctou: 'toctou',
};

function formatMetric(value: number): string {
  return value.toFixed(1);
}

export function EvalView() {
  const summary = PREVIEW_EVAL_SUMMARY;
  const abstainedCount = PREVIEW_EVAL_RAG_ROWS.filter((row) => row.abstained).length;

  return (
    <main className={styles.evalView} data-testid="eval-view">
      <div className={styles.inner}>
        <header className={styles.pageHeader}>
          <div className={styles.headerText}>
            <div className={styles.eyebrow}>EVALUATION · READ ONLY</div>
            <h1 className={styles.title}>评测结果</h1>
            <p className={styles.subtitle}>只读表格 · 示例快照（M5 后续接入真实报告）</p>
          </div>
          <span className={styles.readOnlyPill}>只读 · 无图表</span>
        </header>

        <div className={styles.summaryGrid} data-testid="eval-summary">
          <div className={styles.metricCard}>
            <span className={styles.metricLabel}>CI 场景通过</span>
            <div className={styles.metricValueRow}>
              <span className={`${styles.metricValue} mono`}>
                {summary.ciPassed}/{summary.ciTotal}
              </span>
              <span className={styles.metricUnit}>passed</span>
            </div>
            <span className={styles.metricHint}>6 类场景 · invariant_violations 0</span>
          </div>

          <div className={styles.metricCard}>
            <span className={styles.metricLabel}>Real acceptance</span>
            <div className={styles.metricValueRow}>
              <span className={`${styles.metricValue} mono`}>
                {summary.realAcceptancePassed}/{summary.realAcceptanceTotal}
              </span>
              <span className={styles.metricUnit}>passed</span>
            </div>
            <span className={styles.metricHint}>Hero 验收 · 真实 DeepSeek + BGE-M3</span>
          </div>

          <div className={cx(styles.metricCard, styles.metricCardWide)}>
            <span className={styles.metricLabel}>
              RAG QA 基线
              <span className={styles.metricLabelSub}>{summary.ragSampleSize}</span>
            </span>
            <div className={styles.ragMetrics}>
              <div className={styles.ragMetric}>
                <span className={styles.ragKey}>recall@5</span>
                <span className={`${styles.ragNum} mono`}>{formatMetric(summary.ragRecallAt5)}</span>
              </div>
              <div className={styles.ragMetric}>
                <span className={styles.ragKey}>citation_accuracy</span>
                <span className={`${styles.ragNum} mono`}>
                  {formatMetric(summary.ragCitationAccuracy)}
                </span>
              </div>
              <div className={styles.ragMetric}>
                <span className={styles.ragKey}>grounded</span>
                <span className={`${styles.ragNum} mono`}>{formatMetric(summary.ragGrounded)}</span>
              </div>
              <div className={styles.ragMetric}>
                <span className={styles.ragKey}>abstention</span>
                <span className={`${styles.ragNum} mono`}>
                  {formatMetric(summary.ragAbstention)}
                  <span className={styles.ragSmall}>
                    （{summary.ragAbstentionPassed}/{summary.ragAbstentionTotal}）
                  </span>
                </span>
              </div>
            </div>
          </div>
        </div>

        <div className={styles.sourceLine} data-testid="eval-source">
          <span className={styles.sourceDot} aria-hidden="true" />
          <span>数据来源：{summary.sourceLabel}</span>
          <span className={styles.sourceSep}>·</span>
          <span>只读示例 · M5b 接入真实报告接口</span>
        </div>

        <section className={styles.tableSection} aria-label="场景结果">
          <div className={styles.sectionHeader}>
            <div>
              <h2 className={styles.sectionTitle}>场景结果</h2>
              <p className={styles.sectionSub}>
                示例节选 · {PREVIEW_EVAL_SCENARIOS.length} 行，覆盖 happy / rag / recovery / transient /
                safety / toctou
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
                {PREVIEW_EVAL_SCENARIOS.map((row) => (
                  <tr key={row.scenario} data-testid="scenario-row">
                    <td className={`${styles.scenarioName} mono`}>{row.scenario}</td>
                    <td>
                      <span className={`${styles.categoryBadge} ${styles[`cat_${row.category}`] ?? ''}`}>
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
                示例节选 · {PREVIEW_EVAL_RAG_ROWS.length} 题（10 可回答 + 3 无依据均拒答）
              </p>
            </div>
            <span className={styles.sectionBadge}>abstained {abstainedCount}/3</span>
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
                {PREVIEW_EVAL_RAG_ROWS.map((row) => (
                  <tr key={row.question} data-testid="rag-row">
                    <td className={styles.questionCell}>{row.question}</td>
                    <td className={`${styles.qaCategory} mono`}>{row.category}</td>
                    <td>
                      <span
                        className={cx(
                          styles.booleanPill,
                          row.answerable ? styles.boolYes : styles.boolNo,
                        )}
                      >
                        {row.answerable ? '是' : '否'}
                      </span>
                    </td>
                    <td>
                      <span
                        className={cx(
                          styles.booleanPill,
                          row.abstained ? styles.boolAbstained : styles.boolPlain,
                        )}
                      >
                        {row.abstained ? '是' : '否'}
                      </span>
                    </td>
                    <td className={styles.hitCell}>
                      {row.citationHit ? (
                        <>
                          <span className={styles.hitTag}>命中</span>
                          <span className={`${styles.hitChunk} mono`}>{row.citationHit}</span>
                        </>
                      ) : (
                        <span className={styles.mutedCell}>—</span>
                      )}
                    </td>
                    <td>
                      {row.grounded === null ? (
                        <span className={styles.mutedCell}>—</span>
                      ) : (
                        <span className={cx(styles.booleanPill, styles.boolYes)}>
                          {row.grounded ? '是' : '否'}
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
          说明：以上为 M4 已验证 CI 结果摘要的脱敏示例快照，用于展示只读表格样式；原始报告保存在本地
          data/（gitignored），不随仓库分发，本页不发起任何网络请求。
        </p>
      </div>
    </main>
  );
}
