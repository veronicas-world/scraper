"""Canonical Stargate command entry point; the legacy module remains compatible."""
from scrapers.macondo import main


if __name__ == "__main__":
    raise SystemExit(main())
