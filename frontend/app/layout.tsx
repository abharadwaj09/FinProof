import { Account } from "@/components/account";
import localFont from "next/font/local";
import Rail, { Footer, WakeNotice } from "@/components/rail";
import "./globals.css";
import "./workspace.css";
import "./finproof.css";

const inter = localFont({
  src: "../node_modules/@fontsource-variable/inter/files/inter-latin-wght-normal.woff2",
  variable: "--inter",
  weight: "100 900",
  display: "swap",
});
const sourceSerif = localFont({
  src: "../node_modules/@fontsource-variable/source-serif-4/files/source-serif-4-latin-wght-normal.woff2",
  variable: "--serif",
  weight: "200 900",
  display: "swap",
});

export const metadata = { title: "FinProof AI" };
export const viewport = { viewportFit: "cover" } as const;

export default function Layout({ children }: { children: React.ReactNode }) {
  return (
    <html
      suppressHydrationWarning
      lang="en"
      className={inter.variable + " " + sourceSerif.variable}
    >
      <body className="min-h-screen bg-background font-sans text-foreground">
        <script
          dangerouslySetInnerHTML={{
            __html: `document.documentElement.dataset.theme=localStorage.getItem("theme")||(matchMedia("(prefers-color-scheme: dark)").matches?"dark":"light")`,
          }}
        />
        <Account>
          <Rail />
          <WakeNotice />
          <main className="workspace w-full min-w-0">{children}</main>
          <Footer />
        </Account>
      </body>
    </html>
  );
}
