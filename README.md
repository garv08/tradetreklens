<h1 align="center">◈ TradeTrekLens</h1>

<p align="center">
  <a href="https://github.com/garv08/tradetreklens/actions/workflows/ci.yml"><img src="https://github.com/garv08/tradetreklens/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <img src="https://img.shields.io/badge/python-3.10%E2%80%933.13-7c5cff" alt="Python 3.10 to 3.13">
  <img src="https://img.shields.io/badge/dependencies-none-22d3ee" alt="No dependencies">
  <img src="https://img.shields.io/badge/paper%20only-not%20a%20broker-ffd166" alt="Paper only, not a broker">
  <img src="https://img.shields.io/badge/license-MIT-b026ff" alt="MIT">
</p>

<p align="center"><b>A neon research desk for NSE.</b> Six agents propose strategies, a seven-test gate kills the lucky
ones, the Dip Hunter shows the losses it never sells, a swarm board runs it, and a memory that dreams keeps the lessons.</p>

> **Paper only. Not a broker, not a tip service, not advice.** TradeTrekLens places no orders and connects to no
> broker. Anything that passes its gate is a hypothesis about past data, to be tested
> forward, and is never a stock pick.

<p align="center"><img src="docs/gate.gif" alt="The seven-test gate as a violet tornado: ideas enter at the top, and at each ring the share that fails that test is flung out" width="420"></p>

## See it in one step

```bash
pip install git+https://github.com/garv08/tradetreklens && tradetreklens serve --demo
```

This opens **http://127.0.0.1:8777** with a synthetic demo run already loaded (made-up `DEMOxx` names, about 10 seconds
to prepare, no network; the market cards are synthetic too, labelled `demo`). Add `--live-context` to put today's real
NSE/BSE, F&O and social numbers around the synthetic run. From a clone, the same command is `python -m tradetreklens serve --demo`. Press **Run research** to
run it again on real data.

<p align="center"><img src="docs/tradetreklens.png" alt="TradeTrekLens in big-type mode: NSE and BSE indices on top, F&amp;O with FII and DII and social (Telegram, X) on the left, past-data hypotheses and Nifty analysis on the right, the Dip Hunter at the bottom, and the seven-test gate in the middle" width="100%"></p>

## What it does

