import { analysisReasons, type AnalysisValue } from "./analytics";

export function dividendValue(cell: AnalysisValue): string {
  return cell.value === null
    ? dividendReasons[cell.reason || ""] || "Chưa đủ dữ liệu"
    : Number(cell.value).toLocaleString("vi-VN", { maximumFractionDigits: 4 });
}
export type FinancialInput = AnalysisValue & {
  source_kind?: string;
  run_id?: number;
  inputs?: Record<string, FinancialInput>;
  missing_inputs?: string[];
  conflicting_inputs?: string[];
  calculation?: FinancialInput;
  reconciliation?: { status: string; difference: string | null };
  comparative_check?: { status: string; comparative: FinancialInput };
  evidence?: {
    statement_key?: string;
    row_code?: string;
    row_label?: string;
    source_url?: string;
    pdf_page_index?: number;
  };
};
export type DividendDisclosures = {
  status: string;
  selection?: {
    method: string;
    requested_years: number[];
    remaining_years: number[];
  };
  documents: {
    document_id: string;
    title: string;
    report_type: string;
    published_date: string;
    policy_status: string;
    source: { url: string; sha256: string };
    attachments: { filename: string; sha256: string }[];
  }[];
  errors: { section: string; document_id?: string; reason: string }[];
};
export type DividendNotice = {
  notice_id: string;
  title: string;
  kind: string;
  published_date: string | null;
  record_date: string | null;
  scheduled_payment_date: string | null;
  ex_date?: string | null;
  ex_date_source?: {
    provider: string;
    url: string;
    sha256: string;
    observed_date: string;
    event_ids: string[];
    source_texts: string[];
    retrieved_at: string;
  } | null;
  credit_date?: string | null;
  trading_date?: string | null;
  registration_date?: string | null;
  share_change?: {
    nature: string;
    additional_shares: string | null;
    registered_shares_after: string | null;
    subscription_ratio: { old_shares: number; offered_shares: number } | null;
    issue_price_vnd: string | null;
  } | null;
  original_scheduled_payment_date?: string | null;
  payment_schedule_amendments?: string[];
  revision_notice_ids?: string[];
  original_values?: {
    total_dps_vnd?: string | null;
    record_date?: string | null;
  };
  effective_status?: string;
  review_status?: string;
  source: { url: string; sha256: string };
  source_text: string;
  reasons: string[];
  effective_reasons?: string[];
  components: {
    profit_year: number;
    dps_vnd: string;
    final?: boolean;
    calculation?: {
      formula: string;
      inputs: { cash_percent: string; par_value_vnd: string };
    };
  }[];
  share_ratio: { factor: string; raw: string } | null;
  share_effect?: {
    kind: string;
    method: string;
    evidence: string[];
  } | null;
};
export type ShareDistribution = {
  id: string;
  notice_id: string;
  title: string;
  distribution_kind: "stock_dividend" | "capitalization_issue";
  profit_year: number | null;
  ratio_percent: AnalysisValue;
  ratio: {
    old_shares: string;
    additional_shares: string;
    percent: string;
    factor: string;
    source_texts: string[];
  } | null;
  source_heading: string;
  rounding_terms: string[];
  reasons: string[];
  review_status: string;
  record_date: string | null;
  ex_date: string | null;
  credit_date: string | null;
  trading_date: string | null;
  completion_status: string;
  completion_evidence: {
    notice_id: string;
    credit_date: string | null;
    trading_date: string | null;
    source: { sha256: string };
  }[];
  source: { sha256: string };
};
export type StockDividendYear = {
  items: ShareDistribution[];
  status: string;
  reason: string | null;
  scope: "observed_installments";
  annual_total_percent: null;
};
export const shareDistributionLabels: Record<string, string> = {
  stock_dividend: "Cổ tức bằng cổ phiếu",
  capitalization_issue: "Tăng vốn từ vốn chủ sở hữu / cổ phiếu thưởng",
};
export type DividendHistoryResult = {
  data_source_policy?: {
    schema_version: number;
    mode: "fixed_field_sources";
    assignments: { provider: string; label: string; fields: string[] }[];
    rules: string[];
  };
  market_event_supplement?: MarketEventSupplement | null;
  reference_basis_date?: string;
  reference_basis?: {
    kind: "cash_entitlement" | "calendar_date";
    date: string;
    notice_ids: string[];
  };
  supplementary_disclosures?: DividendDisclosures | null;
  automatic_metadata_amendments?: Record<
    string,
    {
      target_id: string;
      before: string;
      after: string;
    }
  >;
  collection: {
    id: number;
    sha256: string;
    review_revision: number;
    review: {
      decision: string;
      reviewer: string;
      resolution?: {
        basis_complete?: boolean;
        eps_basis_dates?: Record<string, string>;
      };
    } | null;
  } | null;
  catalog?: {
    catalog_complete: boolean;
    pages_visited: number;
    expected_pages: number;
    catalog_count: number;
    as_of: string;
    retrieved_at: string;
  };
  trend_summary?: {
    requested_years: number;
    comparable_years: number;
    missing_years: { year: number; reason: string }[];
    transitions: { from_year: number; to_year: number; direction: string }[];
    longest_positive_streak_in_selection: number;
    confirmed_annual_years?: number;
    annual_comparable_years?: number;
    longest_confirmed_positive_streak_in_selection?: number;
  };
  timeline: DividendNotice[];
  share_distribution_events?: ShareDistribution[];
  missing_share_distribution_extractions?: string[];
  payment_timeline?: {
    notice_id: string;
    profit_year: number;
    dps_vnd: string;
    record_date: string | null;
    ex_date?: string | null;
    scheduled_payment_date?: string | null;
    record_to_payment_days?: number | null;
    schedule_shift_days?: number | null;
    schedule_reason?: string | null;
    source: { sha256: string };
  }[];
  payment_timeline_state?: "confirmed_no_cash" | "observations";
  payment_year_groups?: NonNullable<
    DividendHistoryResult["payment_calendar"]
  >["groups"];
  payment_calendar?: {
    scope: "selected_profit_years";
    profit_years: number[];
    confirmed_received: false;
    groups: {
      payment_year: number | null;
      items: NonNullable<DividendHistoryResult["payment_timeline"]>[number][];
    }[];
  };
  years: {
    year: number;
    within_collection_period?: boolean;
    calculation_scope?: "confirmed_annual" | "announced_installments";
    source_review_status?: string;
    annual_coverage?: { status: string; reason: string | null };
    annual_confirmation?: {
      document_title?: string;
      page?: number;
      excerpt?: string;
      source: { sha256: string };
    } | null;
    plan_comparison?: {
      status?: "preview" | "approved" | "unavailable";
      as_of?: string;
      announced_dps?: string | null;
      annual_coverage_confirmed?: boolean;
      reviewed_source?: {
        excerpt: string;
        page: number;
        attachment_sha256: string;
      } | null;
      schedule_changes: number;
      canceled_installments: number;
      reason: string | null;
      planned_dps: string | null;
      difference: string | null;
      percent: string | null;
      sources: { excerpt: string; page: number; attachment_sha256: string }[];
    };
    annual_reconciliation?: {
      source_total_dps: string;
      selected_total_dps: string;
      confirmed_total_dps: string | null;
      status: string;
    };
    unresolved_basis_notice_ids?: string[];
    components?: { notice_id: string; profit_year: number; dps_vnd: string }[];
    no_cash_policy?: {
      document_title: string;
      source: { sha256: string };
      verification_method: string;
    } | null;
    known_dps: AnalysisValue;
    stock_dividends?: StockDividendYear;
    annual_dps: AnalysisValue;
    reference_dps: AnalysisValue & {
      basis_method?: string;
      basis_interval?: { start: string; end: string };
      notice_ids?: string[];
    };
    basic_eps: AnalysisValue & {
      source_selection?: {
        used_source: "ssc" | "pdf";
        ssc_run_id: number;
        pdf_run_id: number;
        ssc_value: string | null;
        pdf_value: string | null;
        check: { status: string };
      };
      version_context?: { status: string };
      run_id?: number;
      source_fiscal_year?: number;
      source_column_role?: "current" | "comparative";
      calculation?: FinancialInput;
      financial_inputs?: Record<string, FinancialInput>;
      reconciliation?: { status: string; difference: string | null };
      input_version_conflicts?: string[];
      share_basis?: { status: string; reason: string };
      comparative_check?: {
        status: string;
        comparative: AnalysisValue & { run_id?: number };
      };
    };
    stock_dividend_notices?: {
      notice_id: string;
      share_ratio: { raw: string; factor: string } | null;
      source: { url: string };
    }[];
    payout_percent: AnalysisValue & { blockers?: string[] };
    payout_basis?: {
      period_start?: string;
      through_date?: string;
      events_requiring_reconciliation?: string[];
      reconciliation_requirements?: { notice_id: string; reason: string }[];
      status: string;
      reason: string | null;
      method?: string;
      numerator_dps?: string;
      eps_basis_date?: string;
      review_revision: number;
    };
    coverage_confirmed: boolean;
    changes: { delta: AnalysisValue; growth: AnalysisValue };
    annual_changes?: { delta: AnalysisValue; growth: AnalysisValue };
    basis_chain: {
      notice_id: string;
      raw_dps_vnd: string;
      factor: string;
      chain: string[];
    }[];
  }[];
  basis_events: DividendNotice[];
};
export type MarketEventSupplement = {
  provider: "cafef";
  status: string;
  requested_notice_ids: string[];
  linked_notice_ids: string[];
  unresolved_notice_ids: string[];
  conflicts: { notice_id: string; official_date: string; cafef_date: string }[];
  errors: { reason: string; message: string }[];
  source?: { url: string; sha256: string; retrieved_at: string };
  observed_events?: number;
  events?: {
    event_id: string;
    date: string;
    date_kind: string;
    source_text: string;
    percent: string | null;
  }[];
  limitations?: string[];
};
export const dividendReasons: Record<string, string> = {
  outside_collection_period: "Ngoài phạm vi năm của bộ nguồn đã chọn",
  annual_comparison_not_confirmed:
    "Chưa xác nhận tổng cả hai năm để tính tăng trưởng năm; xem chênh lệch các đợt ở phần chi tiết",
  missing_comparative_balance:
    "Chưa có số dư tiền cuối năm này trong dữ liệu được chọn; không dùng số cuối năm sau",
  missing_reference_share_basis:
    "Chưa đối chiếu được cơ sở cổ phiếu của đợt quyền dùng làm tham chiếu",
  missing_cash_share_basis:
    "Chưa có bằng chứng cơ sở cổ phiếu của đợt tiền mặt so với sự kiện cổ phiếu",
  annual_total_mismatch:
    "Tổng các đợt khác tổng năm trong chứng từ đã đối chiếu",
  partial_source_review:
    "Tổng các đợt đã duyệt; còn khoản chưa duyệt trong năm",
  eps_restatement_requires_basis:
    "EPS có thuyết minh trình bày lại; cần đối chiếu cơ sở trước khi tính Payout",
  unsupported_corporate_action: "Loại sự kiện chưa được chuẩn hóa đủ dữ liệu",
  missing_financial_row: "Chưa đọc được dòng dữ liệu này từ báo cáo đã thu",
  original_income_period_mismatch:
    "Cột KQKD năm gốc lệch kỳ; dùng cột so sánh đã đối chiếu số năm, giữ riêng nguồn gốc",
  empty_financial_cell: "Ô dữ liệu nguồn đang trống",
  invalid_financial_cell: "Ô nguồn không phải số hợp lệ hoặc sai vị trí cột",
  ambiguous_financial_row: "Có nhiều dòng phù hợp, cần đối chiếu nguồn",
  ambiguous_basic_eps: "Có nhiều dòng EPS cơ bản, cần đối chiếu nguồn",
  missing_calculation_inputs: "Chưa đủ đầu vào để tự tính",
  conflicting_calculation_inputs: "Đầu vào tự tính có chênh lệch cần đối chiếu",
  conflicting_calculated_eps:
    "EPS tự tính lệch EPS công bố vượt độ chính xác của ô nguồn",
  conflicting_eps_inputs_versions:
    "Đầu vào EPS năm gốc khác số so sánh trên BCTC năm sau, cần đối chiếu",
  conflicting_eps_input_values:
    "Các đầu vào lợi nhuận tính EPS có chênh lệch phép cộng cần đối chiếu",
  unexpected_eps_deductions_sign:
    "Tổng điều chỉnh giảm EPS mang dấu âm, cần đối chiếu",
  ...analysisReasons,
  comparative_eps_source:
    "EPS đọc từ cột so sánh của BCTC năm sau; giữ rõ nguồn, kỳ và trạng thái duyệt",
  rights_index_record_date_mismatch:
    "Ngày quyền ở danh mục VSDC khác nội dung thông báo; cần đối chiếu",
  zero_basic_eps_in_ssc:
    "Ô EPS trong bảng SSC ghi 0; Payout không tính với mẫu số bằng 0",
  mixed_paid_and_free_share_rights:
    "Thông báo gộp quyền mua và cổ phiếu miễn phí; cần tách điều khoản từng quyền trước khi điều chỉnh",
  unsupported_statement_source: "Chưa có bảng nguồn tài chính đã xác minh",
  conflicting_current_columns: "Các cột cùng kỳ có số khác nhau",
  missing_or_invalid_current_value:
    "Ô nguồn trống hoặc chưa đọc được số hợp lệ",
  dividend_source_not_approved: "Bộ nguồn cổ tức chưa được duyệt",
  eps_not_approved: "EPS trong BCTC chưa được duyệt",
  unsupported_ex_dividend_collection:
    "Lần thu này chưa trích ngày không hưởng quyền",
  unsupported_annual_policy_collection:
    "Luồng thu này chưa hỗ trợ chứng từ chính sách cổ tức",
  unknown_ex_dividend_coverage:
    "Chưa xác định độ phủ nguồn ngày không hưởng quyền của bộ dữ liệu này",
  unknown_annual_policy_coverage:
    "Chưa xác định độ phủ chứng từ chính sách của bộ dữ liệu này",
  missing_dividend_event_ledger: "Chưa thu bộ nguồn cổ tức",
  missing_ex_dividend_source: "Thiếu nguồn ngày giao dịch không hưởng quyền",
  price_date_before_reference_basis:
    "Ngày giá trước ngày cơ sở cổ phiếu của DPS; đặt ngày cơ sở tham chiếu không sau ngày giá",
  unapproved_cash_notices_in_window:
    "Có đợt tiền mặt trong 12 tháng chưa được duyệt nên chưa cộng",
  collection_older_than_price_date:
    "Bộ nguồn cổ tức thu trước ngày giá; có thể thiếu đợt công bố sau ngày thu",
  missing_annual_policy_source:
    "Thiếu nghị quyết hoặc chính sách cổ tức cả năm",
  policy_terms_require_manual_review:
    "Đã thu chứng từ SSC; điều khoản cổ tức trong tệp đính kèm cần đối chiếu thủ công",
  no_cash_notice_not_zero: "Chưa thấy thông báo tiền mặt; chưa kết luận bằng 0",
  unresolved_notice: "Còn thông báo chưa trích đủ thành phần",
  ambiguous_share_event_chain:
    "Các sự kiện cổ phiếu cùng mốc chưa xác định được cách ghép hệ số",
  conflicting_cash_notices:
    "Có thông báo tiền mặt trùng hoặc mâu thuẫn cần đối chiếu",
  unresolved_amendment: "Còn thông báo sửa/hủy chưa xử lý",
  annual_coverage_not_confirmed:
    "Chưa xác nhận tổng cuối cùng cả năm; vẫn phân tích các đợt đã công bố",
  share_basis_not_confirmed: "Chưa xác nhận cơ sở và độ phủ sự kiện cổ phiếu",
  unresolved_share_basis_event:
    "Còn sự kiện cổ phiếu chưa xác định mốc hoặc chưa hỗ trợ",
  missing_original_share_event:
    "Chưa liên kết được thông báo hạch toán với đợt phát hành gốc; cần bằng chứng cùng đợt quyền",
  eps_issuance_reconciliation:
    "Cần đối chiếu loại phát hành và cách đưa cổ phiếu vào EPS; số cổ phiếu đăng ký không thay số bình quân gia quyền",
  multiple_bases_in_year: "Các đợt trong năm có cơ sở cổ phiếu khác nhau",
  missing_confirmed_eps_basis: "Thiếu bằng chứng cơ sở cổ phiếu dùng tính EPS",
  incomplete_share_basis_coverage:
    "Phạm vi đối chiếu sự kiện cổ phiếu chưa phủ đủ kỳ tính",
  eps_basis_requires_event_reconciliation:
    "Có sự kiện cổ phiếu cần đối chiếu với EPS",
  missing_eps_publication_date: "Chưa xác định ngày công bố BCTC chứa EPS",
  eps_source_after_cutoff:
    "BCTC chứa EPS được công bố sau ngày chốt nguồn cổ tức",
  unsupported_eps_basis_ssc: "Chưa xác minh cơ sở EPS khớp cơ sở DPS",
  conflicting_eps_versions: "EPS năm gốc khác số so sánh trên BCTC năm sau",
  eps_dps_basis_mismatch: "Cơ sở EPS khác cơ sở DPS tham chiếu",
  eps_unit_not_confirmed: "Chưa xác nhận đơn vị EPS theo nguồn",
  missing_basic_eps: "Chưa có EPS cơ bản phù hợp",
  zero_eps_requires_source_check: "EPS trên SSC bằng 0, cần kiểm tra chứng từ",
  missing_cfo: "Thiếu lưu chuyển tiền từ hoạt động kinh doanh",
  missing_capex: "Thiếu khoản chi đầu tư đã chọn",
  missing_distribution: "Thiếu khoản phân phối đã chọn",
  eps_share_basis_note: "Cần đối chiếu thuyết minh EPS với sự kiện cổ phiếu",
  share_distribution_reparse_required:
    "Bộ nguồn cũ chưa trích riêng quyền cổ phiếu; cần trích lại và duyệt phiên bản mới",
  no_stock_dividend_notice_not_zero:
    "Chưa ghi nhận thông báo cổ tức cổ phiếu cho năm này; chưa kết luận bằng 0",
  missing_stock_dividend_profit_year:
    "Thông báo chưa xác định duy nhất năm lợi nhuận của cổ tức cổ phiếu",
  unresolved_share_distribution_components:
    "Chưa tách được các khoản cổ phiếu trong thông báo hỗn hợp",
  conflicting_share_distribution_ratio:
    "Tỷ lệ phần trăm và biểu thức CP cũ/CP mới trong nguồn không khớp",
  conflicting_share_distribution_notices:
    "Có thông báo cổ phiếu trùng hoặc mâu thuẫn cùng đợt quyền",
  unverified_saved_payout:
    "Payout trong bản lưu chưa có kết quả xác minh cơ sở DPS/EPS. Cần chạy lại phân tích hiện hành; số trong bản lưu vẫn được giữ nguyên lịch sử.",
  unavailable_operands: "Thiếu số đầu vào đủ điều kiện",
  nonpositive_denominator: "Mẫu số phải lớn hơn 0",
  missing_previous_year: "Thiếu năm liền trước đủ cơ sở",
  not_approved: "Chưa được duyệt",
  rejected: "Bộ nguồn đã bị từ chối",
  missing_confirmed_basis_effective_date:
    "Chưa xác nhận mốc hiệu lực cơ sở cổ phiếu",
  unresolved_share_ratio: "Chưa trích được tỷ lệ cổ phiếu",
  unresolved_profit_year_components:
    "Chưa đối chiếu được thành phần năm lợi nhuận",
  cash_ratio_amount_mismatch:
    "Tỷ lệ theo mệnh giá không khớp số tiền trên cùng dòng nguồn",
  missing_payment_schedule: "Chưa xác định lịch thanh toán",
  missing_record_date: "Chưa xác định ngày đăng ký cuối cùng",
};

