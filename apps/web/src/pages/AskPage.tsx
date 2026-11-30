/** 问数页。用一句话查自己新建的表，只显示结果，不改数据。 */

import { useEffect, useState, type FormEvent } from "react";

import { fetchAskSheets, planAskSql, runAskSql } from "@/api/client";
import type { AskResult, AskSheet } from "@/api/types";

const inputClass = "w-full border border-[var(--line)] bg-[var(--paper)] px-2 py-1.5";

export function AskPage() {
  const [sheets, setSheets] = useState<AskSheet[]>([]);
  const [question, setQuestion] = useState("");
  const [busy, setBusy] = useState(false);
  const [phase, setPhase] = useState<"" | "write" | "run">("");
  const [notice, setNotice] = useState("");
  const [liveSql, setLiveSql] = useState("");
  const [result, setResult] = useState<AskResult | null>(null);

  useEffect(() => {
    void fetchAskSheets()
      .then((data) => setSheets(data.items || []))
      .catch((err: Error) => setNotice(err.message));
  }, []);

  async function onAsk(event: FormEvent) {
    event.preventDefault();
    if (busy || sheets.length === 0) return;
    setBusy(true);
    setPhase("write");
    setNotice("");
    setLiveSql("");
    setResult(null);
    try {
      const planned = await planAskSql(question.trim());
      setLiveSql(planned.sql);
      setPhase("run");
      setResult(await runAskSql(question.trim(), planned.sql));
    } catch (err) {
      setNotice((err as Error).message);
    } finally {
      setPhase("");
      setBusy(false);
    }
  }

  return (
    <div className="flex min-h-0 flex-1 gap-8">
      <aside className="w-40 shrink-0 overflow-auto">
        <div className="mb-1 px-2 text-[12px] text-[var(--muted)]">一起查这些表</div>
        {sheets.length === 0 ? (
          <p className="px-2 text-[13px] text-[var(--muted)]">还没有自己的表。先到「数据」里新建一张。</p>
        ) : (
          <ul>
            {sheets.map((item) => (
              <li key={item.name} title={item.name} className="truncate px-2 py-1 text-[13px]">
                {item.label}
              </li>
            ))}
          </ul>
        )}
      </aside>

      <section className="min-w-0 flex-1 overflow-auto">
        {notice ? <p className="mb-3 text-[13px] text-[var(--err)]">{notice}</p> : null}
        {sheets.length === 0 ? (
          <p className="text-[13px] text-[var(--muted)]">先在数据页新建表，再来这里提问。</p>
        ) : (
          <>
            <p className="mb-3 text-[13px] text-[var(--muted)]">不用先选表。问题会在左边这些表里查，不会改数据。</p>
            <form className="mb-5 flex flex-col gap-2" onSubmit={(event) => void onAsk(event)}>
              <textarea
                className={`${inputClass} min-h-[96px]`}
                value={question}
                onChange={(event) => setQuestion(event.target.value)}
                placeholder="例如：姓张的有几个"
              />
              <div>
                <button type="submit" className="border border-[var(--line)] bg-[var(--paper)] px-3 py-1.5" disabled={busy || !question.trim()}>
                  {phase === "write" ? "正在写查询" : phase === "run" ? "正在运行" : "提问"}
                </button>
              </div>
            </form>

            {liveSql ? (
              <div className="mb-4">
                <div className="mb-1 text-[12px] text-[var(--muted)]">{phase === "run" ? "正在运行这条查询" : "实际查询"}</div>
                <pre className="overflow-auto whitespace-pre-wrap border border-[var(--line)] bg-[var(--paper)] px-3 py-2 text-[12px]">{liveSql}</pre>
              </div>
            ) : null}

            {result ? (
              <div className="flex flex-col gap-4">
                <p className="text-[15px]">{result.answer}</p>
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
