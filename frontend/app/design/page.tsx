"use client";
import { useState } from "react";
import {
  EmptyState,
  NumberChip,
  PageTitle,
  StatusBadge,
} from "@/components/evidence";

export default function Design() {
  const [selected, setSelected] = useState(true);
  return (
    <>
      <PageTitle>Design system</PageTitle>
      <div className="space-y-6">
        <h2 className="font-serif text-3xl">Verification status</h2>
        <div className="flex flex-wrap gap-3">
          <StatusBadge status="verified" />
          <StatusBadge status="caveats" />
          <StatusBadge status="insufficient" />
        </div>
        <h2 className="font-serif text-3xl">Figures</h2>
        <div className="flex flex-wrap gap-3">
          <NumberChip aria-pressed={selected} onClick={() => setSelected(true)}>
            $42,100
          </NumberChip>
          <NumberChip
            aria-pressed={!selected}
            onClick={() => setSelected(false)}
          >
            12.50%
          </NumberChip>
          <NumberChip disabled>Unavailable</NumberChip>
        </div>
        <p className="font-serif text-xl" aria-live="polite">
          Example source ·{" "}
          {selected ? "Net sales, page 14" : "Operating margin, page 15"}
        </p>
        <h2 className="font-serif text-3xl">Empty states</h2>
        <EmptyState
          title="No reports yet"
          description="Upload an annual report to start asking questions."
        />
        <EmptyState
          title="No report selected"
          description="Start with a report from your library."
          showLibrary
        />
      </div>
    </>
  );
}
