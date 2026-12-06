import type {
  ApiResult,
  DatabaseWrite,
  FilesEntry,
  FilesList,
  FilesStatus,
  FolderBrowse,
  InterviewSession,
  KbAskHistoryItem,
  KbAskKind,
  KbAskResult,
  KbMindGraph,
  KbChunk,
  KbSession,
  KbSessionDetail,
  KbDocAsset,
  KbImageGroup,
  KbDocument,
  KbEvidenceMode,
  KbVisionEngine,
  KbFolder,
  KbLibrary,
  KbWikiList,
  LlmWrite,
  ModuleList,
  PortalLink,
  ResumeDoc,
  SettingsInfo,
  AskResult,
  BidWareStatus,
  AskSheet,
  DataRow,
  DataRowList,
  DataTableInfo,
  DriveAccount,
  DriveAuthStart,
  DriveEntry,
  DriveKind,
  DriveList,
  DriveQuota,
  DriveUploadProgress,
  DriveProduct,
  DriveOrder,
  WardrobeDetected,
  WardrobeItem,
  WardrobeLook,
  WardrobeSuggest,
  WardrobeStyle,
} from "./types";

/** 请求后端，失败时抛出中文错误 */
async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const headers = new Headers(init?.headers || {});
  const isForm = typeof FormData !== "undefined" && init?.body instanceof FormData;
  if (init?.body && !isForm && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  const res = await fetch(path, {
    ...init,
    headers,
  });
  const body = (await res.json()) as ApiResult<T>;
  if (!res.ok || !body.ok) {
    throw new Error(body.message || "请求失败");
  }
  return body.data;
}

export function fetchSettings() {
  return request<SettingsInfo>("/api/v1/settings");
}

