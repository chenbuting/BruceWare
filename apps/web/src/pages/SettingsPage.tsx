import { Folder } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import { browseFolders, downloadBackup, fetchSettings, importBackup, saveDatabase, saveFilesRoot, saveFilesSftp, saveLlm, saveMindDoor, testDatabase, testFilesSftp, testLlm } from "@/api/client";
import type { DatabaseWrite, FolderBrowse, SettingsInfo } from "@/api/types";
import { Card } from "@/components/Card";
import { ConfirmModal, Modal } from "@/components/Modal";
import { PageFrame } from "@/components/PageFrame";
import {
  loadLayout,
  newCategory,
  saveLayout,
  SETTING_ITEMS,
  type SettingItemId,
  type SettingsLayout,
} from "@/pages/settingsSections";

const inputClass = "w-full border border-[var(--line)] bg-[var(--paper)] px-2 py-1.5";

/** 设置页：左边是分类文件夹，设置内容可以自己归类 */
export function SettingsPage() {
  const [layout, setLayout] = useState<SettingsLayout>(() => loadLayout());
  const [categoryId, setCategoryId] = useState(() => loadLayout().categories[0]?.id || "");
  const [managing, setManaging] = useState(false);
  const [deleteCategoryId, setDeleteCategoryId] = useState<string | null>(null);
  const [info, setInfo] = useState<SettingsInfo | null>(null);
  const [mode, setMode] = useState<DatabaseWrite["mode"]>("local");
  const [sqlitePath, setSqlitePath] = useState("./data/bruceware.db");
  const [host, setHost] = useState("");
  const [port, setPort] = useState("3306");
  const [name, setName] = useState("bruceware");
  const [user, setUser] = useState("");
  const [password, setPassword] = useState("");
  const [hasPassword, setHasPassword] = useState(false);
  const [llmBase, setLlmBase] = useState("https://api.openai.com/v1");
  const [llmModel, setLlmModel] = useState("gpt-4o-mini");
  const [llmImageBase, setLlmImageBase] = useState("");
  const [llmImageModel, setLlmImageModel] = useState("gpt-image-1");
  const [llmEmbeddingBase, setLlmEmbeddingBase] = useState("");
  const [llmEmbeddingModel, setLlmEmbeddingModel] = useState("text-embedding-3-small");
  const [llmKey, setLlmKey] = useState("");
  const [llmImageKey, setLlmImageKey] = useState("");
  const [llmEmbeddingKey, setLlmEmbeddingKey] = useState("");
  const [hasLlmKey, setHasLlmKey] = useState(false);
  const [hasImageKey, setHasImageKey] = useState(false);
  const [hasEmbeddingKey, setHasEmbeddingKey] = useState(false);
  const [milvusUri, setMilvusUri] = useState("");
  const [milvusToken, setMilvusToken] = useState("");
  const [doorEnabled, setDoorEnabled] = useState(false);
  const [doorToken, setDoorToken] = useState("");
  const [doorUrl, setDoorUrl] = useState("");
  const [milvusCollection, setMilvusCollection] = useState("kb_chunks");
  const [hasMilvusToken, setHasMilvusToken] = useState(false);
  const [filesRoot, setFilesRoot] = useState("");
  const [sftpHost, setSftpHost] = useState("");
  const [sftpPort, setSftpPort] = useState("22");
  const [sftpUser, setSftpUser] = useState("");
  const [sftpPassword, setSftpPassword] = useState("");
  const [sftpRemote, setSftpRemote] = useState("");
  const [hasSftpPassword, setHasSftpPassword] = useState(false);
  const [folderPick, setFolderPick] = useState<FolderBrowse | null>(null);
  const [folderChosen, setFolderChosen] = useState("");
  const [error, setError] = useState("");
  const [hint, setHint] = useState("");
  const [busy, setBusy] = useState(false);
  const [importMode, setImportMode] = useState<"replace" | "merge" | null>(null);
  const [pendingFile, setPendingFile] = useState<File | null>(null);
  const [askMove, setAskMove] = useState(false);
  const [askSaveEmbed, setAskSaveEmbed] = useState(false);
  const backupRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    fetchSettings()
      .then((data) => {
        setInfo(data);
        applyForm(data);
      })
      .catch((err: Error) => setError(err.message));
  }, []);

  function applyForm(data: SettingsInfo) {
    const form = data.database.form;
    setMode(form.mode);
    setSqlitePath(form.sqlite_path);
    setHost(form.host);
    setPort(String(form.port || (form.mode === "postgres" ? 5432 : 3306)));
    setName(form.name);
    setUser(form.user);
    setHasPassword(form.has_password);
    setPassword("");
    if (data.llm) {
      setLlmBase(data.llm.base_url || "https://api.openai.com/v1");
      setLlmModel(data.llm.model || "gpt-4o-mini");
      setLlmImageBase(data.llm.image_base_url || "");
      setLlmImageModel(data.llm.image_model || "gpt-image-1");
      setLlmEmbeddingBase(data.llm.embedding_base_url || "");
      setLlmEmbeddingModel(data.llm.embedding_model || "text-embedding-3-small");
      setHasLlmKey(data.llm.has_key);
      setHasImageKey(data.llm.has_image_key);
      setHasEmbeddingKey(Boolean(data.llm.has_embedding_key));
      setLlmKey("");
      setLlmImageKey("");
      setLlmEmbeddingKey("");
    }
    setDoorEnabled(Boolean(data.mind_door?.enabled));
    setDoorToken(data.mind_door?.token || "");
    setDoorUrl(data.mind_door?.url || "");
    setMilvusUri(data.milvus?.uri || "");
    setMilvusCollection(data.milvus?.collection || "kb_chunks");
    setHasMilvusToken(Boolean(data.milvus?.has_token));
    setMilvusToken("");
    setFilesRoot(data.files?.root || "");
    const sftp = data.files?.sftp;
    setSftpHost(sftp?.host || "");
    setSftpPort(String(sftp?.port || 22));
    setSftpUser(sftp?.user || "");
    setSftpRemote(sftp?.remote || "");
    setHasSftpPassword(Boolean(sftp?.has_password));
    setSftpPassword("");
  }

  function openFolderPick(path = "") {
    setBusy(true);
    setError("");
    browseFolders(path)
      .then((data) => {
        setFolderPick(data);
        setFolderChosen(data.path);
      })
      .catch((err: Error) => setError(err.message))
      .finally(() => setBusy(false));
  }

  function usePickedFolder(path: string) {
    if (!path) return;
    setFilesRoot(path);
    setFolderPick(null);
    setFolderChosen("");
    setHint("已选中，点保存根目录才会生效");
  }

  function saveLocalRoot(moveGenerated: boolean) {
    setAskMove(false);
    setBusy(true);
    setError("");
    setHint("");
    saveFilesRoot(filesRoot.trim(), moveGenerated)
      .then((data) => {
        setInfo(data);
        applyForm(data);
        setHint(moveGenerated ? "根目录已保存，项目文件已搬走" : "文件根目录已保存");
      })
      .catch((err: Error) => setError(err.message))
      .finally(() => setBusy(false));
  }

  function payload(): DatabaseWrite {
    return {
      mode,
      sqlite_path: sqlitePath,
      host,
      port: port ? Number(port) : null,
      name,
      user,
      password,
    };
  }

  async function onTest() {
    setBusy(true);
    setError("");
    setHint("");
    try {
      await testDatabase(payload());
      setHint("能连上");
    } catch (err) {
      setError(err instanceof Error ? err.message : "测试失败");
    } finally {
      setBusy(false);
    }
  }

  async function onExportBackup() {
    setBusy(true);
    setError("");
    setHint("");
    try {
      await downloadBackup();
      setHint("已导出备份");
    } catch (err) {
      setError(err instanceof Error ? err.message : "导出失败");
    } finally {
      setBusy(false);
    }
  }

  function pickImport(mode: "replace" | "merge") {
    setImportMode(mode);
    setPendingFile(null);
    if (backupRef.current) backupRef.current.value = "";
    backupRef.current?.click();
  }

  async function runImport(file: File, mode: "replace" | "merge") {
    setBusy(true);
    setError("");
    setHint("");
    try {
      const result = await importBackup(file, mode);
      const warnings = result.warnings || [];
      const tail = warnings.length ? `；${warnings.join("；")}` : "";
      const backup = result.backup ? `。导入前备份：${result.backup}` : "";
      setHint(
        `已导入：网站入口 ${result.portal} 条，简历 ${result.resume} 份，知识库 ${result.kb_library ?? 0} 个（资料 ${result.kb_document ?? 0} 份）${tail}${backup}`,
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : "导入失败");
    } finally {
      setBusy(false);
      setPendingFile(null);
      setImportMode(null);
      if (backupRef.current) backupRef.current.value = "";
    }
  }

  function embeddingChanged() {
    const saved = info?.llm;
    if (!saved) return false;
    return (
      llmEmbeddingBase.trim() !== (saved.embedding_base_url || "").trim() ||
      llmEmbeddingModel.trim() !== (saved.embedding_model || "text-embedding-3-small").trim()
    );
  }

  function saveLlmNow() {
    setBusy(true);
    setError("");
    setHint("");
    setAskSaveEmbed(false);
    saveLlm({
      base_url: llmBase,
      model: llmModel,
      image_base_url: llmImageBase,
      image_model: llmImageModel,
      embedding_base_url: llmEmbeddingBase,
      embedding_model: llmEmbeddingModel,
      api_key: llmKey,
      image_api_key: llmImageKey,
      embedding_api_key: llmEmbeddingKey,
      milvus_uri: milvusUri,
      milvus_token: milvusToken,
      milvus_collection: milvusCollection,
    })
      .then((data) => {
        setInfo(data);
        applyForm(data);
        setHint("AI 已保存");
      })
      .catch((err: Error) => setError(err.message))
      .finally(() => setBusy(false));
  }

  async function onSave() {
    setBusy(true);
    setError("");
    setHint("");
    try {
      const data = await saveDatabase(payload());
      setInfo(data);
      applyForm(data);
      setHint("已保存并切换");
    } catch (err) {
      setError(err instanceof Error ? err.message : "保存失败");
    } finally {
      setBusy(false);
    }
  }

  const rows = info
    ? [
        { label: "应用", value: info.app_name },
        { label: "后端", value: `${info.api_host}:${info.api_port}` },
        { label: "当前", value: `${info.database.label} · ${info.database.connected ? "正常" : "失败"}` },
        { label: "位置", value: info.database.target },
        {
          label: "文件",
          value: [info.files?.root || "本地未指定", info.files?.sftp?.configured ? `${info.files.sftp.user}@${info.files.sftp.host}:${info.files.sftp.remote}` : "服务器未指定"].join(" · "),
        },
      ]
    : [];

  function persist(next: SettingsLayout) {
    setLayout(next);
    saveLayout(next);
  }

  function renameCategory(id: string, label: string, trim = false) {
    persist({
      ...layout,
      categories: layout.categories.map((item) => {
        if (item.id !== id) return item;
        const next = trim ? label.trim() : label;
        return { ...item, label: next || item.label };
      }),
    });
  }

  function moveCategory(id: string, offset: number) {
    const from = layout.categories.findIndex((item) => item.id === id);
    const to = from + offset;
    if (from < 0 || to < 0 || to >= layout.categories.length) return;
    const categories = [...layout.categories];
    const [item] = categories.splice(from, 1);
    categories.splice(to, 0, item);
    persist({ ...layout, categories });
  }

  function addCategory() {
    const created = newCategory();
    persist({ ...layout, categories: [...layout.categories, created] });
    setCategoryId(created.id);
  }

  function removeCategory(id: string) {
    if (layout.categories.length <= 1) return;
    const fallback = layout.categories.find((item) => item.id !== id)?.id;
    if (!fallback) return;
    persist({
      categories: layout.categories.filter((item) => item.id !== id),
      items: layout.items.map((item) => (item.categoryId === id ? { ...item, categoryId: fallback } : item)),
    });
    if (categoryId === id) setCategoryId(fallback);
  }

  function moveItem(id: SettingItemId, nextCategoryId: string) {
    persist({
      ...layout,
      items: layout.items.map((item) => (item.id === id ? { ...item, categoryId: nextCategoryId } : item)),
    });
  }

  const currentId = layout.categories.some((item) => item.id === categoryId)
    ? categoryId
    : layout.categories[0]?.id || "";
  const visibleIds = layout.items.filter((item) => item.categoryId === currentId).map((item) => item.id);

  return (
    <PageFrame hideHeader wide>
      {error ? <p className="mb-4 text-[var(--err)]">{error}</p> : null}
      {hint ? <p className="mb-4 text-[var(--ok)]">{hint}</p> : null}

      <div className="flex flex-col gap-4 md:flex-row md:items-start">
        <nav className="flex shrink-0 flex-col gap-1 md:w-44">
          <div className="px-3 pb-1 text-[11px] text-[var(--muted)]">分类</div>
          {layout.categories.map((item) => (
            <button
              key={item.id}
              type="button"
              className={`rounded-md px-3 py-2 text-left text-[13px] ${
                currentId === item.id ? "bg-[var(--paper)] font-medium" : "text-[var(--muted)] hover:bg-[var(--hover)]"
              }`}
              onClick={() => {
                setCategoryId(item.id);
                setError("");
                setHint("");
              }}
            >
              {item.label || "未命名"}
            </button>
          ))}
        </nav>

        <div className="min-w-0 flex-1 space-y-4">
          <div className="flex justify-end">
            <button
              type="button"
              className="border border-[var(--line)] bg-[var(--paper)] px-3 py-1.5 text-[13px]"
              onClick={() => setManaging((prev) => !prev)}
            >
              {managing ? "完成" : "编辑归类"}
            </button>
          </div>
          {managing ? (
            <Card title="编辑归类" className="px-5 py-4">
              <div className="text-[13px] font-medium">分类</div>
              <div className="mt-2 divide-y divide-[var(--line)]">
                {layout.categories.map((item, index) => (
                  <div key={item.id} className="flex flex-col gap-2 py-3 first:pt-0 last:pb-0 sm:flex-row sm:items-center">
                    <input
                      className={`${inputClass} sm:flex-1`}
                      value={item.label}
                      onChange={(e) => renameCategory(item.id, e.target.value)}
                      onBlur={(e) => renameCategory(item.id, e.target.value, true)}
                    />
                    <div className="flex shrink-0 gap-3 text-[13px]">
                      <button
                        type="button"
                        className="text-[var(--muted)] hover:text-[var(--text)] disabled:opacity-40"
                        disabled={index === 0}
                        onClick={() => moveCategory(item.id, -1)}
                      >
                        上移
                      </button>
                      <button
                        type="button"
                        className="text-[var(--muted)] hover:text-[var(--text)] disabled:opacity-40"
                        disabled={index === layout.categories.length - 1}
                        onClick={() => moveCategory(item.id, 1)}
                      >
                        下移
                      </button>
                      <button
                        type="button"
                        className="text-[var(--err)] disabled:opacity-40"
                        disabled={layout.categories.length <= 1}
                        onClick={() => setDeleteCategoryId(item.id)}
                      >
                        删除
                      </button>
                    </div>
                  </div>
                ))}
              </div>
              <button type="button" className="mt-1 border border-[var(--line)] bg-[var(--paper)] px-3 py-1.5" onClick={addCategory}>
                新增分类
              </button>

              <div className="mt-6 border-t border-[var(--line)] pt-4 text-[13px] font-medium">设置项放到哪</div>
              <p className="mt-1 text-[13px] leading-6 text-[var(--muted)]">选好分类后点左边「完成」，再点分类就能看到。</p>
              <div className="mt-2 divide-y divide-[var(--line)]">
                {SETTING_ITEMS.map((item) => {
                  const place = layout.items.find((row) => row.id === item.id);
                  return (
                    <div key={item.id} className="grid grid-cols-[4.5rem_minmax(0,1fr)] items-center gap-4 py-3 first:pt-0 last:pb-0">
                      <span className="text-[13px]">{item.label}</span>
                      <select
                        className={inputClass}
                        value={place?.categoryId || currentId}
                        onChange={(e) => moveItem(item.id, e.target.value)}
                      >
                        {layout.categories.map((cat) => (
                          <option key={cat.id} value={cat.id}>
                            {cat.label || "未命名"}
                          </option>
                        ))}
                      </select>
                    </div>
                  );
                })}
              </div>
            </Card>
          ) : null}

          {!managing && visibleIds.includes("overview") ? (
            <Card title="当前" className="px-5 py-4">
              {info ? (
                <dl>
                  {rows.map((row, index) => (
                    <div key={row.label} className={`flex gap-6 py-2.5 ${index === 0 ? "pt-0" : "border-t border-[var(--line)]"}`}>
                      <dt className="w-12 shrink-0">{row.label}</dt>
                      <dd className="break-all text-[var(--muted)]">{row.value}</dd>
                    </div>
                  ))}
                </dl>
              ) : (
                <p className="text-[13px] text-[var(--muted)]">正在读取…</p>
              )}
            </Card>
          ) : null}

          {!managing && visibleIds.includes("database") ? (
            <Card title="数据源" className="px-5 py-4">
              <div className="flex flex-wrap gap-4">
                <label className="flex items-center gap-1.5">
                  <input type="radio" name="mode" checked={mode === "local"} onChange={() => setMode("local")} />
                  本地 SQLite
                </label>
                <label className="flex items-center gap-1.5">
                  <input
                    type="radio"
                    name="mode"
                    checked={mode === "mysql"}
                    onChange={() => {
                      setMode("mysql");
                      if (!port || port === "5432") setPort("3306");
                    }}
                  />
                  远程 MySQL
                </label>
                <label className="flex items-center gap-1.5">
                  <input
                    type="radio"
                    name="mode"
                    checked={mode === "postgres"}
                    onChange={() => {
                      setMode("postgres");
                      if (!port || port === "3306") setPort("5432");
                    }}
                  />
                  远程 PostgreSQL
                </label>
              </div>

              {mode === "local" ? (
                <label className="mt-4 block">
                  <span className="mb-1 block text-[var(--muted)]">库文件路径</span>
                  <input className={inputClass} value={sqlitePath} onChange={(e) => setSqlitePath(e.target.value)} />
                </label>
              ) : (
                <div className="mt-4 grid gap-3 sm:grid-cols-2">
                  <label>
                    <span className="mb-1 block text-[var(--muted)]">主机</span>
                    <input className={inputClass} value={host} onChange={(e) => setHost(e.target.value)} />
                  </label>
                  <label>
                    <span className="mb-1 block text-[var(--muted)]">端口</span>
                    <input className={inputClass} value={port} onChange={(e) => setPort(e.target.value)} />
                  </label>
                  <label>
                    <span className="mb-1 block text-[var(--muted)]">库名</span>
                    <input className={inputClass} value={name} onChange={(e) => setName(e.target.value)} />
                  </label>
                  <label>
                    <span className="mb-1 block text-[var(--muted)]">用户名</span>
                    <input className={inputClass} value={user} onChange={(e) => setUser(e.target.value)} />
                  </label>
                  <label className="sm:col-span-2">
                    <span className="mb-1 block text-[var(--muted)]">密码{hasPassword ? "（已保存，不改请留空）" : ""}</span>
                    <input
                      className={inputClass}
                      type="password"
                      value={password}
                      onChange={(e) => setPassword(e.target.value)}
                    />
                  </label>
                </div>
              )}

              <div className="mt-5 flex gap-3">
                <button type="button" className="border border-[var(--line)] bg-[var(--paper)] px-3 py-1.5 disabled:opacity-50" disabled={busy} onClick={onTest}>
                  测试连接
                </button>
                <button type="button" className="border border-[var(--line)] bg-[var(--paper)] px-3 py-1.5 disabled:opacity-50" disabled={busy} onClick={onSave}>
                  保存并切换
                </button>
              </div>
            </Card>
          ) : null}

          {!managing && visibleIds.includes("backup") ? (
            <Card title="备份" className="px-5 py-4">
              <p className="text-[13px] leading-6 text-[var(--muted)]">
                换电脑或换数据库时，先导出再导入。会带上网站入口、简历、知识库（资料和对话）和模块开关，不含 AI Key 和数据库密码。旧的 .json 备份也能导入，只是没有知识库。
              </p>
              <div className="mt-5 flex flex-wrap gap-3">
                <button type="button" className="border border-[var(--line)] bg-[var(--paper)] px-3 py-1.5 disabled:opacity-50" disabled={busy} onClick={() => void onExportBackup()}>
                  导出数据
                </button>
                <button type="button" className="border border-[var(--line)] bg-[var(--paper)] px-3 py-1.5 disabled:opacity-50" disabled={busy} onClick={() => pickImport("replace")}>
                  导入并覆盖
                </button>
                <button type="button" className="border border-[var(--line)] bg-[var(--paper)] px-3 py-1.5 disabled:opacity-50" disabled={busy} onClick={() => pickImport("merge")}>
                  导入并合并
                </button>
                <input
                  ref={backupRef}
                  type="file"
                  accept=".zip,.json"
                  className="hidden"
                  onChange={(e) => {
                    const file = e.target.files?.[0];
                    if (!file || !importMode) return;
                    if (importMode === "replace") {
                      setPendingFile(file);
                      return;
                    }
                    void runImport(file, "merge");
                  }}
                />
              </div>
            </Card>
          ) : null}

          {info && !managing && visibleIds.includes("files") ? (
            <Card title="文件" className="px-5 py-4">
              <p className="text-[13px] leading-6 text-[var(--muted)]">
                本地和服务器可以同时保存。文件页里点「本地」或「服务器」切换。密码不回显，不改请留空。
                选了根目录后，这个项目自己的文件都放在根目录下的 BruceWare：衣橱图、本地库。设置文件还留在程序里。换根目录时会一起搬，避免旧文件找不到。
              </p>
              {info.files?.generated?.path ? <p className="mt-2 text-[12px] text-[var(--muted)]">当前项目文件：{info.files.generated.path}</p> : null}
              <label className="mt-4 block">
                <span className="mb-1 block text-[var(--muted)]">根目录</span>
                <div className="flex flex-wrap gap-2">
                  <input className={`${inputClass} min-w-0 flex-1`} value={filesRoot} onChange={(e) => setFilesRoot(e.target.value)} placeholder="点浏览选择，也可以手填" />
                  <button type="button" className="border border-[var(--line)] bg-[var(--paper)] px-3 py-1.5 disabled:opacity-50" disabled={busy} onClick={() => openFolderPick(filesRoot.trim())}>
                    浏览
                  </button>
                </div>
              </label>
              <div className="mt-5">
                <button
                  type="button"
                  className="border border-[var(--line)] bg-[var(--paper)] px-3 py-1.5 disabled:opacity-50"
                  disabled={busy}
                  onClick={() => {
                    const next = filesRoot.trim();
                    if (!next) {
                      setError("请填写根目录");
                      return;
                    }
                    const old = (info.files?.root || "").trim();
                    const shouldAsk = Boolean(info.files?.generated?.needs_move) || (Boolean(info.files?.generated?.has_files) && next !== old);
                    if (shouldAsk) {
                      setAskMove(true);
                      return;
                    }
                    void saveLocalRoot(false);
                  }}
                >
                  保存本地根目录
                </button>
              </div>
              <p className="mt-6 text-[13px] text-[var(--muted)]">服务器文件夹，用账号密码连过去。</p>
              <label className="mt-3 block">
                <span className="mb-1 block text-[var(--muted)]">地址</span>
                <input className={inputClass} value={sftpHost} onChange={(e) => setSftpHost(e.target.value)} placeholder="例如 192.168.1.8" />
              </label>
              <label className="mt-3 block">
                <span className="mb-1 block text-[var(--muted)]">端口</span>
                <input className={inputClass} value={sftpPort} onChange={(e) => setSftpPort(e.target.value)} placeholder="22" />
              </label>
              <label className="mt-3 block">
                <span className="mb-1 block text-[var(--muted)]">账号</span>
                <input className={inputClass} value={sftpUser} onChange={(e) => setSftpUser(e.target.value)} />
              </label>
              <label className="mt-3 block">
                <span className="mb-1 block text-[var(--muted)]">密码{hasSftpPassword ? "（已保存，不改请留空）" : ""}</span>
                <input className={inputClass} type="password" value={sftpPassword} onChange={(e) => setSftpPassword(e.target.value)} placeholder={hasSftpPassword ? "不改请留空" : ""} />
              </label>
              <label className="mt-3 block">
                <span className="mb-1 block text-[var(--muted)]">远程文件夹</span>
                <input className={inputClass} value={sftpRemote} onChange={(e) => setSftpRemote(e.target.value)} placeholder="例如 /home/你的名字/files" />
              </label>
              <div className="mt-5 flex flex-wrap gap-2">
                <button
                  type="button"
                  className="border border-[var(--line)] bg-[var(--paper)] px-3 py-1.5 disabled:opacity-50"
                  disabled={busy}
                  onClick={() => {
                    setBusy(true);
                    setError("");
                    setHint("");
                    testFilesSftp({
                      host: sftpHost.trim(),
                      port: Number(sftpPort) || 22,
                      user: sftpUser.trim(),
                      password: sftpPassword,
                      remote: sftpRemote.trim(),
                    })
                      .then(() => setHint("服务器能连上"))
                      .catch((err: Error) => setError(err.message))
                      .finally(() => setBusy(false));
                  }}
                >
                  测试服务器
                </button>
                <button
                  type="button"
                  className="border border-[var(--line)] bg-[var(--paper)] px-3 py-1.5 disabled:opacity-50"
                  disabled={busy}
                  onClick={() => {
                    setBusy(true);
                    setError("");
                    setHint("");
                    saveFilesSftp({
                      host: sftpHost.trim(),
                      port: Number(sftpPort) || 22,
                      user: sftpUser.trim(),
                      password: sftpPassword,
                      remote: sftpRemote.trim(),
                    })
                      .then((data) => {
                        setInfo(data);
                        applyForm(data);
                        setHint("服务器文件夹已保存");
                      })
                      .catch((err: Error) => setError(err.message))
                      .finally(() => setBusy(false));
                  }}
                >
                  保存服务器
                </button>
              </div>
            </Card>
          ) : null}

          {!managing && visibleIds.includes("ai") ? (
            <Card title="AI" className="px-5 py-4">
              <p className="text-[13px] leading-6 text-[var(--muted)]">
                对话、生图、向量可以填不同地址和 Key。Key 不回显，不改请留空。生图、向量不填就用对话那套。
              </p>
              <div className="mt-4 grid gap-3 sm:grid-cols-2">
                <label className="sm:col-span-2">
                  <span className="mb-1 block text-[var(--muted)]">对话接口地址</span>
                  <input className={inputClass} value={llmBase} onChange={(e) => setLlmBase(e.target.value)} />
                </label>
                <label>
                  <span className="mb-1 block text-[var(--muted)]">对话模型</span>
                  <input className={inputClass} value={llmModel} onChange={(e) => setLlmModel(e.target.value)} />
                </label>
                <label>
                  <span className="mb-1 block text-[var(--muted)]">对话 Key{hasLlmKey ? "（已保存，不改请留空）" : ""}</span>
                  <input className={inputClass} type="password" value={llmKey} onChange={(e) => setLlmKey(e.target.value)} />
                </label>
                <label className="sm:col-span-2">
                  <span className="mb-1 block text-[var(--muted)]">生图接口地址</span>
                  <input className={inputClass} value={llmImageBase} onChange={(e) => setLlmImageBase(e.target.value)} placeholder="不填就用上面的对话地址" />
                </label>
                <label>
                  <span className="mb-1 block text-[var(--muted)]">生图模型</span>
                  <input className={inputClass} value={llmImageModel} onChange={(e) => setLlmImageModel(e.target.value)} />
                </label>
                <label>
                  <span className="mb-1 block text-[var(--muted)]">生图 Key{hasImageKey ? "（已保存，不改请留空）" : ""}</span>
                  <input className={inputClass} type="password" value={llmImageKey} onChange={(e) => setLlmImageKey(e.target.value)} />
                </label>
                <div className="sm:col-span-2 rounded-md border-2 border-rose-600 bg-rose-50 px-3 py-3">
                  <p className="text-[14px] font-semibold text-rose-900">改向量设置有风险</p>
                  <p className="mt-1 text-[13px] leading-6 text-rose-900">
                    换地址或模型后，知识库里已经算好的向量会作废。下次提问要整库重算，资料多会很慢，也更费接口。没把握不要改。Key 不填就用对话的。
                  </p>
                  <label className="mt-3 block">
                    <span className="mb-1 block text-rose-900">向量接口地址</span>
                    <input className={inputClass} value={llmEmbeddingBase} onChange={(e) => setLlmEmbeddingBase(e.target.value)} placeholder="不填就用上面的对话地址" />
                  </label>
                  <label className="mt-3 block">
                    <span className="mb-1 block text-rose-900">向量模型</span>
                    <input className={inputClass} value={llmEmbeddingModel} onChange={(e) => setLlmEmbeddingModel(e.target.value)} />
                  </label>
                  <label className="mt-3 block">
                    <span className="mb-1 block text-rose-900">向量 Key{hasEmbeddingKey ? "（已保存，不改请留空）" : ""}</span>
                    <input className={inputClass} type="password" value={llmEmbeddingKey} onChange={(e) => setLlmEmbeddingKey(e.target.value)} placeholder="不填就用上面的对话 Key" />
                  </label>
                </div>
                <div className="sm:col-span-2 rounded-md border border-[var(--line)] px-3 py-3">
                  <p className="text-[14px] font-semibold">可选 Milvus</p>
                  <p className="mt-1 text-[13px] leading-6 text-[var(--muted)]">
                    不填地址就还是本机逐条比。填了以后，新算的向量会同步过去，查找用 Milvus 自己的方式。还没同步齐时，提问仍走本机。口令不回显，不改请留空。
                  </p>
                  <label className="mt-3 block">
                    <span className="mb-1 block text-[var(--muted)]">Milvus 地址</span>
                    <input className={inputClass} value={milvusUri} onChange={(e) => setMilvusUri(e.target.value)} placeholder="例如 http://127.0.0.1:19530" />
                  </label>
                  <label className="mt-3 block">
                    <span className="mb-1 block text-[var(--muted)]">集合名</span>
                    <input className={inputClass} value={milvusCollection} onChange={(e) => setMilvusCollection(e.target.value)} placeholder="kb_chunks" />
                  </label>
                  <label className="mt-3 block">
                    <span className="mb-1 block text-[var(--muted)]">口令{hasMilvusToken ? "（已保存，不改请留空）" : ""}</span>
                    <input className={inputClass} type="password" value={milvusToken} onChange={(e) => setMilvusToken(e.target.value)} placeholder="没有就留空" />
                  </label>
                </div>
              </div>
              <div className="mt-4 rounded-md border border-[var(--line)] px-3 py-3">
                <p className="text-[14px] font-semibold">外部工具接入深度目录</p>
                <p className="mt-1 text-[13px] leading-6 text-[var(--muted)]">
                  默认关闭。打开后，把地址和口令填到你要用的工具里。本平台不会自己去连 Cursor 或其他工具。关掉后外面就进不来。网页里的整理和提问仍用上面的模型。
                </p>
                <label className="mt-3 flex items-center gap-2">
                  <input type="checkbox" checked={doorEnabled} onChange={(e) => setDoorEnabled(e.target.checked)} />
                  允许外部工具读写深度目录
                </label>
                {doorEnabled ? (
                  <div className="mt-3 grid gap-3">
                    <label>
                      <span className="mb-1 block text-[var(--muted)]">地址</span>
                      <input className={inputClass} readOnly value={doorUrl} />
                    </label>
                    <label>
                      <span className="mb-1 block text-[var(--muted)]">口令</span>
                      <input className={inputClass} readOnly value={doorToken} />
                    </label>
                  </div>
                ) : null}
                <div className="mt-3 flex gap-3">
                  <button
                    type="button"
                    className="border border-[var(--line)] bg-[var(--paper)] px-3 py-1.5 disabled:opacity-50"
                    disabled={busy}
                    onClick={() => {
                      setBusy(true);
                      setError("");
                      setHint("");
                      saveMindDoor({ enabled: doorEnabled })
                        .then((data) => {
                          setInfo(data);
                          applyForm(data);
                          setHint(doorEnabled ? "外部口已打开" : "外部口已关闭");
                        })
                        .catch((err: Error) => setError(err.message))
                        .finally(() => setBusy(false));
                    }}
                  >
                    保存外部口
                  </button>
                  {doorEnabled ? (
                    <button
                      type="button"
                      className="border border-[var(--line)] bg-[var(--paper)] px-3 py-1.5 disabled:opacity-50"
                      disabled={busy}
                      onClick={() => {
                        setBusy(true);
                        setError("");
                        setHint("");
                        saveMindDoor({ enabled: true, rotate: true })
                          .then((data) => {
                            setInfo(data);
                            applyForm(data);
                            setHint("已换新口令，旧的不能再用");
                          })
                          .catch((err: Error) => setError(err.message))
                          .finally(() => setBusy(false));
                      }}
                    >
                      换一把口令
                    </button>
                  ) : null}
                </div>
              </div>
              <div className="mt-5 flex gap-3">
                <button
                  type="button"
                  className="border border-[var(--line)] bg-[var(--paper)] px-3 py-1.5 disabled:opacity-50"
                  disabled={busy}
                  onClick={() => {
                    if (embeddingChanged()) {
                      setAskSaveEmbed(true);
                      return;
                    }
                    saveLlmNow();
                  }}
                >
                  保存 AI
                </button>
                <button
                  type="button"
                  className="border border-[var(--line)] bg-[var(--paper)] px-3 py-1.5 disabled:opacity-50"
                  disabled={busy}
                  onClick={() => {
                    setBusy(true);
                    setError("");
                    setHint("");
                    testLlm()
                      .then((data) => setHint(`测试通过：${data.reply}`))
                      .catch((err: Error) => setError(err.message))
                      .finally(() => setBusy(false));
                  }}
                >
                  测试 AI
                </button>
              </div>
            </Card>
          ) : null}

          {!managing && visibleIds.length === 0 ? (
            <Card className="px-5 py-4">
              <p className="text-[13px] leading-6 text-[var(--muted)]">这个分类还没有设置。点「编辑归类」，把内容移过来。</p>
            </Card>
          ) : null}
        </div>
      </div>

      {folderPick ? (
        <Modal title="选择文件夹" wide onClose={() => setFolderPick(null)}>
          <p className="text-[13px] text-[var(--muted)]">点文件夹选中，双击进入。右边「选择」可以直接用这个夹。</p>
          <div className="mt-3 flex flex-wrap items-center gap-2 text-[13px]">
            {folderPick.crumbs.map((item, index) => (
              <span key={`${item.path}-${item.name}`} className="flex items-center gap-2">
                {index > 0 ? <span className="text-[var(--muted)]">/</span> : null}
                <button type="button" disabled={busy} onClick={() => openFolderPick(item.path)}>
                  {item.name}
                </button>
              </span>
            ))}
          </div>
          <p className="mt-2 text-[12px] text-[var(--muted)]">当前：{folderChosen || folderPick.path || "此电脑"}</p>
          <div className="mt-3 max-h-[50vh] overflow-auto rounded-md border border-[var(--line)] p-2">
            {folderPick.folders.length === 0 ? (
              <p className="px-2 py-6 text-center text-[13px] text-[var(--muted)]">这里没有子文件夹，可选当前目录</p>
            ) : (
              <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
                {folderPick.folders.map((item) => (
                  <div
                    key={item.path}
                    className={`flex items-center gap-1 rounded-md border px-2 py-2 ${
                      folderChosen === item.path ? "border-[var(--text)] bg-[var(--bg)]" : "border-[var(--line)] bg-[var(--paper)]"
                    }`}
                  >
                    <button
                      type="button"
                      className="flex min-w-0 flex-1 items-center gap-2 text-left"
                      disabled={busy}
                      onClick={() => setFolderChosen(item.path)}
                      onDoubleClick={() => openFolderPick(item.path)}
                    >
                      <Folder className="h-4 w-4 shrink-0" />
                      <span className="truncate text-[13px]">{item.name}</span>
                    </button>
                    <button type="button" className="shrink-0 text-[12px] text-[var(--muted)]" disabled={busy} onClick={() => usePickedFolder(item.path)}>
                      选择
                    </button>
                  </div>
                ))}
              </div>
            )}
          </div>
          <div className="mt-4 flex flex-wrap gap-3">
            {folderPick.parent || folderPick.path ? (
              <button type="button" className="border border-[var(--line)] bg-[var(--paper)] px-3 py-1.5 disabled:opacity-50" disabled={busy} onClick={() => openFolderPick(folderPick.parent)}>
                上一级
              </button>
            ) : null}
            {folderChosen && folderChosen !== folderPick.path ? (
              <button type="button" className="border border-[var(--line)] bg-[var(--paper)] px-3 py-1.5 disabled:opacity-50" disabled={busy} onClick={() => openFolderPick(folderChosen)}>
                进入选中
              </button>
            ) : null}
            <button
              type="button"
              className="border border-[var(--line)] bg-[var(--paper)] px-3 py-1.5 disabled:opacity-50"
              disabled={busy || !folderChosen}
              onClick={() => usePickedFolder(folderChosen)}
            >
              选这个文件夹
            </button>
            <button type="button" className="border border-[var(--line)] bg-[var(--paper)] px-3 py-1.5" onClick={() => setFolderPick(null)}>
              取消
            </button>
          </div>
        </Modal>
      ) : null}

      {askMove ? (
        <Modal title="换根目录" onClose={() => setAskMove(false)}>
          <p className="text-[13px] leading-6 text-[var(--muted)]">
            这里已经有项目文件（衣橱图或本地库）。换根目录要把它们一起搬到新根目录下的 BruceWare；不搬的话旧文件会找不到，所以这里不提供“不搬”。
          </p>
          <div className="mt-4 flex flex-wrap gap-3">
            <button type="button" className="border border-[var(--line)] bg-[var(--paper)] px-3 py-1.5 disabled:opacity-50" disabled={busy} onClick={() => saveLocalRoot(true)}>
              搬过去
            </button>
            <button type="button" className="border border-[var(--line)] bg-[var(--paper)] px-3 py-1.5" onClick={() => setAskMove(false)}>
              取消
            </button>
          </div>
        </Modal>
      ) : null}

      {askSaveEmbed ? (
        <Modal title="确定改向量设置？" onClose={() => setAskSaveEmbed(false)}>
          <p className="rounded-md border-2 border-rose-600 bg-rose-50 px-3 py-2 text-[13px] leading-6 text-rose-900">
            已经算好的知识库向量会作废。下次提问要按新地址或新模型整库重算，资料多会很慢，也更费接口。没把握请取消。
          </p>
          <div className="mt-4 flex gap-3">
            <button type="button" className="border border-rose-600 bg-rose-600 px-3 py-1.5 text-white disabled:opacity-50" disabled={busy} onClick={() => saveLlmNow()}>
              仍然保存
            </button>
            <button type="button" className="border border-[var(--line)] bg-[var(--paper)] px-3 py-1.5" onClick={() => setAskSaveEmbed(false)}>
              取消
            </button>
          </div>
        </Modal>
      ) : null}

      {deleteCategoryId ? (
        <ConfirmModal
          title="删除分类"
          message="这个分类里的设置会移到其他分类。确定删除？"
          onConfirm={() => {
            removeCategory(deleteCategoryId);
            setDeleteCategoryId(null);
          }}
          onClose={() => setDeleteCategoryId(null)}
        />
      ) : null}

      {pendingFile && importMode === "replace" ? (
        <ConfirmModal
          title="导入并覆盖"
          message="会覆盖当前网站入口、简历和知识库，确定导入？"
          confirmLabel="导入"
          busy={busy}
          onConfirm={() => void runImport(pendingFile, "replace")}
          onClose={() => {
            setPendingFile(null);
            setImportMode(null);
            if (backupRef.current) backupRef.current.value = "";
          }}
        />
      ) : null}
    </PageFrame>
  );
}
