/** 后端统一返回 */
export type ApiResult<T> = {
  ok: boolean;
  data: T;
  message: string;
};

export type DatabaseForm = {
  mode: "local" | "mysql" | "postgres";
  sqlite_path: string;
  host: string;
  port: number;
  name: string;
  user: string;
  has_password: boolean;
};

export type DatabaseInfo = {
  mode: "local" | "remote";
  engine: string;
  label: string;
  target: string;
  connected: boolean;
  error: string;
  form: DatabaseForm;
};

export type LlmInfo = {
  base_url: string;
  model: string;
  image_base_url: string;
  image_model: string;
  embedding_base_url: string;
  embedding_model: string;
  has_key: boolean;
  has_image_key: boolean;
  has_embedding_key: boolean;
};

export type FilesSftpSettings = {
  host: string;
  port: number;
  user: string;
  remote: string;
  has_password: boolean;
  configured: boolean;
  ready: boolean;
};

export type FilesSettings = {
  root: string;
  ready: boolean;
  sftp?: FilesSftpSettings;
  generated?: { path: string; has_files: boolean; follow: boolean; needs_move?: boolean };
};

export type FolderBrowse = {
  path: string;
  parent: string;
  crumbs: { name: string; path: string }[];
  folders: { name: string; path: string }[];
};

export type MilvusInfo = {
  uri: string;
  collection: string;
  enabled: boolean;
  has_token: boolean;
};

export type SettingsInfo = {
  app_name: string;
  api_host: string;
  api_port: number;
  database: DatabaseInfo;
  llm: LlmInfo;
  milvus?: MilvusInfo;
  mind_door?: { enabled: boolean; token: string; url: string };
  files: FilesSettings;
};

export type FilesSource = {
  id: "local" | "sftp";
  label: string;
  configured: boolean;
  ready: boolean;
  root: string;
  message: string;
};

export type FilesStatus = {
  configured: boolean;
  ready: boolean;
  root: string;
  message: string;
  sources: FilesSource[];
};

export type FilesEntry = {
  name: string;
  path: string;
  kind: "dir" | "file";
  size: number;
  mtime: string;
  preview: string;
};

export type FilesList = {
  root: string;
  path: string;
  crumbs: { name: string; path: string }[];
  items: FilesEntry[];
};

export type LlmWrite = {
  base_url: string;
  model: string;
  image_base_url: string;
  image_model: string;
  embedding_base_url: string;
  embedding_model: string;
  api_key: string;
  image_api_key: string;
  embedding_api_key: string;
  milvus_uri: string;
  milvus_token: string;
  milvus_collection: string;
};

export type WardrobeItem = {
  id: number;
  name: string;
  part: string;
  part_label: string;
  color: string;
  secondary_color: string;
  tags: string[];
  source_name: string;
  has_cutout: boolean;
  has_modeled: boolean;
  cutout_url: string;
  modeled_url: string;
  original_url: string;
  created_at: string;
};

export type WardrobeLook = {
  id: number;
  title: string;
  item_ids: number[];
  image_url: string;
  source_image_url: string;
  prompt: string;
  style_name: string;
  style_image_urls: string[];
  image_ratio: string;
  image_quality: string;
  created_at: string;
};

export type WardrobeSuggest = {
  item_ids: number[];
  reason: string;
  items: WardrobeItem[];
};

export type WardrobeStyle = {
  id: number;
  name: string;
  active: boolean;
  image_urls: string[];
  created_at: string;
};

export type WardrobeDetected = {
  name: string;
  part: string;
  color: string;
  secondaryColor: string;
  tags: string[];
  boundingBox: { x: number; y: number; width: number; height: number };
};

export type DatabaseWrite = {
  mode: "local" | "mysql" | "postgres";
  sqlite_path: string;
  host: string;
  port: number | null;
  name: string;
  user: string;
  password: string;
};

export type ModuleInfo = {
  id: string;
  name: string;
  description: string;
  version: string;
  path: string;
  route: string;
  kind: "common" | "app";
  enabled: boolean;
  pinned: boolean;
};

export type ModuleList = {
  items: ModuleInfo[];
  count: number;
};

export type PortalLink = {
  id: number;
  title: string;
  url: string;
  remark: string;
  category: string;
  created_at: string;
};

export type ResumeDoc = {
  id: number;
  title: string;
  target_job: string;
  content: string;
  analysis: string;
  intro: string;
  updated_at: string;
};

export type InterviewMessage = {
  id: number;
  role: "user" | "assistant" | "system";
  content: string;
};

export type InterviewSession = {
  id: number | null;
  resume_id: number;
  messages: InterviewMessage[];
};

export type KbEvidenceMode = "strict" | "loose";

