import { useState, useEffect, useCallback } from "react";
import {
  documents,
  storage,
  explain,
  stage,
  type Doc,
  type Stage,
} from "./api";
const key = storage + ".selected";
export function useReports() {
  const [docs, setDocs] = useState<Doc[]>();
  const [progress, setProgress] = useState<Record<string, Stage>>({});
  const [error, setError] = useState("");
  const [selected, setSelected] = useState("");
  const [version, setVersion] = useState(0);
  const reload = useCallback(() => setVersion((v) => v + 1), []);
  function select(id: string) {
    sessionStorage.setItem(key, id);
    setSelected(id);
  }
  useEffect(() => {
    let active = true,
      timer: ReturnType<typeof setTimeout>;
    async function refresh() {
      try {
        const list = await documents();
        const states = await Promise.all(
          list.map(async (d) =>
            d.status === "ready" ? null : await stage(d.document_id),
          ),
        );
        if (!active) return;
        const updates: Record<string, Stage> = {};
        list.forEach((d, i) => {
          const status = states[i];
          if (status) {
            // A newly ready document needs a fresh summary with issuer and form.
            if (status.stage !== "ready") d.status = status.stage;
            updates[d.document_id] = status;
          }
        });
        setProgress(updates);
        setDocs(list);
        setError("");
        const chosen = sessionStorage.getItem(key);
        if (chosen && !list.some((d) => d.document_id === chosen))
          sessionStorage.removeItem(key);
        setSelected(sessionStorage.getItem(key) || "");
        if (list.some((d) => !["ready", "failed"].includes(d.status)))
          timer = setTimeout(refresh, 900);
      } catch (e) {
        if (active) setError(explain(e));
      }
    }
    void refresh();
    window.addEventListener("storage", reload);
    return () => {
      active = false;
      clearTimeout(timer);
      window.removeEventListener("storage", reload);
    };
  }, [version, reload]);
  const filename = docs?.find((d) => d.document_id === selected)?.filename;
  useEffect(() => {
    if (docs) {
      sessionStorage.setItem(storage + ".filename", filename || "");
      window.dispatchEvent(new Event("reportchange"));
    }
  }, [filename, docs]);
  return {
    docs,
    error,
    reload,
    progress,
    select,
    selected,
    current: docs?.find((d) => d.document_id === selected),
  };
}
