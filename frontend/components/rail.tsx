"use client";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useSyncExternalStore } from "react";
import {
  FolderOpen,
  MessageSquareText,
  Table2,
  ChartNoAxesCombined,
  Moon,
  Sun,
  BookOpenCheck,
} from "lucide-react";
import { isWaking, subscribeWake } from "@/lib/readiness";
import { storage } from "@/lib/api";
const pages = [
  ["Ask", "/", MessageSquareText],
  ["Statements", "/statements", Table2],
  ["Benchmark", "/benchmark", ChartNoAxesCombined],
] as const;
function subscribe(update: () => void) {
  window.addEventListener("reportchange", update);
  window.addEventListener("storage", update);
  return () => {
    window.removeEventListener("reportchange", update);
    window.removeEventListener("storage", update);
  };
}
export function Footer() {
  const path = usePathname();
  const file = useSyncExternalStore(
    subscribe,
    () => localStorage.getItem(storage + ".filename"),
    () => null,
  );
  return (
    <footer>
      <span>
        {path === "/benchmark"
          ? "apple-10k.pdf"
          : file ||
            (path === "/" || path === "/analyst"
              ? "apple-10k.pdf · Demo"
              : "No filing selected")}
      </span>
      <p>Answers are checked against the filing. Not investment advice.</p>
    </footer>
  );
}
export function WakeNotice() {
  const waking = useSyncExternalStore(subscribeWake, isWaking, () => false);
  return waking ? (
    <p role="status" className="wakeNotice">
      The backend is waking up, this can take up to a minute
    </p>
  ) : null;
}
export default function Rail() {
  const path = usePathname();
  useEffect(() => {
    const scheme = matchMedia("(prefers-color-scheme: dark)");
    const update = () => {
      document.documentElement.dataset.theme =
        localStorage.getItem("theme") || (scheme.matches ? "dark" : "light");
    };
    scheme.addEventListener("change", update);
    return () => scheme.removeEventListener("change", update);
  }, []);
  return (
    <header className="mast">
      <Link className="brand" href="/">
        <BookOpenCheck aria-hidden size={27} />
        FinProof
      </Link>
      <nav aria-label="Workspace">
        {pages.map(([title, url, Icon]) => (
          <Link
            key={url}
            prefetch={false}
            href={url}
            aria-current={
              (path === "/analyst" ? "/" : path) === url ? "page" : undefined
            }
          >
            <Icon size={19} aria-hidden />
            {title}
          </Link>
        ))}
      </nav>
      <div>
        <Link href="/library" aria-label="Library" title="Library">
          <FolderOpen size={20} />
        </Link>
        <button
          aria-label="Toggle theme"
          title="Toggle theme"
          onClick={() => {
            const root = document.documentElement;
            root.dataset.theme =
              root.dataset.theme === "dark" ? "light" : "dark";
            localStorage.setItem("theme", root.dataset.theme);
          }}
        >
          <Moon size={19} />
          <Sun size={19} />
        </button>
      </div>
    </header>
  );
}
