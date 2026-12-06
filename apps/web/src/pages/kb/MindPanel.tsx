/** 深度目录页面：整理图谱，并只沿这张图提问。 */
import { useEffect, useRef, useState } from "react";

import { askKbMind, compileKbMind, fetchKbMind, updateKbMind } from "../../api/client";
import type { KbMindGraph } from "../../api/types";

type Pick = { kind: "node" | "edge"; id: number };

type MindHop = { from?: string; relation?: string; to?: string; quote?: string };

type MindReply = { text: string; hops: MindHop[] };

/** 深度提问的回答：正文和每一跳分开，避免挤成一整段。 */
function MindReplyView({ reply }: { reply: MindReply }) {
  const parts = reply.text
    .split(/\n+/)
    .map((item) => item.trim())
    .filter(Boolean);
  const hops = reply.hops.filter((hop) => hop.from || hop.relation || hop.to || hop.quote);
  if (!parts.length && !hops.length) return null;
  return (
    <div className="rounded-xl border border-[var(--line)] bg-white px-4 py-3 text-[13px] leading-7">
      {parts.map((part, index) => (
        <p key={index} className={index ? "mt-2" : ""}>
          {part}
        </p>
      ))}
      {hops.length ? (
        <div className={parts.length ? "mt-3 border-t border-[var(--line)] pt-3" : ""}>
          <p className="text-[12px] text-[var(--muted)]">怎么连上的</p>
          <ol className="mt-2 flex flex-col gap-2">
            {hops.map((hop, index) => (
              <li key={index} className="rounded bg-[var(--hover)] px-3 py-2 leading-6">
                <p>
                  {hop.from || "?"}
                  <span className="text-[var(--muted)]">{hop.relation ? ` → ${hop.relation} → ` : " → "}</span>
                  {hop.to || "?"}
                </p>
                {hop.quote ? <p className="mt-1 text-[12px] text-[var(--muted)]">原句：{hop.quote}</p> : null}
              </li>
            ))}
          </ol>
        </div>
      ) : null}
    </div>
  );
}

type Spot = {
  id: number;
  name: string;
  also_names?: string;
  x: number;
  y: number;
  vx: number;
  vy: number;
};

/** 推开靠太近的点，并把有关系的点轻轻拉住。拖住的那个点不动。 */
function nudge(spots: Spot[], edges: KbMindGraph["edges"], heldId: number | null, width: number, height: number) {
  const byId = new Map(spots.map((spot) => [spot.id, spot]));
  for (let i = 0; i < spots.length; i += 1) {
    for (let j = i + 1; j < spots.length; j += 1) {
      const left = spots[i];
      const right = spots[j];
      let dx = right.x - left.x;
      let dy = right.y - left.y;
      let dist = Math.hypot(dx, dy);
      if (dist < 1) {
        dx = 1;
        dy = 0;
        dist = 1;
      }
      const force = Math.min(520 / (dist * dist), 3.2);
      const fx = (dx / dist) * force;
      const fy = (dy / dist) * force;
      if (left.id !== heldId) {
        left.vx -= fx;
        left.vy -= fy;
      }
      if (right.id !== heldId) {
        right.vx += fx;
        right.vy += fy;
      }
    }
  }
  for (const edge of edges) {
    const left = byId.get(edge.src_id);
    const right = byId.get(edge.dst_id);
    if (!left || !right || left === right) continue;
    const dx = right.x - left.x;
    const dy = right.y - left.y;
    const dist = Math.hypot(dx, dy) || 1;
    const pull = (dist - 150) * 0.004;
    if (left.id !== heldId) {
      left.vx += (dx / dist) * pull;
      left.vy += (dy / dist) * pull;
    }
    if (right.id !== heldId) {
      right.vx -= (dx / dist) * pull;
      right.vy -= (dy / dist) * pull;
    }
  }
  let moving = heldId != null;
  for (const spot of spots) {
    if (spot.id === heldId) {
      spot.vx = 0;
      spot.vy = 0;
      continue;
    }
    spot.vx += (width / 2 - spot.x) * 0.0015;
    spot.vy += (height / 2 - spot.y) * 0.0015;
    spot.vx *= 0.82;
    spot.vy *= 0.82;
    if (Math.hypot(spot.vx, spot.vy) > 0.08) moving = true;
    spot.x += spot.vx;
    spot.y += spot.vy;
  }
  return moving;
}

function shortName(name: string) {
  const text = name.trim();
  return text.length > 8 ? `${text.slice(0, 7)}…` : text;
}

const COMMUNITY_COLORS = ["#5b6ee1", "#e15b8d", "#3aa76d", "#d4a017", "#c45b3a", "#6a5acd", "#2a9d8f", "#e07a3d"];

