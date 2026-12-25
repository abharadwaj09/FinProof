"use client";
import { useEffect, useState, type ReactNode } from "react";
import { accountMode, identity } from "@/lib/account";
import { Button } from "./ui/button";

let pending: Promise<boolean> | undefined;
async function resume() {
  const provider = await identity();
  const params = new URLSearchParams(location.search);
  if (params.has("state") && (params.has("code") || params.has("error"))) {
    const url = location.href;
    history.replaceState(null, "", "/");
    await provider.signinRedirectCallback(url);
  }
  const user = await provider.getUser();
  return !!user && !user.expired;
}
export function Account({ children }: { children: ReactNode }) {
  const [signedIn, set] = useState<boolean>();
  const [failed, fail] = useState(false);
  useEffect(() => {
    if (!accountMode) return;
    let active = true;
    (pending ??= resume())
      .then((ok) => {
        if (active) set(ok);
      })
      .catch(() => {
        if (active) fail(true);
      });
    return () => {
      active = false;
    };
  }, []);
  if (!accountMode) return children;
  async function signIn() {
    try {
      await (await identity()).signinRedirect();
    } catch {
      fail(true);
    }
  }
  async function signOut() {
    const provider = await identity();
    await provider.removeUser();
    for (const store of [sessionStorage, localStorage]) {
      for (const key of Object.keys(store))
        if (key.startsWith("fp.")) store.removeItem(key);
    }
    location.replace("/");
  }
  if (signedIn)
    return (
      <>
        <button className="self-end px-5 py-2 underline" onClick={signOut}>
          Sign out of FinProof
        </button>
        {children}
      </>
    );
  return (
    <main className="workspace library">
      <h1>FinProof</h1>
      {failed && (
        <p role="alert">
          Could not sign in. Check the account setup and try again.
        </p>
      )}
      {signedIn === undefined && !failed ? (
        <p>Checking sign-in…</p>
      ) : (
        <Button onClick={signIn}>Sign in to your library</Button>
      )}
    </main>
  );
}
