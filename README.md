# Agent69 Terminal · Hackathon Edition

A standalone Solana research terminal for the [Superteam Long-Tail AI Agents with CoinGecko Data hackathon](https://superteam.fun/earn/listing/long-tail-ai-agents-with-coingecko-data/). It is separate from the production Agent69Markets platform. It has no wallet connection, order execution, customer data, or trading credentials. Paper trading uses virtual funds only.

**Hosted demo:** [Agent69 Terminal](https://agent69markets.com/hackathon/) (no sign-in required). The source in this repository runs locally without a preview login.

## What it does

- Discover and filter recently created Solana pools, select an exact pool, and view provider OHLCV candles in the chart.
- Verify the exact SPL or Token-2022 mint on Solana. Display source times, mint and freeze authority, valuation provenance, and token age or a labeled minimum age where the mint date is unknown.
- Optionally run one-click AI analysis on the selected pool or allow a bounded background reviewer to save evidence-backed recommendations. The app validates cited fields against the supplied market data. AI analysis does not execute trades or drive the paper ledger. The hosted demo offers DeepSeek Flash for a limited number of guest requests per UTC day; local runs use your configured provider.
- Optionally retain watchlist, alert, and simulated trade records in local SQLite files. No external database or JavaScript build is needed.

The pool feed is a sample, not coverage of every Solana market. Estimated valuation is not a reported circulating market cap. A verified mint is not an endorsement. Stale snapshots and missing evidence are labeled.

## Quick start

1. Install Python 3.11 or later.
2. From this directory, run `python terminal.py` (or `python3 terminal.py`).
3. Open <http://127.0.0.1:8765>. The server listens on loopback only.

CoinGecko public access is best-effort. For reliable catalog and historical candle access, provide your own authorized CoinGecko key: set `COINGECKO_API_KEY` for Pro or `COINGECKO_DEMO_API_KEY` for Demo, not both. The server reads process environment variables; it does not load a dotenv file. [`.env.example`](.env.example) contains blank placeholders, not credentials.

On Bash, enter your key without echoing it:

```bash
read -rsp 'CoinGecko Pro key: ' COINGECKO_API_KEY; printf '\n'
export COINGECKO_API_KEY
python3 terminal.py
```

On PowerShell:

```powershell
$secret = Read-Host 'CoinGecko Pro key' -AsSecureString
$env:COINGECKO_API_KEY = [System.Net.NetworkCredential]::new('', $secret).Password
python terminal.py
```

| Optional feature | Configuration |
| --- | --- |
| DeepSeek analysis | Set `FOMO_RESEARCH_PROVIDER=deepseek`, `FOMO_RESEARCH_MODEL=deepseek-flash` (or `deepseek-v4-pro`) and `FOMO_RESEARCH_API_KEY` using your own server-side key. |
| OpenAI analysis | Set `FOMO_RESEARCH_PROVIDER=openai`, `FOMO_RESEARCH_MODEL` to a Responses model supporting strict structured output, and `FOMO_RESEARCH_API_KEY`. |
| Persistent watchlist and alerts | Set `FOMO_JOURNAL_DB` to a dedicated local SQLite path outside the repository. |
| Paper ledger | Set `FOMO_PAPER_DB` to a different local SQLite path outside the repository. |
| Custom Solana RPC | Optionally set `SOLANA_RPC_URL` to your authorized HTTPS endpoint. |

Keep keys server-side. Never add a real `.env`, database, access token, or reviewer credentials to source or screenshots.

## Test and demonstrate

```text
python -B -m unittest -v
node --test chart-workspace.test.cjs market-stats.test.cjs token-identities.test.cjs
```

The JavaScript tests require Node.js. Tests use controlled inputs; provider acceptance is separate. See [the demonstration checklist](DEMO.md) and run `python -B export_review.py agent69-terminal-review.zip` for an allowlisted copy.

## What was built for the hackathon

The standalone December 2026 entry brings together CoinGecko Solana discovery and candles, exact-mint verification, a responsive screener, cited model analysis, and a local watchlist and paper ledger. The chart uses the shared Agent69 renderer and the vendored TradingView library; the pre-existing Agent69Markets platform and execution logic are not part of this entry.

[Powered by CoinGecko API](https://www.coingecko.com/en/api/) ([Onchain API docs](https://docs.coingecko.com/reference/latest-pools-network)). On-chain mint evidence uses [Solana JSON-RPC](https://solana.com/docs/rpc/http/getmultipleaccounts). TradingView Lightweight Charts 5.2.0 is distributed with its [Apache 2.0 license](lightweight-charts-5.2.0-LICENSE.txt) and [notice](lightweight-charts-5.2.0-NOTICE.txt). No additional license for Agent69 project code is granted by publishing this repository.

