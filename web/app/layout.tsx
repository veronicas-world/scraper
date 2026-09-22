import type { Metadata } from "next";
import Link from "next/link";
import { IBM_Plex_Mono, Space_Grotesk } from "next/font/google";
import "./globals.css";
import { Rail } from "@/components/Rail";
import { TopBar } from "@/components/TopBar";
import { PageShell } from "@/components/PageShell";
import { CommandPalette } from "@/components/CommandPalette";
import {
  fetchOverview,
  fetchFormationOverview,
  fetchPaperCount,
  fetchPlacesCount,
  fetchSourceHealth,
  freshestRunHours,
  freshnessLabel,
} from "@/lib/queries";

// Self-hosted via next/font: no render-blocking round trip to Google Fonts
// on first load. The CSS variables plug into the existing type tokens.
const grotesk = Space_Grotesk({
  subsets: ["latin"],
  variable: "--font-space-grotesk",
  display: "swap",
});

const plexMono = IBM_Plex_Mono({
  weight: ["400", "500", "600"],
  subsets: ["latin"],
  variable: "--font-plex-mono",
  display: "swap",
});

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
  const [overview, formation, papers, places, health] = await Promise.all([
    fetchOverview(),
    fetchFormationOverview(),
    fetchPaperCount(),
    fetchPlacesCount(),
    fetchSourceHealth(),
  ]);

  const freshHours = freshestRunHours(health);
  const updated = freshnessLabel(freshHours);

  const badges = {
    founders: overview ? overview.total : null,
    companies: formation ? formation.companyBuilders : null,
    schools: places,
    research: papers,
    health: health ? health.length : null,
  };

  return (
    <html lang="en" className={`${grotesk.variable} ${plexMono.variable}`}>
      <body>
        <div className="shell">
          <TopBar
            indexed={overview ? overview.total : null}
            updated={updated}
            badges={badges}
          />
          <div className="shell-body">
            <Rail badges={badges} updated={updated} />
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
                  Weekly collectors · {updated.toLowerCase()}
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
