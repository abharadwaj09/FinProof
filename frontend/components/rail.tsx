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
    <aside className="shrink-0 bg-sidebar p-3 text-white md:w-56 md:p-5">
      <div className="flex items-center gap-3 px-3 py-4 font-serif text-3xl">
        <BookOpenCheck className="text-accent" />
        FinProof
      </div>
      <nav
        aria-label="Workspace"
        className="grid grid-cols-2 gap-1 md:mt-12 md:grid-cols-1"
      >
        {pages.map(([label, Icon]) => {
          const href = "/" + label.toLowerCase();
          return (
            <Link
              key={label}
              href={href}
              aria-current={path === href ? "page" : undefined}
              className="flex items-center gap-2 rounded-md px-2 py-3 text-sm text-white/85 hover:bg-white/10 aria-[current]:bg-accent aria-[current]:text-sidebar md:gap-3 md:px-3"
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
