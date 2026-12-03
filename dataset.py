"""Load the same benchmark dataset into each app's freshly migrated SQLite database.

Usage: python3 -I dataset.py <php|rust|go> <path-to-database.sqlite>
"""

import random
import sqlite3
import sys
from datetime import datetime, timedelta, timezone

LINKS = 1_000
CLICKS = 100_000
NOW = datetime(2026, 12, 3, 12, 0, 0, tzinfo=timezone.utc)
REFERRERS = ["google.com", "x.com", "news.ycombinator.com", "reddit.com", "github.com", None, None, None]
USER_AGENT = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)"

# Each framework writes timestamps in its own text format, so the data uses the app's own...
FORMATS = {
    "php": lambda t: t.strftime("%Y-%m-%d %H:%M:%S"),
    "rust": lambda t: t.strftime("%Y-%m-%dT%H:%M:%S.%f+00:00"),
    "go": lambda t: t.strftime("%Y-%m-%d %H:%M:%S.%f"),
}


def main(app: str, path: str) -> None:
    fmt = FORMATS[app]
    rng = random.Random(42)
    db = sqlite3.connect(path)

    db.execute("PRAGMA journal_mode = WAL")
    db.execute("DELETE FROM clicks")
    db.execute("DELETE FROM links")

    links = []
    for i in range(LINKS):
        created = NOW - timedelta(days=30, seconds=rng.randrange(0, 86_400)) + timedelta(minutes=i)
        links.append((i + 1, f"bench-{i:03d}", f"https://example.com/articles/{i}", fmt(created), fmt(created)))
    db.executemany("INSERT INTO links (id, slug, url, created_at, updated_at) VALUES (?, ?, ?, ?, ?)", links)

    clicks = []
    for _ in range(CLICKS):
        created = NOW - timedelta(seconds=rng.randrange(0, 30 * 86_400))
        clicks.append((rng.randrange(1, LINKS + 1), rng.choice(REFERRERS), USER_AGENT, fmt(created)))
    db.executemany("INSERT INTO clicks (link_id, referrer_host, user_agent, created_at) VALUES (?, ?, ?, ?)", clicks)

    db.commit()
    db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    db.close()


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