export function testDatabase(payload: DatabaseWrite) {
  return request<{ connected: boolean }>("/api/v1/settings/test-database", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function saveDatabase(payload: DatabaseWrite) {
  return request<SettingsInfo>("/api/v1/settings/database", {
    method: "PUT",
    body: JSON.stringify(payload),
  });
}

export function saveMindDoor(payload: { enabled: boolean; rotate?: boolean }) {
  return request<SettingsInfo>("/api/v1/settings/mind-door", {
    method: "PUT",
    body: JSON.stringify(payload),
  });
}

export function saveLlm(payload: LlmWrite) {
  return request<SettingsInfo>("/api/v1/settings/llm", {
    method: "PUT",
    body: JSON.stringify(payload),
  });
}

export function testLlm() {
  return request<{ reply: string }>("/api/v1/settings/test-llm", {
    method: "POST",
  });
}

export function saveFilesRoot(root: string, moveGenerated = false) {
  return request<SettingsInfo>("/api/v1/settings/files", {
    method: "PUT",
    body: JSON.stringify({ root, move_generated: moveGenerated }),
  });
}

export function saveFilesSftp(body: { host: string; port: number; user: string; password: string; remote: string }) {
  return request<SettingsInfo>("/api/v1/settings/files/sftp", {
    method: "PUT",
    body: JSON.stringify(body),
  });
}

export function testFilesSftp(body: { host: string; port: number; user: string; password: string; remote: string }) {
  return request<boolean>("/api/v1/settings/files/sftp/test", {
    method: "POST",
    body: JSON.stringify(body),
  });
}

export function browseFolders(path = "") {
  return request<FolderBrowse>(`/api/v1/settings/files/browse?path=${encodeURIComponent(path)}`);
}

export function fetchFilesStatus() {
  return request<FilesStatus>("/api/v1/files/status");
}

export function fetchFilesList(path = "", source = "local") {
  return request<FilesList>(`/api/v1/files/list?path=${encodeURIComponent(path)}&source=${encodeURIComponent(source)}`);
}

export function searchFiles(query: string, path = "", source = "local") {
  return request<{ query: string; path: string; items: FilesEntry[] }>(
    `/api/v1/files/search?q=${encodeURIComponent(query)}&path=${encodeURIComponent(path)}&source=${encodeURIComponent(source)}`,
  );
}

export function makeFilesDir(path: string, name: string, source = "local") {
  return request<FilesEntry>("/api/v1/files/mkdir", {
    method: "POST",
    body: JSON.stringify({ path, name, source }),
  });
}

export function uploadFiles(path: string, files: File[], source = "local") {
  const body = new FormData();
  body.append("path", path);
  body.append("source", source);
  files.forEach((file) => body.append("files", file));
  return request<{ items: FilesEntry[] }>("/api/v1/files/upload", { method: "POST", body });
}

export function renameFilesEntry(path: string, name: string, source = "local") {
  return request<FilesEntry>("/api/v1/files/rename", {
    method: "POST",
    body: JSON.stringify({ path, name, source }),
  });
}

export function moveFilesEntry(path: string, dest: string, source = "local") {
  return request<FilesEntry>("/api/v1/files/move", {
    method: "POST",
    body: JSON.stringify({ path, dest, source }),
  });
}

export function deleteFilesEntry(path: string, source = "local") {
  return request<boolean>("/api/v1/files/delete", {
    method: "POST",
    body: JSON.stringify({ path, source }),
  });
}

export function openFilesEntry(path: string, source = "local") {
  return request<boolean>("/api/v1/files/open", {
    method: "POST",
    body: JSON.stringify({ path, source }),
  });
}

export async function downloadFilesEntry(path: string, filename: string, source = "local") {
  const res = await fetch(`/api/v1/files/download?path=${encodeURIComponent(path)}&source=${encodeURIComponent(source)}`);
  if (!res.ok) {
    let message = "下载失败";
    try {
      const body = (await res.json()) as ApiResult<null>;
      message = body.message || message;
    } catch {
      /* 不是 JSON */
    }
    throw new Error(message);
  }
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filenameFrom(res, filename);
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
}

export function fetchModules() {
  return request<ModuleList>("/api/v1/modules");
}

export function setModuleEnabled(id: string, enabled: boolean) {
  return request<ModuleList>(`/api/v1/modules/${id}/enabled`, {
    method: "PUT",
    body: JSON.stringify({ enabled }),
  });
}

export function setModulePinned(id: string, pinned: boolean) {
  return request<ModuleList>(`/api/v1/modules/${id}/pinned`, {
    method: "PUT",
    body: JSON.stringify({ pinned }),
  });
}

export function setModuleOrder(ids: string[]) {
  return request<ModuleList>("/api/v1/modules/order", {
    method: "PUT",
    body: JSON.stringify({ ids }),
  });
}

export function fetchPortalLinks() {
  return request<{ items: PortalLink[] }>("/api/v1/portal/links");
}

export function createPortalLink(payload: { title: string; url: string; remark: string; category: string }) {
  return request<PortalLink>("/api/v1/portal/links", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function updatePortalLink(id: number, payload: { title: string; url: string; remark: string; category: string }) {
  return request<PortalLink>(`/api/v1/portal/links/${id}`, {
    method: "PUT",
    body: JSON.stringify(payload),
  });
}

export function deletePortalLink(id: number) {
  return request<boolean>(`/api/v1/portal/links/${id}`, {
    method: "DELETE",
  });
}

export function fetchResumeDocs() {
  return request<{ items: ResumeDoc[] }>("/api/v1/resume/docs");
}

export function createResumeDoc(payload: { title: string; target_job: string; content: string }) {
  return request<ResumeDoc>("/api/v1/resume/docs", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function updateResumeDoc(
  id: number,
  payload: { title: string; target_job: string; content: string },
) {
  return request<ResumeDoc>(`/api/v1/resume/docs/${id}`, {
    method: "PUT",
    body: JSON.stringify(payload),
  });
}

export function deleteResumeDoc(id: number) {
  return request<boolean>(`/api/v1/resume/docs/${id}`, {
    method: "DELETE",
  });
}

export function analyzeResumeDoc(id: number) {
  return request<ResumeDoc>(`/api/v1/resume/docs/${id}/analyze`, {
    method: "POST",
  });
}

export function generateResumeIntro(id: number, style: string) {
  return request<ResumeDoc>(`/api/v1/resume/docs/${id}/intro`, {
    method: "POST",
    body: JSON.stringify({ style }),
  });
}

export function fetchInterview(id: number) {
  return request<InterviewSession>(`/api/v1/resume/docs/${id}/interview`);
}

export function startInterview(id: number) {
  return request<InterviewSession>(`/api/v1/resume/docs/${id}/interview/start`, {
    method: "POST",
  });
}

export function replyInterview(id: number, content: string) {
  return request<InterviewSession>(`/api/v1/resume/docs/${id}/interview/reply`, {
    method: "POST",
    body: JSON.stringify({ content }),
  });
}

export function importResumeDoc(file: File) {
  const body = new FormData();
  body.append("file", file);
  return request<ResumeDoc>("/api/v1/resume/docs/import", {
    method: "POST",
    body,
  });
}

function filenameFrom(res: Response, fallback: string) {
  const header = res.headers.get("Content-Disposition") || "";
  const encoded = /filename\*=UTF-8''([^;]+)/i.exec(header);
  if (encoded) {
    try {
      return decodeURIComponent(encoded[1]);
    } catch {
      /* 用后备名 */
    }
  }
  const plain = /filename="?([^";]+)"?/i.exec(header);
  if (plain?.[1] && plain[1] !== "resume.docx") return plain[1];
  if (fallback.includes(".")) return fallback;
  return `${fallback}.docx`;
}

export async function downloadBackup() {
  const res = await fetch("/api/v1/settings/export");
  if (!res.ok) {
    let message = "导出失败";
    try {
      const body = (await res.json()) as ApiResult<null>;
      message = body.message || message;
    } catch {
      /* 不是 JSON */
    }
    throw new Error(message);
  }
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filenameFrom(res, "bruceware-backup.zip");
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
}

export function importBackup(file: File, mode: "replace" | "merge") {
  const body = new FormData();
  body.append("file", file);
  body.append("mode", mode);
  return request<{
    mode: string;
    portal: number;
    resume: number;
    interview: number;
    kb_library: number;
    kb_document: number;
    warnings?: string[];
    backup?: string;
  }>(
    "/api/v1/settings/import",
    {
      method: "POST",
      body,
    },
  );
}

export async function downloadResumeDoc(id: number, filename: string) {
  const res = await fetch(`/api/v1/resume/docs/${id}/export`);
  if (!res.ok) {
    let message = "导出失败";
    try {
      const body = (await res.json()) as ApiResult<null>;
      message = body.message || message;
    } catch {
      /* 不是 JSON */
    }
    throw new Error(message);
  }
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filenameFrom(res, filename);
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
}

export function fetchWardrobeStatus() {
  return request<{ has_reference: boolean; reference_url: string; active_style_id: number; active_style_name: string }>(
    "/api/v1/wardrobe/status",
  );
}

export function saveWardrobeReference(file: File) {
  const body = new FormData();
  body.append("file", file);
  return request<{ has_reference: boolean; reference_url: string }>("/api/v1/wardrobe/reference", {
    method: "POST",
    body,
  });
}

export function fetchWardrobeItems() {
  return request<{ items: WardrobeItem[] }>("/api/v1/wardrobe/items");
}

export function addWardrobeItem(file: File, name: string, part: string) {
  const body = new FormData();
  body.append("file", file);
  body.append("name", name);
  body.append("part", part);
  return request<WardrobeItem>("/api/v1/wardrobe/items", { method: "POST", body });
}

export function deleteWardrobeItem(id: number) {
  return request<boolean>(`/api/v1/wardrobe/items/${id}`, { method: "DELETE" });
}

/** 改衣橱单件的分类或名称 */
export function updateWardrobeItem(id: number, payload: { part?: string; name?: string }) {
  return request<WardrobeItem>(`/api/v1/wardrobe/items/${id}`, {
    method: "PUT",
    body: JSON.stringify(payload),
  });
}

export function analyzeWardrobePhoto(file: File) {
  const body = new FormData();
  body.append("file", file);
  return request<{ upload_id: string; source_name: string; items: WardrobeDetected[] }>("/api/v1/wardrobe/analyze", {
    method: "POST",
    body,
  });
}

export function importWardrobeItems(uploadId: string, items: WardrobeDetected[]) {
  return request<{ items: WardrobeItem[] }>("/api/v1/wardrobe/import", {
    method: "POST",
    body: JSON.stringify({ upload_id: uploadId, items }),
  });
}

export function remakeWardrobeModeled(id: number) {
  return request<WardrobeItem>(`/api/v1/wardrobe/items/${id}/modeled`, { method: "POST" });
}

export function fetchWardrobeLooks() {
  return request<{ items: WardrobeLook[] }>("/api/v1/wardrobe/looks");
}

export function createWardrobeLook(itemIds: number[], title: string, ratio = "", quality = "") {
  return request<WardrobeLook>("/api/v1/wardrobe/looks", {
    method: "POST",
    body: JSON.stringify({ item_ids: itemIds, title, ratio, quality }),
  });
}

export function deleteWardrobeLook(id: number) {
  return request<boolean>(`/api/v1/wardrobe/looks/${id}`, { method: "DELETE" });
}

/** 按改过的提示词重做这一套搭配 */
export function remakeWardrobeLook(lookId: number, prompt: string, ratio = "", quality = "") {
  return request<WardrobeLook>(`/api/v1/wardrobe/looks/${lookId}/remake`, {
    method: "POST",
    body: JSON.stringify({ prompt, ratio, quality }),
  });
}

/** 看本人照片，从衣橱里出 2 套适合这个人的搭配方案 */
export function suggestWardrobeLooks() {
  return request<{ items: WardrobeSuggest[] }>("/api/v1/wardrobe/suggest", { method: "POST" });
}

/** 人、衣服、姿势不变，只换场景 */
export function changeWardrobeScene(lookId: number, scene: string, ratio = "", quality = "") {
  return request<WardrobeLook>("/api/v1/wardrobe/looks/scene", {
    method: "POST",
    body: JSON.stringify({ look_id: lookId, scene, ratio, quality }),
  });
}

/** 从现有搭配或上传图做姿势裂变，张数 1～3 */
export function varyWardrobeLook(lookId?: number, file?: File, count = 2, ratio = "", quality = "") {
  const body = new FormData();
  if (lookId) body.append("look_id", String(lookId));
  if (file) body.append("file", file);
  body.append("count", String(Math.max(1, Math.min(3, count))));
  if (ratio) body.append("ratio", ratio);
  if (quality) body.append("quality", quality);
  return request<{ items: WardrobeLook[] }>("/api/v1/wardrobe/looks/vary", { method: "POST", body });
}

export function fetchWardrobeStyles() {
  return request<{ items: WardrobeStyle[]; active_id: number }>("/api/v1/wardrobe/styles");
}

export function addWardrobeStyle(name: string, files: File[]) {
  const body = new FormData();
  body.append("name", name);
  files.forEach((file) => body.append("files", file));
  return request<WardrobeStyle>("/api/v1/wardrobe/styles", { method: "POST", body });
}

export function setWardrobeStyleActive(id: number, active: boolean) {
  return request<{ items: WardrobeStyle[]; active_id: number }>(`/api/v1/wardrobe/styles/${id}/active`, {
    method: "PUT",
    body: JSON.stringify({ active }),
  });
}

export function deleteWardrobeStyle(id: number) {
  return request<boolean>(`/api/v1/wardrobe/styles/${id}`, { method: "DELETE" });
}

export function fetchKbLibraries() {
  return request<{ items: KbLibrary[] }>("/api/v1/kb/libraries");
}

export function createKbLibrary(name: string, description = "") {
  return request<KbLibrary>("/api/v1/kb/libraries", {
    method: "POST",
    body: JSON.stringify({ name, description }),
  });
}

export function updateKbLibrary(id: number, name: string, description = "") {
  return request<KbLibrary>(`/api/v1/kb/libraries/${id}`, {
    method: "PUT",
    body: JSON.stringify({ name, description }),
  });
}

export function deleteKbLibrary(id: number) {
  return request<boolean>(`/api/v1/kb/libraries/${id}`, { method: "DELETE" });
}

export function updateKbLibraryPolicy(
  id: number,
  wikiEnabled: boolean,
  evidenceMode: KbEvidenceMode,
  rule: string,
  wikiLearn = false,
  visionEnabled = false,
  visionEngine: KbVisionEngine = "vision",
  flow: {
    textLimit?: number;
    sheetLimit?: number;
    sheetRows?: number;
    cleanCollapse?: boolean;
    chunkSize?: number;
    chunkOverlap?: number;
    maxChunks?: number;
    vectorEnabled?: boolean;
  } = {},
  linkEnabled = false,
  linkHops = 3,
  auditMode: "off" | "rules" = "rules",
  aliases = "",
  splitWords = "",
  idLabels = "",
) {
  return request<KbLibrary>(`/api/v1/kb/libraries/${id}/policy`, {
    method: "PUT",
    body: JSON.stringify({
      wiki_enabled: wikiEnabled,
      wiki_learn: wikiLearn,
      vision_enabled: visionEnabled,
      vision_engine: visionEngine,
      evidence_mode: evidenceMode,
      rule,
      text_limit: flow.textLimit ?? 20000,
      sheet_limit: flow.sheetLimit ?? 40000,
      sheet_rows: flow.sheetRows ?? 500,
      clean_collapse: flow.cleanCollapse ?? true,
      chunk_size: flow.chunkSize ?? 400,
      chunk_overlap: flow.chunkOverlap ?? 60,
      max_chunks: flow.maxChunks ?? 40,
      vector_enabled: flow.vectorEnabled ?? true,
      link_enabled: linkEnabled,
      link_hops: linkHops,
      audit_mode: auditMode,
      aliases,
      split_words: splitWords,
      id_labels: idLabels,
    }),
  });
}

export function processKbDocument(
  id: number,
  step: "parse" | "clean" | "chunk" | "vector" | "all",
  flow: {
    parse: string;
    parseHint: string;
    parseScript: string;
    cleans: string[];
    rules: { how: string; action: string; find: string; replace: string }[];
    script: string;
    chunk: string;
    vector: boolean;
    chunkSize: number;
    chunkOverlap: number;
    maxChunks: number;
  },
) {
  return request<KbDocument & { message?: string; quality?: { name: string; passed: number; blocked: number }[]; result_text?: string; chunks?: { id: number; index: number; text: string; edited: boolean; preview: string }[] }>(`/api/v1/kb/documents/${id}/process`, {
    method: "POST",
    body: JSON.stringify({
      step,
      parse: flow.parse,
      parse_hint: flow.parseHint,
      parse_script: flow.parseScript,
      cleans: flow.cleans,
      rules: flow.rules,
      script: flow.script,
      chunk: flow.chunk,
      vector: flow.vector,
      chunk_size: flow.chunkSize,
      chunk_overlap: flow.chunkOverlap,
      max_chunks: flow.maxChunks,
    }),
  });
}

export function fetchKbWikis(
  libraryId: number,
  query: { q?: string; stale?: string; sort?: string; order?: string; page?: number } = {},
) {
  const params = new URLSearchParams();
  if (query.q?.trim()) params.set("q", query.q.trim());
  if (query.stale) params.set("stale", query.stale);
  if (query.sort) params.set("sort", query.sort);
  if (query.order) params.set("order", query.order);
  if (query.page) params.set("page", String(query.page));
  const qs = params.toString();
  return request<KbWikiList>(`/api/v1/kb/libraries/${libraryId}/wikis${qs ? `?${qs}` : ""}`);
}

export function fetchKbFolders(libraryId: number) {
  return request<{ items: KbFolder[] }>(`/api/v1/kb/libraries/${libraryId}/folders`);
}

export function createKbFolder(libraryId: number, name: string, parentId: number | null) {
  return request<KbFolder>(`/api/v1/kb/libraries/${libraryId}/folders`, {
    method: "POST",
    body: JSON.stringify({ name, parent_id: parentId }),
  });
}

export function renameKbFolder(id: number, name: string) {
  return request<KbFolder>(`/api/v1/kb/folders/${id}`, {
    method: "PUT",
    body: JSON.stringify({ name }),
  });
}

export function deleteKbFolder(id: number) {
  return request<boolean>(`/api/v1/kb/folders/${id}`, { method: "DELETE" });
}

export function fetchKbDocuments(libraryId: number, folderId: number | null, q = "", tag = "") {
  const params = new URLSearchParams();
  if (folderId != null) params.set("folder_id", String(folderId));
  if (q.trim()) params.set("q", q.trim());
  if (tag.trim()) params.set("tag", tag.trim());
  const query = params.toString();
  return request<{ items: KbDocument[] }>(`/api/v1/kb/libraries/${libraryId}/documents${query ? `?${query}` : ""}`);
}

/** 按原文件出一份可检查的整理稿，不入库。 */
export async function downloadKbReadyDraft(file: File, job = "", copy = false): Promise<string> {
  const body = new FormData();
  body.append("file", file);
  if (job) body.append("job", job);
  if (copy) body.append("copy", "true");
  const res = await fetch("/api/v1/kb/ready-draft", { method: "POST", body });
  const kind = res.headers.get("content-type") || "";
  if (!res.ok || kind.includes("application/json")) {
    const data = await res.json().catch(() => null);
    throw new Error((data && data.message) || "出稿失败");
  }
  const blob = await res.blob();
  const note = decodeURIComponent(res.headers.get("X-Kb-Note") || "");
  const name = decodeURIComponent(res.headers.get("X-Kb-Name") || "") || `${file.name.replace(/\.[^.]+$/, "")}-图字.docx`;
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  link.click();
  URL.revokeObjectURL(url);
  return note;
}

/** 整理稿规则原文。plain 是普通看图，careful 是仔细看图。 */
export function fetchKbReadySkill(kind: "plain" | "careful" = "careful") {
  return request<{ name: string; text: string }>(`/api/v1/kb/ready-skill?kind=${kind}`);
}

/** 出稿或导入走到哪一步了。 */
export function fetchKbProgress(job: string) {
  return request<{ text: string; current: number; total: number }>(`/api/v1/kb/progress/${job}`);
}

export function uploadKbDocument(
  libraryId: number,
  file: File,
  folderId: number | null,
  tags = "",
  force = false,
  ready = false,
  job = "",
  draft: File | null = null,
) {
  const body = new FormData();
  body.append("file", file);
  if (folderId != null) body.append("folder_id", String(folderId));
  if (tags) body.append("tags", tags);
  if (force) body.append("force", "true");
  if (ready) body.append("ready", "true");
  if (job) body.append("job", job);
  if (draft) body.append("draft", draft);
  return request<KbDocument>(`/api/v1/kb/libraries/${libraryId}/documents`, { method: "POST", body });
}

export function updateKbDocument(
  id: number,
  payload: { title?: string; tags?: string; folder_id?: number | null; disabled?: boolean },
) {
  return request<KbDocument>(`/api/v1/kb/documents/${id}`, {
    method: "PUT",
    body: JSON.stringify(payload),
  });
}

export function indexKbDocument(id: number) {
  return request<KbDocument & { index_state?: string; vector_ok?: boolean; vector_hint?: string }>(
    `/api/v1/kb/documents/${id}/index`,
    { method: "POST" },
  );
}

export function indexKbLibrary(libraryId: number, limit = 10) {
  return request<{ indexed: number; failed: number; vector_ready: number; remaining: number; error: string }>(
    `/api/v1/kb/libraries/${libraryId}/index?limit=${limit}`,
    { method: "POST" },
  );
}

export function fetchKbIndexStatus(libraryId: number) {
  return request<{ counts: Record<string, number>; total: number; pending: number }>(
    `/api/v1/kb/libraries/${libraryId}/index-status`,
  );
}

export function deleteKbDocument(id: number) {
  return request<boolean>(`/api/v1/kb/documents/${id}`, { method: "DELETE" });
}

export function kbDocumentFileUrl(id: number) {
  return `/api/v1/kb/documents/${id}/file`;
}

export function kbDocumentReadyFileUrl(id: number) {
  return `/api/v1/kb/documents/${id}/ready-file`;
}

/** 整理稿正文。只有带整理稿的资料才有。 */
export function fetchKbReadyText(id: number) {
  return request<{ text: string }>(`/api/v1/kb/documents/${id}/ready-text`);
}

/** 合成 PDF。assetIds 有值时只带这几张，顺序仍按资料里的原顺序。 */
export function kbDocumentImagesPdfUrl(id: number, assetIds?: number[]) {
  const base = `/api/v1/kb/documents/${id}/images.pdf`;
  if (!assetIds?.length) return base;
  return `${base}?ids=${assetIds.join(",")}`;
}

export function kbAssetFileUrl(id: number) {
  return `/api/v1/kb/assets/${id}/file`;
}

export function fetchKbDocumentAssets(id: number) {
  return request<{ items: KbDocAsset[]; groups?: KbImageGroup[] }>(`/api/v1/kb/documents/${id}/assets`);
}

export function saveKbImageGroups(id: number, groups: KbImageGroup[]) {
  return request<{ groups: KbImageGroup[] }>(`/api/v1/kb/documents/${id}/image-groups`, {
    method: "PUT",
    body: JSON.stringify({ groups }),
  });
}

export function saveKbAssetOcr(id: number, note: { caption?: string; keywords?: string; ocr_text?: string }) {
  return request<KbDocAsset>(`/api/v1/kb/assets/${id}`, {
    method: "PUT",
    body: JSON.stringify({
      caption: note.caption || "",
      keywords: note.keywords || "",
      ocr_text: note.ocr_text || "",
    }),
  });
}

export function saveKbAssetsBatch(
  docId: number,
  items: { id: number; caption?: string; keywords?: string; ocr_text?: string }[],
) {
  return request<{ items: KbDocAsset[]; vector_ok?: boolean; vector_hint?: string }>(`/api/v1/kb/documents/${docId}/assets`, {
    method: "PUT",
    body: JSON.stringify({
      items: items.map((item) => ({
        id: item.id,
        caption: item.caption || "",
        keywords: item.keywords || "",
        ocr_text: item.ocr_text || "",
      })),
    }),
  });
}

export function reindexKbDocument(id: number) {
  return request<KbDocument>(`/api/v1/kb/documents/${id}/vector`, { method: "POST" });
}

export function recognizeKbDocument(id: number) {
  return request<{ done: number; left: number; message: string }>(`/api/v1/kb/documents/${id}/vision`, { method: "POST" });
}

export function recognizeKbAsset(id: number) {
  return request<KbDocAsset>(`/api/v1/kb/assets/${id}/vision`, { method: "POST" });
}

export function fetchKbDocument(id: number) {
  return request<KbDocument>(`/api/v1/kb/documents/${id}`);
}

export function fetchKbDocumentText(id: number) {
  return request<{ text: string }>(`/api/v1/kb/documents/${id}/text`);
}

export function fetchKbDocumentChunks(id: number) {
  return request<{ items: KbChunk[] }>(`/api/v1/kb/documents/${id}/chunks`);
}

export function saveKbChunk(id: number, text: string, embed = true) {
  return request<KbChunk>(`/api/v1/kb/chunks/${id}`, {
    method: "PUT",
    body: JSON.stringify({ text, embed }),
  });
}

export function saveKbStage(id: number, step: "parse" | "clean", text: string) {
  return request<KbDocument & { result_text?: string; message?: string }>(`/api/v1/kb/documents/${id}/stage`, {
    method: "PUT",
    body: JSON.stringify({ step, text }),
  });
}

function askKbBody(
  question: string,
  folderId: number | null,
  onlyFolder: boolean,
  evidenceMode: KbEvidenceMode | "",
  history: KbAskHistoryItem[],
  sessionId: number | null,
  askKind: KbAskKind,
  linkEnabled: "" | "on" | "off" = "",
) {
  return JSON.stringify({
    question,
    folder_id: onlyFolder ? folderId : null,
    only_folder: onlyFolder && folderId != null,
    evidence_mode: evidenceMode || null,
    link_enabled: linkEnabled === "" ? null : linkEnabled === "on",
    ask_kind: askKind,
    history,
    session_id: sessionId,
  });
}

export function askKbLibrary(
  libraryId: number,
  question: string,
  folderId: number | null,
  onlyFolder: boolean,
  evidenceMode: KbEvidenceMode | "",
  history: KbAskHistoryItem[] = [],
  sessionId: number | null = null,
  askKind: KbAskKind = "answer",
  signal?: AbortSignal,
  linkEnabled: "" | "on" | "off" = "",
) {
  return request<KbAskResult>(`/api/v1/kb/libraries/${libraryId}/ask`, {
    method: "POST",
    signal,
    body: askKbBody(question, folderId, onlyFolder, evidenceMode, history, sessionId, askKind, linkEnabled),
  });
}

export function fetchKbMind(libraryId: number) {
  return request<KbMindGraph>(`/api/v1/kb/libraries/${libraryId}/mind`);
}

export function updateKbMind(
  libraryId: number,
  body: { multimodal?: boolean; hops?: number; starts?: number; node_cap?: number; name_len?: number },
) {
  return request<{ multimodal: boolean; hops: number; starts: number; node_cap: number; name_len: number }>(
    `/api/v1/kb/libraries/${libraryId}/mind`,
    { method: "PUT", body: JSON.stringify(body) },
  );
}

export function compileKbMind(libraryId: number) {
  return request<{ items: { document_id: number; kept: number; skipped: string }[]; multimodal: boolean }>(
    `/api/v1/kb/libraries/${libraryId}/mind/compile`,
    { method: "POST" },
  );
}

export function askKbMind(libraryId: number, question: string, hops?: number) {
  return request<{ answer: string; hops: { from?: string; relation?: string; to?: string; quote?: string }[] }>(
    `/api/v1/kb/libraries/${libraryId}/mind/ask`,
    { method: "POST", body: JSON.stringify({ question, hops }) },
  );
}

export type KbAskStreamEvent =
  | { type: "start"; citations: KbAskResult["citations"]; used_vector?: boolean; ask_kind?: KbAskResult["ask_kind"]; evidence_mode?: KbAskResult["evidence_mode"] }
  | { type: "delta"; text: string };

/** 后端 SSE 的四种帧。start/delta 给页面，error/done 由这里收尾。 */
type KbAskStreamPayload =
  | {
      type: "start";
      citations?: KbAskResult["citations"];
      used_vector?: boolean;
      ask_kind?: KbAskResult["ask_kind"];
      evidence_mode?: KbAskResult["evidence_mode"];
    }
  | { type: "delta"; text?: string }
  | { type: "error"; message?: string }
  | { type: "done"; result?: KbAskResult };

export async function askKbLibraryStream(
  libraryId: number,
  question: string,
  folderId: number | null,
  onlyFolder: boolean,
  evidenceMode: KbEvidenceMode | "",
  history: KbAskHistoryItem[] = [],
  sessionId: number | null = null,
  askKind: KbAskKind = "answer",
  onEvent?: (event: KbAskStreamEvent) => void,
  signal?: AbortSignal,
  linkEnabled: "" | "on" | "off" = "",
) {
  const res = await fetch(`/api/v1/kb/libraries/${libraryId}/ask?stream=1`, {
    method: "POST",
    signal,
    headers: { "Content-Type": "application/json" },
    body: askKbBody(question, folderId, onlyFolder, evidenceMode, history, sessionId, askKind, linkEnabled),
  });
  if (!res.ok) {
    let message = "请求失败";
    try {
      const body = (await res.json()) as ApiResult<null>;
      message = body.message || message;
    } catch {
      /* 不是 JSON */
    }
    throw new Error(message);
  }
  if (!res.body) {
    throw new Error("回答中断了");
  }
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let result: KbAskResult | null = null;
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const chunks = buffer.split("\n\n");
    buffer = chunks.pop() || "";
    for (const chunk of chunks) {
      const line = chunk.split("\n").find((item) => item.startsWith("data:"));
      if (!line) continue;
      let obj: KbAskStreamPayload;
      try {
        obj = JSON.parse(line.slice(5).trim()) as KbAskStreamPayload;
      } catch {
        continue;
      }
      if (obj.type === "error") {
        throw new Error(obj.message || "回答失败");
      }
      if (obj.type === "start") {
        onEvent?.({
          type: "start",
          citations: obj.citations || [],
          used_vector: obj.used_vector,
          ask_kind: obj.ask_kind,
          evidence_mode: obj.evidence_mode,
        });
      }
      if (obj.type === "delta" && obj.text) {
        onEvent?.({ type: "delta", text: obj.text });
      }
      if (obj.type === "done" && obj.result) {
        result = obj.result;
      }
    }
  }
  if (!result) {
    throw new Error("回答中断了");
  }
  return result;
}

export function fetchKbSessions(libraryId: number) {
  return request<{ items: KbSession[] }>(`/api/v1/kb/libraries/${libraryId}/sessions`);
}

export function createKbSession(libraryId: number, title = "") {
  return request<KbSession>(`/api/v1/kb/libraries/${libraryId}/sessions`, {
    method: "POST",
    body: JSON.stringify({ title }),
  });
}

export function fetchKbSession(id: number) {
  return request<KbSessionDetail>(`/api/v1/kb/sessions/${id}`);
}

export function renameKbSession(id: number, title: string) {
  return request<KbSession>(`/api/v1/kb/sessions/${id}`, {
    method: "PUT",
    body: JSON.stringify({ title }),
  });
}

export function deleteKbSession(id: number) {
  return request<boolean>(`/api/v1/kb/sessions/${id}`, { method: "DELETE" });
}

export function generateKbWiki(id: number) {
  return request<KbDocument>(`/api/v1/kb/documents/${id}/wiki`, { method: "POST" });
}

export function saveKbWiki(id: number, summary: string) {
  return request<KbDocument>(`/api/v1/kb/documents/${id}/wiki`, {
    method: "PUT",
    body: JSON.stringify({ summary }),
  });
}

export function deleteKbWiki(id: number) {
  return request<KbDocument>(`/api/v1/kb/documents/${id}/wiki`, { method: "DELETE" });
}

export function fetchDataTables() {
  return request<{ items: DataTableInfo[] }>("/api/v1/data/tables");
}

export function fetchDataRows(table: string, page = 1, q = "") {
  const query = new URLSearchParams({ page: String(page), page_size: "30", q });
  return request<DataRowList>(`/api/v1/data/tables/${encodeURIComponent(table)}/rows?${query}`);
}

export function fetchDataRow(table: string, id: string) {
  return request<DataRow>(`/api/v1/data/tables/${encodeURIComponent(table)}/rows/${encodeURIComponent(id)}`);
}

export function createDataRow(table: string, values: DataRow) {
  return request<DataRow>(`/api/v1/data/tables/${encodeURIComponent(table)}/rows`, {
    method: "POST",
    body: JSON.stringify({ values }),
  });
}

export function updateDataRow(table: string, id: string, values: DataRow) {
  return request<DataRow>(`/api/v1/data/tables/${encodeURIComponent(table)}/rows/${encodeURIComponent(id)}`, {
    method: "PUT",
    body: JSON.stringify({ values }),
  });
}

export function deleteDataRow(table: string, id: string) {
  return request<boolean>(`/api/v1/data/tables/${encodeURIComponent(table)}/rows/${encodeURIComponent(id)}`, {
    method: "DELETE",
  });
}

export function createDataSheet(title: string, columns: { name: string; type: string }[]) {
  return request<DataTableInfo>("/api/v1/data/sheets", {
    method: "POST",
    body: JSON.stringify({ title, columns }),
  });
}

/** 用 Excel、CSV 或 SQL 新建自己的表，并导入里面的行。 */
export function createDataSheetFromFile(title: string, file: File) {
  const body = new FormData();
  body.append("title", title);
  body.append("file", file);
  return request<DataTableInfo & { inserted: number }>("/api/v1/data/sheets/import", {
    method: "POST",
    body,
  });
}

export function addDataSheetColumn(table: string, name: string, type: string) {
  return request<DataTableInfo>(`/api/v1/data/sheets/${encodeURIComponent(table)}/columns`, {
    method: "POST",
    body: JSON.stringify({ name, type }),
  });
}

export function deleteDataSheet(table: string) {
  return request<boolean>(`/api/v1/data/sheets/${encodeURIComponent(table)}`, { method: "DELETE" });
}

/** 下载当前表。format 为 sql 时是 INSERT 语句，否则是 Excel。 */
export async function downloadDataTable(table: string, format: "xlsx" | "sql" = "xlsx") {
  const query = format === "sql" ? "?format=sql" : "";
  const res = await fetch(`/api/v1/data/tables/${encodeURIComponent(table)}/export${query}`);
  if (!res.ok) {
    const body = (await res.json().catch(() => null)) as { message?: string } | null;
    throw new Error(body?.message || "导出失败");
  }
  const blob = await res.blob();
  const link = document.createElement("a");
  link.href = URL.createObjectURL(blob);
  link.download = `${table}.${format}`;
  link.click();
  URL.revokeObjectURL(link.href);
}

export function importDataTable(table: string, file: File) {
  const body = new FormData();
  body.append("file", file);
  return request<{ inserted: number }>(`/api/v1/data/tables/${encodeURIComponent(table)}/import`, {
    method: "POST",
    body,
  });
}

/** 问数：只列出自己新建的表。 */
export function fetchAskSheets() {
  return request<{ items: AskSheet[] }>("/api/v1/ask/sheets");
}

/** 先把问题写成 SQL，页面可以马上显示。 */
export function planAskSql(question: string) {
  return request<{ sql: string }>("/api/v1/ask/sql", {
    method: "POST",
    body: JSON.stringify({ question }),
  });
}

/** 执行刚才写出的 SQL，并返回人话和结果行。 */
export function runAskSql(question: string, sql: string) {
  return request<AskResult>("/api/v1/ask/run", {
    method: "POST",
    body: JSON.stringify({ question, sql }),
  });
}

export function fetchDriveKinds() {
  return request<{ items: DriveKind[] }>("/api/v1/drive/kinds");
}

export function fetchDriveAccounts() {
  return request<{ items: DriveAccount[] }>("/api/v1/drive/accounts");
}

export function createDriveAccount(payload: { kind?: string; name?: string; app_key: string; secret_key: string; app_name?: string }) {
  return request<DriveAccount>("/api/v1/drive/accounts", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function updateDriveAccount(
  id: string,
  payload: { name?: string; app_key?: string; secret_key?: string; app_name?: string },
) {
  return request<DriveAccount>(`/api/v1/drive/accounts/${id}`, {
    method: "PUT",
    body: JSON.stringify(payload),
  });
}

export function deleteDriveAccount(id: string) {
  return request<boolean>(`/api/v1/drive/accounts/${id}`, { method: "DELETE" });
}

export function startDriveAuth(id: string) {
  return request<DriveAuthStart>(`/api/v1/drive/accounts/${id}/auth/start`, { method: "POST" });
}

export function pollDriveAuth(id: string) {
  return request<DriveAccount & { done: boolean }>(`/api/v1/drive/accounts/${id}/auth/poll`, { method: "POST" });
}

export function fetchDriveQuota(accountId: string) {
  return request<DriveQuota>(`/api/v1/drive/accounts/${accountId}/quota`);
}

export function fetchDriveList(accountId: string, path = "") {
  return request<DriveList>(`/api/v1/drive/accounts/${accountId}/list?path=${encodeURIComponent(path)}`);
}

export function searchDrive(accountId: string, query: string, path = "") {
  return request<DriveList>(
    `/api/v1/drive/accounts/${accountId}/search?q=${encodeURIComponent(query)}&path=${encodeURIComponent(path)}`,
  );
}

export function makeDriveDir(accountId: string, path: string, name: string) {
  return request<DriveEntry>(`/api/v1/drive/accounts/${accountId}/mkdir`, {
    method: "POST",
    body: JSON.stringify({ path, name }),
  });
}

export async function uploadDriveFiles(
  accountId: string,
  path: string,
  files: File[],
  onProgress?: (info: DriveUploadProgress) => void,
) {
  const items: DriveEntry[] = [];
  for (let index = 0; index < files.length; index += 1) {
    const file = files[index];
    const report = (percent: number, stage: DriveUploadProgress["stage"]) => {
      onProgress?.({ index, total: files.length, name: file.name, percent, stage });
    };
    report(Math.round((index / files.length) * 100), "send");
    const body = new FormData();
    body.append("path", path);
    body.append("files", file);
    const row = await postForm<{ items: DriveEntry[] }>(
      `/api/v1/drive/accounts/${accountId}/upload`,
      body,
      (loaded, total) => {
        const part = total ? loaded / total : 0;
        report(Math.round(((index + part * 0.9) / files.length) * 100), "send");
      },
      () => report(Math.round(((index + 0.9) / files.length) * 100), "save"),
    );
    report(Math.round(((index + 0.95) / files.length) * 100), "save");
    items.push(...row.items);
    report(Math.round(((index + 1) / files.length) * 100), "save");
  }
  return { items };
}

function postForm<T>(
  path: string,
  body: FormData,
  onUpload?: (loaded: number, total: number) => void,
  onSent?: () => void,
): Promise<T> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", path);
    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable) onUpload?.(event.loaded, event.total);
    };
    xhr.upload.onload = () => onSent?.();
    xhr.onload = () => {
      try {
        const data = JSON.parse(xhr.responseText) as ApiResult<T>;
        if (xhr.status >= 400 || !data.ok) {
          reject(new Error(data.message || "请求失败"));
          return;
        }
        resolve(data.data);
      } catch {
        reject(new Error("请求失败"));
      }
    };
    xhr.onerror = () => reject(new Error("请求失败"));
    xhr.send(body);
  });
}

