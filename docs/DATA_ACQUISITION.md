# Data acquisition

## NSE MCP (automatic, read-only)
- The endpoint is `https://mcp.nseindia.in/bhavcopy/cm/mcp` (landing page: https://www.nseindia.in/nse-mcp). The
  client refuses any other MCP URL.
- Calls are **sequential only**, at least 1.5 s apart. NSE's CDN returns 403 after parallel bursts. On a 403,
  429 or 5xx response the client backs off for 30, 60, 120 and then 240 s; if all of those fail it stops with
  `McpBlocked`. There are no workarounds.
- `force_gc` is never called.
- Each tool description carries a SEBI disclaimer ("for educational and research purposes only"). Re-check the
  terms before any large acquisition.
- Each successful response is stored once in `data/raw/nse_mcp/<tool>/<key>.json` and recorded in
  `data/manifests/raw_files.jsonl` with its SHA-256. A re-run reads the cache and makes zero network calls, so
  acquisition can be resumed. Tool errors are never cached.
- Stock history is fetched in 3-month chunks and index history in 12-month chunks (tool limits).
- By default, symbols come from the imported membership. Use `--symbols A,B` to override, and `--dry-run` to see
  the plan first.

```bash
uv run project-edge data mcp-check
uv run project-edge data acquire --source nse_mcp --dry-run
uv run project-edge data acquire --source nse_mcp [--symbols ...] [--start 2021-12-27] [--end ...]
```

### Recorded check — 2026-12-25 (NSE holiday), 2 network calls
- `tools/list` returned 25 tools, including `force_gc`, which the client never calls.
- `get_cache_status`:
  - `cache_from` 2021-12-27, `cache_to` 2026-12-24
  - 1,233 dates and 7,210 symbols
  - `retention_years: 5`

**The window rolls.** Data older than five years drops off the server. Raw responses cached locally under
`data/raw/nse_mcp/` are the only lasting copy, so acquire before the earliest sessions age out. The 2021-12
start is needed for EMA warm-up.

## Manual official files
These are downloaded **by hand** from the official websites. There is no scraping, and CAPTCHAs, rate limits
and site terms are never bypassed. Import each file with:

```bash
uv run project-edge data import --source <id> <file> [--note "..."]
```

The file is copied into `data/raw/manual/<id>/`, parsed straight away (a bad file is rejected) and recorded in
the manifest. Re-importing a changed file under the same name is refused: give the new file a new name.

| id | What | Where | Format |
|---|---|---|---|
| nse_bhavcopy | Daily CM bhavcopy | nseindia.com > All Reports > Equities | `sec_bhavdata_full_*.csv` or UDiFF `BhavCopy_NSE_CM_*.csv` |
| nse_equity_list | Symbol → ISIN | nseindia.com > Securities available for trading | `EQUITY_L.csv` (needs SYMBOL and ISIN NUMBER) |
| nse_indices_membership | Point-in-time constituents | niftyindices.com constituent lists and reconstitution press releases | `templates/membership.csv` |
| nse_indices_tri | Nifty LargeMidcap 250 TRI | niftyindices.com > Historical Data > Total Returns Index | CSV with date and close |
| nse_indices_price | Nifty LargeMidcap 250 price index | niftyindices.com > Historical Data > Price | CSV with date and close |
| nse_symbol_changes | Symbol changes | nseindia.com symbol change list | `templates/symbol_changes.csv` |
| nse_holidays | Trading holidays | nseindia.com holiday list | `templates/holidays.csv` |
| sectors | Sector per ISIN (D-3) | niftyindices.com constituent files (Industry field) | `templates/sectors.csv` |

## Membership transcription (D-4)
Enter one row per stint of an ISIN in the index. `effective_from` is the first session as a member.
`effective_to` is the first session **no longer** a member (exclusive); leave it blank if the stock is still a
member. Set `verification_status: verified` only after checking the row against the official notice.

A session counts as "reconstructed" only when it has about 250 members and every active row is verified.
Strict mode needs 100% reconstruction across the evaluation window.
