export type AnalysisValue = {
  value: string | null;
  status: string;
  reason: string | null;
  warnings?: string[];
  calculation_scope?: "confirmed_annual" | "announced_installments";
  interpretation?: string | null;
  review_status?: string;
  review_revision?: number;
  candidate_id?: number;
  value_origin?: string;
  evidence?: unknown;
  formula?: string;
  label?: string;
  unit?: string;
  operands?: string[];
  operand_labels?: Record<string, string>;
};
export type AnalysisPoint = {
  year: number;
  run_id: number | null;
  source_sha256: string | null;
  source: Record<string, unknown> | null;
  dataset_approved: boolean;
  metrics: Record<string, AnalysisValue>;
  ratios: Record<string, AnalysisValue>;
  changes: Record<string, { delta: AnalysisValue; growth: AnalysisValue }>;
};
export type AnalysisResult = {
  roe_analysis?: RoeAnalysisResult;
  cash_flow_analysis?: CashFlowAnalysis;
  roe_comparison?: RoeComparisonResult;
  comparison_group?: ComparisonGroup & { selected_tickers: string[] };
  snapshot_id: string;
  formula_version: string;
  mode: string;
  kind: string;
  baseline: string | null;
  metric_labels: Record<string, string>;
  years: number[];
  series: {
    ticker: string;
    company_name: string | null;
    points: AnalysisPoint[];
  }[];
  comparisons: {
    year: number;
    items: Record<
      string,
      {
        baseline: string;
        sample_count: number;
        sample_total: number;
        sample_tickers: string[];
        median: AnalysisValue;
        differences: Record<
          string,
          { delta: AnalysisValue; growth: AnalysisValue }
        >;
      }
    >;
  }[];
  limitations: string[];
};
export type StatementInput = AnalysisValue & {
  label: string;
  run_id?: number | null;
  fiscal_year?: number;
  source_fiscal_year?: number;
  source_column_role?: string;
  opening_basis?: "previous_approved_report";
  evidence?: {
    source_sha256?: string;
    statement_key?: string;
    row_code?: string;
    row_label?: string;
    columns?: { label: string; raw_value: string; used_value: string }[];
  };
};
export type RoeProfile = {
  ticker: string;
  year: number;
  run_id: number | null;
  source_sha256: string | null;
  status: string;
  inputs: Record<string, StatementInput>;
  opening_reconciliation?: Record<
    string,
    {
      label: string;
      previous: StatementInput;
      difference: AnalysisValue;
    }
  >;
  averages: Record<string, AnalysisValue>;
  factors: Record<string, AnalysisValue>;
  roe: AnalysisValue;
  blockers: { input: string; label: string; reason: string }[];
};
type DuPontMetadata = {
  formula_version: string;
  factors: { code: string; label: string; unit: string; formula: string }[];
  limitations: string[];
};
export type RoeAnalysisResult = DuPontMetadata & {
  ticker: string;
  profiles: RoeProfile[];
};
export type RoeComparisonResult = DuPontMetadata & {
  method: string;
  substitution_orders: number;
  periods: {
    year: number;
    profiles: RoeProfile[];
    comparisons: {
      ticker: string;
      baseline: string;
      status: string;
      difference: AnalysisValue;
      contributions: Record<string, AnalysisValue>;
      reconciliation: { status: string; exact_residual: string | null };
    }[];
  }[];
};
export type CashFlowCheck = {
  status: string;
  residual: AnalysisValue;
  tolerance_vnd: string | null;
};
type CashFlowBridge = {
  year: number;
  source_column_role: string;
  run_id: number | null;
  source_sha256: string | null;
  method: string | null;
  status: string;
  reason: string | null;
  complete: boolean;
  reconciled: boolean;
  lines: Record<string, StatementInput & { role: string; group: string }>;
  groups: Record<string, AnalysisValue>;
  net_income: AnalysisValue;
  calculated_cfo: AnalysisValue;
  subtotal_check: CashFlowCheck;
  reconciliation: CashFlowCheck;
  issues: { code: string; label: string; reason: string }[];
  steps: {
    code: string;
    label: string;
    value: string;
    before: string;
    after: string;
    role: string;
  }[];
};
export type CashFlowAnalysis = {
  comparison_basis?: "dividend_cash_inputs" | "same_report_comparative";
  formula_version: string;
  method: string;
  operand_codes: string[];
  group_labels: Record<string, string>;
  limitations: string[];
  periods: {
    year: number;
    current: CashFlowBridge;
    previous: CashFlowBridge;
    change: {
      complete: boolean;
      difference: AnalysisValue;
      contributions: Record<string, AnalysisValue>;
      residual_difference: AnalysisValue;
      explained: AnalysisValue;
      reconciliation: CashFlowCheck;
    };
  }[];
};
export type ComparisonGroup = {
  id: string;
  label: string;
  tickers: string[];
  note: string;
  available_tickers?: string[];
  missing_tickers?: string[];
};
/**
 * Quy một chuỗi giá trị theo năm về chỉ số, năm đầu = 100, để so tốc độ thay đổi của các
 * doanh nghiệp có quy mô khác nhau. Mọi doanh nghiệp dùng chung năm gốc (năm đầu của dải
 * năm); trả null khi giá trị năm gốc thiếu hoặc không dương, vì chia cho nền ≤ 0 không có
 * nghĩa. Chỉ dùng cho biểu đồ; bảng và JSON vẫn giữ số gốc.
 */
export function indexToBase(
  values: (string | null)[],
): (string | null)[] | null {
  const base = values[0] === null ? NaN : Number(values[0]);
  if (!(base > 0)) return null;
  return values.map((v) =>
    v === null ? null : String((Number(v) / base) * 100),
  );
}

