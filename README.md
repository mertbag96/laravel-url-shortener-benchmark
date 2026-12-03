# Laravel URL shortener benchmark

Load tests for the three apps in `~/Herd`: `laravel-php-url-shortener`, `laravel-rust-url-shortener` and `laravel-go-url-shortener`.

## Files

- `dataset.py` writes the same 1,000 links and 100,000 clicks into an app's freshly migrated SQLite database, in that app's own timestamp format.
- `templates/` (not committed) holds the loaded database for each app. Every scenario starts from a fresh copy in `db/`.
- `run.sh <php|rust|go> [label]` runs the redirect and dashboard scenarios against one app and writes oha JSON, peak memory and cold start to `results/`.
- `summarize.py <label ...>` writes `results/summary.json` and prints a Markdown table.
- `results/results.csv` and `results/startup.csv` are the data behind the published report. `report/index.html` is its page.

## Rerunning

1. Build each app for production: `npm run build` in all three, `cargo build --release` for Rust and `go build -o app .` for Go.
2. Load the dataset: migrate each app's database fresh, run `python3 -I dataset.py <app> <path-to-database>`, and copy the database into `templates/<app>.sqlite`.
3. For PHP, set `APP_ENV=production`, `APP_DEBUG=false`, `LOG_LEVEL=error` and `DB_DATABASE=<this folder>/db/php.sqlite` in its `.env`, run `php artisan optimize`, and serve it over plain HTTP in Herd.
4. Run `./run.sh php php-stock`, `./run.sh rust rust` and `./run.sh go go`, then `python3 -I summarize.py php-stock rust go`.

Rust and Go run on ports 9001 and 9002 with their own database copies, so `laravel dev` on 8001 and 8002 can keep running. Defaults are 50 connections, a 5-second warm-up and 20 seconds of load. Change them with `CONNECTIONS`, `WARMUP` and `DURATION`.
