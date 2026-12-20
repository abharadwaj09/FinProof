import localFont from "next/font/local";
import Rail from "@/components/rail";
import "./globals.css";

const inter = localFont({
  src: "../node_modules/@fontsource-variable/inter/files/inter-latin-wght-normal.woff2",
  variable: "--inter",
  weight: "100 900",
});
const newsreader = localFont({
  src: "../node_modules/@fontsource-variable/newsreader/files/newsreader-latin-wght-normal.woff2",
  variable: "--newsreader",
  weight: "200 800",
});

export const metadata = { title: "FinProof AI" };

export default function Layout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className={inter.variable + " " + newsreader.variable}>
      <body className="min-h-screen bg-background font-sans text-foreground md:flex">
        <Rail />
        <main className="mx-auto w-full min-w-0 max-w-6xl px-5 py-10 md:px-12 md:py-16">
          {children}
        </main>
      </body>
    </html>
  );
}
