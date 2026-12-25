"use client";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useRef, useSyncExternalStore } from "react";
import { isWaking, subscribeWake, startupFailed } from "@/lib/readiness";
import { storage } from "@/lib/api";
import { FpIcon, type FpIconName } from "./fp-icon";

const primaryPages: ReadonlyArray<readonly [string, string, FpIconName]> = [
  ["Ask", "/analyst", "chat"],
  ["Statements", "/statements", "document"],
  ["Benchmark", "/benchmark", "bar-chart"],
];

const secondaryPages: ReadonlyArray<readonly [string, string, FpIconName]> = [
  ["My Reports", "/library", "folder"],
  ["Saved Answers", "/library#saved", "bookmark"],
];

function subscribe(update: () => void) {
  window.addEventListener("reportchange", update);
  window.addEventListener("storage", update);
  window.addEventListener("themechange", update);
  return () => {
    window.removeEventListener("reportchange", update);
    window.removeEventListener("storage", update);
    window.removeEventListener("themechange", update);
  };
}

function Appearance({ mobile = false }: { mobile?: boolean }) {
  const menu = useRef<HTMLDialogElement>(null);
  const pref = useSyncExternalStore(
    subscribe,
    () => localStorage.getItem("theme") || "system",
    () => "system",
  );
  function choose(value: string) {
    if (value === "system") localStorage.removeItem("theme");
    else localStorage.setItem("theme", value);
    window.dispatchEvent(new Event("themechange"));
    menu.current?.close();
  }
  return (
    <>
      <button
        className="themeBtn"
        aria-label="Appearance"
        aria-haspopup="dialog"
        onClick={() => menu.current?.showModal()}
      >
        <span className="themeBtnLeft">
          <FpIcon name="sun" size={24} className="themeIconSun" />
          <FpIcon name="moon" size={24} className="themeIconMoon" />
          {!mobile && (
            <>
              <span className="themeLabelLight">Light</span>
              <span className="themeLabelDark">Dark</span>
            </>
          )}
        </span>
        <FpIcon name="expand-more" size={22} />
      </button>
      <dialog
        ref={menu}
        className="appearanceMenu"
        aria-label="Appearance"
        onClick={(e) => {
          if (e.target === e.currentTarget) menu.current?.close();
        }}
      >
        <div>
          <strong>Appearance</strong>
          {(["light", "dark", "system"] as const).map((v, i) => (
            <button
              type="button"
              key={v}
              onClick={() => choose(v)}
              aria-pressed={pref === v}
            >
              <FpIcon
                name={
                  v === "light"
                    ? "sun"
                    : v === "dark"
                      ? "moon"
                      : "system-display"
                }
                size={21}
              />
              {["Light", "Dark", "Use system setting"][i]}
              {pref === v && <FpIcon name="check" size={20} />}
            </button>
          ))}
        </div>
      </dialog>
    </>
  );
}
function watchHash(update: () => void) {
  window.addEventListener("hashchange", update);
  window.addEventListener("popstate", update);
  window.addEventListener("fpnav", update);
  return () => {
    window.removeEventListener("hashchange", update);
    window.removeEventListener("popstate", update);
    window.removeEventListener("fpnav", update);
  };
}
export function useSavedView() {
  const path = usePathname();
  const hash = useSyncExternalStore(
    watchHash,
    () => location.hash,
    () => "",
  );
  return path === "/library" && hash === "#saved";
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
        <FpIcon name="document" size={14} />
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
  const failed = useSyncExternalStore(
    subscribeWake,
    startupFailed,
    () => false,
  );
  if (!failed && !waking) return null;
  return (
    <div className="offlineScreen" role={failed ? "alert" : "status"}>
      <header>
        <BrandLogo />
      </header>
      {failed ? (
        <section>
          <span>
            <FpIcon name="cloud-offline" size={44} />
          </span>
          <h1>Can’t connect to FinProof</h1>
          <p>
            We couldn’t reach the server. Check your connection and try again.
            If it still doesn’t work, try again in a few minutes.
          </p>
          <button
            className="primaryBtn"
            onClick={() => window.location.reload()}
          >
            <FpIcon name="refresh" size={22} />
            Try again
          </button>
        </section>
      ) : (
        <section className="connecting">
          <div className="connectionMark" aria-hidden="true">
            <svg viewBox="0 0 112 112" fill="none" strokeWidth="5">
              <circle cx="56" cy="56" r="53" stroke="var(--surface-tint)" />
              <circle
                cx="56"
                cy="56"
                r="53"
                stroke="var(--link)"
                strokeDasharray="125 209"
                strokeLinecap="round"
                transform="rotate(-110 56 56)"
              />
            </svg>
          </div>
          <h1>Connecting to FinProof</h1>
          <p>
            Your workspace will open automatically.
            <br />
            This can take up to a minute.
          </p>
        </section>
      )}
    </div>
  );
}

function BrandLogo() {
  return (
    <>
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img
        src="/brand/finproof-horizontal-color.svg"
        alt="FinProof"
        width={148}
        height={32}
        className="railLogo railLogoLight"
      />
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img
        src="/brand/finproof-horizontal-reversed.svg"
        alt="FinProof"
        width={148}
        height={32}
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
    window.addEventListener("themechange", update);
    window.addEventListener("storage", update);
    scheme.addEventListener("change", update);
    return () => {
      window.removeEventListener("themechange", update);
      window.removeEventListener("storage", update);
      scheme.removeEventListener("change", update);
    };
  }, []);

  const saved = useSavedView();

  return (
    <>
      <header className="mobileHeader">
        <Link href="/" aria-label="FinProof">
          <BrandLogo />
        </Link>
        <Appearance mobile />
      </header>

      <aside className="rail" aria-label="Primary navigation">
        <Link className="railBrand" href="/" aria-label="FinProof">
          <BrandLogo />
        </Link>
        <nav className="railNav" aria-label="Workspace">
          {primaryPages.map(([title, url, icon]) => (
            <Link
              key={url}
              prefetch={false}
              href={url}
              aria-current={path === url ? "page" : undefined}
            >
              <FpIcon name={icon} size={23} />
              {title}
            </Link>
          ))}
        </nav>

        <div className="railDivider" />
        <p className="railSectionLabel">Reports</p>
        <nav className="railSecondary" aria-label="Reports">
          {secondaryPages.map(([title, url, icon]) => (
            <Link
              key={url}
              prefetch={false}
              href={url}
              aria-current={
                (saved ? "/library#saved" : path) === url ? "page" : undefined
              }
              onClick={() =>
                setTimeout(() => window.dispatchEvent(new Event("fpnav")), 50)
              }
            >
              <FpIcon name={icon} size={23} />
              <span className="wideLabel">{title}</span>
              <span className="shortLabel">
                {url.includes("#") ? "Saved" : "Reports"}
              </span>
            </Link>
          ))}
        </nav>

        <div className="railFooter">
          <Appearance />
        </div>
      </aside>
    </>
  );
}
