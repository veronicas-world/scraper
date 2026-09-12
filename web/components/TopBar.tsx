import Link from "next/link";

export function TopBar() {
  return (
    <div className="topbar">
      <div className="topbar-inner">
        <form
          action="/search"
          method="GET"
          style={{ flex: "1 1 auto", maxWidth: "520px" }}
        >
          <input
            type="text"
            name="search"
            placeholder="Search builders by name, university, or GitHub"
            className="field"
            aria-label="Search builders"
          />
        </form>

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
