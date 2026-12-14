// Interactive view of the destination's knowledge graph (Phase 3).
//
// - Node colour + shape = node family (3 families, colours checked for colour-blind safety):
//     places (blue circles), people & periods (orange squares), features (aqua diamonds).
// - Place size = how well it fits the user (Personalized PageRank score from the backend).
// - Dark ring = in the trip; dashed ring = suggested next; ★ = one of the user's interests.
// - Dashed line = a fact only the LLM stated, without a verified quote (less certain).
// - Hover: details. Click: details panel + the node's neighbours are added to the view.
// - The highlighted path is why a place is recommended.
import React, { useEffect, useMemo, useRef, useState } from "react";
import ForceGraph2D from "react-force-graph-2d";
import { forceCollide, forceX, forceY } from "d3-force";
import "./KnowledgeGraph.css";

const API = "http://localhost:5000";

// Colours: the first 3 slots of the reference palette, validated for all pairs
// (colour-blind and normal vision). Text always uses the text inks, never these.
const FAMILIES = {
  place: { label: "Places", color: "#257de0", shape: "circle" },
  people: { label: "People & periods", color: "#f47230", shape: "square" },
  feature: { label: "Features (style, category, heritage, religion, activities, themes)", color: "#00b894", shape: "diamond" },
};
const TEXT_PRIMARY = "#191919";
const TEXT_SECONDARY = "#666666";
const SURFACE = "#ffffff";

const TYPE_LABELS = {
  Attraction: "Attraction", Location: "Area", Person: "Person", Era: "Period",
  ArchitecturalStyle: "Architectural style", Category: "Kind of place",
  HeritageDesignation: "Heritage status", Religion: "Religion", Activity: "Activity",
  Theme: "Theme", Cuisine: "Cuisine", Event: "Event", VisitTime: "Best time to visit", City: "City",
};

function familyOf(type) {
  if (type === "Attraction" || type === "Location") return "place";
  if (type === "Person" || type === "Era") return "people";
  return "feature";
}

function isUncertain(edge) {
  return edge.sources && edge.sources.length === 1 && edge.sources[0] === "gemini";
}

// Readable names for where a fact comes from
const SOURCE_LABELS = {
  google: "Google Maps",
  wikidata: "Wikidata",
  wikidata_unreferenced: "Wikidata (no reference)",
  gemini_evidence: "AI (quote checked)",
  gemini: "AI (unchecked)",
};

function sourceText(sources) {
  return (sources || []).map((s) => SOURCE_LABELS[s] || s).join(" + ");
}

function percent(x) {
  return x == null ? "?" : `${Math.round(x * 100)}%`;
}

function drawShape(ctx, shape, x, y, r) {
  ctx.beginPath();
  if (shape === "square") {
    ctx.rect(x - r * 0.9, y - r * 0.9, r * 1.8, r * 1.8);
  } else if (shape === "diamond") {
    ctx.moveTo(x, y - r * 1.15);
    ctx.lineTo(x + r * 1.15, y);
    ctx.lineTo(x, y + r * 1.15);
    ctx.lineTo(x - r * 1.15, y);
    ctx.closePath();
  } else {
    ctx.arc(x, y, r, 0, 2 * Math.PI);
  }
}