export const dividendRemedies: Record<string, string> = {
  ambiguous_share_event_chain:
    "Đối chiếu mẫu số và quan hệ giữa các đợt cùng ngày; không tự nhân các hệ số độc lập.",
  incomplete_share_basis_coverage:
    "Thu bộ nguồn phủ đủ năm lợi nhuận và các ngày quyền đến ngày chốt; xác nhận phạm vi sau khi đối chiếu.",
  eps_basis_requires_event_reconciliation:
    "Đối chiếu loại sự kiện và cách EPS đã điều chỉnh trong thuyết minh. Không dùng hệ số DPS để tự điều chỉnh EPS.",
  missing_eps_publication_date:
    "Kiểm tra metadata ngày công bố từ danh mục SSC, không dùng ngày hiện tại thay thế.",
  eps_source_after_cutoff:
    "Thu cập nhật bộ nguồn cổ tức tới ngày bao gồm mốc công bố BCTC; không dùng báo cáo xuất hiện sau ngày chốt.",
  conflicting_cash_notices:
    "Đối chiếu các thông báo cùng ngày đăng ký và năm lợi nhuận; xác minh bản hủy/thay thế trước khi cộng các đợt.",
  dividend_source_not_approved:
    "Đối chiếu thông báo tại Quản lý dữ liệu → Duyệt dữ liệu, loại Quyền và cổ tức.",
  eps_not_approved:
    "Đối chiếu EPS trong bảng kết quả kinh doanh và duyệt bộ bảng BCTC của năm tương ứng tại Quản lý dữ liệu.",
  unsupported_ex_dividend_collection:
    "Thu lại bằng bộ trích hiện hành để đọc ngày nếu chứng từ ghi rõ. Không suy ngày không hưởng quyền từ ngày đăng ký cuối cùng; duyệt lại không tạo ra dữ liệu còn thiếu.",
  unsupported_annual_policy_collection:
    "Cần bổ sung bước thu, trích và liên kết nghị quyết/chính sách với từng đợt. Đây là giới hạn của luồng thu, chưa là kết luận thiếu tài liệu của doanh nghiệp.",
  unknown_ex_dividend_coverage:
    "Bộ nguồn trước đây chưa ghi nhận phạm vi dữ liệu được hỗ trợ. Thu lại bằng phiên bản hiện tại để ghi nhận phạm vi hỗ trợ; chưa kết luận trường này bị thiếu.",
  unknown_annual_policy_coverage:
    "Bộ nguồn trước đây chưa ghi nhận phạm vi dữ liệu được hỗ trợ. Thu lại để ghi nhận phạm vi hỗ trợ; chưa kết luận doanh nghiệp thiếu nghị quyết.",
  missing_dividend_event_ledger:
    "Thu thông báo tại Quản lý dữ liệu → Thu thập & chuẩn hóa, loại Quyền và cổ tức.",
  not_approved:
    "Đối chiếu nguồn và lưu quyết định duyệt tại Quản lý dữ liệu. Duyệt nguồn cổ tức và số liệu BCTC là hai việc riêng.",
  rejected: "Xem lý do từ chối, sửa hoặc thu lại dữ liệu rồi đối chiếu lại.",
  annual_coverage_not_confirmed:
    "Các phép tính trên các đợt đã công bố vẫn dùng được khi đủ đầu vào. Chỉ cần bổ sung bằng chứng nếu muốn xác nhận tổng cuối cùng cả năm; không coi thiếu thông báo là cổ tức bằng 0.",
  share_basis_not_confirmed:
    "Kiểm tra sự kiện làm thay đổi số cổ phiếu và xác nhận độ phủ nguồn trong phần duyệt cổ tức.",
  unresolved_share_basis_event:
    "Bổ sung bằng chứng về loại sự kiện, tỷ lệ và mốc hiệu lực. Sự kiện chưa được hỗ trợ vẫn chặn tính toán.",
  multiple_bases_in_year:
    "Các đợt có cơ sở cổ phiếu khác nhau; xem DPS tham chiếu sau khi đối chiếu chuỗi điều chỉnh.",
  missing_confirmed_eps_basis:
    "Cần dữ liệu có nguồn về số cổ phiếu bình quân và điều chỉnh EPS; ngày nhập tay không chứng minh cùng cơ sở với DPS.",
  unsupported_eps_basis_ssc:
    "Cần đối chiếu thuyết minh EPS và sự kiện cổ phiếu của từng kỳ với cơ sở DPS. Đọc được EPS hoặc số cổ phiếu bình quân chưa đồng thời xác minh hai chỉ tiêu cùng cơ sở.",
  conflicting_eps_versions:
    "Đối chiếu EPS năm gốc và cột so sánh năm sau; không tự thay số, lấy trung bình hoặc kết luận hồi tố khi chưa có căn cứ.",
  eps_dps_basis_mismatch:
    "Đối chiếu cơ sở EPS với chuỗi điều chỉnh DPS; chưa thể dùng hai số trên cơ sở khác nhau.",
  missing_basic_eps: "Thu và đối chiếu dòng EPS cơ bản trong BCTC của năm này.",
  eps_unit_not_confirmed:
    "Đối chiếu đơn vị đồng/cổ phiếu của EPS trong chứng từ BCTC.",
  unresolved_notice:
    "Đọc thông báo nguồn, xử lý thành phần hoặc số tiền chưa trích được; sửa bộ trích rồi chạy lại nếu dữ liệu sai.",
  unresolved_amendment:
    "Liên kết thông báo sửa/hủy với thông báo gốc và ghi nhận kết quả đối chiếu trong phần duyệt cổ tức.",
  no_cash_notice_not_zero:
    "Kiểm tra danh mục và nguồn bổ sung. Chưa thấy thông báo không có nghĩa doanh nghiệp trả 0 đồng.",
  missing_record_date:
    "Đối chiếu ngày đăng ký cuối cùng trong thông báo gốc; nếu bộ trích bỏ sót, sửa code rồi thu lại.",
  missing_payment_schedule:
    "Đối chiếu lịch thanh toán trong thông báo gốc và các bản điều chỉnh.",
  missing_ex_dividend_source:
    "Đối chiếu ngày GDKHQ trong chứng từ chính thức VSDC/SSC. Thiếu dữ kiện thì giữ trống; không suy lùi từ ngày đăng ký cuối cùng.",
  missing_annual_policy_source:
    "Cần thu nghị quyết ĐHĐCĐ/HĐQT hoặc tài liệu chính sách chính thức và liên kết với các đợt cổ tức; luồng hiện tại chưa chuẩn hóa phần này.",
  nonpositive_denominator:
    "Không áp dụng payout khi EPS không dương; duyệt lại không làm tỷ số này có ý nghĩa.",
};