export function renameDriveEntry(accountId: string, path: string, name: string) {
  return request<DriveEntry>(`/api/v1/drive/accounts/${accountId}/rename`, {
    method: "POST",
    body: JSON.stringify({ path, name }),
  });
}

export function moveDriveEntry(accountId: string, path: string, dest: string) {
  return relocateDriveEntries(accountId, "move", [path], dest);
}

export function copyDriveEntry(accountId: string, path: string, dest: string) {
  return relocateDriveEntries(accountId, "copy", [path], dest);
}

export function relocateDriveEntries(accountId: string, action: "move" | "copy", paths: string[], dest: string) {
  return request<{ items: DriveEntry[] }>(`/api/v1/drive/accounts/${accountId}/${action}`, {
    method: "POST",
    body: JSON.stringify({ paths, dest }),
  });
}

export function deleteDriveEntry(accountId: string, path: string) {
  return deleteDriveEntries(accountId, [path]);
}

export function deleteDriveEntries(accountId: string, paths: string[]) {
  return request<boolean>(`/api/v1/drive/accounts/${accountId}/delete`, {
    method: "POST",
    body: JSON.stringify({ paths }),
  });
}

export async function downloadDriveEntry(accountId: string, path: string, filename: string, fsid: number) {
  const res = await fetch(
    `/api/v1/drive/accounts/${accountId}/download?path=${encodeURIComponent(path)}&fsid=${encodeURIComponent(String(fsid))}`,
  );
  if (!res.ok) {
    let message = "下载失败";
    try {
      const body = (await res.json()) as ApiResult<null>;
      message = body.message || message;
    } catch {
      /* 不是 JSON */
    }
    throw new Error(message);
  }
  const blob = await res.blob();
  if (!blob.size) {
    throw new Error("下载失败");
  }
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filenameFrom(res, filename);
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
}

