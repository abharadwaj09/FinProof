"use client";

import { useState } from "react";
import { EmptyState, PageTitle } from "@/components/evidence";

const sections = [
  ["Evidence", "Select a figure to see its source page in the report."],
  [
    "Calculation",
    "Select a calculated figure to inspect its formula and inputs.",
  ],
  ["Verification", "Select a figure to review its verification checks."],
] as const;

function clamp(value: number) {
  return Math.max(35, Math.min(60, Math.round(value)));
}

export default function Analyst() {
  const [width, setWidth] = useState(45);
  const [active, setActive] = useState(0);

  return (
    <>
      <PageTitle>Analyst</PageTitle>
      <div className="grid gap-y-8 lg:flex">
        <section
          id="conversation"
          aria-label="Conversation"
          className="min-w-0 shrink-0 lg:pr-6"
          style={{ flexBasis: width + "%" }}
        >
          <EmptyState
            title="No report selected"
            description="Choose a report in the library to ask questions about its figures."
            showLibrary
          />
        </section>
        <div
          role="separator"
          tabIndex={0}
          aria-label="Conversation width"
          aria-controls="conversation"
          aria-orientation="vertical"
          aria-valuemin={35}
          aria-valuemax={60}
          aria-valuenow={width}
          aria-valuetext={width + "%"}
          className="hidden w-6 shrink-0 cursor-col-resize touch-none justify-center before:w-px before:bg-border lg:flex"
          onKeyDown={(event) => {
            if (event.key === "ArrowLeft" || event.key === "ArrowRight") {
              event.preventDefault();
              setWidth(clamp(width + (event.key === "ArrowLeft" ? -5 : 5)));
            }
          }}
          onPointerDown={(event) =>
            event.currentTarget.setPointerCapture(event.pointerId)
          }
          onPointerMove={(event) => {
            const handle = event.currentTarget;
            if (!handle.hasPointerCapture(event.pointerId)) return;
            const box = handle.parentElement!.getBoundingClientRect();
            setWidth(
              clamp(
                (100 * (event.clientX - box.left - handle.offsetWidth / 2)) /
                  box.width,
              ),
            );
          }}
        />
        <section aria-label="Report details" className="min-w-0 flex-1 lg:pl-4">
          <div
            role="tablist"
            aria-label="Figure details"
            className="flex flex-wrap gap-x-3 border-b border-border"
          >
            {sections.map(([label], index) => (
              <button
                key={label}
                role="tab"
                id={"tab-" + index}
                aria-controls="details"
                aria-selected={active === index}
                tabIndex={active === index ? 0 : -1}
                className="cursor-pointer border-b-4 border-transparent py-3 text-sm aria-selected:border-foreground"
                onClick={() => setActive(index)}
                onKeyDown={(event) => {
                  if (event.key !== "ArrowLeft" && event.key !== "ArrowRight")
                    return;
                  event.preventDefault();
                  const step = event.key === "ArrowLeft" ? -1 : 1;
                  const next =
                    (index + step + sections.length) % sections.length;
                  document.getElementById("tab-" + next)?.focus();
                  setActive(next);
                }}
              >
                {label}
              </button>
            ))}
          </div>
          <p
            id="details"
            role="tabpanel"
            aria-labelledby={"tab-" + active}
            tabIndex={0}
            className="mt-5 text-muted-foreground"
          >
            {sections[active][1]}
          </p>
        </section>
      </div>
    </>
  );
}
