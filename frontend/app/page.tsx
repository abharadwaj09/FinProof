"use client";
import { useRouter } from "next/navigation";
import { ReportPicker } from "@/components/report-picker";
import { useReports } from "@/lib/reports";

export default function Welcome() {
  const reports = useReports();
  const router = useRouter();

  function startAsk(id: string) {
    reports.clearCompare();
    reports.select(id);
    router.push("/analyst");
  }

  return (
    <div className="analyst analystWelcome">
      <ReportPicker reports={{ ...reports, select: startAsk }} />
    </div>
  );
}