export function fetchDriveProducts() {
  return request<{ items: DriveProduct[] }>("/api/v1/drive/products");
}

export function createDriveProduct(payload: {
  account_id: string;
  title: string;
  price: string;
  path: string;
  fsid: number;
  period_days: number;
}) {
  return request<DriveProduct>("/api/v1/drive/products", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function updateDriveProduct(id: number, payload: { title?: string; price?: string; period_days?: number }) {
  return request<DriveProduct>(`/api/v1/drive/products/${id}`, {
    method: "PUT",
    body: JSON.stringify(payload),
  });
}

export function deleteDriveProduct(id: number) {
  return request<boolean>(`/api/v1/drive/products/${id}`, { method: "DELETE" });
}

export function fetchDriveOrders() {
  return request<{ items: DriveOrder[] }>("/api/v1/drive/orders");
}

export function createDriveOrder(productId: number) {
  return request<DriveOrder>(`/api/v1/drive/products/${productId}/orders`, { method: "POST" });
}

export function testPayDriveOrder(orderId: number) {
  return request<DriveOrder>(`/api/v1/drive/orders/${orderId}/test-pay`, { method: "POST" });
}

export function fetchDriveBuy(token: string) {
  return request<DriveOrder>(`/api/v1/drive/buy/${encodeURIComponent(token)}`);
}

export function testPayDriveBuy(token: string) {
  return request<DriveOrder>(`/api/v1/drive/buy/${encodeURIComponent(token)}/test-pay`, { method: "POST" });
}

/** 打开 BidWare 页面时启动它自己的程序。 */
export function startBidWare() {
  return request<BidWareStatus>("/api/v1/bidware/start", { method: "POST" });
}

/** 把工作台里的对话模型抄给 BidWare。 */
export function copyBidWareModel() {
  return request<Record<string, unknown>>("/api/v1/bidware/copy-model", { method: "POST" });
}
