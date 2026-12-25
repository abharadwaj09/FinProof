"use client";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useSyncExternalStore } from "react";
import {
  FolderOpen,
  MessageSquareText,
  FileSpreadsheet,
  BarChart2,
  Bookmark,
  Moon,
  Sun,
  ChevronDown,
  FileText,
} from "lucide-react";
import { isWaking, subscribeWake } from "@/lib/readiness";
import { storage } from "@/lib/api";

const primaryPages = [
  ["Ask", "/", MessageSquareText],
  ["Statements", "/statements", FileSpreadsheet],
  ["Benchmark", "/benchmark", BarChart2],
] as const;

const secondaryPages = [
  ["My Reports", "/library", FolderOpen],
  ["Saved Answers", "/library#saved", Bookmark],
] as const;

function subscribe(update: () => void) {
  window.addEventListener("reportchange", update);
  window.addEventListener("storage", update);
  return () => {
    window.removeEventListener("reportchange", update);
    window.removeEventListener("storage", update);
  };
}

function toggleTheme() {
  const root = document.documentElement;
  root.dataset.theme = root.dataset.theme === "dark" ? "light" : "dark";
  localStorage.setItem("theme", root.dataset.theme);
}

export function Footer() {
  const path = usePathname();
  const file = useSyncExternalStore(
    subscribe,
    () => sessionStorage.getItem(storage + ".filename"),
    () => null,
  );
  return (
    <footer>
      <span className="footerMeta">
        <FileText size={14} aria-hidden />
        {path === "/benchmark"
          ? "Benchmark filing"
          : file || "No filing selected"}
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

function BrandLogo() {
  return (
    <>
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img
        src="/brand/finproof-horizontal-color.svg"
        alt="FinProof"
        width={142}
        height={30}
        className="railLogo railLogoLight"
      />
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img
        src="/brand/finproof-horizontal-reversed.svg"
        alt="FinProof"
        width={142}
        height={30}
        className="railLogo railLogoDark"
      />
    </>
  );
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

  const currentPrimary = path === "/analyst" ? "/" : path;

  return (
    <>
      <header className="mobileHeader">
        <Link href="/" aria-label="FinProof">
          <BrandLogo />
        </Link>
        <div className="mobileHeaderRight">
          <Link
            href="/library"
            className="mobileIconBtn"
            aria-label="My Reports"
            title="My Reports"
          >
            <FolderOpen size={20} />
          </Link>
          <button
            type="button"
            className="mobileIconBtn"
            aria-label="Toggle theme"
            title="Toggle theme"
            onClick={toggleTheme}
          >
            <Sun size={19} className="themeIconSun" />
            <Moon size={19} className="themeIconMoon" />
          </button>
        </div>
      </header>

      <aside className="rail" aria-label="Primary navigation">
        <Link className="railBrand" href="/" aria-label="FinProof">
          <BrandLogo />
        </Link>
        <nav className="railNav" aria-label="Workspace">
          {primaryPages.map(([title, url, Icon]) => (
            <Link
              key={url}
              prefetch={false}
              href={url}
              aria-current={currentPrimary === url ? "page" : undefined}
            >
              <Icon size={18} strokeWidth={1.9} aria-hidden />
              {title}
            </Link>
          ))}
        </nav>

        <div className="railDivider" />
        <p className="railSectionLabel">Reports</p>
        <nav className="railSecondary" aria-label="Reports">
          {secondaryPages.map(([title, url, Icon]) => (
            <Link
              key={url}
              prefetch={false}
              href={url}
              aria-current={path === url ? "page" : undefined}
            >
              <Icon size={18} strokeWidth={1.8} aria-hidden />
              {title}
            </Link>
          ))}
        </nav>

        <div className="railFooter">
          <button
            type="button"
            className="themeBtn"
            aria-label="Toggle theme"
            title="Toggle theme"
            onClick={toggleTheme}
          >
            <span className="themeBtnLeft">
              <Sun size={18} className="themeIconSun" aria-hidden />
              <Moon size={18} className="themeIconMoon" aria-hidden />
              <span className="themeLabelLight">Light</span>
              <span className="themeLabelDark">Dark</span>
            </span>
            <ChevronDown size={15} aria-hidden />
          </button>
        </div>
      </aside>
    </>
  );
}
