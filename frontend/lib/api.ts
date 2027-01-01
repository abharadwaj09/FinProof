import { accountMode, bearer } from "./account";
import {
  invalidateBackend,
  isQualifyingOutageStatus,
  parseFallbackUrl,
  ready,
} from "./readiness";
import type { components } from "./schema";
type Schemas = components["schemas"];
export type Doc = Schemas["Summary"];
export type Answer = Schemas["Response"];
export type CalculationStep = Schemas["app__calculate__Step"];
export type Citation = Schemas["Citation"];
export type Stage = Schemas["Status"];
export const mock = process.env.NEXT_PUBLIC_MOCK === "1";
const base = (
  process.env.NEXT_PUBLIC_API_URL || "http://127.0.0.1:8000"
).replace(/\/$/, "");
const fallbackBase = parseFallbackUrl(
  process.env.NEXT_PUBLIC_FALLBACK_API_URL,
  base,
);
// Keep session and history keys pinned to the configured primary origin.
export const storage = mock ? "fp.recorded" : "fp." + base;
function session() {
  const key = storage + ".session";
  let value = localStorage.getItem(key);
  if (!value) {
    value = crypto.randomUUID();
    localStorage.setItem(key, value);
  }
  return value;
}
const messages: Record<string, string> = {
  duplicate: "This PDF is already in your library. Select it below.",
  scanned:
    "Scanned PDFs aren’t supported yet. Choose a PDF with selectable text.",
  password_protected: "Remove the password from this PDF and try again.",
  corrupted: "This PDF could not be opened. Export it again and retry.",
  not_pdf: "Select a PDF document.",
  empty: "The document is empty. Choose another PDF.",
};
export function explain(e: unknown) {
  return e instanceof Error ? e.message : "Request failed. Try again.";
}
function isSafeGet(options: RequestInit) {
  const method = (options.method || "GET").toUpperCase();
  return method === "GET" || method === "HEAD";
}
function isAbortError(err: unknown) {
  return (
    (err instanceof DOMException && err.name === "AbortError") ||
    (err instanceof Error && err.name === "AbortError")
  );
}
async function request(path: string, options: RequestInit = {}) {
  const signal = options.signal ?? undefined;
  const canRetryGet = isSafeGet(options) && Boolean(fallbackBase);
  let target = await ready(base, fallbackBase, signal);
  const headers = new Headers(options.headers);
  if (accountMode) headers.set("Authorization", await bearer());
  else headers.set("X-Session-Id", session());

  const send = (endpoint: string) =>
    fetch(endpoint + path, {
      ...options,
      headers,
      cache: "no-store",
      redirect: "error",
    });

  let response: Response;
  try {
    response = await send(target);
  } catch (err) {
    if (isAbortError(err)) throw err;
    invalidateBackend(target);
    if (canRetryGet) {
      target = await ready(base, fallbackBase, signal, target);
      try {
        response = await send(target);
      } catch (retryErr) {
        if (isAbortError(retryErr)) throw retryErr;
        invalidateBackend(target);
        throw Error(
          "Cannot reach FinProof. Check the API connection and retry.",
        );
      }
    } else {
      throw Error("Cannot reach FinProof. Check the API connection and retry.");
    }
  }

  if (isQualifyingOutageStatus(response.status)) {
    invalidateBackend(target);
    if (canRetryGet && !signal?.aborted) {
      target = await ready(base, fallbackBase, signal, target);
      response = await send(target).catch((retryErr) => {
        if (isAbortError(retryErr)) throw retryErr;
        invalidateBackend(target);
        throw Error(
          "Cannot reach FinProof. Check the API connection and retry.",
        );
      });
    }
  }

  if (!response.ok) {
    const problem = (await response
      .json()
      .catch(() => ({}))) as Schemas["Problem"];
    if (path.endsWith("/pdf") && [401, 403, 404].includes(response.status))
      throw Error(
        "PDF unavailable in this session. Reopen the report from your library.",
      );
    throw Error(
      messages[problem.code] ||
        problem.message ||
        "Request failed. Please retry.",
    );
  }
  return response;
}
const demoKey = storage + ".demo";
async function sampleMetadata(): Promise<
  Pick<Doc, "company" | "filename" | "form" | "page_count">
