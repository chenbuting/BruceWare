import { useEffect, useMemo, useRef, useState, type FormEvent } from "react";

import {
  addDataSheetColumn,
  createDataRow,
  createDataSheet,
  createDataSheetFromFile,
  deleteDataRow,
  deleteDataSheet,
  downloadDataTable,
  fetchDataRow,
  fetchDataRows,
  fetchDataTables,
  importDataTable,
  updateDataRow,
} from "@/api/client";
import type { DataColumn, DataRow, DataTableInfo } from "@/api/types";
import { ConfirmModal, Modal } from "@/components/Modal";

const inputClass = "w-full border border-[var(--line)] bg-[var(--paper)] px-2 py-1.5";
const areaClass = `${inputClass} min-h-[96px]`;

function rowId(row: DataRow, columns: DataColumn[]) {
  const pk = columns.find((col) => col.primary) || columns.find((col) => col.name === "id");
  return pk ? String(row[pk.name] ?? "") : "";
}

function cellText(value: DataRow[string]) {
  if (value === null || value === undefined) return "";
  return String(value);
}

function emptyForm(columns: DataColumn[]): DataRow {
  const next: DataRow = {};
  for (const col of columns) next[col.name] = "";
  return next;
}

/** 自己建的表可选的列类型。名称用数据库里的写法，后面是中文说明。 */
const SHEET_TYPES = [
  { id: "text", label: "TEXT 长文字" },
  { id: "string", label: "VARCHAR 短文字" },
  { id: "integer", label: "INTEGER 整数" },
  { id: "number", label: "REAL 小数" },
  { id: "date", label: "DATE 日期" },
  { id: "datetime", label: "DATETIME 日期时间" },
  { id: "boolean", label: "BOOLEAN 是/否" },
] as const;

type SheetColDraft = { name: string; type: (typeof SHEET_TYPES)[number]["id"] };

function blankColumns(): SheetColDraft[] {
  return [
    { name: "", type: "text" },
    { name: "", type: "text" },
  ];
}

/** 左边按模块收成几组，避免十多张表排成一长条。 */
const TABLE_GROUPS: { title: string; prefix: string }[] = [
  { title: "我的表", prefix: "sheet_" },
  { title: "知识库", prefix: "kb_" },
  { title: "简历", prefix: "resume_" },
  { title: "衣橱", prefix: "wardrobe_" },
  { title: "网盘", prefix: "drive_" },
  { title: "网站入口", prefix: "portal_" },
];

function groupTables(tables: DataTableInfo[]) {
  const used = new Set<string>();
  const groups = TABLE_GROUPS.map((group) => {
    const items = tables.filter((item) => item.name.startsWith(group.prefix));
    items.forEach((item) => used.add(item.name));
    return { title: group.title, items };
  }).filter((group) => group.items.length > 0);
  const rest = tables.filter((item) => !used.has(item.name));
  if (rest.length) groups.push({ title: "其它", items: rest });
  return groups;
}

/** 常见字段的中文。表头仍会把英文名和数据库类型注在下面。 */
const COLUMN_LABELS: Record<string, string> = {
  id: "编号",
  library_id: "库",
  folder_id: "文件夹",
  document_id: "资料",
  session_id: "对话",
  parent_id: "上级",
  product_id: "货品",
  resume_id: "简历",
  interview_id: "面试",
  title: "标题",
  name: "名称",
  file_name: "文件名",
  description: "说明",
  url: "网址",
  remark: "备注",
  category: "分类",
  content: "正文",
  tags: "标签",
  status: "状态",
  kind: "类型",
  source: "来源",
  note: "备注",
  token: "口令",
  path: "路径",
  rel_path: "相对路径",
  created_at: "创建时间",
  updated_at: "更新时间",
  paid_at: "付款时间",
  price_cent: "价格分",
  share_url: "分享链接",
  share_pwd: "提取码",
  pay_channel: "付款方式",
  period_days: "天数",
  question: "问题",
  answer: "回答",
  role: "角色",
  intro: "自我介绍",
  analysis: "分析",
  target_job: "目标岗位",
  part: "部位",
  color: "颜色",
  disabled: "停用",
  parse_status: "解析状态",
  index_state: "索引状态",
  index_error: "索引错误",
  chunk_count: "切片数",
  page: "页码",
  text: "正文",
};

