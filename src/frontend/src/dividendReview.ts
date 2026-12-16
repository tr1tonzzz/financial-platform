import type {
  DividendDisclosures,
  DividendNotice,
  ShareDistribution,
  StockDividendYear,
  MarketEventSupplement,
} from "./dividends";
import type { AnalysisValue } from "./analytics";

export type AnnualPolicy = {
  decision: "no_cash_dividend" | "cash_dividend_total";
  document_id?: string;
  attachment_sha256?: string;
  notice_id?: string;
  total_dps_vnd?: string;
  page?: number;
  excerpt?: string;
  evidence_id?: string;
};
export type Amendment = {
  target_id: string;
  action: "metadata_only" | "cancel" | "";
};
export type ReviewPlan = {
  notice_ids: string[];
  notice_count: number;
  excluded: { notice_id: string; title: string; reasons: string[] }[];
};
export type DividendLedger = {
  id: number;
  review_revision: number;
  source_changes?: {
    previous_collection_id: number;
    unchanged_notice_ids: string[];
    changed_notice_ids: string[];
    unreviewed_notice_ids: string[];
    added_notice_ids: string[];
    removed_notice_ids: string[];
  };
  review: {
    decision: string;
    resolution: {
      notice_ids?: string[];
      basis_complete?: boolean;
      annual_cash_policies?: Record<string, AnnualPolicy>;
      cash_plan_evidence?: Record<string, string>;
      amendments?: Record<string, Amendment>;
    };
  } | null;
  review_plan: ReviewPlan;
  suggested_annual_cash_policies?: Record<string, AnnualPolicy>;
  effective_notices: DividendNotice[];
  share_distribution_events?: ShareDistribution[];
  annual_total_candidates: {
    profit_year: number;
    notice_id: string;
    total_dps_vnd: string;
    source_text: string;
  }[];
  policy_document_candidates: DividendDisclosures["documents"];
  cash_plan_candidates?: {
    evidence_id: string;
    profit_year: number;
    planned_dps: string;
    document_title: string;
    published_date: string;
    attachment_sha256: string;
    page: number;
    excerpt: string;
  }[];
  document_policy_candidates?: {
    evidence_id: string;
    decision: AnnualPolicy["decision"];
    profit_year: number;
    total_dps_vnd: string;
    page: number;
    excerpt: string;
    method: string;
    source: { sha256: string };
    document_title: string;
  }[];
  review_suggestions?: Record<
    string,
    {
      target_id: string | null;
      suggested_action: string | null;
      before: string;
      after: string;
    }
  >;
  review_summary: {
    year: number;
    known_dps: AnalysisValue;
    stock_dividends?: StockDividendYear;
    coverage_confirmed: boolean;
    annual_coverage: { status: string; reason: string | null };
    source_review_status: string;
    components: {
      notice_id: string;
      dps_vnd: string;
      record_date: string | null;
      scheduled_payment_date?: string | null;
      review_status: string;
      source: { sha256: string };
    }[];
    unresolved_notices: string[];
  }[];
  payload: {
    ticker: string;
    start_year: number;
    end_year: number;
    as_of: string;
    pages_visited: number;
    expected_pages: number;
    manual_documents?: {
      kind: "notice" | "resolution";
      source: { filename: string; sha256: string };
      published_date_declared: string;
      document_number?: string;
      document_date?: string;
      issuing_body?: string;
      clauses?: {
        scope: "annual" | "installment" | "plan";
        page: number;
        excerpt: string;
        year?: number;
        amount?: string;
      }[];
      target_notice_id?: string;
      notice_fields?: {
        record_date: string | null;
        scheduled_payment_date: string | null;
        total_dps_vnd: string | null;
      };
      pages: { page: number; method: string; text: string }[];
    }[];
    notices: DividendNotice[];
    supplementary_disclosures?: DividendDisclosures;
    market_event_supplement?: MarketEventSupplement;
  };
};

/** Duyệt tất cả số trích không tự xác nhận tổng năm hoặc cơ sở cổ phiếu. */
export function dividendReviewResolution(
  plan: ReviewPlan,
  scope: "all" | "selected",
  selected: string[],
  policies: Record<string, AnnualPolicy>,
  basisComplete: boolean,
  amendments: Record<string, Amendment>,
) {
  return {
    notice_ids: scope === "all" ? plan.notice_ids : selected,
    annual_cash_policies: policies,
    basis_complete: basisComplete,
    amendments: Object.fromEntries(
      Object.entries(amendments).filter(([, a]) => a.target_id && a.action),
    ),
  };
}