/** 按这张图里关系最少和最多的点，拉开一个顺眼的大小。差得越多，最大的点相对越大。 */
function radiusOf(degrees: Map<number, number>) {
  const values = [...degrees.values()];
  const radii = new Map<number, number>();
  if (!values.length) return radii;
  const lo = Math.min(...values);
  const hi = Math.max(...values);
  const base = values.length > 120 ? 3.4 : values.length > 40 ? 4.2 : 5.2;
  const contrast = hi <= lo ? 1 : (1 + hi) / (1 + lo);
  const rMax = base * (1 + Math.log2(contrast) * 0.5);
  const span = Math.log(1 + hi) - Math.log(1 + lo);
  for (const [id, degree] of degrees) {
    const place = span <= 0 ? 0.5 : (Math.log(1 + degree) - Math.log(1 + lo)) / span;
    radii.set(id, base + (rMax - base) * place);
  }
  return radii;
}

/** 每个点连了几条线。 */
function degreeOf(graph: KbMindGraph) {
  const degree = new Map<number, number>();
  for (const node of graph.nodes) degree.set(node.id, 0);
  for (const edge of graph.edges) {
    if (edge.src_id === edge.dst_id) continue;
    degree.set(edge.src_id, (degree.get(edge.src_id) || 0) + 1);
    degree.set(edge.dst_id, (degree.get(edge.dst_id) || 0) + 1);
  }
  return degree;
}

/** 页面上的社区编号来自后端，和提问用的是同一套。 */
function communityOf(graph: KbMindGraph) {
  const colorOf = new Map<number, number>();
  const seen = new Set<number>();
  for (const node of graph.nodes) {
    const mark = node.community ?? -1;
    if (mark < 0) {
      colorOf.set(node.id, -1);
      continue;
    }
    seen.add(mark);
    colorOf.set(node.id, mark % COMMUNITY_COLORS.length);
  }
  return { colorOf, communities: seen.size };
}

/** 图上已有的种类。没有就用原来的字，不另外编分类。 */
function kindLabel(kind: string) {
  if (kind === "entity") return "实体";
  if (kind === "event") return "事件";
  return kind || "未标明";
}

type ConflictRow = { quote: string; file: string; inferred: boolean };
type ConflictNote = { quote: string; file: string; relation: string };
type FactConflict = { key: string; left: string; right: string; same: boolean; relation: string; rows: ConflictRow[]; notes: ConflictNote[] };
type LabelConflict = { key: string; left: string; right: string; relations: string[]; file: string };

/** 去掉空白和句号，用来比较两句是不是同一句。 */
function plainQuote(text: string) {
  return text.replace(/\s/g, "").replace(/[。！？；]/g, "");
}

/** 两句不一样的那一段。别的原句如果带上这段，就标在卡片旁边。 */
function wordingHooks(quotes: string[]) {
  const texts = quotes.map(plainQuote).filter(Boolean);
  const hooks: string[] = [];
  for (let i = 0; i < texts.length; i += 1) {
    for (let j = i + 1; j < texts.length; j += 1) {
      const left = texts[i];
      const right = texts[j];
      let prefix = 0;
      while (prefix < left.length && prefix < right.length && left[prefix] === right[prefix]) prefix += 1;
      let suffix = 0;
      while (
        suffix < left.length - prefix &&
        suffix < right.length - prefix &&
        left[left.length - 1 - suffix] === right[right.length - 1 - suffix]
      ) {
        suffix += 1;
      }
      for (const text of [left, right]) {
        const middle = text.slice(prefix, text.length - suffix);
        if (!middle) continue;
        let hook = middle + text.slice(text.length - suffix);
        if (hook.length < 4) hook = text.slice(Math.max(0, prefix - (4 - hook.length)));
        if (hook.length >= 4) hooks.push(hook);
      }
    }
  }
  return [...new Set(hooks)];
}

