# Laravel URL shortener benchmark

Load tests for three identical URL shortener apps: [laravel-php-url-shortener](https://github.com/mertbag96/laravel-php-url-shortener), [laravel-rust-url-shortener](https://github.com/mertbag96/laravel-rust-url-shortener) and [laravel-go-url-shortener](https://github.com/mertbag96/laravel-go-url-shortener). The scripts expect all four repos to sit side by side in one folder.

**Results:** [interactive results page](https://claude.ai/artifact/B6Em3W2h2mYwP66ZP3J5gC) with charts for every endpoint, the concurrency sweep and memory.

## Setups

| Setup | How it runs |
|---|---|
| `php-fpm` | Herd's nginx and PHP-FPM, 10 static workers, OPcache |
| `php-fpm-jit` | Same, plus OPcache JIT (`tracing`, 128 MB buffer) |
| `php-fpm-preload` | Same, plus OPcache preloading of the framework (`php/preload.php`) |
| `octane-frankenphp` | Laravel Octane on FrankenPHP, 10 workers |
| `octane-roadrunner` | Laravel Octane on RoadRunner, 10 workers |
| `rust` | Laravel for Rust release binary |
| `go` | Laravel for Go binary |

## Tests

| Test | Request | What it exercises |
|---|---|---|
| `up` | `GET /up` | Framework floor: routing and a response, no app code |
| `redirect` | `GET /bench-NNN` | Slug lookup, click insert, 302 |
| `missing` | `GET /missing-NNN` | Slug lookup that finds nothing, 404, no write |
| `dashboard` | `GET /` | Inertia page: 10 links with click counts, new session |
| `stats` | `GET /links/N/stats` | Inertia page: 7-day grouping and top referrers |
| `create` | `POST /links` | Validation, random slug, insert, flash, 302 |
| `static` | `GET /build/manifest.json` | A file from `public/` |

`redirect` and `dashboard` are swept over 1, 10, 50, 100 and 200 connections; the rest run at 50. Each test runs 3 times for 10 seconds after a 3-second warm-up, from a fresh copy of the same database.

## What limits the dashboard

Dashboard requests carry no cookie, so each one starts a session, and both the Rust and Go apps store sessions in SQLite: one write per page view, and SQLite takes one write at a time. `limits.py` reruns their dashboard test with database sessions and with cookie sessions (no write), recording the CPU each app uses. With database sessions, Rust used about 2.5 of the 10 cores and Go about 4.5, and adding connections didn't help. With cookie sessions both roughly doubled their requests per second and used most of the machine. So the database-session ceiling is the session write, not CPU. The results page shows both, since real apps often write something on every request.

## Files

- `dataset.py` writes the same 1,000 links and 100,000 clicks into an app's freshly migrated SQLite database, in that app's own timestamp format.
- `matrix.py` runs every setup, test, connection count and repeat. It switches Herd's PHP-FPM setup and the PHP app's `.env` while it runs and restores both at the end.
- `summarize_matrix.py` combines the repeats into `results/matrix.csv`: medians with the fastest and slowest run.
- `run.sh` and `summarize.py` are the first, smaller benchmark (one run, two endpoints). Its results are in `results/*.json`, `results/results.csv` and `results/startup.csv`.
- `results/matrix/` holds the raw oha JSON of every matrix run, and `results/setups.csv` the cold starts and sizes per setup.
- `limits.py` and `summarize_limits.py` run the session test above and write `results/limits.csv`. `results/limits/` holds every run and a gzipped macOS `sample` profile of each app under load.
- `report/index.html` is the published results page.
- `report/linkedin/` holds four 1080×1350 summary slides; `python3 -I report/linkedin/build.py` rebuilds them from `results/matrix.csv` with headless Chrome.
- `templates/` and `db/` (not committed) hold the loaded databases.

## Rerunning

1. Build each app for production: `npm run build` in all three, `cargo build --release` for Rust, `go build -o app .` for Go, and `php artisan octane:install` for FrankenPHP and RoadRunner in the PHP app.
2. Load the dataset: migrate each app's database fresh, run `python3 -I dataset.py <app> <path-to-database>`, and copy the database into `templates/<app>.sqlite`.
3. Run `python3 -I matrix.py`, then `python3 -I summarize_matrix.py`.

`REPEATS`, `DURATION`, `WARMUP`, `SWEEP`, `SETUPS` and `TESTS` shorten or narrow a run, for example `REPEATS=1 DURATION=2s SETUPS=rust,go python3 -I matrix.py`.
