import { CheckCircleFilled, ShopOutlined } from '@ant-design/icons';
import { PolicyChip } from './PolicyChip';
import type { PolicyCitation, PreviewProduct } from '../types';
import styles from './RecommendationCard.module.css';

export interface RecommendationCardProps {
  product: PreviewProduct;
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
          <span className={styles.compliant}>
            <CheckCircleFilled aria-hidden="true" />
            政策校验通过
          </span>
        </div>
        <span className={styles.quoteVersion}>quote_version {product.quoteVersion}</span>
      </header>

      <div className={styles.body}>
        <div className={styles.productMain}>
          <div className={styles.productIcon} aria-hidden="true">
            <ShopOutlined />
          </div>
          <div className={styles.productInfo}>
            <h2 className={styles.productName}>{product.name}</h2>
            <div className={styles.specs}>
              {product.specs.map((spec) => (
                <span key={spec} className={styles.specChip}>
                  {spec}
                </span>
              ))}
            </div>
            <div className={styles.productMeta}>
              <span>
                SKU <span className="mono">{product.sku}</span>
              </span>
              <span className={styles.metaSep}>·</span>
              <span>{product.merchantName}</span>
              <span className={styles.metaSep}>·</span>
              <span>{product.sourceLabel}</span>
            </div>
            <div className={styles.warrantyLine}>
              <span>
                保修 <span className="mono">{product.warrantyMonths}</span> 个月（政策下限{' '}
                <span className="mono">{product.warrantyPolicyMinimumMonths}</span> 个月）
              </span>
              <span className={styles.metaSep}>·</span>
              <span>
                数量 <span className="mono">{product.qty}</span>
              </span>
            </div>
          </div>
          <div className={styles.priceBlock}>
            <div className={styles.priceLabel}>预计总额</div>
            <div className={`${styles.price} mono`}>¥{product.expectedTotal}</div>
            <div className={styles.priceMeta}>
              {product.currency} · 含运费 <span className="mono">¥{product.shippingFee}</span>
            </div>
          </div>
        </div>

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
      </div>
    </section>
  );
}
