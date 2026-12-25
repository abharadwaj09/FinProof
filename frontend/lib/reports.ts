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
  const [compareIds, setCompareIds] = useState<string[]>([]);
  const compareKey = storage + ".compare";
  const [version, setVersion] = useState(0);
  const reload = useCallback(() => setVersion((v) => v + 1), []);
  function select(id: string) {
    sessionStorage.setItem(key, id);
    setSelected(id);
  }
  function saveCompare(ids: string[]) {
    const clean = Array.from(new Set(ids.filter(Boolean))).slice(0, 5);
    sessionStorage.setItem(compareKey, JSON.stringify(clean));
    setCompareIds(clean);
  }
  function toggleCompare(id: string) {
    if (compareIds.includes(id)) {
      saveCompare(compareIds.filter((item) => item !== id));
    } else if (compareIds.length < 5) {
      saveCompare([...compareIds, id]);
    }
  }
  function clearCompare() {
    sessionStorage.removeItem(compareKey);
    setCompareIds([]);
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
        try {
          const rawCompare = JSON.parse(
            sessionStorage.getItem(compareKey) || "[]",
          );
          if (Array.isArray(rawCompare)) {
            const validCompare = rawCompare.filter(
              (id): id is string =>
                typeof id === "string" &&
                list.some((d) => d.document_id === id && d.status === "ready"),
            );
            setCompareIds(validCompare);
          }
        } catch {
          sessionStorage.removeItem(compareKey);
          setCompareIds([]);
        }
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
  }, [version, reload, compareKey]);
  const filename = docs?.find((d) => d.document_id === selected)?.filename;
  useEffect(() => {
    if (docs) {
      sessionStorage.setItem(storage + ".filename", filename || "");
      window.dispatchEvent(new Event("reportchange"));
    }
  }, [filename, docs]);
  const compareDocs = (docs ?? []).filter(
    (d) => d.status === "ready" && compareIds.includes(d.document_id),
  );
  return {
    docs,
    error,
    reload,
    progress,
    select,
    selected,
    current: docs?.find((d) => d.document_id === selected),
    compareIds,
    compareDocs,
    toggleCompare,
    clearCompare,
  };
}
