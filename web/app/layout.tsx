import type { Metadata } from "next";
import "./globals.css";
import { Rail } from "@/components/Rail";
import { TopBar } from "@/components/TopBar";

export const metadata: Metadata = {
  title: "Student Builder Discovery",
  description:
    "Search public-data signals across student builders, research papers, labs, and events",
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="en">
      <body>
        <div className="shell">
          <Rail />
          <div className="content">
            <TopBar />
            <main className="page">{children}</main>
          </div>
        </div>
      </body>
    </html>
  );
}
