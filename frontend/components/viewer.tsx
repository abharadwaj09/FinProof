"use client";
import { useState, useEffect, useRef } from "react";
import { FpIcon } from "./fp-icon";
import type { PDFDocumentProxy, PDFDocumentLoadingTask } from "pdfjs-dist";
import {
  filingFacts,
  type Filing,
  pdf,
  explain,
  type Citation,
} from "@/lib/api";
import { rectangle } from "@/lib/rectangle";

// Serve the matching ESM build and worker together. Rebundling PDF.js
// with the development runtime breaks its internal module exports.
function loadLibrary(): Promise<typeof import("pdfjs-dist")> {
  const src = "/pdf.min.mjs";
  return import(/* webpackIgnore: true */ /* turbopackIgnore: true */ src);
}

function Excerpt({ id, citation }: { id: string; citation: Citation }) {
  const [data, setData] = useState<Filing["data"]>();
  useEffect(() => {
    const controller = new AbortController();
    if (matchMedia("(max-width:800px)").matches)
      filingFacts(id, controller.signal)
        .then((v) => {
          if (!controller.signal.aborted) setData(v);
        })
        .catch(() => {});
    return () => controller.abort();
  }, [id]);
  if (!data) return null;
  const lines = data.statements.flatMap((s) =>
    s.sections.flatMap((g) => g.rows),
  );
  const idx = lines.findIndex((r) =>
    r.cells.some((c) => c.fact_id === citation.fact_id),
  );
  if (idx < 0) return null;
  const current = lines[idx];
  const selected = current.cells.find((c) => c.fact_id === citation.fact_id)!;
  const nearby = lines.filter((r) =>
    r.cells.some((c) => c.pdf_page_index === citation.pdf_page_index),
  );
  const start = Math.max(
    0,
    Math.min(nearby.indexOf(current) - 1, nearby.length - 3),
  );
  const years = [
    selected.period,
    ...data.periods.filter((y) => y !== selected.period),
  ].slice(0, 2);
  return (
    <section className="mobileExcerpt">
      <h3>
        {current.label}
        <strong>{selected.raw_text}</strong>
      </h3>
      <p>Statement excerpt · As reported</p>
      <table>
        <thead>
          <tr>
            <th>Line item</th>
            {years.map((y) => (
              <th key={y}>{y}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {nearby.slice(start, start + 3).map((r) => (
            <tr
              key={r.cells[0].fact_id}
              className={r === current ? "highlighted" : ""}
            >
              <th>{r.label}</th>
              {years.map((y) => (
                <td key={y}>
                  {r.cells.find((c) => c.period === y)?.raw_text ?? "—"}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}
export default function Viewer({
  id,
  citation,
  jump,
}: {
  id: string;
  citation?: Citation;
  jump?: { page: number };
}) {
  const [doc, setDoc] = useState<PDFDocumentProxy>();
  const [error, setError] = useState("");
  const [attempt, retry] = useState(0);
  const [zoom, setZoom] = useState(0);
  const [width, measure] = useState(0);
  const [nav, setNav] = useState<{
    citation?: Citation;
    jump?: typeof jump;
    page: number;
  }>();
  const page =
    nav && nav.citation === citation && nav.jump === jump
      ? nav.page
      : (jump?.page ?? (citation?.pdf_page_index ?? 0) + 1);
  const [wide, setWide] = useState(false);
  const [rendered, setRendered] = useState<{
    doc: PDFDocumentProxy;
    page: number;
    zoom: number;
    citation?: Citation;
  }>();
  const paper = useRef<HTMLDivElement>(null);
  const scroll = useRef<HTMLDivElement>(null);
  const focusPoint = useRef<{ x: number; y: number } | null>(null);
  const lastHeight = useRef(0);
  useEffect(() => {
    const el = scroll.current;
    if (!el) return;
    const observer = new ResizeObserver(([entry]) => {
      if (!zoom) measure(Math.floor(entry.contentRect.width));
      const h = entry.contentRect.height;
      if (lastHeight.current <= 10 && h > 10 && focusPoint.current) {
        const { x, y } = focusPoint.current;
        el.scrollTo(x - el.clientWidth / 2 + 16, y - el.clientHeight / 2 + 16);
      }
      lastHeight.current = h;
    });
    observer.observe(el);
    return () => observer.disconnect();
  }, [zoom]);
  useEffect(() => {
    let closed = false,
      task: PDFDocumentLoadingTask | undefined;
    async function load() {
      const [lib, data] = await Promise.all([loadLibrary(), pdf(id)]);
      if (closed) return;
      lib.GlobalWorkerOptions.workerSrc = "/pdf.worker.min.mjs";
      task = lib.getDocument({ data, isEvalSupported: false });
      const document = await task.promise;
      if (!closed) setDoc(document);
    }
    load().catch((e) => {
      if (!closed) setError(explain(e));
    });
    return () => {
      closed = true;
      void task?.destroy();
    };
  }, [id, attempt]);
  useEffect(() => {
    if (!doc || !paper.current || (!zoom && !width)) return;
    let cancelled = false,
      stop = () => {};
    async function draw(document: PDFDocumentProxy) {
      const [p, { TextLayer }] = await Promise.all([
        document.getPage(page),
        loadLibrary(),
      ]);
      if (cancelled) return;
      const viewport = p.getViewport({
        scale: zoom
          ? zoom / 100
          : Math.max(1, width - 2) / p.getViewport({ scale: 1 }).width,
      });
      const canvas = window.document.createElement("canvas");
      const layer = window.document.createElement("div");
      layer.className = "textLayer";
      const ratio = window.devicePixelRatio || 1;
      canvas.width = Math.ceil(viewport.width * ratio);
      canvas.height = Math.ceil(viewport.height * ratio);
      const text = new TextLayer({
        textContentSource: p.streamTextContent(),
        container: layer,
        viewport,
      });
      const render = p.render({
        canvas,
        viewport,
        transform: [ratio, 0, 0, ratio, 0, 0],
      });
      stop = () => {
        render.cancel();
        text.cancel();
      };
      await Promise.all([render.promise, text.render()]);
      const host = paper.current,
        frame = scroll.current;
      if (cancelled || !host || !frame) return;
      host.style.width = viewport.width + "px";
      host.style.height = viewport.height + "px";
      host.style.setProperty(
        "--total-scale-factor",
        String(viewport.scale * viewport.userUnit),
      );
      host.replaceChildren(canvas, layer);
      let x = 0,
        y = 0;
      if (citation && citation.pdf_page_index === page - 1) {
        const box = rectangle(citation.bbox, viewport);
        const mark = window.document.createElement("div");
        mark.className = "highlight";
        mark.dataset.testid = "highlight";
        for (const [key, value] of Object.entries(box))
          mark.style.setProperty(key, value + "px");
        host.append(mark);
        x = box.left + box.width / 2;
        y = box.top + box.height / 2;
        focusPoint.current = { x, y };
      } else {
        focusPoint.current = null;
      }
      lastHeight.current = frame.clientHeight;
      frame.scrollTo(
        x - frame.clientWidth / 2 + 16,
        y - frame.clientHeight / 2 + 16,
      );
      setRendered({ doc: document, page, zoom, citation });
    }
    draw(doc).catch((e) => {
      if (!cancelled) setError(explain(e));
    });
    return () => {
      cancelled = true;
      stop();
    };
  }, [doc, page, zoom, citation, width]);
  const ready =
    rendered &&
    rendered.doc === doc &&
    rendered.zoom === zoom &&
    rendered.page === page &&
    rendered.citation === citation;
  return (
    <div
      className={"viewer" + (wide ? " fullscreen" : "")}
      onKeyDown={(e) => {
        if (e.key === "Escape" && wide) {
          e.stopPropagation();
          e.preventDefault();
          setWide(false);
        }
      }}
    >
      <div className="tools">
        <button
          aria-label="Previous page"
          disabled={page <= 1}
          onClick={() => setNav({ citation, jump, page: page - 1 })}
        >
          <FpIcon name="previous" size={16} />
        </button>
        <span data-testid="page">
          Page {page} of {doc?.numPages ?? "…"}
        </span>
        <button
          aria-label="Next page"
          disabled={!doc || page >= doc.numPages}
          onClick={() => setNav({ citation, jump, page: page + 1 })}
        >
          <FpIcon name="next" size={16} />
        </button>
        <select
          aria-label="Zoom"
          value={zoom}
          onChange={(e) => setZoom(Number(e.target.value))}
        >
          <option value={0}>Fit width</option>
          {[50, 75, 100, 125, 150, 200, 250].map((z) => (
            <option key={z} value={z}>
              {z}%
            </option>
          ))}
        </select>
        <button
          disabled={!!error && !wide}
          aria-label={wide ? "Exit fullscreen" : "Fullscreen"}
          onClick={() => setWide(!wide)}
        >
          <FpIcon name={wide ? "fullscreen-exit" : "fullscreen"} size={16} />
        </button>
      </div>
      {ready &&
        !wide &&
        !error &&
        citation &&
        citation.pdf_page_index === page - 1 &&
        citation.source_kind !== "footnote" && (
          <Excerpt id={id} citation={citation} />
        )}
      <div
        ref={scroll}
        className="pdfScroll"
        tabIndex={0}
        aria-label="Report page"
      >
        {error ? (
          <p role="alert" className="pdfFailure">
            <strong>PDF preview unavailable</strong>
            {error}{" "}
            <button
              onClick={() => {
                setError("");
                setDoc(undefined);
                retry((a) => a + 1);
              }}
            >
              Reload page
            </button>
          </p>
        ) : (
          !ready && <p role="status">Loading page…</p>
        )}
        <div
          data-zoom={rendered?.zoom}
          ref={paper}
          className="paper"
          style={{ visibility: error || !ready ? "hidden" : "visible" }}
        />
      </div>
    </div>
  );
}
