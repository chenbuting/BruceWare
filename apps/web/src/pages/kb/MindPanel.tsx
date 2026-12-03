/** 深度目录页面：整理图谱，并只沿这张图提问。 */
import { useEffect, useState } from "react";

import { askKbMind, compileKbMind, fetchKbMind, updateKbMind } from "../../api/client";
import type { KbMindGraph } from "../../api/types";

type Props = {
  libraryId: number | null;
  busy: boolean;
  onBusy: (value: boolean) => void;
  onError: (message: string) => void;
  onHint: (message: string) => void;
};

export function MindPanel({ libraryId, busy, onBusy, onError, onHint }: Props) {
  const [graph, setGraph] = useState<KbMindGraph | null>(null);
  const [question, setQuestion] = useState("");
  const [answer, setAnswer] = useState("");

  useEffect(() => {
    if (libraryId == null) {
      setGraph(null);
      return;
    }
    fetchKbMind(libraryId)
      .then(setGraph)
      .catch((err: Error) => onError(err.message));
  }, [libraryId, onError]);

  async function onToggle(multimodal: boolean) {
    if (libraryId == null) return;
    onBusy(true);
    try {
      const saved = await updateKbMind(libraryId, multimodal);
      setGraph((prev) => (prev ? { ...prev, multimodal: saved.multimodal } : prev));
      onHint(saved.multimodal ? "已勾选原生多模态" : "深度目录改回读清洗正文");
    } catch (err) {
      onError(err instanceof Error ? err.message : "没保存上");
    } finally {
      onBusy(false);
    }
  }

  async function onCompile() {
    if (libraryId == null) return;
    onBusy(true);
    onError("");
    try {
      const result = await compileKbMind(libraryId);
      const skipped = result.items.find((item) => item.skipped);
      setGraph(await fetchKbMind(libraryId));
      onHint(skipped?.skipped || `整理完了，收下 ${result.items.reduce((sum, item) => sum + item.kept, 0)} 条`);
    } catch (err) {
      onError(err instanceof Error ? err.message : "整理失败");
    } finally {
      onBusy(false);
    }
  }

  async function onAsk() {
    if (libraryId == null || !question.trim()) return;
    onBusy(true);
    onError("");
    try {
      const result = await askKbMind(libraryId, question.trim());
      const hops = result.hops
        .map((hop) => [hop.from, hop.relation, hop.to, hop.quote].filter(Boolean).join(" "))
        .filter(Boolean);
      setAnswer([result.answer, ...hops].filter(Boolean).join("\n"));
      setGraph(await fetchKbMind(libraryId));
    } catch (err) {
      onError(err instanceof Error ? err.message : "没问成");
    } finally {
      onBusy(false);
    }
  }

  const names = new Map((graph?.nodes || []).map((node) => [node.id, node.name]));

  return (
    <section className="flex min-h-0 flex-1 flex-col overflow-auto px-6 py-5">
      <div className="mx-auto flex w-full max-w-[760px] flex-col gap-4">
        <p className="text-[13px] text-[var(--text)]">深度目录单独提问，不走现在的检索。</p>
        <label className="flex items-center gap-2 text-[13px]">
          <input
            type="checkbox"
            checked={!!graph?.multimodal}
            disabled={busy || libraryId == null}
            onChange={(event) => void onToggle(event.target.checked)}
          />
          原生多模态。勾选后，表格和已经识出的图也进入深度目录。不勾就只读清洗后的正文。
        </label>
        <button
          type="button"
          className="w-fit rounded border border-[var(--line)] px-3 py-1 text-[13px]"
          disabled={busy || libraryId == null}
          onClick={() => void onCompile()}
        >
          整理深度目录
        </button>
        <div className="text-[13px] leading-6">
          {(graph?.edges || []).length ? (
            graph?.edges.map((edge) => (
              <p key={edge.id}>
                {names.get(edge.src_id) || "未命名"} — {edge.relation} — {names.get(edge.dst_id) || "未命名"}
                {edge.inferred ? "（推断）" : ""}
              </p>
            ))
          ) : (
            <p className="text-[var(--muted)]">还没有关系。整理之后会出现在这里。</p>
          )}
        </div>
        <textarea
          className="min-h-[88px] rounded border border-[var(--line)] bg-transparent px-3 py-2 text-[13px]"
          placeholder="只问这张图谱，例如：这两份资料是怎么连上的？"
          value={question}
          onChange={(event) => setQuestion(event.target.value)}
        />
        <button
          type="button"
          className="w-fit rounded border border-[var(--line)] px-3 py-1 text-[13px]"
          disabled={busy || !question.trim()}
          onClick={() => void onAsk()}
        >
          深度提问
        </button>
        {answer ? <pre className="whitespace-pre-wrap text-[13px] leading-6">{answer}</pre> : null}
      </div>
    </section>
  );
}
