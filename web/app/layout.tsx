import type { Metadata } from "next";
import Link from "next/link";
import "./globals.css";
import { Rail } from "@/components/Rail";
import { TopBar } from "@/components/TopBar";
import { PageShell } from "@/components/PageShell";
import { CommandPalette } from "@/components/CommandPalette";
import {
  fetchOverview,
  fetchOutreachStats,
  fetchPaperCount,
  fetchPlacesCount,
  fetchSourceHealth,
  freshestRunHours,
  freshnessLabel,
} from "@/lib/queries";

export const metadata: Metadata = {
  title: "Eureka",
  description:
    "Search public-data signals across student builders, research papers, labs, and events",
};

export default async function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  const [overview, outreach, papers, places, health] = await Promise.all([
    fetchOverview(),
    fetchOutreachStats(),
    fetchPaperCount(),
    fetchPlacesCount(),
    fetchSourceHealth(),
  ]);

  const freshHours = freshestRunHours(health);
  const updated = freshnessLabel(freshHours);

  const badges = {
    ranking: overview ? overview.guild : null,
    places,
    evidence: papers,
    pipeline: outreach ? outreach.total : null,
  };

  return (
    <html lang="en">
      <head>
        <link rel="preconnect" href="https://fonts.googleapis.com" />
        <link
          rel="preconnect"
          href="https://fonts.gstatic.com"
          crossOrigin="anonymous"
        />
        <link
          href="https://fonts.googleapis.com/css2?family=Space+Grotesk:wght@300;400;500;600;700&family=IBM+Plex+Mono:wght@400;500;600&display=swap"
          rel="stylesheet"
        />
      </head>
      <body>
        <div className="shell">
          <TopBar
            indexed={overview ? overview.total : null}
            updated={updated}
            badges={badges}
          />
          <div className="shell-body">
            <Rail badges={badges} />
            <div className="content">
              <PageShell>{children}</PageShell>
              <footer className="footer-strip">
                <Link href="/methodology" className="label-mono">
                  Methodology
                </Link>
                <Link href="/dashboard" className="label-mono">
                  Source health
                </Link>
                <span
                  className="label-mono"
                  style={{ marginLeft: "auto", fontSize: "9px" }}
                >
                  Nightly collectors · {updated.toLowerCase()}
                </span>
              </footer>
            </div>
          </div>
        </div>
        <CommandPalette />
      </body>
    </html>
  );
}
