import { useEffect, useState } from 'react';
import {
  CheckCircleFilled,
  FileSearchOutlined,
  InfoCircleOutlined,
  LoadingOutlined,
  SearchOutlined,
  StopOutlined,
} from '@ant-design/icons';
import { Button, Input } from 'antd';
import { PREVIEW_POLICY_QUESTIONS } from '../preview';
import { cx } from '../lib/cx';
import type { PolicyAskResult, PolicyCitation } from '../types';
import styles from './PolicyPanel.module.css';

export type PolicyAskViewState =
  | { status: 'idle' }
  | { status: 'loading'; question: string }
  | { status: 'error'; question: string; message: string }
  | { status: 'ready'; result: PolicyAskResult };

export interface CitationCardProps {
  citation: PolicyCitation;
  highlighted?: boolean;
  compact?: boolean;
}

export function CitationCard({ citation, highlighted = false, compact = false }: CitationCardProps) {
  return (
    <article
      className={cx(
        styles.citationCard,
        highlighted && styles.citationHighlighted,
        compact && styles.citationCompact,
      )}
      data-highlighted={highlighted ? 'true' : 'false'}
    >
      <div className={styles.citationHeader}>
        <h4 className={styles.citationTitle}>{citation.title}</h4>
        <span className={styles.citationVersion}>v{citation.version}</span>
        <span className={styles.citationStatus}>{citation.status}</span>
      </div>
      <div className={styles.citationMeta}>
        <span className={styles.metaItem}>
          <span className={styles.metaKey}>source_id</span>
          <span className="mono">{citation.sourceId}</span>
        </span>
        <span className={styles.metaItem}>
          <span className={styles.metaKey}>chunk_id</span>
          <span className="mono">{citation.chunkId}</span>
        </span>
        <span className={styles.metaItem}>
          <span className={styles.metaKey}>score</span>
          <span className="mono">{citation.score.toFixed(3)}</span>
        </span>
        <span className={styles.metaItem}>
          <span className={styles.metaKey}>生效日期</span>
          <span className="mono">{citation.effectiveDate}</span>
        </span>
        <span className={styles.metaItem}>
          <span className={styles.metaKey}>状态</span>
          <span className={styles.citationStatusText}>{citation.status}</span>
        </span>
      </div>
      <p className={styles.excerpt}>{citation.excerpt.slice(0, 300)}</p>
    </article>
  );
}

export interface PolicyAskAnswerProps {
  state: PolicyAskViewState;
  onRetry?: () => void;
}

export function PolicyAskAnswer({ state, onRetry }: PolicyAskAnswerProps) {
  if (state.status === 'idle') {
    return (
      <p className={styles.askIdle} data-testid="policy-ask-idle">
        点击上方示例问题，或输入政策问题查看预览响应（不联网）。
      </p>
    );
  }

  if (state.status === 'loading') {
    return (
      <div className={styles.askLoading} data-testid="policy-ask-loading" role="status">
        <LoadingOutlined aria-hidden="true" />
        <div>
          <div className={styles.askLoadingTitle}>正在检索政策 v1 并校验引用…</div>
          <div className={styles.askLoadingSub}>问题：{state.question}</div>
        </div>
      </div>
    );
  }

  if (state.status === 'error') {
    return (
      <div className={styles.askError} data-testid="policy-ask-error" role="alert">
        <div className={styles.askErrorTitle}>
          <InfoCircleOutlined aria-hidden="true" />
          政策问答暂不可用
        </div>
        <p className={styles.askErrorText}>{state.message}</p>
        <div className={styles.askErrorFooter}>
          <span>未找到结果时不会编造答案，可稍后重试。</span>
          {onRetry && (
            <Button size="small" onClick={onRetry} data-testid="policy-ask-retry">
              重试
            </Button>
          )}
        </div>
      </div>
    );
  }

  const { result } = state;

  if (result.abstained || !result.answerable) {
    return (
      <div
        id="policy-ask-answer"
        className={cx(styles.answerCard, styles.answerAbstained)}
        data-testid="policy-ask-abstained"
        data-abstained="true"
      >
        <div className={styles.answerHeader}>
          <span className={styles.answerTitle}>
            <StopOutlined aria-hidden="true" />
            未在现行政策中找到依据，已拒答
          </span>
          <span className={cx(styles.answerBadge, styles.badgeAbstained)}>abstained=true</span>
        </div>
        <p className={styles.answerText}>
          该问题不在现行采购政策 v1 的语料范围内，或检索最高分低于阈值 0.25。ProcurePilot
          不会在缺乏政策依据时编造答案。
        </p>
        <div className={styles.answerMeta}>
          {result.abstentionReason && (
            <span>
              reason <span className="mono">{result.abstentionReason}</span>
            </span>
          )}
          {result.retrieval && (
            <>
              <span>
                top_score{' '}
                <span className="mono">
                  {result.retrieval.topScore === null
                    ? '—'
                    : result.retrieval.topScore.toFixed(3)}
                </span>
              </span>
              <span>
                hits <span className="mono">{result.retrieval.hitCount}</span>
              </span>
              <span>
                top_k <span className="mono">{result.retrieval.topK}</span>
              </span>
            </>
          )}
        </div>
      </div>
    );
  }

  return (
    <div
      id="policy-ask-answer"
      className={cx(styles.answerCard, styles.answerGrounded)}
      data-testid="policy-ask-grounded"
      data-abstained="false"
    >
      <div className={styles.answerHeader}>
        <span className={styles.answerTitle}>
          <CheckCircleFilled aria-hidden="true" />
          有依据回答
        </span>
        <span className={cx(styles.answerBadge, styles.badgeGrounded)}>abstained=false</span>
      </div>
      <p className={styles.answerText}>{result.answer}</p>
      {result.citations.length > 0 && (
        <div className={styles.answerCitations}>
          {result.citations.map((citation) => (
            <div key={citation.id} data-testid={`ask-citation-${citation.id}`}>
              <CitationCard citation={citation} compact />
            </div>
          ))}
        </div>
      )}
      <div className={styles.answerMeta}>
        {result.retrieval && (
          <>
            <span>
              top_score{' '}
              <span className="mono">
                {result.retrieval.topScore === null
                  ? '—'
                  : result.retrieval.topScore.toFixed(3)}
              </span>
            </span>
            <span>
              hits <span className="mono">{result.retrieval.hitCount}</span>
            </span>
            <span>
              top_k <span className="mono">{result.retrieval.topK}</span>
            </span>
          </>
        )}
        <span>仅引用 active v1</span>
      </div>
    </div>
  );
}

