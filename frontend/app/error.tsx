"use client";

import { Button } from "@/components/ui/button";

export default function WorkspaceError({ retry }: { retry: () => void }) {
  return (
    <section
      role="alert"
      className="space-y-4 border-l-4 border-insufficient pl-5"
    >
      <h1 className="font-serif text-3xl">The workspace failed to load</h1>
      <p>Try again. If the problem continues, refresh the page.</p>
      <Button onClick={retry}>Try again</Button>
    </section>
  );
}
