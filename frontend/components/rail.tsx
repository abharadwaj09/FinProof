"use client";
import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  Library,
  MessagesSquare,
  Table2,
  ChartNoAxesCombined,
  BookOpenCheck,
} from "lucide-react";

const pages = [
  ["Library", Library],
  ["Analyst", MessagesSquare],
  ["Statements", Table2],
  ["Benchmark", ChartNoAxesCombined],
] as const;

export default function Rail() {
  const path = usePathname();
  return (
    <aside className="rail shrink-0 bg-sidebar text-background">
      <div className="flex items-center gap-3 px-3 py-4 font-serif text-3xl">
        <BookOpenCheck className="text-primary" />
        FinProof
      </div>
      <nav aria-label="Workspace" className="grid gap-1">
        {pages.map(([label, Icon]) => {
          const href = "/" + label.toLowerCase();
          return (
            <Link
              key={label}
              href={href}
              aria-current={path === href ? "page" : undefined}
              className="flex items-center gap-2 rounded-sm px-2 py-3 text-sm text-background hover:underline aria-[current]:bg-primary aria-[current]:text-sidebar md:gap-3 md:px-3"
            >
              <Icon size={18} aria-hidden />
              {label}
            </Link>
          );
        })}
      </nav>
    </aside>
  );
}
