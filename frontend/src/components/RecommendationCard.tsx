import { CheckCircleFilled, ShopOutlined, StarFilled } from '@ant-design/icons';
import { PolicyChip } from './PolicyChip';
import type { PolicyCitation, ProductView } from '../types';
import styles from './RecommendationCard.module.css';

export interface RecommendationCardProps {
  product: ProductView;
  citations: PolicyCitation[];
  citationIds: string[];
  highlightedCitationId?: string | null;
  onCitationClick?: (citationId: string) => void;
}

export function RecommendationCard({
  product,
  citations,
  citationIds,
  highlightedCitationId = null,
  onCitationClick,
}: RecommendationCardProps) {
  const chips = citationIds
    .map((id) => citations.find((item) => item.id === id))
    .filter((item): item is PolicyCitation => Boolean(item));

  return (
    <section className={styles.card} data-testid="recommendation-card" aria-label="推荐方案">
      <header className={styles.header}>
        <div className={styles.headerTitle}>
          <span className={styles.kicker}>推荐方案</span>
          {product.policyValidated && (
            <span className={styles.compliant}>
              <CheckCircleFilled aria-hidden="true" />
              政策校验通过
            </span>
          )}
        </div>
        {product.quoteVersion !== null && (
          <span className={styles.quoteVersion}>quote_version {product.quoteVersion}</span>
        )}
      </header>

      <div className={styles.body}>
        <div className={styles.productMain}>
          <div className={styles.productIcon} aria-hidden="true">
            <ShopOutlined />
          </div>
          <div className={styles.productInfo}>
            <h2 className={styles.productName}>{product.name}</h2>
            {product.brand && (
              <div className={styles.specs}>
                <span className={styles.specChip}>{product.brand}</span>
              </div>
            )}
            <div className={styles.productMeta}>
              <span>
                SKU <span className="mono">{product.sku}</span>
              </span>
              <span className={styles.metaSep}>·</span>
              <span>
                {product.merchantName}
                {product.merchantId && product.merchantId !== product.merchantName
                  ? `（${product.merchantId}）`
                  : ''}
              </span>
              {product.sourceLabel && (
                <>
                  <span className={styles.metaSep}>·</span>
                  <span>{product.sourceLabel}</span>
                </>
              )}
            </div>
            {(product.warrantyMonths !== undefined ||
              product.rating !== undefined ||
              product.leadTimeDays !== undefined ||
              product.qty !== null) && (
              <div className={styles.warrantyLine}>
                {product.warrantyMonths !== undefined && (
                  <span>
                    保修 <span className="mono">{product.warrantyMonths}</span> 个月
                  </span>
                )}
                {product.rating !== undefined && (
                  <>
                    <span className={styles.metaSep}>·</span>
                    <span>
                      <StarFilled aria-hidden="true" /> 评分{' '}
                      <span className="mono">{product.rating}</span>
                    </span>
                  </>
                )}
                {product.leadTimeDays !== undefined && (
                  <>
                    <span className={styles.metaSep}>·</span>
                    <span>
                      交期 <span className="mono">{product.leadTimeDays}</span> 天
                    </span>
                  </>
                )}
                {product.qty !== null && (
                  <>
                    <span className={styles.metaSep}>·</span>
                    <span>
                      数量 <span className="mono">{product.qty}</span>
                    </span>
                  </>
                )}
              </div>
            )}
            {product.rationale && (
              <p className={styles.productMeta} data-testid="recommendation-rationale">
                推荐理由：{product.rationale}
              </p>
            )}
          </div>
          <div className={styles.priceBlock}>
            <div className={styles.priceLabel}>预计总额</div>
            <div className={`${styles.price} mono`}>¥{product.expectedTotal}</div>
            <div className={styles.priceMeta}>
              {product.currency}
              {product.shippingFee !== '—' ? (
                <>
                  {' '}
                  · 含运费 <span className="mono">¥{product.shippingFee}</span>
                </>
              ) : (
                ''
              )}
            </div>
          </div>
        </div>

        {chips.length > 0 && (
          <div className={styles.citationRow}>
            <span className={styles.citationLabel}>政策依据</span>
            <div className={styles.chips}>
              {chips.map((citation) => (
                <PolicyChip
                  key={citation.id}
                  citation={citation}
                  active={highlightedCitationId === citation.id}
                  onClick={onCitationClick}
                />
              ))}
            </div>
          </div>
        )}
      </div>
    </section>
  );
}