export type CashValue = AnalysisValue & {
  run_id?: number | null;
  source_fiscal_year?: number | null;
  source_column_role?: string | null;
  definition?: string;
  missing_inputs?: string[];
  evidence?: {
    statement_key?: string;
    row_code?: string;
    row_label?: string;
    columns?: { label: string; raw_value: string; used_value: string }[];
  };
};
type DividendYieldRow = {
  year: number;
  dps_vnd: string | null;
  calculation_scope: string | null;
  value_percent: string | null;
  status: string;
  reason: string | null;
};
export type DividendYield = {
  status: "needs_price" | "available";
  price_vnd: string | null;
  price_date: string | null;
  price_source: "user_input";
  reference_basis_date?: string | null;
  years: (DividendYieldRow & {
    source_dps_vnd: string | null;
    basis_event_ids: string[];
    blocking_event_ids: string[];
  })[];
  trailing_12m: {
    status: "available" | "partial" | "unavailable";
    reason: string | null;
    window: { start: string; end: string; date_field: string };
    dps_vnd: string | null;
    value_percent: string | null;
    notice_ids: string[];
    excluded_notice_ids: string[];
    basis_event_ids: string[];
    blocking_event_ids: string[];
    collection_as_of: string | null;
    warnings: string[];
  } | null;
  limitations?: string[];
};
export type DividendResult = {
  selected_year_cash_flow?: import("./analytics").CashFlowAnalysis;
  cash_sustainability?: {
    lowest_residual_year: number | null;
    evaluated_years: number[];
    shortfall_years: number[];
    changes: {
      year: number;
      previous_year: number;
      run_id: number | null;
      previous_run_id: number | null;
      change: CashValue;
      effects: Record<"cfo" | "capex" | "distribution", CashValue>;
    }[];
  };
  financial_source_plan?: {
    year: number;
    primary_run_id: number;
    primary_source: string;
    supplement_run_id: number | null;
    attachment_sha256?: string | null;
    manual_checks_by_year?: { year: number; reasons: string[] }[];
  }[];
  history: DividendHistoryResult;
  dividend_yield?: DividendYield;
  snapshot_id: string;
  formula_version: string;
  mode: string;
  ticker: string;
  company_name: string | null;
  years: number[];
  points: {
    year: number;
    source_fiscal_year?: number | null;
    source_column_role?: string | null;
    run_id: number | null;
    source_sha256: string | null;
    inputs: Record<string, CashValue>;
    calculations: Record<string, CashValue>;
    interpretation: string | null;
    financial_inputs?: Record<string, FinancialInput>;
    financial_context?: Record<string, CashValue>;
  }[];
  data_requirements: {
    function: string;
    label: string;
    reason: string;
    required: string[];
    consequence: string;
    status?: string;
    facts: string[];
    available_years: number[];
    blockers: { year: number | null; reason: string }[];
    source_checks: {
      field: string;
      required?: boolean;
      status: string;
      reason: string | null;
      present_notice_ids: string[];
      missing_notice_ids: string[];
    }[];
  }[];
  limitations: string[];
};
