export interface UserMeResponse {
  user: {
    id: string;
    email: string;
    full_name: string;
    role: string;
  };
  organization: {
    id: string;
    name: string;
    slug: string;
    plan_tier: string;
    monthly_analysis_limit: number;
    data_retention_days: number;
  };
  usage_this_month: {
    analyses_used: number;
    analyses_limit: number;
    total_tokens: number;
    estimated_cost_usd: string;
  };
  legal_disclaimer: string;
}

export interface LotSummary {
  id: string;
  title: string;
  uf: string | null;
  city: string | null;
  source_type: string;
  domain_trust_status: string;
  documents_count: number;
  has_matricula: boolean;
  latest_analysis: {
    id: string;
    status: string;
    risk_score: number | null;
    risk_level: string | null;
    completed_at: string | null;
  } | null;
  created_at: string;
}

export interface CaixaCatalogItemDTO {
  id: string;
  caixa_id: string;
  uf: string;
  city: string;
  neighborhood: string | null;
  address: string | null;
  property_type: string | null;
  description: string | null;
  appraisal_value: string | null;
  min_bid: string | null;
  discount_pct: string | null;
  modality: string | null;
  source_url: string | null;
  collected_at: string | null;
  is_active: boolean;
}

export interface FindingDTO {
  id: string;
  category: string;
  field_key: string;
  label: string;
  normalized_value: string;
  verification_status:
    | "VERIFIED"
    | "VERIFIED_OCR"
    | "CONFLICT_NEEDS_REVIEW"
    | "UNVERIFIED"
    | "NOT_FOUND";
  quote_exact: string | null;
  page_number: number | null;
  clause_ref: string | null;
  char_start: number | null;
  char_end: number | null;
  match_score: number | null;
  model_a_payload: Record<string, unknown> | null;
  model_b_payload: Record<string, unknown> | null;
}

export interface MissingInfoDTO {
  id: string;
  severity: "high" | "medium" | "low";
  code: string;
  title: string;
  description: string;
  recommended_action: string;
}

export interface JudicialProcessDTO {
  id: string;
  cnj_number: string;
  tribunal: string | null;
  status: string;
  classe: string | null;
  assuntos: string[];
  orgao_julgador: string | null;
  filing_date: string | null;
  movements: Array<{ data_hora?: string; nome?: string; codigo?: number }>;
  source_note: string | null;
  checked_at: string;
}

export interface FinancialScenarioDTO {
  id: string;
  scenario_name: string;
  inputs: Record<string, string | number>;
  outputs: {
    cost_breakdown: Record<string, string>;
    total_cash_cost: string;
    total_economic_cost: string;
    market_value_source: string;
    returns_by_market_band: Record<
      "min" | "base" | "max",
      {
        sale_price: string;
        selling_brokerage: string;
        capital_gains_tax_est: string;
        net_sale_proceeds: string;
        net_profit: string;
        roi_pct: string;
        annualized_roi_pct: string;
      }
    >;
  };
}

export interface FullReportDTO {
  legal_disclaimer: string;
  anonymized_lgpd: boolean;
  analysis: {
    id: string;
    status: string;
    prompt_version: string;
    dual_read_mode: string;
    model_a: string | null;
    model_b: string | null;
    risk_score: number | null;
    risk_level: string | null;
    risk_breakdown: Array<{ code: string; points: number; reason: string }>;
    error_message?: string | null;
    telemetry: {
      input_tokens: number;
      output_tokens: number;
      total_tokens: number;
      estimated_cost_usd: string;
    };
    started_at: string;
    completed_at: string | null;
  };
  lot: {
    id: string;
    title: string;
    uf: string | null;
    city: string | null;
    source_type: string;
    auction_url: string | null;
    auctioneer_name: string | null;
    auctioneer_registry: string | null;
    domain_trust_status: string;
    domain_trust_details: {
      status?: string;
      domain?: string | null;
      warnings?: string[];
      recommendations?: string[];
    } | null;
    collected_at: string | null;
  };
  documents: Array<{
    id: string;
    doc_type: string;
    filename: string;
    page_count: number;
    ocr_used: boolean;
    low_text_pages: number[];
    pages: Array<{ page_number: number; text: string }>;
  }>;
  missing_info_panel: MissingInfoDTO[];
  findings: FindingDTO[];
  judicial_processes: JudicialProcessDTO[];
  financial_scenarios: FinancialScenarioDTO[];
}
