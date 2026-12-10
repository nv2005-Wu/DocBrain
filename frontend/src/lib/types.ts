export interface User {
  id: string;
  email: string;
  nickname: string;
  avatar_url: string;
  bio: string;
  role: "user" | "doc_engineer" | "admin";
  department: string;
  is_active: boolean;
  created_at: string;
}

export interface Page<T> {
  items: T[];
  total: number;
  page: number;
  size: number;
  pages: number;
}

export interface DocumentItem {
  id: string;
  filename: string;
  file_type: string;
  file_size: number;
  page_count: number;
  status: string;
  doc_class: string;
  folder: string;
  tags: string[];
  created_at: string;
  processed_at: string | null;
}

export interface Entity {
  type: string;
  value: string;
  confidence: number;
}

export interface TableData {
  index: number;
  page: number;
  headers: string[];
  rows: string[][];
  row_count: number;
  col_count: number;
  source: string;
}

export interface DocumentDetail extends DocumentItem {
  parsed_text: string;
  ocr_text: string;
  layout: { blocks?: Array<Record<string, unknown>>; warnings?: string[] };
  entities: Entity[];
  tables: TableData[];
  meta: {
    summary?: string;
    keywords?: Array<{ word: string; weight: number }>;
    fields?: Record<string, string>;
    cost?: Record<string, number | string | boolean>;
    warnings?: string[];
    ocr_engine?: string;
    ocr_confidence?: number;
    class_confidence?: number;
    steps?: string[];
    [key: string]: unknown;
  };
}

export interface TaskItem {
  id: string;
  run_id: string | null;
  document_id: string | null;
  template_id: string | null;
  task_type: string;
  status: string;
  priority: number;
  progress: number;
  retry_count: number;
  duration_ms: number;
  error_message: string;
  result_file_path: string;
  output_data: Record<string, unknown>;
  created_at: string;
  finished_at: string | null;
}

export interface PipelineStep {
  id: string;
  run_id: string;
  step_key: string;
  step_type: string;
  name: string;
  sequence: number;
  status: string;
  attempts: number;
  max_attempts: number;
  condition: Record<string, unknown>;
  output_data: Record<string, unknown>;
  error_message: string;
  duration_ms: number;
  started_at: string | null;
  finished_at: string | null;
}

export interface PipelineRun {
  id: string;
  task_id: string | null;
  workflow_run_id: string | null;
  document_id: string | null;
  template_id: string | null;
  task_type: string;
  status: string;
  progress: number;
  current_step: string;
  plan: Record<string, unknown>;
  config_hash: string;
  pipeline_version: string;
  result_file_path: string;
  error_message: string;
  started_at: string | null;
  finished_at: string | null;
  created_at: string;
  steps: PipelineStep[];
}

export interface RunEvent {
  seq: number;
  type: string;
  run_status: string;
  progress: number;
  payload: Record<string, unknown>;
  created_at: string;
}

export interface DocumentVersion {
  id: string;
  document_id: string;
  run_id: string | null;
  version: number;
  pipeline_version: string;
  model_version: string;
  config_hash: string;
  created_at: string;
}

export interface DocumentVersionDetail extends DocumentVersion {
  artifact: Record<string, unknown>;
}

export interface DocumentVersionCompare {
  document_id: string;
  left_version: number;
  right_version: number;
  changed_sections: string[];
  fields_added: string[];
  fields_removed: string[];
  fields_changed: string[];
  text_length_left: number;
  text_length_right: number;
  entity_count_left: number;
  entity_count_right: number;
  table_count_left: number;
  table_count_right: number;
}

export interface TemplateVersion {
  id: string;
  template_id: string;
  version: number;
  structure: Record<string, unknown>;
  variables: Array<{ name: string; label?: string; required?: boolean }>;
  created_by: string | null;
  created_at: string;
}

export interface TemplateVersionDetail extends TemplateVersion {
  content_base64: string;
}

export interface ExtractionRule {
  id: string;
  name: string;
  doc_class: string;
  pattern: string;
  group_index: number;
  flags: string;
  priority: number;
  is_active: boolean;
  created_at: string;
  updated_at: string;
}

export interface TemplateItem {
  id: string;
  name: string;
  type: "word" | "pdf" | "excel";
  description: string;
  variables: Array<{ name: string; label?: string; required?: boolean }>;
  structure?: Record<string, unknown> | null;
  version: number;
  is_active: boolean;
  used_count: number;
  created_at: string;
}

export interface WorkflowStep {
  id: string;
  type: "parse" | "ocr" | "extract" | "generate";
  name: string;
  config: Record<string, unknown>;
}

export interface WorkflowItem {
  id: string;
  name: string;
  description: string;
  steps: WorkflowStep[];
  is_active: boolean;
  run_count: number;
  created_at: string;
}

export interface RunItem {
  id: string;
  workflow_id: string;
  document_id: string | null;
  status: string;
  current_step: string;
  steps_state: Array<{ id: string; type: string; name: string; status: string; message?: string }>;
  error_message: string;
  started_at: string | null;
  finished_at: string | null;
  created_at: string;
}

export interface ScheduledJobItem {
  id: string;
  workflow_id: string;
  name: string;
  cron: string;
  watch_dir: string;
  is_active: boolean;
  last_run_at: string | null;
  next_run_at: string | null;
  last_status: string;
}

export interface AdminStats {
  users: number;
  documents: number;
  tasks: number;
  failed_tasks: number;
  storage_backend: string;
  storage_encrypt: boolean;
  ocr_engine: string;
  ocr_available: boolean;
  task_mode: string;
  queue_depths: Record<string, number>;
}

export interface UsageRow {
  user_id: string;
  email: string;
  department: string;
  month: string;
  document_count: number;
  page_count: number;
  success_count: number;
  failed_count: number;
  cost: number;
  quota_pages: number;
  usage_ratio: number;
}

export interface QuotaItem {
  id: string;
  scope: "user" | "department";
  subject_id: string;
  monthly_pages: number;
  monthly_docs: number;
  month: string;
  alert_ratio: number;
}

export interface AuditItem {
  id: string;
  user_id: string | null;
  action: string;
  resource_type: string;
  resource_id: string;
  ip: string;
  detail: Record<string, unknown>;
  created_at: string;
}

export interface CostReport {
  month: string;
  total_documents: number;
  total_pages: number;
  total_cost: number;
  by_department: Array<Record<string, unknown>>;
  by_user: Array<Record<string, unknown>>;
  top_users: Array<Record<string, unknown>>;
  alerts: Array<Record<string, unknown>>;
}

export interface UsageOverview {
  user_id: string;
  email: string;
  department: string;
  month: string;
  document_count: number;
  page_count: number;
  success_count: number;
  failed_count: number;
  cost: number;
  quota_pages: number;
  quota_docs: number;
  usage_ratio: number;
}

export interface ApiKeyItem {
  id: string;
  name: string;
  masked: string;
  is_active: boolean;
  last_used_at: string | null;
  created_at: string;
  plain_key?: string;
}

export interface UploadResult {
  items: Array<{ document_id: string; filename: string; status: string; message: string }>;
  accepted: number;
  rejected: number;
}