/** 同一件事、原句不同，才算要对照的冲突。同一句只是关系名不同，另放。 */
function conflictGroups(graph: KbMindGraph) {
  const names = new Map(graph.nodes.map((node) => [node.id, node.name]));
  const community = new Map(graph.nodes.map((node) => [node.id, node.community ?? -1]));
  const buckets = new Map<string, { leftId: number; rightId: number; edges: KbMindGraph["edges"] }>();
  for (const edge of graph.edges) {
    const leftId = Math.min(edge.src_id, edge.dst_id);
    const rightId = Math.max(edge.src_id, edge.dst_id);
    if (leftId === rightId) continue;
    const key = `${leftId}-${rightId}`;
    const held = buckets.get(key) || { leftId, rightId, edges: [] };
    held.edges.push(edge);
    buckets.set(key, held);
  }
  const facts: FactConflict[] = [];
  const labels: LabelConflict[] = [];
  for (const [key, bucket] of buckets) {
    const left = names.get(bucket.leftId) || "未命名";
    const right = names.get(bucket.rightId) || "未命名";
    const leftMark = community.get(bucket.leftId) ?? -1;
    const rightMark = community.get(bucket.rightId) ?? -1;
    const same = leftMark >= 0 && leftMark === rightMark;
    const byRelation = new Map<string, ConflictRow[]>();
    for (const edge of bucket.edges) {
      const evidence = graph.evidence.find((item) => item.edge_id === edge.id && item.quote);
      const row = {
        quote: evidence?.quote || "",
        file: evidence?.file || "",
        inferred: edge.inferred,
      };
      const list = byRelation.get(edge.relation) || [];
      const seen = plainQuote(row.quote);
      if (list.some((item) => item.quote.replace(/\s/g, "") === seen && item.file === row.file)) continue;
      list.push(row);
      byRelation.set(edge.relation, list);
    }
    for (const [relation, rows] of byRelation) {
      const quotes = new Set(rows.map((row) => plainQuote(row.quote)).filter(Boolean));
      if (quotes.size < 2) continue;
      const shown = new Set(quotes);
      const hooks = wordingHooks(rows.map((row) => row.quote));
      const notes: ConflictNote[] = [];
      for (const edge of bucket.edges) {
        if (edge.relation === relation) continue;
        const evidence = graph.evidence.find((item) => item.edge_id === edge.id && item.quote);
        const quote = evidence?.quote || "";
        const mark = plainQuote(quote);
        if (!mark || shown.has(mark) || !hooks.some((hook) => mark.includes(hook))) continue;
        if (notes.some((item) => plainQuote(item.quote) === mark && item.file === (evidence?.file || ""))) continue;
        notes.push({ quote, file: evidence?.file || "", relation: edge.relation });
      }
      facts.push({ key: `${key}-${relation}`, left, right, same, relation, rows, notes });
    }
    const relations = [...byRelation.keys()];
    const quoteSet = new Set(
      [...byRelation.values()].flat().map((row) => plainQuote(row.quote)).filter(Boolean),
    );
    if (relations.length >= 2 && quoteSet.size === 1) {
      const sample = [...byRelation.values()].flat().find((row) => row.file);
      labels.push({ key, left, right, relations, file: sample?.file || "" });
    }
  }
  facts.sort((left, right) => Number(right.same) - Number(left.same));
  return { facts, labels };
}

/** 同一件事的几种原句，左右摊开，不判断哪句算数。 */
function ConflictCard({ group }: { group: FactConflict }) {
  return (
    <article className="rounded-xl border border-[var(--line)] bg-white p-4">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <p className="text-[15px] font-medium">{group.relation}</p>
          <p className="mt-1 truncate text-[13px] text-[var(--muted)]">
            {group.left} · {group.right}
          </p>
        </div>
        <span className="shrink-0 rounded-full border border-[var(--line)] px-2 py-0.5 text-[12px] text-[var(--muted)]">
          {group.same ? "同一群" : "不在同一群"}
        </span>
      </div>
      <div className={`mt-3 grid gap-3 ${group.rows.length > 1 ? "sm:grid-cols-2" : ""}`}>
        {group.rows.map((row, index) => (
          <div key={`${group.key}-${index}`} className="rounded-lg bg-[#f6f5f2] p-3">
            <p className="text-[12px] text-[var(--muted)]">{row.file || "没有文件名"}</p>
            <p className="mt-2 text-[14px] leading-6">{row.quote || "没有留下原句。"}</p>
          </div>
        ))}
      </div>
      {group.notes.length ? (
        <div className="mt-3 border-t border-[var(--line)] pt-3">
          <p className="text-[12px] text-[var(--muted)]">旁边还有原句提到了上面的不同写法。不判断哪句算数。</p>
          {group.notes.map((note, index) => (
            <p key={`${group.key}-note-${index}`} className="mt-2">
              <span className="text-[12px] text-[var(--muted)]">{note.file || "没有文件名"} · {note.relation}</span>
              <span className="mt-1 block leading-6">{note.quote}</span>
            </p>
          ))}
        </div>
      ) : null}
    </article>
  );
}