const KnowledgeGraph = ({ city, places, selectedIds, interests, suggestedIds, onTogglePlace }) => {
  const [graph, setGraph] = useState(null);      // {nodes, edges} from the backend
  const [error, setError] = useState(null);
  const [hideUncertain, setHideUncertain] = useState(false);
  const [showAll, setShowAll] = useState(false);
  const [expanded, setExpanded] = useState(() => new Set());
  const [focusId, setFocusId] = useState(null);
  const [hover, setHover] = useState(null);      // {kind: "node"|"link", item}
  const [mouse, setMouse] = useState({ x: 0, y: 0 });
  const [width, setWidth] = useState(800);
  const wrapRef = useRef(null);
  const fgRef = useRef(null);
  const nodeCache = useRef(new Map());           // keeps node positions between renders
  const userMoved = useRef(false);               // stop auto-fitting once the user zooms/drags

  // ---------------------------------------------------------------- data
  useEffect(() => {
    let cancelled = false;
    setGraph(null);
    setError(null);
    fetch(`${API}/api/kg/${encodeURIComponent(city)}`)
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error(`HTTP ${r.status}`))))
      .then((data) => { if (!cancelled) setGraph(data); })
      .catch((e) => { if (!cancelled) setError(e.message); });
    return () => { cancelled = true; };
  }, [city]);

  useEffect(() => {
    const el = wrapRef.current;
    if (!el) return undefined;
    const ro = new ResizeObserver(([entry]) => setWidth(Math.max(320, entry.contentRect.width)));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  const selected = useMemo(() => new Set(selectedIds), [selectedIds]);
  const suggested = useMemo(() => new Set(suggestedIds), [suggestedIds]);

  // graph node id -> place (matched by Google place_id)
  const placeByNode = useMemo(() => {
    const byNode = new Map();
    if (graph) {
      const byGoogle = new Map(places.map((p) => [p.place_id, p]));
      graph.nodes.forEach((n) => {
        const p = n.google_place_id && byGoogle.get(n.google_place_id);
        if (p) byNode.set(n.id, p);
      });
    }
    return byNode;
  }, [graph, places]);

  const interestIds = useMemo(
    () => new Set((interests || []).filter((s) => s.method !== "picked").map((s) => s.node)),
    [interests]
  );

  // Size of a place = its score relative to the best place not yet in the trip
  const maxScore = useMemo(() => {
    let m = 0;
    places.forEach((p) => {
      if (!selected.has(p.place_id) && p.kg && p.kg.score != null) m = Math.max(m, p.kg.score);
    });
    return m || 1;
  }, [places, selected]);

  // The "why" path of the focused (or hovered) place
  const highlight = useMemo(() => {
    const nodes = new Set();
    const edges = new Set();
    const id = (hover && hover.kind === "node" && hover.item.id) || focusId;
    const place = id && placeByNode.get(id);
    const path = place && place.kg && place.kg.explanation ? place.kg.explanation.path : [];
    if (id) nodes.add(id);
    path.forEach((f) => {
      nodes.add(f.from_id);
      nodes.add(f.to_id);
      edges.add(`${f.from_id}|${f.to_id}`);
    });
    return { nodes, edges, active: nodes.size > 0 };
  }, [hover, focusId, placeByNode]);

  // Which nodes and edges to draw
  const graphData = useMemo(() => {
    if (!graph) return { nodes: [], links: [] };
    const cityIds = new Set(graph.nodes.filter((n) => n.type === "City").map((n) => n.id));
    const usable = graph.edges.filter(
      (e) => !cityIds.has(e.source) && !cityIds.has(e.target) && !(hideUncertain && isUncertain(e))
    );
    let visible;
    if (showAll) {
      visible = new Set(graph.nodes.filter((n) => !cityIds.has(n.id)).map((n) => n.id));
    } else {
      visible = new Set([...placeByNode.keys(), ...interestIds]);
      // the facts behind the top recommendations and the user's picks
      places
        .filter((p) => selected.has(p.place_id) || (p.kg && p.kg.rank <= 6))
        .forEach((p) => (p.kg && p.kg.explanation ? p.kg.explanation.path : []).forEach((f) => {
          visible.add(f.from_id);
          visible.add(f.to_id);
        }));
      // neighbours of the nodes the user clicked
      usable.forEach((e) => {
        if (expanded.has(e.source)) visible.add(e.target);
        if (expanded.has(e.target)) visible.add(e.source);
      });
    }
    const nodes = graph.nodes
      .filter((n) => visible.has(n.id))
      .map((n) => {
        const cached = nodeCache.current.get(n.id) || { ...n };
        nodeCache.current.set(n.id, cached);
        return cached;
      });
    const links = usable
      .filter((e) => visible.has(e.source) && visible.has(e.target))
      .map((e) => ({ ...e, key: `${e.source}|${e.target}` }));
    return { nodes, links };
  }, [graph, showAll, hideUncertain, expanded, placeByNode, interestIds, places, selected]);

  useEffect(() => {
    const fg = fgRef.current;
    if (!fg) return;
    fg.d3Force("charge").strength(-260);
    fg.d3Force("link").distance(70);
    // keep room around each node for its label, so names don't overlap
    fg.d3Force("collide", forceCollide((n) => (n.type === "Attraction" ? 34 : 22)));
    // a gentle pull to the centre keeps separate clusters close, so the fitted view
    // can zoom in further (labels have a fixed screen size and need the room)
    fg.d3Force("x", forceX(0).strength(0.07));
    fg.d3Force("y", forceY(0).strength(0.07));
    fg.d3ReheatSimulation();   // the new forces only apply to a running simulation
  }, [graph]);

  // ------------------------------------------------------------- drawing
  const radiusOf = (node) => {
    const place = placeByNode.get(node.id);
    if (!place) return 4.5;
    if (selected.has(place.place_id)) return 12;
    const s = place.kg && place.kg.score != null ? place.kg.score / maxScore : 0;
    return 5 + 9 * Math.sqrt(Math.max(0, Math.min(1, s)));
  };

  const paintNode = (node, ctx, scale) => {
    const fam = FAMILIES[familyOf(node.type)];
    const r = radiusOf(node);
    const place = placeByNode.get(node.id);
    const inTrip = place && selected.has(place.place_id);
    const isSuggested = place && !inTrip && suggested.has(place.place_id);
    const dim = highlight.active && !highlight.nodes.has(node.id);
    ctx.globalAlpha = dim ? 0.22 : 1;

    // 2px surface ring keeps overlapping marks apart
    ctx.fillStyle = SURFACE;
    drawShape(ctx, fam.shape, node.x, node.y, r + 2 / scale);
    ctx.fill();
    ctx.fillStyle = fam.color;
    drawShape(ctx, fam.shape, node.x, node.y, r);
    ctx.fill();

    if (inTrip || isSuggested) {
      ctx.strokeStyle = TEXT_PRIMARY;
      ctx.lineWidth = (inTrip ? 2.5 : 1.5) / scale;
      ctx.setLineDash(isSuggested ? [3 / scale, 2 / scale] : []);
      drawShape(ctx, fam.shape, node.x, node.y, r + 3.5 / scale);
      ctx.stroke();
      ctx.setLineDash([]);
    }

    const isInterest = interestIds.has(node.id);
    const showLabel = place || isInterest || scale >= 1.6 || highlight.nodes.has(node.id)
      || node.id === focusId;
    if (showLabel) {
      const label = `${isInterest ? "★ " : ""}${inTrip ? "✓ " : ""}${node.name}`;
      const size = (place || isInterest ? 12 : 10.5) / scale;
      ctx.font = `${place || isInterest ? 600 : 400} ${size}px sans-serif`;
      ctx.textAlign = "center";
      ctx.textBaseline = "top";
      const y = node.y + r + 3 / scale;
      ctx.lineWidth = 3 / scale;
      ctx.strokeStyle = SURFACE;              // halo so labels stay readable over lines
      ctx.strokeText(label, node.x, y);
      ctx.fillStyle = place || isInterest ? TEXT_PRIMARY : TEXT_SECONDARY;
      ctx.fillText(label, node.x, y);
    }
    ctx.globalAlpha = 1;
  };

  // Hit area bigger than the mark (at least 12 graph units across)
  const paintPointerArea = (node, color, ctx) => {
    ctx.fillStyle = color;
    ctx.beginPath();
    ctx.arc(node.x, node.y, Math.max(radiusOf(node) + 5, 12), 0, 2 * Math.PI);
    ctx.fill();
  };

  const linkKey = (l) => `${l.source.id || l.source}|${l.target.id || l.target}`;
  const linkHighlighted = (l) => highlight.edges.has(linkKey(l));

  // ------------------------------------------------------------ details
  const nodeById = useMemo(() => new Map((graph ? graph.nodes : []).map((n) => [n.id, n])), [graph]);
  const focusNode = focusId ? nodeById.get(focusId) : null;
  const focusPlace = focusId ? placeByNode.get(focusId) : null;
  const focusFacts = useMemo(() => {
    if (!graph || !focusId) return [];
    return graph.edges
      .filter((e) => (e.source === focusId || e.target === focusId)
        && nodeById.get(e.source).type !== "City" && nodeById.get(e.target).type !== "City")
      .sort((a, b) => (b.confidence || 0) - (a.confidence || 0));
  }, [graph, focusId, nodeById]);

  const focusOn = (id) => {
    setFocusId(id);
    setExpanded((prev) => new Set(prev).add(id));
  };

  if (error) {
    return <p className="kg-message">The knowledge graph for {city} isn't available yet ({error}).</p>;
  }
  if (!graph) {
    return <p className="kg-message">Loading the knowledge graph…</p>;
  }

  const tooltip = hover && (
    <div className="kg-tooltip" style={{ left: mouse.x + 14, top: mouse.y + 14 }} role="status">
      {hover.kind === "node" ? (
        <>
          <strong>{hover.item.name}</strong>
          <span className="kg-muted">{TYPE_LABELS[hover.item.type] || hover.item.type}</span>
          {placeByNode.get(hover.item.id) && placeByNode.get(hover.item.id).kg && (
            <span>
              Rank {placeByNode.get(hover.item.id).kg.rank}
              {selected.has(placeByNode.get(hover.item.id).place_id) ? " · in your trip" : ""}
            </span>
          )}
        </>
      ) : (
        <>
          <strong>{percent(hover.item.confidence)} confident</strong>
          <span>
            {(hover.item.source.name || hover.item.source)} <i>{hover.item.label}</i>{" "}
            {(hover.item.target.name || hover.item.target)}
          </span>
          <span className="kg-muted">from {sourceText(hover.item.sources)}</span>
        </>
      )}
    </div>
  );

  return (
    <div className="kg">
      <div className="kg-toolbar">
        <label>
          <input type="checkbox" checked={hideUncertain} onChange={(e) => setHideUncertain(e.target.checked)} />
          Hide uncertain facts
        </label>
        <label>
          <input type="checkbox" checked={showAll} onChange={(e) => setShowAll(e.target.checked)} />
          Show the whole graph
        </label>
        <button type="button" className="kg-button-link"
          onClick={() => {
            setExpanded(new Set());
            setFocusId(null);
            userMoved.current = false;
            if (fgRef.current) fgRef.current.zoomToFit(400, 50);
          }}>
          Reset view
        </button>
        <span className="kg-muted">{graphData.nodes.length} of {graph.nodes.length - 1} nodes shown · click a node to see its connections</span>
      </div>

      <div className="kg-legend" aria-label="Legend">
        {Object.values(FAMILIES).map((f) => (
          <span key={f.label} className="kg-legend-item">
            <svg width="14" height="14" aria-hidden="true">
              {f.shape === "circle" && <circle cx="7" cy="7" r="6" fill={f.color} />}
              {f.shape === "square" && <rect x="1.5" y="1.5" width="11" height="11" fill={f.color} />}
              {f.shape === "diamond" && <polygon points="7,0 14,7 7,14 0,7" fill={f.color} />}
            </svg>
            {f.label}
          </span>
        ))}
        <span className="kg-legend-item"><span className="kg-ring kg-ring-solid" />In your trip</span>
        <span className="kg-legend-item"><span className="kg-ring kg-ring-dashed" />Suggested next</span>
        <span className="kg-legend-item">★ Your interest</span>
        <span className="kg-legend-item"><span className="kg-line kg-line-dashed" />Uncertain fact (AI, no source quote)</span>
        <span className="kg-legend-item kg-muted">Bigger place = better fit</span>
      </div>

      <div className="kg-body">
        <div className="kg-canvas" ref={wrapRef}
          onWheel={() => { userMoved.current = true; }}
          onMouseDown={() => { userMoved.current = true; }}
          onMouseMove={(e) => {
            const box = wrapRef.current.getBoundingClientRect();
            setMouse({ x: e.clientX - box.left, y: e.clientY - box.top });
          }}>
          <ForceGraph2D
            ref={fgRef}
            graphData={graphData}
            width={width}
            height={560}
            backgroundColor={SURFACE}
            nodeId="id"
            nodeLabel={() => ""}
            linkLabel={() => ""}
            nodeCanvasObject={paintNode}
            nodePointerAreaPaint={paintPointerArea}
            linkColor={(l) => (linkHighlighted(l) ? TEXT_PRIMARY : "rgba(102,102,102,0.35)")}
            linkWidth={(l) => (linkHighlighted(l) ? 2.5 : 0.5 + 1.5 * (l.confidence || 0.5))}
            linkLineDash={(l) => (isUncertain(l) ? [4, 3] : null)}
            linkDirectionalArrowLength={3.5}
            linkDirectionalArrowRelPos={0.85}
            linkDirectionalArrowColor={(l) => (linkHighlighted(l) ? TEXT_PRIMARY : "rgba(102,102,102,0.6)")}
            onNodeHover={(n) => setHover(n ? { kind: "node", item: n } : null)}
            onLinkHover={(l) => setHover(l ? { kind: "link", item: l } : null)}
            onNodeClick={(n) => focusOn(n.id)}
            onBackgroundClick={() => setFocusId(null)}
            cooldownTicks={120}
            onEngineStop={() => {
              // fit everything in view after each layout, until the user takes over
              if (!userMoved.current && fgRef.current) fgRef.current.zoomToFit(400, 50);
            }}
          />
          {tooltip}
        </div>

        <aside className="kg-panel" aria-live="polite">
          {!focusNode ? (
            <div className="kg-muted">
              <p><b>How to read this</b></p>
              <p>Each dot is something the app knows about {city}: places, the people and periods
                behind them, and their features. Lines are facts, with arrows pointing from a place to what it relates to.</p>
              <p>Hover over a place to see <b>why</b> it is recommended; click anything to see all its facts.</p>
              <p>Prefer a list? Switch back to <b>Cards</b>.</p>
            </div>
          ) : (
            <div>
              <p className="kg-type">{TYPE_LABELS[focusNode.type] || focusNode.type}</p>
              <h3 className="kg-title">{focusNode.name}</h3>
              {focusNode.description && <p className="kg-muted">{focusNode.description}</p>}
              {focusPlace && (
                <>
                  {focusPlace.rating != null && <p>Rated {focusPlace.rating}/5 on Google</p>}
                  {focusPlace.kg && focusPlace.kg.explanation && (
                    <p className="kg-why">Why: {focusPlace.kg.explanation.text}</p>
                  )}
                  <button type="button" className="kg-button"
                    onClick={() => onTogglePlace(focusPlace.place_id)}>
                    {selected.has(focusPlace.place_id) ? "Remove from trip" : "Add to trip"}
                  </button>
                </>
              )}
              {focusNode.qid && (
                <p>
                  <a href={`https://www.wikidata.org/wiki/${encodeURIComponent(focusNode.qid)}`}
                    target="_blank" rel="noopener noreferrer">Wikidata entry</a>
                </p>
              )}
              <p className="kg-subtitle">Facts ({focusFacts.length})</p>
              <ul className="kg-facts">
                {focusFacts.map((e) => {
                  // "Red Fort was commissioned or founded by Shah Jahan": the other node is a link
                  const name = (id) => (id === focusId
                    ? <b>{focusNode.name}</b>
                    : <button type="button" className="kg-button-link" onClick={() => focusOn(id)}>
                        {nodeById.get(id).name}
                      </button>);
                  return (
                    <li key={`${e.source}|${e.relation}|${e.target}`} className={isUncertain(e) ? "kg-uncertain" : ""}>
                      {name(e.source)} <i>{e.label}</i> {name(e.target)}
                      <span className="kg-muted"> · {percent(e.confidence)} · {sourceText(e.sources)}</span>
                      {e.evidence && e.evidence.length > 0 && (
                        <span className="kg-evidence">“{e.evidence[0]}”</span>
                      )}
                    </li>
                  );
                })}
              </ul>
            </div>
          )}
        </aside>
      </div>
    </div>
  );
};

export default KnowledgeGraph;
