# TradeTrekLens design

## Name

**TradeTrekLens** (renamed from NeonDalal on 4 Dec 2026). *Trade* for the subject, *trek* for the journey every idea
makes through seven tests, and *lens* for looking at the result plainly, open losses included. A GitHub search found no
repository with that name. The old `github.com/garv08/neondalal` address redirects here.

Names considered earlier:

| Name | Why not |
|---|---|
| NeonDalal | the first name; "dalal" also means broker or tout, an unhelpful echo for a paper-only research tool |
| Chakra Desk | 7 repositories already match "chakra desk" |
| Nifty Nebula | 2 matches, and it suggests the index rather than a research desk |

## What the research found

### The four posts, frame by frame

Each video was downloaded once, sampled at 2 frames per second into contact sheets, and its densest frame was read at
full resolution. I did this one video at a time, with single-threaded ffmpeg, to stay inside 3 GB of RAM.

| Post | Video (frame by frame) | What TradeTrekLens takes |
|---|---|---|
| [TGweb3333](https://x.com/TGweb3333/status/2128437432928604174), "下跌猎手" (Dip Hunter, 30 s) | Dark dashboard: a 200 → 3,947.62 USD "overnight" counter; 138 trades, 117 won, 84.8%; a ladder of limit buys under a 5-day-high drop; average cost; take-profit at 1.05–1.12×; a 25% position cap; Micron, Nvidia and Nasdaq-100 worked examples; a "never sell at a loss" rule | The five formulas, run as a paper book on NSE names. It also does what the video does not: it reports the bags (open losers), their deepest drawdown and the capital they lock. |
| [Slonski_rt](https://x.com/Slonski_rt/status/2128223004031377907), /swarm rules (19 s) | Cream poster with an orange accent: a coordinator, worker cards each with "owns" and "done when", a verifier for every 2–4 workers, sleeping workers at 0 tokens, and a monitor that only wakes when everyone is quiet | The swarm board: per-worker shard files, verifiers that re-run a sample and must match exactly, a sleeping state, and a stall monitor |
| [qwinsi0x](https://x.com/qwinsi0x/status/2128226615347834904), AI quant team (24 s) | A terminal "command center": 6 agents pitching in parallel, about 550 ideas, a 7-test kill funnel, survivors re-tested and demoted, a winners JSON | The six research families plus an evolver, the 7-test gate (ported from [roan-maverick/ai-trading-strategy-agents](https://github.com/roan-maverick/ai-trading-strategy-agents), MIT), re-validation with demotion, and `survivors.json` |
| [plusxbt](https://x.com/plusxbt/status/2128481483115421836), agent memory (26 s) | 413 memory files vs 9 files plus one dashboard; "dreaming" consolidation; Claude Code reads only the first 200 lines of MEMORY.md | A searchable SQLite FTS5 journal of every run, and a MEMORY.md "dream" that merges repeated facts and never exceeds 200 lines |

The Pulse four-sided square and the central funnel come from the earlier Pulse work. Here the funnel's rings are the
gate's seven tests. Particles are flung out at each ring in proportion to that test's real kill rate, so the
animation is the data.

### BetaList (trading, fintech, finance, AI topics; 25 launch pages read)

| Seen on BetaList | Idea | In TradeTrekLens |
|---|---|---|
| tickerseer: "Stock research that keeps score in public" | Public scorekeeping | Every survivor keeps `first_seen` and `last_validated`, demotions stay listed with a reason, and the journal can be searched |
| Critivest: "see why they match" | Explain each result | Every rejected idea names the first test it failed; "closest misses" show how many tests passed |
| AlphaRanks.ai: nightly scores | Scheduled runs | `tradetreklens run --forever --interval 3600` |
| PutFinder / VolaMint: "transparent, rules-based ranks" | No black box | Strategies are plain JSON rules and the gate thresholds are printed |
| Tradoshi / TakeJournal: risk before trading, rule checks | Risk first | The Dip Hunter card shows bags, deepest loss and locked capital next to the win rate |
| Deep Blue Alpha: whale tracker | Follow large money | Left to TOP, which already has bulk and block deals; TradeTrekLens reads TOP rather than duplicating it |

### Discord (Disboard, read through a browser because of the Cloudflare check)

Indian communities such as Hedger's Hub (Nifty, Bank Nifty, live NSE updates) and the larger options servers share
signals and digests inside Discord. TradeTrekLens therefore has `tradetreklens alert`, a digest made for Discord:
- it stays under 2,000 characters;
- it pings no one (`allowed_mentions` is empty and `@everyone` and `@here` are defused);
- it carries the disclaimer;
- it is a dry run unless you pass `--send` with `TRADETREKLENS_DISCORD_WEBHOOK` set.

It never claims a win rate on its own: the bag count is always next to it.

## Architecture

```
providers (TOP API → Yahoo → demo)  ──►  research.Run
                                          ├─ revalidate stored survivors   → demote on failure
                                          ├─ swarm.run_jobs (coordinator, workers, verifiers, monitor)
                                          │     └─ per symbol: brief → 6 agents propose → backtest → gate → evolve → gate
                                          ├─ diphunter.simulate (shared book over the universe, last 750 bars)
                                          ├─ memory: journal + dream → MEMORY.md (≤ 200 lines)
                                          └─ data/last_run.json, data/survivors.json
snapshot.build(last_run, memory) → /api/snapshot → web (four sides + gate tornado + panels)
```

- **Standard library only.** No NumPy and no pandas. Nifty 50 runs peak at about 220 MB; demo runs at about 50 MB.
- **No database lock.** TradeTrekLens reads TOP over its HTTP API, so it can run next to a TOP server that holds its
  DuckDB file.
- **Local and paper only.** The server binds 127.0.0.1, refuses path traversal and caps request bodies.

## The gate

A survivor must pass all seven tests:
1. at least 15 trades;
2. in-sample Sharpe ≥ 0.5 on the first 70% of history;
3. out-of-sample Sharpe ≥ 0.5 on the last 30%;
4. maximum drawdown ≤ 35%;
5. a positive Sharpe in at least 3 of 5 walk-forward slices;
6. still positive at 2× costs and slippage;
7. a Deflated Sharpe Ratio ≥ 0.90, measured against the independent ideas tried on that symbol.

For test 7, ideas are grouped by correlation, so tweaks of the same idea count as one trial.

Costs are about 12 bps of Indian delivery charges plus 5 bps of slippage per side.

Results on 3 Dec 2026 data:
- **Nifty 50 history, through TOP:** 1,619 ideas, 564 of them independent; **4 passed**. They are hypotheses about
  past data, to be tested forward, and are deliberately not named in posts or the Discord digest.
- **Demo:** zero survivors on the noise symbols. The one survivor is on a symbol with a planted edge, which is the
  behaviour wanted.

## Dip Hunter, honestly

The published rules never sell at a loss, so every closed lot is a win by construction, and a closed-lot win rate
says nothing about skill. On three years of Nifty 50 history, 9 positions were still under water at the end (the
deepest at −54%), with the book fully invested. The dashboard shows the open losses next to the closed-lot count,
and the Discord digest reports the open losses rather than a win rate.

## Framing rules

- TradeTrekLens is paper only and is not a broker: "Paper only · not a broker · not advice" is on the page header, on
  the dashboard square itself (so it is in every screenshot), in the README and in every digest.
- Demo data uses made-up names (`DEMO00` ...) and a "Demo index", so no screenshot or GIF shows a real stock.
- Strategies that pass the gate are called hypotheses about past data, never picks, and no post names a stock.

## Tests

The tests generate one `unittest` method per case, covering:
- indicators against brute-force references;
- metrics and DSR properties;
- backtest no-look-ahead;
- each gate test at its threshold;
- the Dip Hunter formulas;
- swarm grouping, plus the verifier and monitor behaviour;
- memory: the 200-line cap, deduplication and search;
- Discord limits and mention defusing;
- provider parsers, using Yahoo and TOP fixtures;
- snapshot validation;
- server routes and path-traversal refusal;
- the DOM ids the page relies on.

## Checks and balances on the square

`snapshot.balance()` runs inside `validate()`. Each pair in `snapshot.PAIRS` must have both cards, on the same side, with
the same live/down status: Nifty 50 and Sensex, FII and DII, Telegram and X, closed wins and open losses. NSE participant
OI is parsed only when both the FII and DII rows exist. The right side never shows an empty slot. After the hypotheses
it shows Trend, EMA gap, Volume, P/E (NSE `ind_close_all`) and Geo & news (Google News RSS, keyword counts only).

## Demo numbers and labels

`serve --demo` uses `context.demo()`: synthetic market cards that are labelled `demo`, need no network, and are
internally consistent (Nifty 50, Sensex and Bank Nifty move the same way). `--live-context` swaps in `context.gather()`
for real NSE/BSE, F&O and social numbers while the research run stays synthetic (`DEMOxx` names). The index cards show
one-year changes, so their short titles end in "1y" ("Nifty 1y", "Sensex 1y", "Bank Nifty 1y"). In big mode a title
that would not fit shrinks until it does, so the "1y" is never cut off.