/** 会跟着动的关系图。点全部都在，自己散开，有关系的会互相拉住。 */
function MindGraph({
  graph,
  picked,
  onPick,
}: {
  graph: KbMindGraph;
  picked: Pick | null;
  onPick: (value: Pick | null) => void;
}) {
  const width = 980;
  const height = 560;
  const svgRef = useRef<SVGSVGElement | null>(null);
  const spotsRef = useRef<Spot[]>([]);
  const viewRef = useRef({ x: 0, y: 0, k: 1 });
  const dragRef = useRef<{ id: number; moved: boolean } | null>(null);
  const panRef = useRef<{ x: number; y: number; vx: number; vy: number; moved: boolean } | null>(null);
  const [hover, setHover] = useState<number | null>(null);
  const [find, setFind] = useState("");
  const [frame, setFrame] = useState(0);
  const nodeKey = graph.nodes.map((node) => `${node.id}:${node.name}`).join(",");
  const graphRef = useRef(graph);
  graphRef.current = graph;

  useEffect(() => {
    const previous = new Map(spotsRef.current.map((spot) => [spot.id, spot]));
    const nodes = graphRef.current.nodes;
    spotsRef.current = nodes.map((node, index) => {
      const kept = previous.get(node.id);
      if (kept) return { ...kept, name: node.name, also_names: node.also_names };
      const angle = (Math.PI * 2 * index) / Math.max(nodes.length, 1);
      const ring = 80 + (index % 7) * 28;
      return {
        ...node,
        x: width / 2 + Math.cos(angle) * ring,
        y: height / 2 + Math.sin(angle) * ring * 0.72,
        vx: 0,
        vy: 0,
      };
    });
    setFrame((value) => value + 1);
  }, [nodeKey]);

  useEffect(() => {
    let alive = true;
    let timer = 0;
    const loop = () => {
      if (!alive) return;
      const moving = nudge(spotsRef.current, graphRef.current.edges, dragRef.current?.id ?? null, width, height);
      if (moving || dragRef.current || panRef.current) setFrame((value) => value + 1);
      timer = window.requestAnimationFrame(loop);
    };
    timer = window.requestAnimationFrame(loop);
    return () => {
      alive = false;
      window.cancelAnimationFrame(timer);
    };
  }, []);

  useEffect(() => {
    const svg = svgRef.current;
    if (!svg) return;
    const onWheel = (event: WheelEvent) => {
      event.preventDefault();
      const rect = svg.getBoundingClientRect();
      const px = ((event.clientX - rect.left) / rect.width) * width;
      const py = ((event.clientY - rect.top) / rect.height) * height;
      const view = viewRef.current;
      const next = Math.min(2.8, Math.max(0.35, view.k * (event.deltaY > 0 ? 0.9 : 1.1)));
      const worldX = (px - view.x) / view.k;
      const worldY = (py - view.y) / view.k;
      view.k = next;
      view.x = px - worldX * next;
      view.y = py - worldY * next;
      setFrame((value) => value + 1);
    };
    svg.addEventListener("wheel", onWheel, { passive: false });
    return () => svg.removeEventListener("wheel", onWheel);
  }, []);

  function toWorld(event: React.PointerEvent) {
    const svg = svgRef.current;
    const view = viewRef.current;
    if (!svg) return { x: 0, y: 0 };
    const rect = svg.getBoundingClientRect();
    const px = ((event.clientX - rect.left) / rect.width) * width;
    const py = ((event.clientY - rect.top) / rect.height) * height;
    return { x: (px - view.x) / view.k, y: (py - view.y) / view.k };
  }

  function onPointerMove(event: React.PointerEvent) {
    const dragging = dragRef.current;
    if (dragging) {
      const spot = spotsRef.current.find((item) => item.id === dragging.id);
      if (!spot) return;
      const point = toWorld(event);
      if (Math.hypot(point.x - spot.x, point.y - spot.y) > 3) dragging.moved = true;
      spot.x = point.x;
      spot.y = point.y;
      setFrame((value) => value + 1);
      return;
    }
    const pan = panRef.current;
    const svg = svgRef.current;
    if (!pan || !svg) return;
    if (Math.hypot(event.clientX - pan.x, event.clientY - pan.y) > 3) pan.moved = true;
    const rect = svg.getBoundingClientRect();
    viewRef.current.x = pan.vx + ((event.clientX - pan.x) / rect.width) * width;
    viewRef.current.y = pan.vy + ((event.clientY - pan.y) / rect.height) * height;
    setFrame((value) => value + 1);
  }

  function onPointerUp() {
    const dragging = dragRef.current;
    if (dragging && !dragging.moved) onPick({ kind: "node", id: dragging.id });
    const pan = panRef.current;
    if (!dragging && pan && !pan.moved) onPick(null);
    dragRef.current = null;
    panRef.current = null;
  }

  const spots = spotsRef.current;
  const at = new Map(spots.map((node) => [node.id, node]));
  const view = viewRef.current;
  const query = find.trim();
  const matched = new Set(
    query
      ? spots
          .filter((node) => node.name.includes(query) || (node.also_names || "").includes(query))
          .map((node) => node.id)
      : [],
  );
  const focusId = picked?.kind === "node" ? picked.id : hover;
  const linked = new Set<number>();
  const named = new Set<number>();
  if (focusId != null) {
    named.add(focusId);
    for (const edge of graph.edges) {
      if (edge.src_id === focusId || edge.dst_id === focusId) {
        linked.add(edge.id);
        named.add(edge.src_id);
        named.add(edge.dst_id);
      }
    }
  }
  if (picked?.kind === "edge") {
    const edge = graph.edges.find((item) => item.id === picked.id);
    if (edge) {
      linked.add(edge.id);
      named.add(edge.src_id);
      named.add(edge.dst_id);
    }
  }
  const note = query
    ? matched.size
      ? `对上 ${matched.size} 个，其余的点还在`
      : "没有对上的名字，点都还在"
    : "";
  const radii = radiusOf(degreeOf(graph));
  const communities = communityOf(graph);
  void frame;

  return (
    <div className="relative h-full w-full">
    <input
      value={find}
      onChange={(event) => setFind(event.target.value)}
      placeholder="找一个名字"
      className="absolute left-3 top-3 z-10 h-7 w-36 rounded border border-[var(--line)] bg-white px-2 text-[12px]"
    />
    {note ? (
      <p className="pointer-events-none absolute left-3 top-11 z-10 text-[11px] text-[var(--muted)]">{note}</p>
    ) : null}
    <p className="pointer-events-none absolute bottom-2 right-3 z-10 text-[11px] text-[var(--muted)]">
      点 {graph.nodes.length} · 关系 {graph.edges.length} · 社区 {communities.communities}
    </p>
    <svg
      ref={svgRef}
      viewBox={`0 0 ${width} ${height}`}
      className="h-full w-full touch-none"
      onPointerMove={onPointerMove}
      onPointerUp={onPointerUp}
    >
      <rect
        width={width}
        height={height}
        fill="transparent"
        onPointerDown={(event) => {
          svgRef.current?.setPointerCapture(event.pointerId);
          panRef.current = { x: event.clientX, y: event.clientY, vx: viewRef.current.x, vy: viewRef.current.y, moved: false };
        }}
      />
      <g transform={`translate(${view.x} ${view.y}) scale(${view.k})`}>
        {graph.edges.map((edge) => {
          const src = at.get(edge.src_id);
          const dst = at.get(edge.dst_id);
          if (!src || !dst) return null;
          const active = picked?.kind === "edge" && picked.id === edge.id;
          const near = linked.has(edge.id);
          const dx = dst.x - src.x;
          const dy = dst.y - src.y;
          const len = Math.hypot(dx, dy) || 1;
          const bend = ((edge.id % 5) - 2) * 14;
          const midX = (src.x + dst.x) / 2 + (-dy / len) * bend;
          const midY = (src.y + dst.y) / 2 + (dx / len) * bend;
          const path = `M ${src.x} ${src.y} Q ${midX} ${midY} ${dst.x} ${dst.y}`;
          return (
            <g key={edge.id}>
              <path
                d={path}
                fill="none"
                stroke="transparent"
                strokeWidth="14"
                className="cursor-pointer"
                onClick={(event) => {
                  event.stopPropagation();
                  onPick({ kind: "edge", id: edge.id });
                }}
              />
              <path
                d={path}
                fill="none"
                stroke={active || near ? "#5d6d82" : "#d5dbe3"}
                strokeWidth={active ? 1.8 : 1}
                strokeOpacity={focusId != null && !near && !active ? 0.2 : 0.95}
                pointerEvents="none"
              />
            </g>
          );
        })}
        {spots.map((node) => {
          const active = picked?.kind === "node" && picked.id === node.id;
          const hot = hover === node.id || active;
          const hit = matched.has(node.id);
          const quiet = (query && !hit) || (named.size > 0 && !named.has(node.id) && !hit);
          const radius = radii.get(node.id) || 4;
          const paint = communities.colorOf.get(node.id) ?? -1;
          const color = paint < 0 ? "#b7c0cc" : COMMUNITY_COLORS[paint];
          const labelX = node.x + radius + 4;
          return (
            <g
              key={node.id}
              className="cursor-grab"
              onPointerDown={(event) => {
                event.stopPropagation();
                svgRef.current?.setPointerCapture(event.pointerId);
                dragRef.current = { id: node.id, moved: false };
                const point = toWorld(event);
                node.x = point.x;
                node.y = point.y;
              }}
              onMouseEnter={() => setHover(node.id)}
              onMouseLeave={() => setHover((current) => (current === node.id ? null : current))}
            >
              <circle cx={node.x} cy={node.y} r={Math.max(14, radius + 8)} fill="transparent" />
              <circle
                cx={node.x}
                cy={node.y}
                r={active ? radius + 1.4 : radius}
                fill={hot || hit ? "#1f2a44" : color}
                fillOpacity={quiet ? 0.28 : 1}
                stroke={active ? "#1f2a44" : "none"}
                strokeWidth={active ? 1.4 : 0}
              />
              <text x={labelX} y={node.y - 8} fontSize="12" fill={hot || hit ? "#1f2a44" : "#66788a"}>
                {hot || hit ? node.name.trim().slice(0, 18) : shortName(node.name)}
              </text>
            </g>
          );
        })}
      </g>
    </svg>
    </div>
  );
}

