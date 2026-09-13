import Link from "next/link";

export function TopBar() {
  return (
    <div className="topbar">
      <div className="topbar-inner">
        <div className="flex items-center gap-3">
          <Link href="/add" className="btn">
            Add Builder
          </Link>
          <Link href="/leaderboard" className="btn">
            Leaderboard
          </Link>
          <Link href="/pipeline" className="btn btn-primary">
            Pipeline
          </Link>
        </div>
      </div>
    </div>
  );
}