export interface PolicyPanelProps {
  citations: PolicyCitation[];
  highlightedCitationId: string | null;
  resolveAnswer: (question: string) => PolicyAskResult;
}

export function PolicyPanel({
  citations,
  highlightedCitationId,
  resolveAnswer,
}: PolicyPanelProps) {
  const [question, setQuestion] = useState('');
  const [askState, setAskState] = useState<PolicyAskViewState>({ status: 'idle' });

  useEffect(() => {
    if (!highlightedCitationId) {
      return;
    }
    const element = document.getElementById(`citation-card-${highlightedCitationId}`);
    element?.scrollIntoView?.({ block: 'nearest', behavior: 'auto' });
  }, [highlightedCitationId]);

  useEffect(() => {
    if (askState.status !== 'ready') {
      return;
    }
    const element = document.getElementById('policy-ask-answer');
    element?.scrollIntoView?.({ block: 'nearest', behavior: 'auto' });
  }, [askState]);

  const ask = (raw: string) => {
    const trimmed = raw.trim();
    if (!trimmed) {
      return;
    }
    // M5a preview answers are resolved locally; loading/error states are
    // reserved for the M5b policy QA API and rendered by PolicyAskAnswer.
    setAskState({ status: 'ready', result: resolveAnswer(trimmed) });
  };

  return (
    <div className={styles.panel} data-testid="policy-panel">
      <section className={styles.section} aria-label="当前运行引用">
        <div className={styles.sectionHeader}>
          <div>
            <h3 className={styles.sectionTitle}>当前运行引用</h3>
            <p className={styles.sectionSub}>仅展示 active 版本 · 已排除 superseded v0</p>
          </div>
          <span className={styles.countBadge}>{citations.length} 条</span>
        </div>

        {citations.length === 0 ? (
          <div className={styles.emptyCitations} data-testid="policy-empty-citations">
            <FileSearchOutlined aria-hidden="true" />
            <p>
              暂无运行引用。发起采购后，这里会显示当前运行引用的 active v1 政策条款；也可以先问政策。
            </p>
          </div>
        ) : (
          <ul className={styles.citationList}>
            {citations.map((citation) => {
              const highlighted = highlightedCitationId === citation.id;
              return (
                <li
                  key={citation.id}
                  id={`citation-card-${citation.id}`}
                  data-testid={`citation-card-${citation.id}`}
                  data-highlighted={highlighted ? 'true' : 'false'}
                >
                  <CitationCard citation={citation} highlighted={highlighted} />
                </li>
              );
            })}
          </ul>
        )}
      </section>

      <section className={styles.askSection} aria-label="问政策" data-testid="policy-ask-section">
        <div className={styles.sectionHeader}>
          <div>
            <h3 className={styles.sectionTitle}>问政策</h3>
            <p className={styles.sectionSub}>预览响应（M5b 接入真实 API）</p>
          </div>
        </div>

        <form
          className={styles.askForm}
          onSubmit={(event) => {
            event.preventDefault();
            ask(question);
          }}
        >
          <Input
            value={question}
            onChange={(event) => setQuestion(event.target.value)}
            placeholder="输入政策问题…"
            aria-label="政策问题"
            prefix={<SearchOutlined aria-hidden="true" />}
            data-testid="policy-question-input"
          />
          <Button
            type="primary"
            htmlType="submit"
            disabled={!question.trim()}
            data-testid="policy-ask-submit"
          >
            提问
          </Button>
        </form>

        <div className={styles.questionChips}>
          {PREVIEW_POLICY_QUESTIONS.map((item) => (
            <button
              key={item.id}
              type="button"
              className={styles.questionChip}
              onClick={() => {
                setQuestion(item.question);
                ask(item.question);
              }}
              data-testid={`ask-question-${item.id}`}
              title={item.hint}
            >
              {item.question}
            </button>
          ))}
        </div>

        <PolicyAskAnswer
          state={askState}
          onRetry={() => {
            if (question.trim()) {
              ask(question);
            }
          }}
        />
        <p className={styles.previewNote}>
          <InfoCircleOutlined aria-hidden="true" />
          预览响应 · 当前不发起网络请求，M5b 接入真实 POST /api/rag/policy/query
        </p>
      </section>
    </div>
  );
}