export type KbVisionEngine = "vision" | "ocr";

export type KbLibrary = {
  id: number;
  name: string;
  description: string;
  wiki_enabled: boolean;
  wiki_learn: boolean;
  vision_enabled: boolean;
  vision_engine: KbVisionEngine;
  evidence_mode: KbEvidenceMode;
  rule: string;
  text_limit: number;
  sheet_limit: number;
  sheet_rows: number;
  clean_collapse: boolean;
  chunk_size: number;
  chunk_overlap: number;
  max_chunks: number;
  vector_enabled: boolean;
  link_enabled: boolean;
  link_hops: number;
  audit_mode: "off" | "rules";
  aliases: string;
  split_words: string;
  id_labels: string;
  created_at: string;
};

export type KbWikiItem = {
  id: number;
  title: string;
  wiki_updated_at: string;
  wiki_stale: boolean;
};

export type KbWikiList = {
  items: KbWikiItem[];
  total: number;
  page: number;
  page_size: number;
  all_count: number;
  stale_count: number;
};

export type KbFolder = {
  id: number;
  library_id: number;
  parent_id: number | null;
  name: string;
};

export type KbAskImage = {
  id: number;
  alt: string;
  page: number;
  url: string;
};

export type KbChunk = {
  id: number;
  index: number;
  text: string;
  edited: boolean;
  preview: string;
  vector_ok?: boolean;
  vector_hint?: string;
};

export type KbImageGroup = {
  name: string;
  start: number;
  end: number;
};

export type KbDocAsset = {
  id: number;
  alt: string;
  page: number;
  url: string;
  caption: string;
  keywords: string;
  ocr_text: string;
  vector_ok?: boolean;
  vector_hint?: string;
};

export type KbScoreBar = {
  index: number;
  score: number;
  kept: boolean;
  figures: string[];
  /** 这一段的一句原文。旧记录可能没有。 */
  text?: string;
  /** 弹框里看的这段原文。旧记录可能没有。 */
  body?: string;
};

export type KbAskHit = {
  id: number;
  title: string;
  score: number;
  images?: KbAskImage[];
  preview?: string;
  image_count?: number;
  score_bars?: KbScoreBar[];
  /** 这次交给模型的原文。旧记录可能没有。 */
  snippet?: string;
  /** 这份资料一共有几段。旧记录可能没有。 */
  chunk_count?: number;
  /** 截断前的原文字数。旧记录可能没有。 */
  original_chars?: number;
  /** 前几名没盖住，后来补进来的。 */
  supplemented?: boolean;
};

export type KbAskKind = "answer" | "checklist" | "materials";

export type KbAuditItem = {
  code: string;
  severity: "error" | "warn" | "info";
  message: string;
  claim?: string;
  refs?: { citation: number; id?: number; title: string }[];
};

export type KbAudit = {
  status: "ok" | "warn" | "error";
  score?: number;
  items: KbAuditItem[];
  checked?: number;
  elapsed_ms?: number;
  enabled?: boolean;
};

export type KbAskResult = {
  answer: string;
  citations: KbAskHit[];
  used_llm: boolean;
  evidence_mode?: KbEvidenceMode;
  wiki_update_hint?: string;
  used_vector?: boolean;
  session_id?: number;
  ask_kind?: KbAskKind;
  audit?: KbAudit;
  /** 这一轮的补充说法。只跟着页面走，不进会话记录。 */
  search_extra?: string;
  /** 拿资料图太多时先不铺图，等人点开。 */
  hold_images?: boolean;
  /** 送给模型的资料份数。旧记录可能没有。 */
  sent_total?: number;
  /** 送进去了，但回答没引用。没送进去的不在这里。 */
  uncited?: { id: number; title: string }[];
};

export type KbMindNode = { id: number; kind: string; name: string; also_names?: string; community?: number };
export type KbMindEdge = { id: number; src_id: number; dst_id: number; relation: string; inferred: boolean };
export type KbMindEvidence = {
  id: number;
  document_id: number;
  node_id: number | null;
  edge_id: number | null;
  quote: string;
  file?: string;
};
export type KbMindImage = {
  id: number;
  document_id: number;
  alt: string;
  page: number;
  url: string;
  text: string;
};
export type KbMindGraph = {
  multimodal: boolean;
  hops?: number;
  starts?: number;
  node_cap?: number;
  name_len?: number;
  nodes: KbMindNode[];
  edges: KbMindEdge[];
  evidence: KbMindEvidence[];
  images?: KbMindImage[];
};

export type KbSession = {
  id: number;
  library_id: number;
  title: string;
  updated_at: string;
};

export type KbSessionDetail = KbSession & {
  turns: { question: string; result: KbAskResult }[];
};