| Side | What you see | Where the idea came from |
|---|---|---|
| **Centre** | The robustness gate as a tornado: each ring is one test, labelled with how many ideas are left, and particles fall out at that test's real kill rate | [qwinsi0x](https://x.com/qwinsi0x/status/2128226615347834904), [ai-trading-strategy-agents](https://github.com/roan-maverick/ai-trading-strategy-agents) |
| **Top · NSE · BSE** | Nifty 50, Sensex and Bank Nifty change over one year (the cards say "1y", so nobody reads it as a one-day move), India VIX, and names above their 200-DMA | Pulse, your TOP desk |
| **Right · Hyp · Analysis** | Past-data hypotheses that passed all seven tests (out-of-sample Sharpe, Deflated Sharpe, demotions); spare slots are filled with Nifty analysis, never left empty: trend (EMA 20/50/200), EMA gap, volume surge, P/E · P/B · dividend yield from NSE, and a geopolitics and news count | qwinsi0x, NSE, Google News |
| **Bottom** | Dip Hunter: open losing positions, their deepest loss and the capital they lock, next to the closed-lot count | [TGweb3333](https://x.com/TGweb3333/status/2128437432928604174) |
| **Left · F&O · Social** | Next Nifty expiry and lot size, FII **and** DII index-futures long share, Telegram and X posts archived (with social calls scored against the Nifty) | NSE archives, [social-alpha](https://github.com/garv08/social-alpha) |
| **Panels** | The swarm board (coordinator, workers, verifiers, monitor), why ideas died, families, the Dip Hunter equity curve and open positions, memory search and MEMORY.md, closest misses | [Slonski_rt](https://x.com/Slonski_rt/status/2128223004031377907), [plusxbt](https://x.com/plusxbt/status/2128481483115421836), BetaList, Discord |

**Checks and balances.** Paired cards always appear together, on the same side, and both live or both down: NSE with BSE, FII with DII, Telegram with X, and closed wins with open losses. If one half is missing, the snapshot fails validation. News is shown as counts only; headlines are never shown.

Research notes, the frame-by-frame video analysis and the naming are in [docs/design.md](docs/design.md).

### What it found on past data

- **The gate is strict.** On Nifty 50 history to 3 Dec 2026, 1,619 ideas (564 independent) went in and **4 passed all seven tests**. Most died on in-sample Sharpe (712) or too few trades (516). On pure noise, nothing passes. The four are hypotheses to test forward: past data with costs, not a forecast and not a pick list.
- **The Dip Hunter's perfect record is an artefact.** The published rules never sell at a loss, so every *closed* lot is a win by construction. Over three years, 9 positions were still under water at the end (the worst at −54%), with the book fully invested. The dashboard puts that next to the closed-lot count, and so should anyone quoting it.

## Run it

Python 3.10 or newer, with no dependencies.

```bash
git clone https://github.com/garv08/tradetreklens && cd tradetreklens
python -m tradetreklens serve --demo                             # the UI with a synthetic run, in one step
python -m tradetreklens serve --demo --live-context              # same, with live NSE/BSE, F&O and social cards
python -m tradetreklens serve                                    # your own data: press "Run research"
```

| Data | How |
|---|---|
| `top` | Your local [TOP](https://github.com/garv08/Trade-Observability-Platform) desk on 127.0.0.1:8000, over HTTP (no DuckDB lock) |
| `yahoo` | The public chart endpoint, `SYMBOL.NS`, adjusted |
| `demo` | Deterministic synthetic bars with made-up names, for CI and first looks |
| `auto` | Tries top, then yahoo, then demo. The dashboard always says which one was used |

```bash
python -m tradetreklens run --provider top --workers 2           # Nifty 50: about 4 min, about 220 MB peak RAM
python -m tradetreklens run --forever --interval 3600            # re-test, demote, research, repeat
python -m tradetreklens dip --provider top                       # Dip Hunter book and today's ladder plans
python -m tradetreklens memory search demoted reversion          # search every run's journal
python -m tradetreklens memory dream                             # rewrite MEMORY.md (never more than 200 lines)
TRADETREKLENS_DISCORD_WEBHOOK=... python -m tradetreklens alert --send   # Discord digest: counts only, never a stock name
```

Add `?big=1` to the address (http://127.0.0.1:8777/?big=1) for big-type mode: about 2.5× text and short titles, made
for videos and posters.

The market context is aggregates only, never a stock: indices from your TOP desk (or Yahoo), F&O from NSE's public
archive files, and Telegram/X counts from social-alpha's `output/` folder (set `TRADETREKLENS_SOCIAL_DIR` to point
elsewhere). A source that is not reachable leaves its card saying "no data".

`data/survivors.json` is the output another program can read. Each strategy carries `first_seen` and
`last_validated`, and one that fails its re-test on fresh data moves to `demoted`, with the reason. The Discord
digest reports counts and families and never names a stock, so a post cannot be read as a tip.

## The gate

A strategy passes only if it clears all seven tests:
1. at least 15 trades;
2. in-sample Sharpe ≥ 0.5;
3. out-of-sample Sharpe ≥ 0.5, on the last 30% of history;
4. drawdown ≤ 35%;
5. positive in ≥ 60% of walk-forward slices;
6. still positive at 2× costs;
7. a Deflated Sharpe Ratio ≥ 0.90 against every independent idea tried on that symbol.

Costs are Indian delivery charges plus slippage, about 17 bps per side.

## Light on memory

It uses the standard library only, loads one symbol at a time, keeps three years of bars for the Dip Hunter book, and
reads TOP over HTTP. It was built and tested on a 3 GB laptop.

## Credits

- The robustness gate is ported from [roan-maverick/ai-trading-strategy-agents](https://github.com/roan-maverick/ai-trading-strategy-agents) (MIT); see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
- The ideas come from the posts linked above, by @TGweb3333, @Slonski_rt, @qwinsi0x and @plusxbt.
- The Deflated Sharpe Ratio is from Bailey and López de Prado (2014).

MIT licence. Made by [@0xgarv08](https://x.com/0xgarv08). Formerly NeonDalal; the old repository URL redirects here.
