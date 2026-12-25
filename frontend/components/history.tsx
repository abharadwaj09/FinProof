"use client";
import { useState } from "react";
import { savedAnswers } from "@/lib/api";
export function History({ id }: { id: string }) {
  const [rows, show] = useState<Awaited<ReturnType<typeof savedAnswers>>>();
  const [error, fail] = useState(false);
  return (
    <details
      className="my-5"
      onToggle={(e) => {
        if (e.currentTarget.open) {
          fail(false);
          savedAnswers(id)
            .then(show)
            .catch(() => fail(true));
        }
      }}
    >
      <summary className="cursor-pointer">Saved questions and answers</summary>
      <p className="sub">
        Recent answers from your own uploads. Ask again to recheck the sources.
        Deleting a report removes its history.
      </p>
      {error ? (
        <p role="alert">Could not load history. Reopen to retry.</p>
      ) : !rows ? (
        <p>Loading…</p>
      ) : !rows.length ? (
        <p>No saved answers.</p>
      ) : (
        rows.map((row) => (
          <article key={row.saved} className="border-b py-4">
            <p>{row.question}</p>
            <p>{row.answer}</p>
            <time className="sub">{new Date(row.saved).toLocaleString()}</time>
          </article>
        ))
      )}
    </details>
  );
}
