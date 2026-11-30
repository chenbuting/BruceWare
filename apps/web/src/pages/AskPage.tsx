/** 问数页。用一句话查自己新建的表，只显示结果，不改数据。 */

import { useEffect, useState, type FormEvent } from "react";

import { askSheet, fetchAskSheets } from "@/api/client";
import type { AskResult, AskSheet } from "@/api/types";

const inputClass = "w-full border border-[var(--line)] bg-[var(--paper)] px-2 py-1.5";

export function AskPage() {
  const [sheets, setSheets] = useState<AskSheet[]>([]);
  const [tableName, setTableName] = useState("");
  const [question, setQuestion] = useState("");
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [result, setResult] = useState<AskResult | null>(null);

  const current = sheets.find((item) => item.name === tableName) || null;

  useEffect(() => {
    void fetchAskSheets()
      .then((data) => {
        const items = data.items || [];
        setSheets(items);
        setTableName((prev) => (prev && items.some((item) => item.name === prev) ? prev : items[0]?.name || ""));
      })
      .catch((err: Error) => setNotice(err.message));
  }, []);

  function onPick(name: string) {
    setTableName(name);
    setResult(null);
    setNotice("");
  }

  async function onAsk(event: FormEvent) {
    event.preventDefault();
    if (!current || busy) return;
    setBusy(true);
    setNotice("");
    setResult(null);
    try {
      setResult(await askSheet(current.name, question.trim()));
    } catch (err) {
      setNotice((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex min-h-0 flex-1 gap-8">
      <aside className="w-40 shrink-0 overflow-auto">
        <div className="mb-1 px-2 text-[12px] text-[var(--muted)]">我的表</div>
        {sheets.length === 0 ? (
          <p className="px-2 text-[13px] text-[var(--muted)]">还没有自己的表。先到「数据」里新建一张。</p>
        ) : (
          <ul>
            {sheets.map((item) => (
              <li key={item.name}>
                <button
                  type="button"
                  title={item.name}
                  className={`w-full truncate rounded-md px-2 py-1 text-left text-[13px] ${
                    item.name === tableName ? "bg-[var(--paper)] font-medium text-[var(--text)]" : "text-[var(--muted)] hover:bg-[var(--hover)] hover:text-[var(--text)]"
                  }`}
                  onClick={() => onPick(item.name)}
                >
                  {item.label}
                </button>
              </li>
            ))}
          </ul>
        )}
      </aside>

      <section className="min-w-0 flex-1 overflow-auto">
        {notice ? <p className="mb-3 text-[13px] text-[var(--err)]">{notice}</p> : null}
        {!current ? (
          <p className="text-[13px] text-[var(--muted)]">先在数据页新建一张表，再来这里提问。</p>
        ) : (
          <>
            <div className="mb-1 text-[15px] font-medium">{current.label}</div>
            <p className="mb-3 text-[13px] text-[var(--muted)]">
              只查这张表，不会改数据。字段：{current.columns.map((col) => col.name).join("、")}
            </p>
            <form className="mb-5 flex flex-col gap-2" onSubmit={(event) => void onAsk(event)}>
              <textarea
                className={`${inputClass} min-h-[96px]`}
                value={question}
                onChange={(event) => setQuestion(event.target.value)}
                placeholder="例如：姓张的有几个"
              />
              <div>
                <button type="submit" className="border border-[var(--line)] bg-[var(--paper)] px-3 py-1.5" disabled={busy || !question.trim()}>
                  {busy ? "正在查" : "提问"}
                </button>
              </div>
            </form>

            {result ? (
              <div className="flex flex-col gap-4">
                <p className="text-[15px]">{result.answer}</p>
                <div>
                  <div className="mb-1 text-[12px] text-[var(--muted)]">实际查询</div>
                  <pre className="overflow-auto whitespace-pre-wrap border border-[var(--line)] bg-[var(--paper)] px-3 py-2 text-[12px]">{result.sql}</pre>
                </div>
                {result.rows.length === 0 ? (
                  <p className="text-[13px] text-[var(--muted)]">没有查到行。</p>
                ) : (
                  <div className="overflow-auto">
                    <table className="w-max min-w-full border-collapse text-left text-[13px]">
                      <thead>
                        <tr className="text-[var(--muted)]">
                          {result.columns.map((name) => (
                            <th key={name} className="sticky top-0 whitespace-nowrap border-b border-[var(--line)] bg-[var(--bg)] px-3 py-2 font-normal">
                              {name}
                            </th>
                          ))}
                        </tr>
                      </thead>
                      <tbody>
                        {result.rows.map((row, index) => (
                          <tr key={index}>
                            {result.columns.map((name) => (
                              <td key={name} className="max-w-[16rem] truncate border-b border-[var(--line)] px-3 py-2 align-top" title={cellText(row[name])}>
                                {cellText(row[name]) || "—"}
                              </td>
                            ))}
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
            ) : null}
          </>
        )}
      </section>
    </div>
  );
}

function cellText(value: AskResult["rows"][number][string]) {
  if (value === null || value === undefined) return "";
  return String(value);
}