/** 表头：有中文就写中文，下面注明英文名和数据库类型。 */
function ColumnHead({ name, sqlType }: { name: string; sqlType?: string }) {
  const zh = COLUMN_LABELS[name];
  const note = [zh ? name : "", sqlType || ""].filter(Boolean).join(" · ");
  return (
    <div className="leading-4">
      <div>{zh || name}</div>
      {note ? <div className="mt-0.5 text-[11px] font-normal text-[var(--muted)]">{note}</div> : null}
    </div>
  );
}

function isNarrowColumn(name: string) {
  return name === "id" || name.endsWith("_id");
}

/** 数据：左边选表，右边看行。表从库里自动扫。 */
export function DataPage() {
  const [tables, setTables] = useState<DataTableInfo[]>([]);
  const [tableName, setTableName] = useState("");
  const [rows, setRows] = useState<DataRow[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [query, setQuery] = useState("");
  const [notice, setNotice] = useState("");
  const [tip, setTip] = useState("");
  const [busy, setBusy] = useState(false);
  const [form, setForm] = useState<DataRow | null>(null);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [formError, setFormError] = useState("");
  const [deleteId, setDeleteId] = useState<string | null>(null);
  const [sheetOpen, setSheetOpen] = useState(false);
  const [sheetTitle, setSheetTitle] = useState("");
  const [sheetCols, setSheetCols] = useState<SheetColDraft[]>(blankColumns);
  const [sheetError, setSheetError] = useState("");
  const [sheetFile, setSheetFile] = useState<File | null>(null);
  const [sheetManual, setSheetManual] = useState(false);
  const sheetFileRef = useRef<HTMLInputElement>(null);
  const [columnOpen, setColumnOpen] = useState(false);
  const [columnName, setColumnName] = useState("");
  const [columnType, setColumnType] = useState<SheetColDraft["type"]>("text");
  const [columnError, setColumnError] = useState("");
  const [dropSheet, setDropSheet] = useState(false);
  const importRef = useRef<HTMLInputElement>(null);

  const current = tables.find((item) => item.name === tableName) || null;
  const groups = useMemo(() => groupTables(tables), [tables]);
  const pageCount = Math.max(1, Math.ceil(total / 30));

  const previewCols = useMemo(() => {
    if (!current) return [];
    // 向量是一长串数字，列表里不占一列。其余列都显示。
    const cols = current.columns.filter((col) => col.name !== "embedding");
    return cols.length ? cols : current.columns;
  }, [current]);

  async function reloadTables(prefer?: string) {
    const data = await fetchDataTables();
    setTables(data.items);
    setTableName((prev) => {
      const pick = prefer ?? prev;
      if (pick && data.items.some((item) => item.name === pick)) return pick;
      return data.items[0]?.name || "";
    });
  }

  async function reloadRows(name: string, nextPage: number, q: string) {
    if (!name) {
      setRows([]);
      setTotal(0);
      return;
    }
    const data = await fetchDataRows(name, nextPage, q);
    setRows(data.items);
    setTotal(data.total);
    setPage(data.page);
  }

  useEffect(() => {
    reloadTables().catch((err: Error) => setNotice(err.message));
  }, []);

  useEffect(() => {
    if (!tableName) return;
    reloadRows(tableName, 1, "").catch((err: Error) => setNotice(err.message));
  }, [tableName]);

  async function onSearch(event: FormEvent) {
    event.preventDefault();
    setNotice("");
    try {
      await reloadRows(tableName, 1, query);
    } catch (err) {
      setNotice((err as Error).message);
    }
  }

  async function openCreate() {
    if (!current) return;
    setFormError("");
    setEditingId(null);
    setForm(emptyForm(current.columns));
  }

  async function openEdit(id: string) {
    if (!current) return;
    setFormError("");
    setBusy(true);
    try {
      const row = await fetchDataRow(current.name, id);
      setEditingId(id);
      setForm(row);
    } catch (err) {
      setNotice((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    if (!current || !form) return;
    setBusy(true);
    setFormError("");
    try {
      if (editingId) await updateDataRow(current.name, editingId, form);
      else await createDataRow(current.name, form);
      setForm(null);
      setEditingId(null);
      await reloadRows(current.name, page, query);
    } catch (err) {
      setFormError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  function openSheet() {
    setSheetError("");
    setSheetTitle("");
    setSheetCols(blankColumns());
    setSheetFile(null);
    setSheetManual(false);
    if (sheetFileRef.current) sheetFileRef.current.value = "";
    setSheetOpen(true);
  }

  function useManualColumns() {
    setSheetFile(null);
    setSheetManual(true);
    if (sheetFileRef.current) sheetFileRef.current.value = "";
  }

  async function onCreateSheet(event: FormEvent) {
    event.preventDefault();
    const columns = sheetCols.map((col) => ({ name: col.name.trim(), type: col.type })).filter((col) => col.name);
    if (!sheetFile && columns.length === 0) {
      setSheetError("请选一个 Excel。不用先加列，第一行表头就是列名。");
      return;
    }
    setBusy(true);
    setSheetError("");
    setTip("");
    try {
      const created = sheetFile
        ? await createDataSheetFromFile(sheetTitle.trim(), sheetFile)
        : await createDataSheet(sheetTitle.trim(), columns);
      setSheetOpen(false);
      setQuery("");
      if (sheetFile) setTip(`已建表，导入 ${created.inserted ?? 0} 行。`);
      await reloadTables(created.name);
    } catch (err) {
      setSheetError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function onAddColumn(event: FormEvent) {
    event.preventDefault();
    if (!current) return;
    setBusy(true);
    setColumnError("");
    try {
      await addDataSheetColumn(current.name, columnName.trim(), columnType);
      setColumnOpen(false);
      setColumnName("");
      await reloadTables();
    } catch (err) {
      setColumnError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function onDropSheet() {
    if (!current) return;
    setBusy(true);
    try {
      await deleteDataSheet(current.name);
      setDropSheet(false);
      setTableName("");
      await reloadTables();
    } catch (err) {
      setNotice((err as Error).message);
      setDropSheet(false);
    } finally {
      setBusy(false);
    }
  }

  async function onExport(format: "xlsx" | "sql") {
    if (!current) return;
    setNotice("");
    try {
      await downloadDataTable(current.name, format);
    } catch (err) {
      setNotice((err as Error).message);
    }
  }

  async function onImport(file: File) {
    if (!current) return;
    setBusy(true);
    setNotice("");
    setTip("");
    try {
      const result = await importDataTable(current.name, file);
      setTip(`已追加 ${result.inserted} 行。原来的行还在。`);
      await reloadRows(current.name, 1, query);
    } catch (err) {
      setNotice((err as Error).message);
    } finally {
      setBusy(false);
      if (importRef.current) importRef.current.value = "";
    }
  }

  async function onDelete() {
    if (!current || !deleteId) return;
    setBusy(true);
    try {
      await deleteDataRow(current.name, deleteId);
      setDeleteId(null);
      await reloadRows(current.name, page, query);
    } catch (err) {
      setNotice((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex min-h-0 flex-1 gap-8">
      <aside className="w-40 shrink-0 overflow-auto">
        <button type="button" className="mb-4 w-full border border-[var(--line)] bg-[var(--paper)] px-2 py-1.5 text-[13px]" onClick={openSheet}>
          新建表格
        </button>
        {tables.length === 0 ? (
          <p className="text-[13px] text-[var(--muted)]">还没有表。</p>
        ) : (
          groups.map((group) => (
            <div key={group.title} className="mb-4">
              <div className="mb-1 px-2 text-[12px] text-[var(--muted)]">{group.title}</div>
              <ul>
                {group.items.map((item) => (
                  <li key={item.name}>
                    <button
                      type="button"
                      title={item.name}
                      className={`w-full truncate rounded-md px-2 py-1 text-left text-[13px] ${
                        item.name === tableName ? "bg-[var(--paper)] font-medium text-[var(--text)]" : "text-[var(--muted)] hover:bg-[var(--hover)] hover:text-[var(--text)]"
                      }`}
                      onClick={() => {
                        setQuery("");
                        setTableName(item.name);
                      }}
                    >
                      {item.label}
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          ))
        )}
      </aside>

      <section className="min-w-0 flex-1 overflow-auto">
        {notice ? <p className="mb-3 text-[13px] text-[var(--err)]">{notice}</p> : null}
        {!current ? (
          <p className="text-[13px] text-[var(--muted)]">先选左边一张表。</p>
        ) : (
          <>
            <div className="mb-1 flex flex-wrap items-center justify-between gap-3">
              <div className="text-[15px] font-medium">{current.label}</div>
              <div className="flex flex-wrap items-center gap-2">
                <form className="flex gap-2" onSubmit={onSearch}>
                  <input
                    className="w-52 border border-[var(--line)] bg-[var(--paper)] px-2 py-1.5"
                    value={query}
                    onChange={(e) => setQuery(e.target.value)}
                    placeholder="搜索"
                  />
                  <button type="submit" className="shrink-0 border border-[var(--line)] bg-[var(--paper)] px-3 py-1.5">
                    查找
                  </button>
                </form>
                <button type="button" className="border border-[var(--line)] bg-[var(--paper)] px-3 py-1.5" onClick={() => void onExport("xlsx")}>
                  导出 Excel
                </button>
                <button type="button" className="border border-[var(--line)] bg-[var(--paper)] px-3 py-1.5" onClick={() => void onExport("sql")}>
                  导出 SQL
                </button>
                {current.name.startsWith("sheet_") ? (
                  <>
                    <button type="button" className="border border-[var(--line)] bg-[var(--paper)] px-3 py-1.5" onClick={() => importRef.current?.click()}>
                      导入
                    </button>
                    <input
                      ref={importRef}
                      type="file"
                      accept=".xlsx,.csv,.sql"
                      className="hidden"
                      onChange={(e) => {
                        const file = e.target.files?.[0];
                        if (file) void onImport(file);
                      }}
                    />
                  </>
                ) : null}
                {current.row_lock ? null : (
                  <button type="button" className="border border-[var(--line)] bg-[var(--paper)] px-3 py-1.5" onClick={() => void openCreate()}>
                    添加一行
                  </button>
                )}
                {current.name.startsWith("sheet_") ? (
                  <>
                    <button
                      type="button"
                      className="border border-[var(--line)] bg-[var(--paper)] px-3 py-1.5"
                      onClick={() => {
                        setColumnError("");
                        setColumnName("");
                        setColumnType("text");
                        setColumnOpen(true);
                      }}
                    >
                      加一列
                    </button>
                    <button type="button" className="border border-[var(--line)] bg-[var(--paper)] px-3 py-1.5" onClick={() => setDropSheet(true)}>
                      删除这张表
                    </button>
                  </>
                ) : null}
              </div>
            </div>
            <p className="mb-3 text-[13px] text-[var(--muted)]">
              共 {total} 条。
              {current.row_lock || "删除只去记录，磁盘文件还在。"}
              {tip ? ` ${tip}` : ""}
              {" "}
              {current.name.startsWith("sheet_")
                ? "导出 Excel 的第一行是字段英文名。导出 SQL 是 INSERT 语句。导入按字段追加，不覆盖原来的行。"
                : "系统模块的表只能导出，不能导入。"}
            </p>

            {rows.length === 0 ? (
              <p className="text-[13px] text-[var(--muted)]">这张表还没有行。</p>
            ) : (
              <div className="overflow-auto">
                <table className="w-max min-w-full border-collapse text-left text-[13px]">
                  <thead>
                    <tr className="text-[var(--muted)]">
                      {previewCols.map((col) => (
                        <th
                          key={col.name}
                          title={`${col.name}${col.sql_type ? " " + col.sql_type : ""}`}
                          className="sticky top-0 whitespace-nowrap border-b border-[var(--line)] bg-[var(--bg)] px-3 py-2 font-normal"
                        >
                          <ColumnHead name={col.name} sqlType={col.sql_type} />
                        </th>
                      ))}
                      <th className="sticky top-0 whitespace-nowrap border-b border-[var(--line)] bg-[var(--bg)] px-3 py-2 font-normal">操作</th>
                    </tr>
                  </thead>
                  <tbody>
                    {rows.map((row) => {
                      const id = rowId(row, current.columns);
                      return (
                        <tr key={id || JSON.stringify(row)} className="hover:bg-[var(--hover)]">
                          {previewCols.map((col) => {
                            const text = cellText(row[col.name]);
                            return (
                              <td
                                key={col.name}
                                title={text}
                                className={`max-w-[16rem] truncate border-b border-[var(--line)] px-3 py-2 align-top ${
                                  isNarrowColumn(col.name) ? "text-[var(--muted)]" : ""
                                }`}
                              >
                                {text || "—"}
                              </td>
                            );
                          })}
                          <td className="border-b border-[var(--line)] px-3 py-2 whitespace-nowrap text-[var(--muted)]">
                            <button type="button" className="mr-3 hover:text-[var(--text)]" onClick={() => void openEdit(id)}>
                              编辑
                            </button>
                            {current.row_lock ? null : (
                              <button type="button" className="hover:text-[var(--text)]" onClick={() => setDeleteId(id)}>
                                删除
                              </button>
                            )}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}

            {pageCount > 1 ? (
              <div className="mt-4 flex gap-3 text-[13px] text-[var(--muted)]">
                <button type="button" disabled={page <= 1} onClick={() => void reloadRows(tableName, page - 1, query)}>
                  上一页
                </button>
                <span>
                  {page} / {pageCount}
                </span>
                <button
                  type="button"
                  disabled={page >= pageCount}
                  onClick={() => void reloadRows(tableName, page + 1, query)}
                >
                  下一页
                </button>
              </div>
            ) : null}
          </>
        )}
      </section>

      {form && current ? (
        <Modal title={editingId ? "编辑记录" : "添加记录"} wide onClose={() => setForm(null)}>
          {formError ? <p className="mb-3 text-[13px] text-[var(--err)]">{formError}</p> : null}
          <form className="space-y-3" onSubmit={onSubmit}>
            {current.columns.map((col) => {
              const locked = col.readonly;
              const long = col.type === "text" && cellText(form[col.name]).length > 40;
              return (
                <label key={col.name} className="block">
                  <span className="mb-1 block text-[var(--muted)]">
                    {COLUMN_LABELS[col.name] ? `${COLUMN_LABELS[col.name]} ${col.name}` : col.name}
                    {col.sql_type ? ` · ${col.sql_type}` : ""}
                    {locked ? "（只能看）" : ""}
                  </span>
                  {long ? (
                    <textarea
                      className={areaClass}
                      value={cellText(form[col.name])}
                      disabled={locked}
                      onChange={(e) => setForm({ ...form, [col.name]: e.target.value })}
                    />
                  ) : (
                    <input
                      className={inputClass}
                      value={cellText(form[col.name])}
                      disabled={locked}
                      onChange={(e) => setForm({ ...form, [col.name]: e.target.value })}
                    />
                  )}
                </label>
              );
            })}
            <div className="flex gap-3 pt-1">
              <button type="submit" className="border border-[var(--line)] bg-[var(--paper)] px-3 py-1.5" disabled={busy}>
                保存
              </button>
              <button type="button" className="border border-[var(--line)] bg-[var(--paper)] px-3 py-1.5" onClick={() => setForm(null)}>
                取消
              </button>
            </div>
          </form>
        </Modal>
      ) : null}

      {deleteId ? (
        <ConfirmModal
          title="删除这条记录"
          message="只删除数据库里的这一行，磁盘上的文件还在。确定删除？"
          busy={busy}
          onConfirm={() => void onDelete()}
          onClose={() => setDeleteId(null)}
        />
      ) : null}

      {dropSheet ? (
        <ConfirmModal
          title="删除这张表"
          message="整张表和里面的行都会删掉，不能恢复。确定删除？"
          busy={busy}
          onConfirm={() => void onDropSheet()}
          onClose={() => setDropSheet(false)}
        />
      ) : null}

      {sheetOpen ? (
        <Modal title="新建表格" onClose={() => setSheetOpen(false)}>
          {sheetError ? <p className="mb-3 text-[13px] text-[var(--err)]">{sheetError}</p> : null}
          <form className="space-y-3" onSubmit={onCreateSheet}>
            <label className="block">
              <span className="mb-1 block text-[var(--muted)]">表格名称</span>
              <input className={inputClass} value={sheetTitle} onChange={(e) => setSheetTitle(e.target.value)} placeholder="例如：客户" />
            </label>
            <label className="block">
              <span className="mb-1 block text-[var(--muted)]">Excel、CSV 或 SQL</span>
              <input
                ref={sheetFileRef}
                className="block w-full text-[13px]"
                type="file"
                accept=".xlsx,.csv,.sql"
                onChange={(e) => {
                  setSheetFile(e.target.files?.[0] || null);
                  setSheetManual(false);
                }}
              />
              <span className="mt-1 block text-[12px] text-[var(--muted)]">不用先加列。文件第一行写什么，表里就是什么列。</span>
            </label>
            {sheetFile ? null : sheetManual ? (
            <div className="space-y-2">
              <div className="text-[var(--muted)]">列</div>
              {sheetCols.map((col, index) => (
                <div key={index} className="flex gap-2">
                  <input
                    className={inputClass}
                    value={col.name}
                    placeholder="列名，例如姓名"
                    onChange={(e) => setSheetCols(sheetCols.map((item, i) => (i === index ? { ...item, name: e.target.value } : item)))}
                  />
                  <select
                    className="border border-[var(--line)] bg-[var(--paper)] px-2 py-1.5"
                    value={col.type}
                    onChange={(e) =>
                      setSheetCols(sheetCols.map((item, i) => (i === index ? { ...item, type: e.target.value as SheetColDraft["type"] } : item)))
                    }
                  >
                    {SHEET_TYPES.map((item) => (
                      <option key={item.id} value={item.id}>
                        {item.label}
                      </option>
                    ))}
                  </select>
                </div>
              ))}
              <button type="button" className="text-[13px] text-[var(--muted)]" onClick={() => setSheetCols([...sheetCols, { name: "", type: "text" }])}>
                再加一列
              </button>
            </div>
            ) : (
              <button type="button" className="text-[13px] text-[var(--muted)]" onClick={useManualColumns}>
                不导入文件，自己填列
              </button>
            )}
            <button type="submit" className="border border-[var(--line)] bg-[var(--paper)] px-3 py-1.5" disabled={busy}>
              创建
            </button>
          </form>
        </Modal>
      ) : null}

      {columnOpen ? (
        <Modal title="加一列" onClose={() => setColumnOpen(false)}>
          {columnError ? <p className="mb-3 text-[13px] text-[var(--err)]">{columnError}</p> : null}
          <form className="space-y-3" onSubmit={onAddColumn}>
            <label className="block">
              <span className="mb-1 block text-[var(--muted)]">列名</span>
              <input className={inputClass} value={columnName} onChange={(e) => setColumnName(e.target.value)} placeholder="例如：电话" />
            </label>
            <label className="block">
              <span className="mb-1 block text-[var(--muted)]">类型</span>
              <select className="w-full border border-[var(--line)] bg-[var(--paper)] px-2 py-1.5" value={columnType} onChange={(e) => setColumnType(e.target.value as SheetColDraft["type"])}>
                {SHEET_TYPES.map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.label}
                  </option>
                ))}
              </select>
            </label>
            <button type="submit" className="border border-[var(--line)] bg-[var(--paper)] px-3 py-1.5" disabled={busy}>
              加上
            </button>
          </form>
        </Modal>
      ) : null}
    </div>
  );
}
