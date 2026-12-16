export type ReportSummary = {
  dataset_approved: boolean;
  run_id: number;
  document_id: number;
  version_id: number;
  ticker: string;
  company_name: string | null;
  fiscal_year: number;
  scope: string;
  pipeline: string;
  created_at: string;
  source_format: string;
  sha256: string;
  published_at: string | null;
  retrieved_at: string | null;
  context_status: string | null;
  selected_record_id?: string | null;
  counts: {
    total: number;
    present: number;
    missing: number;
    pending: number;
    approved: number;
    rejected: number;
  };
  review_status: string;
};
type Column = {
  position: number;
  label: string;
  column_role: string | null;
  fiscal_year: number | null;
  period_kind: string;
  as_of_date: string | null;
  period_start: string | null;
  period_end: string | null;
  basis: string;
  restatement_status: string;
};
type Proof = {
  raw_value?: string;
  raw_unit?: string;
  extraction_method?: string;
  row_label?: string;
  row_code?: string;
  row_position?: number;
  statement_key?: string;
  pdf_page_index?: number;
  columns?: Column[];
  [key: string]: unknown;
};
export type Metric = {
  value_origin: string;
  extracted_value: string | null;
  review_revision: number;
  review_status: string;
  approved_value: string | null;
  review: Review | null;
  reviews: Review[];
  id: number | null;
  metric_code: string;
  label: string;
  definition: string;
  value: string | null;
  unit: string;
  status: string;
  reason: string | null;
  evidence: {
    evidence?: Proof | null;
    period_kind?: string;
    as_of_date?: string;
    period_start?: string;
    period_end?: string;
    [key: string]: unknown;
  };
};
export type Line = {
  reviewed_cells: string[];
  position: number;
  code: string;
  code_origin?: string;
  label_match?: string;
  label: string;
  cells: string[];
  numeric_values: (string | null)[];
  unit_kind: string;
  validation_status: string;
};
export type Statement = {
  review_status: string;
  key: string;
  statement_type: string;
  headers: string[];
  columns: Column[];
  lines: Line[];
  metadata: {
    applicable: boolean | null;
    unit_evidence?: { unit: string; method: string };
    cash_flow_method?: string;
    validation_status: string;
  };
};
export type Report = ReportSummary & {
  has_attachment: boolean;
  dataset_review: Review | null;
  dataset_reviews: Review[];
  metrics: Metric[];
  statements: Statement[];
  source: Record<string, unknown>;
  processing: Record<string, unknown>;
};
export type Correction = { value: string; reason: string };
export type CellCorrection = Correction & {
  statement_key: string;
  row_position: number;
  column_position: number;
};
export type Review = {
  corrected_value?: string | null;
  change?: {
    before: string | null;
    after: string | null;
    reason: string;
  } | null;
  cell_corrections?: Record<string, CellCorrection>;
  id: number;
  decision: "approved" | "rejected";
  reviewer: string;
  reason: string;
  created_at: string;
};
export type Job = {
  id: string;
  action: string;
  ticker: string;
  year: number | null;
  run_id: number | null;
  status: "running" | "completed" | "failed" | "interrupted";
  stage: string;
  message: string;
  end_year?: number | null;
  as_of?: string | null;
  result?: { database_run_id?: number; dividend_collection_id?: number };
};

export type EvidenceSelection = {
  metric?: Metric;
  line?: Line;
  statement?: Statement;
  columnIndex?: number;
};

export type ReviewTarget = {
  statement_key?: string;
  row_position?: number;
  column_position?: number;
  metric_code?: string;
};
export type ReviewFocus = { request: number; target: ReviewTarget };
export type DataIssue = {
  id: string;
  run_id: number | null;
  ticker: string;
  fiscal_year: number | null;
  pipeline: string | null;
  category: string;
  title: string;
  detail: string;
  created_at: string | null;
  sha256: string | null;
  status: "open" | "resolved";
  resolution: string | null;
  metric_code: string | null;
  review_target?: ReviewTarget | null;
  /** Chỉ có ở mục đối chiếu giữa nguồn: số đang dùng của từng bản cùng doanh nghiệp/năm. */
  sources?: {
    run_id: number;
    pipeline: string;
    value: string | null;
    review_status: string;
  }[];
  retry?: {
    action: string;
    ticker?: string;
    year?: number;
    end_year?: number;
    as_of?: string;
    run_id?: number;
    record_id?: string;
  };
  targets: (ReviewTarget & {
    row_code: string;
    row_label: string;
    column_label: string;
    raw_value: string;
    used_value: string;
    unit: string | null;
  })[];
  job:
    | (Pick<Job, "id" | "action" | "ticker" | "year" | "run_id" | "stage"> & {
        record_id?: string | null;
        error_code?: string | null;
        end_year?: number | null;
        as_of?: string | null;
      })
    | null;
};

export type WorkspacePage =
  "home" | "manage" | "data" | "analysis" | "comparison" | "dividend" | "watch";

export type CatalogReport = {
  record_id: string;
  company_name: string;
  report_type: string;
  scope: "consolidated";
  summary: string;
  published_at: string;
};
export type CompanySearchResult = {
  ticker: string;
  reports: CatalogReport[];
  record_count: number;
  catalog_url: string;
};
