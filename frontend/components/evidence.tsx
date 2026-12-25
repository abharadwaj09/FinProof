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
  verified: ["Verified", CheckCircle2, "text-verified"],
  caveats: ["Needs review", TriangleAlert, "text-[var(--review)]"],
  insufficient: ["Insufficient evidence", CircleMinus, "text-insufficient"],
} as const;

export function StatusBadge({ status }: { status: keyof typeof badges }) {
  const [label, Icon, classes] = badges[status];
  return (
    <span
      className={
        "statusBadge inline-flex items-center gap-2 rounded-sm px-3 py-1.5 text-sm font-medium " +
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
      className="tabular-nums text-foreground"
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
    <section className="border-l-2 border-border pl-5 py-2">
      <div className="mb-4 text-muted-foreground">
        <FileChartColumn size={38} strokeWidth={1.3} aria-hidden />
      </div>
      <h2 className="font-sans font-bold text-2xl">{title}</h2>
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
      <p className="mb-3 text-sm font-medium text-muted-foreground">
        Workspace
      </p>
      <h1 className="font-sans font-bold text-4xl tracking-tight">{children}</h1>
    </header>
  );
}
