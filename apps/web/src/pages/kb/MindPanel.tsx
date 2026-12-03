/** 深度目录页面：整理图谱，并只沿这张图提问。 */
import { useEffect, useState } from "react";

import { askKbMind, compileKbMind, fetchKbMind, updateKbMind } from "../../api/client";
import type { KbMindGraph } from "../../api/types";

type Pick = { kind: "node" | "edge"; id: number };

/** 把点和边画成一张可点击的图。 */
function MindGraph({
  graph,
  picked,
  onPick,
}: {
  graph: KbMindGraph;
  picked: Pick | null;
  onPick: (value: Pick) => void;
}) {
  const width = 640;
  const height = 360;
  const cx = width / 2;
  const cy = height / 2;
  const radius = Math.min(cx, cy) - 64;
  const count = Math.max(graph.nodes.length, 1);
  const spots = graph.nodes.map((node, index) => {
    const angle = (Math.PI * 2 * index) / count - Math.PI / 2;
    return {
      ...node,
      x: graph.nodes.length === 1 ? cx : cx + radius * Math.cos(angle),
      y: graph.nodes.length === 1 ? cy : cy + radius * Math.sin(angle),
    };
  });
  const at = new Map(spots.map((node) => [node.id, node]));

  return (
    <svg viewBox={`0 0 ${width} ${height}`} className="h-[360px] w-full">
      {graph.edges.map((edge) => {
        const src = at.get(edge.src_id);
        const dst = at.get(edge.dst_id);
        if (!src || !dst) return null;
        const active = picked?.kind === "edge" && picked.id === edge.id;
        const midX = (src.x + dst.x) / 2;
        const midY = (src.y + dst.y) / 2;
        return (
          <g key={edge.id} className="cursor-pointer" onClick={() => onPick({ kind: "edge", id: edge.id })}>
            <line
              x1={src.x}
              y1={src.y}
              x2={dst.x}
              y2={dst.y}
              stroke={active ? "var(--text)" : "var(--line)"}
              strokeWidth={active ? 2.5 : 1.2}
            />
            <text x={midX} y={midY} textAnchor="middle" fontSize="11" fill="var(--muted)">
              {edge.relation}
              {edge.inferred ? "（推断）" : ""}
            </text>
          </g>
        );
      })}
      {spots.map((node) => {
        const active = picked?.kind === "node" && picked.id === node.id;
        return (
          <g key={node.id} className="cursor-pointer" onClick={() => onPick({ kind: "node", id: node.id })}>
            <circle cx={node.x} cy={node.y} r={active ? 18 : 14} fill="transparent" stroke="var(--text)" />
            <text x={node.x} y={node.y + 28} textAnchor="middle" fontSize="12" fill="var(--text)">
              {node.name}
            </text>
          </g>
        );
      })}
    </svg>
  );
}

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
  const [picked, setPicked] = useState<Pick | null>(null);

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
          原生多模态。勾选后，重新读 PDF 版面，表格、已经识出的图和音视频转写也进入深度目录。不勾就只读清洗后的正文。
        </label>
        <button
          type="button"
          className="w-fit rounded border border-[var(--line)] px-3 py-1 text-[13px]"
          disabled={busy || libraryId == null}
          onClick={() => void onCompile()}
        >
          整理深度目录
        </button>
        {graph?.nodes.length ? (
          <MindGraph graph={graph} picked={picked} onPick={setPicked} />
        ) : (
          <p className="text-[13px] text-[var(--muted)]">还没有关系。整理之后会出现在这里。</p>
        )}
        {picked && graph ? (
          <div className="text-[13px] leading-6">
            {picked.kind === "node" && graph.nodes.find((node) => node.id === picked.id)?.also_names ? (
              <p className="text-[var(--muted)]">
                同一个：
                {graph.nodes
                  .find((node) => node.id === picked.id)
                  ?.also_names?.split("\n")
                  .filter(Boolean)
                  .join("、")}
              </p>
            ) : null}
            {graph.evidence.filter((item) =>
              picked.kind === "node" ? item.node_id === picked.id : item.edge_id === picked.id,
            ).length ? (
              graph.evidence
                .filter((item) => (picked.kind === "node" ? item.node_id === picked.id : item.edge_id === picked.id))
                .map((item) => (
                  <p key={item.id}>
                    {item.file ? `${item.file}：` : ""}
                    {item.quote}
                  </p>
                ))
            ) : (
              <p className="text-[var(--muted)]">这里没有留下原句。</p>
            )}
          </div>
        ) : null}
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
