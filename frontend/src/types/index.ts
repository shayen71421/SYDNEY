export interface VariantSearchResult {
  id: number;
  hgvs_c: string | null;
  hgvs_p: string | null;
  protein_change: string | null;
  gene: string;
  gene_full_name: string | null;
  variant_type: string | null;
  clinical_significance: string | null;
  clinvar_id: string | null;
  review_status: string | null;
  diseases: string[];
}

export interface VariantDetail extends VariantSearchResult {
  description: string | null;
  clinvar_data: Record<string, unknown> | null;
  gnomad_af?: number | null;
  gnomad_data?: Record<string, unknown> | null;
  why_matters?: string | null;
  evidence: EvidenceItem[];
  report: ReportData | null;
}

export interface EvidenceItem {
  id: number;
  pmid: string;
  title: string;
  authors: string | null;
  journal: string | null;
  year: number | null;
  abstract: string | null;
  evidence_type: string;
  relevance_score: number;
  study_quality_score: number;
  recency_score: number;
  evidence_score: number;
  key_findings: string | null;
}

export interface ReportData {
  id: number;
  variant_id: number;
  confidence_level: string;
  confidence_score: number;
  evidence_volume: number;
  evidence_quality: number;
  study_agreement: number;
  clinvar_review_strength: number;
  executive_summary: string | null;
  clinical_significance: string | null;
  disease_associations: Record<string, unknown>[];
  mechanism_of_action: string | null;
  evidence_overview: string | null;
  confidence_assessment: string | null;
  research_gaps: Record<string, unknown>[];
  ai_summary: string | null;
  created_at: string | null;
}

export interface DashboardStats {
  total_variants: number;
  total_papers: number;
  total_genes: number;
  total_diseases: number;
  recent_searches: string[];
}

export interface GraphNode {
  id: string;
  label: string;
  type: string;
}

export interface GraphEdge {
  source: string;
  target: string;
  label: string;
}

export interface GraphData {
  nodes: GraphNode[];
  edges: GraphEdge[];
}

export interface ResearchGaps {
  rule_based: {
    gaps: string[];
    well_studied: boolean;
    summary: string;
    paper_types: Record<string, number>;
    total_papers: number;
    high_quality_studies: number;
  };
  ai_analysis: string | null;
}

export interface AISummary {
  summary: string;
}

export interface CompareVariantData {
  id: number;
  label: string;
  gene: string;
  clinical_significance: string | null;
  papers: number;
  confidence_score: number;
  confidence_level: string;
  evidence_volume: number;
  evidence_quality: number;
  study_agreement: number;
  clinvar_review_strength: number;
  clinvar_id: string | null;
  review_status: string | null;
}

export interface CompareResponse {
  variant1: CompareVariantData;
  variant2: CompareVariantData;
}

export interface PublicationTrend {
  year: number;
  count: number;
}

export interface PublicationTrendsResponse {
  variant_id: number;
  label: string;
  trends: PublicationTrend[];
}

export interface WhyMattersResponse {
  explanation: string;
}

export interface EvidenceProvenanceItem {
  id: number;
  pmid: string;
  title: string;
  authors: string | null;
  year: number | null;
  evidence_score: number;
  relevance_score: number;
  study_quality_score: number;
  recency_score: number;
  study_type: string | null;
  volume_contrib: number;
  quality_contrib: number;
  agreement_contrib: number;
  review_contrib: number;
  total_contrib: number;
  contribution_pct: number;
}

export interface EvidenceProvenanceResponse {
  variant_id: number;
  total_papers: number;
  confidence_score: number;
  confidence_level: string;
  papers: EvidenceProvenanceItem[];
}

export interface ACMGCriterion {
  code: string;
  strength: string;
  description: string;
  evidence: string;
  classification: string;
}

export interface ACMGClassificationResponse {
  criteria: ACMGCriterion[];
  classification: string;
  pathogenic_score: number;
  benign_score: number;
  net_score: number;
  summary: string;
  total_evidence_papers: number;
}

export interface ClassificationEntry {
  classification: string;
  review_status: string;
  date: string;
}

export interface ClassificationTimelineResponse {
  variant_id: number;
  label: string;
  current_classification: string;
  current_review_status: string;
  history: ClassificationEntry[];
}
