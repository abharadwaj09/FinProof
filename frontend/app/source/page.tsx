"use client";
import { ReportPicker, ReportSwitcher } from "@/components/report-picker";
import Viewer from "@/components/viewer";
import { useReports } from "@/lib/reports";

export default function SourcePage() {
  const reports = useReports();
  const { current } = reports;
  if (!current)
    return (
      <div className="analyst">
        <ReportPicker reports={reports} />
      </div>
    );
  return (
    <div className="library">
      <h1>Source</h1>
      <ReportSwitcher reports={reports} />
      {reports.error ? (
        <p role="alert">
          {reports.error} <button onClick={reports.reload}>Retry</button>
        </p>
      ) : current.status === "ready" ? (
        <div className="flex h-[72dvh]">
          <Viewer key={current.document_id} id={current.document_id} />
        </div>
      ) : (
        <p role="status">
          {reports.progress[current.document_id]?.error ||
            "Report " + current.status}
        </p>
      )}
    </div>
  );
}