> {
  const response = await fetch("/sample.json");
  if (!response.ok) throw Error("Apple’s 10-K is unavailable. Try uploading a report.");
  return response.json();
}
async function recordedSample(): Promise<Doc> {
  return {
    ...(await sampleMetadata()),
    is_sample: true,
    has_facts: true,
    document_id: "sample",
    status: "ready",
  };
}
export async function documents(): Promise<Doc[]> {
  if (mock)
    return sessionStorage.getItem(demoKey) ? [await recordedSample()] : [];
  const [list, shared]: [Doc[], Doc | null] = await Promise.all([
    request("/documents").then((r) => r.json()),
    sessionStorage.getItem(demoKey)
      ? request("/documents/demo").then((r) => r.json())
      : null,
  ]);
  if (shared && !shared.form) {
    const sample = await sampleMetadata();
    if (shared.filename === sample.filename) shared.form = sample.form;
  }
  return shared ? [...list, shared] : list;
}
export async function stage(id: string): Promise<Stage> {
  return (
    await request("/documents/" + encodeURIComponent(id) + "/status")
  ).json();
}
export function sharedDemo(id: string) {
  return !mock && sessionStorage.getItem(demoKey) === id;
}
export async function remove(id: string) {
  if (mock || sharedDemo(id)) sessionStorage.removeItem(demoKey);
  else
    await request("/documents/" + encodeURIComponent(id), { method: "DELETE" });
  sessionStorage.removeItem(storage + ".history." + id);
}
export async function upload(file?: File): Promise<Doc> {
  if (mock) {
    if (file) throw Error("File uploads require a live connection.");
    const demo = await recordedSample();
    sessionStorage.setItem(demoKey, demo.document_id);
    return demo;
  }
  const form = new FormData();
  if (file) form.append("file", file);
  else {
    const seeded: Doc | null = await (await request("/documents/demo")).json();
    if (seeded) {
      sessionStorage.setItem(demoKey, seeded.document_id);
      return seeded;
    }
    const demo = await sampleMetadata();
    const res = await fetch("/" + demo.filename);
    if (!res.ok) throw Error("Apple’s 10-K is unavailable. Try uploading a report.");
    form.append("file", await res.blob(), demo.filename);
  }
  return (await request("/documents", { method: "POST", body: form })).json();
}
export async function pdf(id: string) {
  const res = mock
    ? await fetch("/" + (await sampleMetadata()).filename)
    : await request("/documents/" + encodeURIComponent(id) + "/pdf");
  if (!res.ok) throw Error("Could not load the PDF. Try again.");
  return res.arrayBuffer();
}
export async function ask(
  document_id: string | string[],
  question: string,
): Promise<Answer> {
  const ids = Array.isArray(document_id) ? document_id : [document_id];
  if (mock) {
    if (ids.length > 1) {
      throw Error("Offline answers cover one report at a time.");
    }
    const { default: answers } =
      await import("../../docs/apple_questions.json");
    const { default: more } = await import("../../docs/apple_followups.json");
    const norm = (s: string) => s.trim().toLowerCase().replace(/\?$/, "");
    const row = [...answers, ...more].find(
      (r) => norm(r.request.question) === norm(question),
    );
    if (!row)
      throw Error(
        "No offline answer is available. Choose a suggested question.",
      );
    return row.response as Answer;
  }
  const body: Schemas["Question"] =
    ids.length > 1
      ? { document_ids: ids, question }
      : { document_id: ids[0], question };
  return (
    await request("/ask", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    })
  ).json();
}

export type Cell = Schemas["Cell"];
export type LineItem = Schemas["Line"];
export type Calculation = Schemas["Answer"];
export type NarrativeClaim = Schemas["NarrativeClaim"];
export type DisclosureRef = Schemas["DisclosureRef"];
export type Filing = {
  data: Schemas["Statements"];
  results: Calculation[];
  pending?: boolean;
};
export async function filingFacts(
  id: string,
  signal: AbortSignal,
): Promise<Filing["data"]> {
  if (mock)
    return (
      (await import("../../docs/apple_statements.json")).default as unknown as Filing
    ).data;
  return (
    await request("/documents/" + encodeURIComponent(id) + "/facts", { signal })
  ).json();
}
export async function statements(
  id: string,
  signal: AbortSignal,
  onFacts: (data: Filing["data"]) => void,
): Promise<Filing> {
  if (mock)
    return (await import("../../docs/apple_statements.json"))
      .default as unknown as Filing;
  const data = await filingFacts(id, signal);
  onFacts(data);
  const programs = data.statements.flatMap((s) =>
    s.sections.flatMap((section) =>
      section.rows.flatMap((row) =>
        row.change_program ? [row.change_program] : [],
      ),
    ),
  );
  programs.push(...Object.values(data.margins));
  const results: Calculation[] = [];
  while (programs.length) {
    const body: Schemas["Batch"] = {
      document_id: id,
      programs: programs.splice(0, 100),
    };
    const response = await request("/calculate/batch", {
      signal,
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    results.push(...(await response.json()));
  }
  return { data, results };
}
export type BenchmarkRun = Schemas["SummaryRun"];
export async function benchmark(run = false): Promise<BenchmarkRun[]> {
  if (mock) throw Error("Running a benchmark requires a live connection.");
  const response = run
    ? await request("/benchmark/run", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: "{}",
      })
    : await request("/benchmark/results");
  return response.json();
}

export async function disclosures(
  id: string,
  signal: AbortSignal,
  note?: string,
): Promise<DisclosureRef[]> {
  if (mock) return [];
  const q = note ? "?note=" + encodeURIComponent(note) : "";
  const response = await request(
    "/documents/" + encodeURIComponent(id) + "/disclosures" + q,
    { signal },
  );
  return response.json();
}

export async function footnotes(
  id: string,
  signal: AbortSignal,
): Promise<Schemas["Footnote"][]> {
  if (mock) return [];
  const response = await request("/facts/" + encodeURIComponent(id), {
    signal,
  });
  const detail: Schemas["Detail"] = await response.json();
  return detail.footnotes ?? [];
}

export type Findings = Schemas["Findings"];
export async function research(body: Schemas["Research"]): Promise<Findings> {
  if (mock) throw Error("Research requires a live filing.");
  return (
    await request("/research", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    })
  ).json();
}

export async function savedAnswers(id: string): Promise<Schemas["Previous"][]> {
  return (
    await request("/documents/" + encodeURIComponent(id) + "/history")
  ).json();
}