export const analysisReasons: Record<string, string> = {
  direct_cash_flow_method:
    "Báo cáo dùng phương pháp trực tiếp; không dựng cầu nối LNTT → CFO gián tiếp",
  unresolved_cash_flow_method: "Chưa xác định rõ phương pháp lập BCLCTT",
  unmapped_operating_line:
    "Có dòng HĐKD chưa ánh xạ; cần đối chiếu trước khi xác nhận đủ cầu nối",
  incomplete_dupont_inputs:
    "Chưa đủ đầu vào DuPont hợp lệ ở cả hai doanh nghiệp",
  nonpositive_assets:
    "Tài sản đầu và cuối năm cần dương để phân rã theo cơ sở này",
  nonpositive_equity: "Vốn chủ sở hữu cần dương để tính theo cơ sở này",
  no_interest_expense:
    "Không có chi phí lãi vay trong năm; không tính khả năng trả lãi",
  nonpositive_revenue: "Doanh thu cần dương để tính biên lợi nhuận",
  nonpositive_net_income: "LNST cần dương để tính tỷ lệ trên lợi nhuận",
  nonpositive_free_cash_flow:
    "Dòng tiền tự do âm hoặc bằng 0; cổ tức phải dùng nguồn tiền khác",
  unexpected_outflow_sign:
    "Dòng chi trong báo cáo mang dấu thu; cần đối chiếu chứng từ",
  not_approved: "Chưa được duyệt",
  missing_financial_row: "Thiếu dòng chỉ tiêu trong bảng nguồn",
  ambiguous_financial_row:
    "Có nhiều dòng chỉ tiêu chưa xác định được dòng dùng",
  missing_or_ambiguous_statement:
    "Thiếu hoặc có nhiều bảng báo cáo chưa xác định rõ",
  unresolved_line_definition: "Tên dòng chưa khớp định nghĩa chỉ tiêu",
  empty_financial_cell: "Ô nguồn đang trống; không coi là số 0",
  invalid_financial_cell: "Ô nguồn chưa có số hợp lệ",
  conflicting_financial_columns: "Các cột cùng kỳ có số liệu mâu thuẫn",
  unsupported_statement_source:
    "Chưa có bảng SSC được xác minh cho phép tính này",
  rejected: "Số liệu bị từ chối",
  missing_metric: "Thiếu chỉ tiêu",
  incompatible_context: "Định danh/kỳ/phạm vi đầu vào không khớp báo cáo",
  incompatible_period: "Kỳ chưa phù hợp năm lịch trọn vẹn",
  inconsistent_statement_period:
    "Có cột cùng vai trò nhưng khác kỳ báo cáo; cần đối chiếu trước khi dùng số năm",
  incompatible_unit: "Đơn vị chưa phù hợp VND",
  missing_value: "Thiếu giá trị",
  missing_or_ambiguous_row: "Chưa xác định được dòng chỉ tiêu trong báo cáo",
  missing_or_invalid_current_value:
    "Giá trị kỳ hiện tại bị thiếu hoặc chưa hợp lệ",
  conflicting_current_columns: "Các cột kỳ hiện tại có số liệu chưa thống nhất",
  invalid_normalized_monetary_value: "Chưa chuẩn hóa được số tiền hợp lệ",
  unverified_report_context:
    "Chưa xác minh được thông tin kỳ và phạm vi báo cáo",
  missing_report: "Chưa chọn hoặc chưa có báo cáo năm này",
  unavailable_operands: "Thiếu số đầu vào đủ điều kiện",
  nonpositive_denominator: "Mẫu số phải lớn hơn 0",
  missing_previous_year: "Thiếu năm liền trước",
  no_available_sample: "Chưa có mẫu đủ điều kiện",
};

const reviewNames: Record<string, string> = {
  source_unreviewed: "Bảng nguồn chưa được duyệt đầy đủ",
  approved: "Đã duyệt",
  rejected: "Đã từ chối",
  pending_review: "Chờ duyệt",
  missing_or_ambiguous: "Thiếu hoặc chưa xác định rõ",
};
const originNames: Record<string, string> = {
  machine_extraction: "Số trích từ báo cáo",
  human_review_correction: "Số đã được người duyệt chỉnh sửa",
  // Gắn bởi read_fact/statement_metrics ở backend cho dòng đọc từ bảng BCTC và số tính ra.
  reported: "Số đọc từ bảng báo cáo tài chính",
  calculated: "Số tính từ các dòng báo cáo",
};
export const reviewName = (value?: string) =>
  value
    ? reviewNames[value] || "Chưa xác định trạng thái duyệt"
    : "Chưa có dữ liệu";
export const originName = (value?: string) =>
  value
    ? originNames[value] || "Chưa xác định nguồn số liệu"
    : "Chưa có dữ liệu";

export function formulaName(
  ratio: AnalysisValue,
  labels: Record<string, string>,
) {
  const names = { ...labels, ...ratio.operand_labels };
  const operands = ratio.operands;
  if (!operands?.length || operands.some((code) => !names[code]))
    return "Chưa có đủ thông tin công thức";
  // Ô cũ chỉ có hai toán hạng mà không ghi công thức được hiểu là phép chia.
  const formula =
    ratio.formula ??
    `${operands[0]} / ${operands[1]}${ratio.unit === "percent" ? " × 100" : ""}`;
  // Thay mã bằng tên từ mã dài đến ngắn để mã con (vd. "cfo") không ăn vào mã dài hơn.
  return [...operands]
    .sort((a, b) => b.length - a.length)
    .reduce((text, code) => text.replaceAll(code, names[code]), formula)
    .replaceAll(" / ", " ÷ ")
    .replace(/ [×*] 100$/, " × 100%");
}