type SourceRow = { file: string; document_id: number; relation: string; quote: string };

/** 原句和图上的字有一段相同，就当成对应的图。 */
function pictureMatches(quote: string, text: string) {
  const left = quote.replace(/\s/g, "");
  const right = text.replace(/\s/g, "");
  if (left.length < 4 || right.length < 4) return false;
  for (let index = 0; index <= left.length - 4; index += 2) {
    if (right.includes(left.slice(index, index + 4))) return true;
  }
  return false;
}

/** 这份资料里，和原句对得上的图。对不上就先给有字的前几张。 */
function picturesFor(rows: SourceRow[], images: NonNullable<KbMindGraph["images"]>) {
  const docIds = new Set(rows.map((row) => row.document_id));
  const own = images.filter((img) => docIds.has(img.document_id));
  const quote = rows.map((row) => row.quote).join("\n");
  const matched = own.filter((img) => pictureMatches(quote, `${img.alt}\n${img.text}`));
  return (matched.length ? matched : own.filter((img) => img.alt || img.text)).slice(0, 6);
}

/** 把点到的点或线，按文件整理出原句。 */
function sourceRows(graph: KbMindGraph, picked: Pick): { title: string; also: string; rows: SourceRow[] } {
  const names = new Map(graph.nodes.map((node) => [node.id, node.name]));
  if (picked.kind === "edge") {
    const edge = graph.edges.find((item) => item.id === picked.id);
    const title = edge
      ? `${names.get(edge.src_id) || "未命名"} — ${edge.relation}${edge.inferred ? "（推断）" : ""} — ${names.get(edge.dst_id) || "未命名"}`
      : "这条关系";
    const rows = graph.evidence
      .filter((item) => item.edge_id === picked.id && item.quote)
      .map((item) => ({
        file: item.file || "未标明文件",
        document_id: item.document_id,
        relation: edge?.relation || "",
        quote: item.quote,
      }));
    return { title, also: "", rows };
  }
  const node = graph.nodes.find((item) => item.id === picked.id);
  const rows: SourceRow[] = [];
  for (const item of graph.evidence) {
    if (item.node_id === picked.id && item.quote) {
      rows.push({ file: item.file || "未标明文件", document_id: item.document_id, relation: "这个点", quote: item.quote });
    }
  }
  for (const edge of graph.edges) {
    if (edge.src_id !== picked.id && edge.dst_id !== picked.id) continue;
    const otherId = edge.src_id === picked.id ? edge.dst_id : edge.src_id;
    const relation = `${edge.relation}${edge.inferred ? "（推断）" : ""} → ${names.get(otherId) || "未命名"}`;
    for (const item of graph.evidence) {
      if (item.edge_id === edge.id && item.quote) {
        rows.push({ file: item.file || "未标明文件", document_id: item.document_id, relation, quote: item.quote });
      }
    }
  }
  return { title: node?.name || "这个点", also: node?.also_names || "", rows };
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
  const [reply, setReply] = useState<MindReply | null>(null);
  const [picked, setPicked] = useState<Pick | null>(null);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [sheet, setSheet] = useState<"graph" | "entity" | "conflict">("graph");
  const [openKind, setOpenKind] = useState("");
  const [entityQuery, setEntityQuery] = useState("");

  useEffect(() => {
    setReply(null);
  }, [libraryId]);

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
      const saved = await updateKbMind(libraryId, { multimodal });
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

  async function onLimit(key: "hops" | "starts" | "node_cap" | "name_len", value: number, low: number, high: number) {
    if (libraryId == null || !Number.isFinite(value)) return;
    const next = Math.min(high, Math.max(low, Math.round(value)));
    setGraph((prev) => (prev ? { ...prev, [key]: next } : prev));
    try {
      const saved = await updateKbMind(libraryId, { [key]: next });
      setGraph((prev) => (prev ? { ...prev, [key]: saved[key] } : prev));
    } catch (err) {
      onError(err instanceof Error ? err.message : "没保存上");
    }
  }

  async function onAsk() {
    if (libraryId == null || !question.trim()) return;
    onBusy(true);
    onError("");
    try {
      const result = await askKbMind(libraryId, question.trim(), graph?.hops || 3);
      setReply({ text: result.answer || "", hops: result.hops || [] });
      setGraph(await fetchKbMind(libraryId));
    } catch (err) {
      onError(err instanceof Error ? err.message : "没问成");
    } finally {
      onBusy(false);
    }
  }

  const pickedInfo = graph && picked ? sourceRows(graph, picked) : null;
  const files = new Map<string, SourceRow[]>();
  for (const row of pickedInfo?.rows || []) {
    const list = files.get(row.file) || [];
    list.push(row);
    files.set(row.file, list);
  }
  const clashView = graph ? conflictGroups(graph) : { facts: [], labels: [] };
  const kindGroups = new Map<string, KbMindGraph["nodes"]>();
  for (const node of graph?.nodes || []) {
    const key = node.kind || "";
    const list = kindGroups.get(key) || [];
    list.push(node);
    kindGroups.set(key, list);
  }
  const entityText = entityQuery.trim();

  return (
    <section className="flex min-h-0 flex-1 flex-col overflow-auto px-6 py-5">
      <div className="mx-auto flex w-full max-w-none flex-col gap-4">
        <div className="flex flex-wrap items-center gap-2">
          <p className="mr-2 text-[13px] text-[var(--text)]">深度目录单独提问，不走现在的检索。</p>
          {(["graph", "entity", "conflict"] as const).map((item) => (
            <button
              key={item}
              type="button"
              className={`rounded border px-3 py-1 text-[13px] ${sheet === item ? "border-[var(--text)]" : "border-[var(--line)] text-[var(--muted)]"}`}
              onClick={() => setSheet(item)}
            >
              {item === "graph" ? "关系图" : item === "entity" ? "实体说明" : "冲突检测"}
            </button>
          ))}
          <button
            type="button"
            className="rounded border border-[var(--line)] px-3 py-1 text-[13px]"
            disabled={busy || libraryId == null}
            onClick={() => setSettingsOpen(true)}
          >
            范围设置
          </button>
        </div>
        {settingsOpen ? (
          <div
            className="fixed inset-0 z-50 flex items-center justify-center bg-black/30 px-4"
            onClick={() => setSettingsOpen(false)}
          >
            <div
              className="w-full max-w-[460px] rounded-xl bg-white p-4 text-[13px]"
              onClick={(event) => event.stopPropagation()}
            >
              <p className="font-medium">提问范围</p>
              <div className="mt-3 grid gap-3 sm:grid-cols-2">
          <label className="flex flex-col gap-1" title="从问句对上的点出发，顺着关系再走几步。数字越大，看得越远。">
            <span className="flex items-center gap-2">
              沿关系再走
              <input
                type="number"
                min={1}
                max={8}
                className="h-7 w-14 rounded border border-[var(--line)] bg-transparent px-2"
                value={graph?.hops ?? 3}
                disabled={busy || libraryId == null}
                onChange={(event) => void onLimit("hops", Number(event.target.value), 1, 8)}
              />
              步
            </span>
            <span className="text-[12px] text-[var(--muted)]">从对上的点出发，顺着线再走几步。</span>
          </label>
          <label className="flex flex-col gap-1" title="问句对上好几个名字时，最多从几个名字开始找。">
            <span className="flex items-center gap-2">
              出发点最多
              <input
                type="number"
                min={1}
                max={30}
                className="h-7 w-14 rounded border border-[var(--line)] bg-transparent px-2"
                value={graph?.starts ?? 8}
                disabled={busy || libraryId == null}
                onChange={(event) => void onLimit("starts", Number(event.target.value), 1, 30)}
              />
              个
            </span>
            <span className="text-[12px] text-[var(--muted)]">问句对上好几个名字时，最多从几个开始找。</span>
          </label>
          <label className="flex flex-col gap-1" title="顺着线走出去的点，到这个数就停，避免一次看太多。">
            <span className="flex items-center gap-2">
              最多再看
              <input
                type="number"
                min={1}
                max={200}
                className="h-7 w-16 rounded border border-[var(--line)] bg-transparent px-2"
                value={graph?.node_cap ?? 40}
                disabled={busy || libraryId == null}
                onChange={(event) => void onLimit("node_cap", Number(event.target.value), 1, 200)}
              />
              个点
            </span>
            <span className="text-[12px] text-[var(--muted)]">走出去的点到这个数就停。</span>
          </label>
          <label className="flex flex-col gap-1" title="少于此字数的名字，不拿来和问句对。">
            <span className="flex items-center gap-2">
              名字至少
              <input
                type="number"
                min={1}
                max={6}
                className="h-7 w-14 rounded border border-[var(--line)] bg-transparent px-2"
                value={graph?.name_len ?? 2}
                disabled={busy || libraryId == null}
                onChange={(event) => void onLimit("name_len", Number(event.target.value), 1, 6)}
              />
              个字
            </span>
            <span className="text-[12px] text-[var(--muted)]">少于此字数的名字，不拿来和问句对。</span>
          </label>
              </div>
              <p className="mt-3 text-[12px] text-[var(--muted)]">原文按整句带上，不再从一句中间按字数砍掉。</p>
              <button
                type="button"
                className="mt-4 rounded border border-[var(--line)] px-3 py-1"
                onClick={() => setSettingsOpen(false)}
              >
                关闭
              </button>
            </div>
          </div>
        ) : null}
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
        <p className="text-[12px] text-[var(--muted)]">
          新加或改过的资料，点一次即可。没变的段落会跳过，不用从头重做。删掉的资料会自动从这张图拿掉。
        </p>
        {!graph?.nodes.length ? (
          <p className="text-[13px] text-[var(--muted)]">还没有关系。整理之后会出现在这里。</p>
        ) : sheet === "graph" ? (
          <div className="flex h-[520px] min-h-0 gap-3">
            <div className="relative min-h-0 min-w-0 flex-1 overflow-hidden rounded-xl border border-[var(--line)] bg-white">
              <MindGraph graph={graph} picked={picked} onPick={setPicked} />
              <p className="pointer-events-none absolute bottom-2 left-3 text-[11px] text-[var(--muted)]">
                点会自己散开，名字写在旁边。拖点可以拉开，滚轮放大。
              </p>
            </div>
            <aside className="flex h-full min-h-0 w-[300px] shrink-0 flex-col overflow-hidden rounded-xl border border-[var(--line)] bg-white text-[13px]">
              <div className="min-h-0 flex-1 overflow-auto p-3 leading-6">
                {pickedInfo ? (
                  <>
                    <p className="font-medium">{pickedInfo.title}</p>
                    {pickedInfo.also ? (
                      <p className="text-[var(--muted)]">
                        同一个：
                        {pickedInfo.also
                          .split("\n")
                          .filter(Boolean)
                          .join("、")}
                      </p>
                    ) : null}
                    {files.size ? (
                      [...files.entries()].map(([file, rows]) => (
                        <div key={file} className="mt-3 border-t border-[var(--line)] pt-2">
                          <p className="text-[var(--text)]">{file}</p>
                          {rows.map((row, index) => (
                            <p key={`${file}-${index}`} className="mt-1 text-[var(--muted)]">
                              {row.relation ? `${row.relation}：` : ""}
                              {row.quote}
                            </p>
                          ))}
                          {picturesFor(rows, graph?.images || []).map((img) => (
                            <img
                              key={img.id}
                              src={img.url}
                              alt={img.alt || "图"}
                              title={img.alt || img.text || "图"}
                              className="mt-2 max-h-28 rounded border border-[var(--line)]"
                            />
                          ))}
                        </div>
                      ))
                    ) : (
                      <p className="mt-2 text-[var(--muted)]">这里没有留下原句。</p>
                    )}
                  </>
                ) : (
                  <p className="text-[var(--muted)]">点一个点或一条线，这里会列出是哪份资料、原句是什么。</p>
                )}
              </div>
            </aside>
          </div>
        ) : sheet === "entity" ? (
          <div className="flex h-[520px] min-h-0 overflow-hidden rounded-xl border border-[var(--line)] bg-white">
            <div className="flex w-[240px] shrink-0 flex-col border-r border-[var(--line)] p-3">
              <input
                value={entityQuery}
                onChange={(event) => setEntityQuery(event.target.value)}
                placeholder="找一个名字"
                className="h-7 rounded border border-[var(--line)] bg-transparent px-2 text-[12px]"
              />
              <div className="mt-2 min-h-0 flex-1 overflow-auto text-[13px]">
                {[...kindGroups.entries()].map(([kind, nodes]) => {
                  const shown = nodes.filter(
                    (node) => !entityText || node.name.includes(entityText) || (node.also_names || "").includes(entityText),
                  );
                  if (entityText && !shown.length) return null;
                  const opened = openKind === kind || !!entityText;
                  return (
                    <div key={kind || "plain"} className="mt-2">
                      <button
                        type="button"
                        className="text-left"
                        onClick={() => setOpenKind(openKind === kind ? "" : kind)}
                      >
                        {kindLabel(kind)} · 共 {nodes.length}
                      </button>
                      {opened
                        ? shown.map((node) => (
                            <button
                              key={node.id}
                              type="button"
                              className={`mt-1 block w-full truncate text-left text-[12px] ${picked?.kind === "node" && picked.id === node.id ? "text-[var(--text)]" : "text-[var(--muted)]"}`}
                              onClick={() => setPicked({ kind: "node", id: node.id })}
                            >
                              {node.name}
                            </button>
                          ))
                        : null}
                    </div>
                  );
                })}
              </div>
            </div>
            <div className="min-w-0 flex-1 overflow-auto p-4 text-[13px] leading-6">
              {pickedInfo ? (
                <>
                  <p className="text-[15px] font-medium">{pickedInfo.title}</p>
                  {pickedInfo.also ? <p className="text-[var(--muted)]">同一个：{pickedInfo.also.split("\n").filter(Boolean).join("、")}</p> : null}
                  {files.size ? (
                    [...files.entries()].map(([file, rows]) => (
                      <div key={file} className="mt-3 border-t border-[var(--line)] pt-2">
                        <p>{file}</p>
                        {rows.map((row, index) => (
                          <p key={`${file}-${index}`} className="mt-1 text-[var(--muted)]">
                            {row.relation ? `${row.relation}：` : ""}
                            {row.quote}
                          </p>
                        ))}
                      </div>
                    ))
                  ) : (
                    <p className="mt-2 text-[var(--muted)]">这里没有留下原句。</p>
                  )}
                </>
              ) : (
                <p className="text-[var(--muted)]">先点开一个种类，再点一个名字。这里只按图上已有的种类分，不另外编类。</p>
              )}
            </div>
          </div>
        ) : (
          <div className="max-h-[520px] space-y-3 overflow-auto text-[13px] leading-6">
            <p className="text-[var(--muted)]">同一件事，不同资料写得不一样。原句摊开，不判断哪句算数。</p>
            {clashView.facts.length ? (
              clashView.facts.map((group) => <ConflictCard key={group.key} group={group} />)
            ) : (
              <p>现在没有两份资料对不上的原句。</p>
            )}
            {clashView.labels.length ? (
              <div className="text-[12px] text-[var(--muted)]">
                <p>下面不是两份资料对不上，只是同一句原话写成了两个关系名。</p>
                {clashView.labels.map((group) => (
                  <p key={group.key} className="mt-1">
                    {group.left} · {group.right}：{group.relations.map((name) => `「${name}」`).join("、")}
                    {group.file ? ` · ${group.file}` : ""}
                  </p>
                ))}
              </div>
            ) : null}
          </div>
        )}
        <div className="flex items-end gap-2">
          <textarea
            className="min-h-[72px] flex-1 rounded border border-[var(--line)] bg-transparent px-3 py-2 text-[13px]"
            placeholder="只问这张图谱，例如：这两份资料是怎么连上的？"
            value={question}
            onChange={(event) => setQuestion(event.target.value)}
          />
          <button
            type="button"
            className="shrink-0 rounded border border-[var(--line)] px-3 py-2 text-[13px]"
            disabled={busy || !question.trim()}
            onClick={() => void onAsk()}
          >
            深度提问
          </button>
        </div>
        {reply ? (
          <div className="max-h-80 overflow-auto">
            <MindReplyView reply={reply} />
          </div>
        ) : null}
      </div>
    </section>
  );
}
