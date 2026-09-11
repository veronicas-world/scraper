import type { Metadata } from "next";
import "./globals.css";
import { Sidebar } from "@/components/Sidebar";

export const metadata: Metadata = {
  title: "Student Builder Discovery",
  description: "Track and discover top student builders for Factory.ai Guild and Dorm Room Fund",
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="en">
      <body>
        <Sidebar />
        <main
          className="relative z-10"
          style={{ maxWidth: "1180px", margin: "0 auto", padding: "48px 40px 80px" }}
        >
          {children}
        </main>
      </body>
    </html>
  );
}