/** 发给后端的上一轮问答。search_extra 只在这一页传来传去，刷新后就没了。 */
export type KbAskHistoryItem = {
  question: string;
  answer: string;
  search_extra?: string | null;
};

export type KbCleanRule = {
  how: "contains" | "start" | "end" | "regex";
  action: "replace" | "cut" | "drop_line" | "keep_line";
  find: string;
  replace: string;
};

/** 清洗后某一类的质量结果。过了是留下来的，挡了是被改掉或丢掉的。 */
export type KbQuality = {
  name: string;
  passed: number;
  blocked: number;
};

export type KbDocFlow = {
  parse: string;
  parse_hint: string;
  parse_script: string;
  cleans: string[];
  rules: KbCleanRule[];
  script: string;
  chunk: "chars" | "paragraph" | "whole";
  vector: boolean;
  chunk_size: number;
  chunk_overlap: number;
  max_chunks: number;
  saved?: boolean;
};

export type KbDocument = {
  id: number;
  library_id: number;
  folder_id: number | null;
  title: string;
  file_name: string;
  tags: string;
  kind: string;
  preview: string;
  parse_status: string;
  has_wiki: boolean;
  wiki_summary: string;
  wiki_updated_at: string;
  wiki_stale: boolean;
  vector_state?: "none" | "ready" | "stale";
  index_state?: "text_ready" | "chunk_ready" | "vector_ready" | "stale_vector" | "failed" | "none" | "";
  index_error?: string;
  chunk_count?: number;
  indexed_chars?: number;
  total_chars?: number;
  original_chars?: number;
  clean_edited?: boolean;
  disabled?: boolean;
  has_ready_draft?: boolean;
  vector_ok?: boolean;
  vector_hint?: string;
  flow?: KbDocFlow;
  created_at: string;
  updated_at: string;
};

export type DriveKind = {
  id: string;
  label: string;
  ready: boolean;
};

export type DriveAccount = {
  id: string;
  kind: string;
  kind_label: string;
  name: string;
  app_name: string;
  has_app_key: boolean;
  has_secret: boolean;
  authorized: boolean;
  user_label: string;
  ready: boolean;
  message: string;
};

export type DriveAuthStart = {
  user_code: string;
  verify_url: string;
  qrcode_url: string;
  auth_url: string;
  interval: number;
};

export type DriveEntry = {
  name: string;
  path: string;
  kind: "dir" | "file";
  size: number;
  mtime: string;
  preview: string;
  fsid: number;
  thumb: string;
};

export type DriveList = {
  root: string;
  path: string;
  crumbs: { name: string; path: string }[];
  items: DriveEntry[];
};

export type DriveQuota = {
  total: number;
  used: number;
  remain: number;
  over: boolean;
  total_text: string;
  used_text: string;
  remain_text: string;
  message: string;
};

export type DriveUploadProgress = {
  index: number;
  total: number;
  name: string;
  percent: number;
  stage: "send" | "save";
};

export type DriveProduct = {
  id: number;
  account_id: string;
  account_name: string;
  title: string;
  price: string;
  price_cent: number;
  path: string;
  fsid: number;
  period_days: number;
  period_text: string;
  created_at: string;
};

export type DriveOrder = {
  id: number;
  product_id: number;
  title: string;
  price: string;
  token: string;
  status: "unpaid" | "paid" | "expired" | string;
  pay_channel: string;
  share_url: string;
  share_pwd: string;
  period_days: number;
  period_text: string;
  expire_at: string;
  expired: boolean;
  buyer_path: string;
  paid_at: string;
  created_at: string;
};

export type DataColumn = {
  name: string;
  type: "integer" | "datetime" | "number" | "text";
  /** 数据库里的类型名，例如 VARCHAR(255)、TEXT、INTEGER */
  sql_type?: string;
  readonly: boolean;
  primary: boolean;
  nullable: boolean;
};

export type DataTableInfo = {
  name: string;
  label: string;
  columns: DataColumn[];
  /** 非空时，这张表只能看和改字，不能在数据页新增或删除 */
  row_lock?: string;
};

export type DataRow = Record<string, string | number | boolean | null>;

export type DataRowList = {
  items: DataRow[];
  total: number;
  page: number;
  page_size: number;
};

/** 问数可选的表，只包括自己新建的表。 */
export type AskSheet = {
  name: string;
  label: string;
  columns: DataColumn[];
};

/** BidWare 是否已由工作台拉起。地址来自它自己的配置。 */
export type BidWareStatus = {
  running: boolean;
  url: string;
  message: string;
};

/** 一次提问的结果：人话、实际查询和查出来的行。 */
export type AskResult = {
  answer: string;
  sql: string;
  columns: string[];
  rows: DataRow[];
  truncated: boolean;
};
