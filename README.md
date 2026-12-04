<h1 align="center">◈ NeonDalal</h1>

<p align="center"><b>A neon research desk for NSE.</b> Six agents propose strategies, a seven-test gate kills the lucky
ones, the Dip Hunter shows its bags, a swarm board runs it, and a memory that dreams keeps the lessons. Paper only.</p>

<p align="center"><img src="docs/neondalal.png" alt="NeonDalal: market on top, survivors on the right, Dip Hunter at the bottom, the swarm on the left, and the seven-test gate as a violet tornado in the middle" width="100%"></p>

> Research tool, not advice. No broker, no order. A survivor is a hypothesis that beat luck on past data. It is not a promise.

## What it does

| Side | What you see | Where the idea came from |
|---|---|---|
| **Centre** | The robustness gate as a tornado: each ring is one test, labelled with how many ideas are left, and particles fall out at the real kill rate | [qwinsi0x](https://x.com/qwinsi0x/status/2128226615347834904) and [ai-trading-strategy-agents](https://github.com/roan-maverick/ai-trading-strategy-agents) |
| **Top** | Market: Nifty 1-year and 20-session change, names above their 200-DMA, median volatility, dip frequency | Pulse |
| **Right** | Survivors with their out-of-sample Sharpe and Deflated Sharpe, plus demotions | qwinsi0x |
| **Bottom** | Dip Hunter: closed-lot win rate next to bags under water, capital locked, book return, today's watch pool | [TGweb3333](https://x.com/TGweb3333/status/2128437432928604174) |
| **Left** | Swarm: workers, verifiers, agents, the best family, the monitor | [Slonski_rt](https://x.com/Slonski_rt/status/2128223004031377907) |
| **Panels** | The swarm board and its events, why ideas died, families, the Dip Hunter equity curve and bags, memory search and MEMORY.md, survivors JSON, closest misses | [plusxbt](https://x.com/plusxbt/status/2128481483115421836), BetaList, Discord |

Research notes, the frame-by-frame video analysis and the naming are in [docs/design.md](docs/design.md).

### Real results (Nifty 50, data to 3 Dec 2026)

- **Gate:** 1,619 ideas (564 independent) → **4 survivors**: MAXHEALTH dip hunter, BSE momentum, BEL trend ×2. Most ideas died on in-sample Sharpe (712) or trade count (516).
- **Dip Hunter, as published:** 372 lots closed, all of them won, book **+99.6%**. But **9 bags were under water** (the worst at −54%) and ₹10.4 L was locked. The perfect win rate comes from never selling a loser.

## Run it

Python 3.10 or newer, with no dependencies.

```bash
git clone https://github.com/garv08/neondalal && cd neondalal
python -m neondalal run --provider demo      # offline, about 10 s; one survivor, on a symbol with a planted edge
python -m neondalal serve                    # http://127.0.0.1:8777, then press "Run research"
```

| Data | How |
|---|---|
| `top` | Your local [TOP](https://github.com/garv08/Trade-Observability-Platform) desk on 127.0.0.1:8000, over HTTP (no DuckDB lock) |
| `yahoo` | The public chart endpoint, `SYMBOL.NS`, adjusted |
| `demo` | Deterministic synthetic bars for CI and offline use |
| `auto` | Tries top, then yahoo, then demo. The dashboard always says which one was used |

```bash
python -m neondalal run --provider top --workers 2           # Nifty 50: about 4 min, about 220 MB peak RAM
python -m neondalal run --forever --interval 3600            # re-test, demote, research, repeat
python -m neondalal dip --provider top                       # Dip Hunter book and today's ladder plans
python -m neondalal memory search demoted reversion          # search every run's journal
python -m neondalal memory dream                             # rewrite MEMORY.md (never more than 200 lines)
NEONDALAL_DISCORD_WEBHOOK=... python -m neondalal alert --send   # Discord digest; dry run without --send
```

`data/survivors.json` is the output any bot can read. Survivors carry `first_seen` and `last_validated`, and a
survivor that fails its re-test moves to `demoted`, with the reason.

## The gate

A survivor passes all seven tests: at least 15 trades, in-sample Sharpe ≥ 0.5, out-of-sample Sharpe ≥ 0.5 (on the last
30% of history), drawdown ≤ 35%, positive in ≥ 60% of walk-forward slices, still positive at 2× costs, and a Deflated
Sharpe Ratio ≥ 0.90 against every independent idea tried on that symbol. Costs are Indian delivery charges plus
slippage, about 17 bps per side.

## Light on memory

It uses the standard library only, loads one symbol at a time, keeps three years of bars for the Dip Hunter book, and
reads TOP over HTTP. It was built and tested on a 3 GB laptop.

## Credits

- The robustness gate is ported from [roan-maverick/ai-trading-strategy-agents](https://github.com/roan-maverick/ai-trading-strategy-agents) (MIT); see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
- The ideas come from the posts linked above, by @TGweb3333, @Slonski_rt, @qwinsi0x and @plusxbt.
- The Deflated Sharpe Ratio is from Bailey and López de Prado (2014).

MIT licence.
