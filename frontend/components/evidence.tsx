import {
  CheckCircle2,
  TriangleAlert,
  CircleMinus,
  FileChartColumn,
  ArrowRight,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import Link from "next/link";

const badges = {
  verified: ["Verified", CheckCircle2, "bg-emerald-50 text-verified"],
  caveats: ["Caveats", TriangleAlert, "bg-amber-50 text-caveats"],
  insufficient: ["Insufficient", CircleMinus, "bg-rose-50 text-insufficient"],
} as const;

export function StatusBadge({ status }: { status: keyof typeof badges }) {
  const [label, Icon, classes] = badges[status];
  return (
    <span
      className={
        "inline-flex items-center gap-2 rounded-full px-3 py-1.5 text-sm font-medium " +
        classes
      }
    >
      <Icon size={16} aria-hidden />
      {label}
    </span>
  );
}

export function NumberChip({
  children,
  ...props
}: React.ComponentProps<"button">) {
  return (
    <Button
      type="button"
      variant="outline"
      className="tabular-nums text-primary"
      {...props}
    >
      {children}
    </Button>
  );
}

export function EmptyState({
  title,
  description,
  showLibrary = false,
}: {
  title: string;
  description: string;
  showLibrary?: boolean;
}) {
  return (
    <section className="flex flex-col items-center rounded-xl border border-border bg-white px-6 py-20 text-center">
      <div className="mb-7 rotate-6 rounded-md border border-border bg-muted p-4 text-primary shadow-[-7px_5px_0_var(--accent)]">
        <FileChartColumn size={38} strokeWidth={1.3} aria-hidden />
      </div>
      <h2 className="font-serif text-3xl">{title}</h2>
      <p className="mt-2 max-w-sm leading-relaxed text-muted-foreground">
        {description}
      </p>
      {showLibrary && (
        <Button asChild className="mt-6">
          <Link href="/library">
            Open library <ArrowRight size={16} />
          </Link>
        </Button>
      )}
    </section>
  );
}

export function PageTitle({ children }: { children: string }) {
  return (
    <header className="mb-8 border-b border-border pb-5">
      <p className="mb-3 text-xs font-semibold uppercase tracking-[.18em] text-primary">
        Workspace
      </p>
      <h1 className="font-serif text-5xl tracking-tight">{children}</h1>
    </header>
  );
}
