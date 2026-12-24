"use client";
import { useState, useEffect, useRef } from "react";
import { ChevronLeft, ChevronRight, Maximize2, Minimize2 } from "lucide-react";
import type { PDFDocumentProxy, PDFDocumentLoadingTask } from "pdfjs-dist";
import { pdf, explain, type Citation } from "@/lib/api";
import { rectangle } from "@/lib/rectangle";

// Serve the matching ESM build and worker together. Rebundling PDF.js
// with the development runtime breaks its internal module exports.
function loadLibrary(): Promise<typeof import("pdfjs-dist")> {
  const src = "/pdf.min.mjs";
  return import(/* webpackIgnore: true */ /* turbopackIgnore: true */ src);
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
  const [zoom, setZoom] = useState(100);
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
    if (!doc || !paper.current) return;
    let cancelled = false,
      stop = () => {};
    async function draw(document: PDFDocumentProxy) {
      const [p, { TextLayer }] = await Promise.all([
        document.getPage(page),
        loadLibrary(),
      ]);
      if (cancelled) return;
      const viewport = p.getViewport({ scale: zoom / 100 });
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
      }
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
  }, [doc, page, zoom, citation]);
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
          <ChevronLeft size={16} />
        </button>
        <span data-testid="page">
          Page {page} of {doc?.numPages ?? "…"}
        </span>
        <button
          aria-label="Next page"
          disabled={!doc || page >= doc.numPages}
          onClick={() => setNav({ citation, jump, page: page + 1 })}
        >
          <ChevronRight size={16} />
        </button>
        <select
          aria-label="Zoom"
          value={zoom}
          onChange={(e) => setZoom(Number(e.target.value))}
        >
          {[50, 75, 100, 125, 150, 200, 250].map((z) => (
            <option key={z} value={z}>
              {z}%
            </option>
          ))}
        </select>
        <button
          aria-label={wide ? "Exit fullscreen" : "Fullscreen"}
          onClick={() => setWide(!wide)}
        >
          {wide ? <Minimize2 size={16} /> : <Maximize2 size={16} />}
        </button>
      </div>
      <div
        ref={scroll}
        className="pdfScroll"
        tabIndex={0}
        aria-label="Report page"
      >
        {error ? (
          <p role="alert">
            {error}{" "}
            <button
              onClick={() => {
                setError("");
                setDoc(undefined);
                retry((a) => a + 1);
              }}
            >
              Retry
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
