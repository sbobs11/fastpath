# GROK adversarial review of FastPath

**Produced by:** GROK  
**Date:** 25 Dec 2026  
**Scope:** Read-only review of FastPath against the JJ Simon corpus.  
**Corpus:** The JJ Simon corpus itself is not in this repository.

---

# FastPath vs JJ Simon: adversarial and design review

**For:** Steve Stewart  
**Scope:** Read-only review of the FastPath app against the JJ Simon prop-trading corpus. No application code was changed.  
**Date:** 25 Dec 2026  
**App judged:** FastPath workstation as implemented in `/agent/repos/fastpath` (Live Watch + Configure). Docs were used only as a map; findings below are from actual code and UI behavior.  
**Corpus used:** `docs/jj-simons-yt-extract/README.md`, `notebook_bundle/01_Master_Playbook.md`, `02_Topic_and_Setup_Deep_Dive.md`, `03_Contradictions_and_Evolution.md`, plus targeted `notes/` and `ytkb.db` checks.

This review is written for a novice trader with strong technical skill and average math/stats skill, whose goal is to follow JJ Simon’s rules and later scale across many prop accounts.

---

## Direct answers

### 1. Can a novice use FastPath to follow JJ Simon’s strategy correctly?

**Not yet, if “correctly” means live session timing, setups, entries, stops, targets, and the rules he treats as non-negotiable.**

The app already contains a JJ Simon playbook and a JJ Simon 50K eval profile. Those pieces encode several real rules: opening-drive continuation, fair-price reversion, 25/38 vs 50/76 brackets, displacement candles, a 15-point minimum extension, a 15-minute opening-drive expiry, HITL (the app never sends a live order), and some eval guardrails.

The workstation a novice actually uses does **not** run that playbook against a live 9:30–11:00 session. Live Watch evaluates canned replay fixtures. The default replay mode is “Test Scenario’s Own Detector,” so clicking “Replay Clean MNQ ORB” runs a 15-minute opening-range breakout, even while the JJ Simon playbook is armed. The 11:00 ET cutoff stored on the JJ Simon profile is skipped on the normal UI evaluation path. Confidence is shown as a percent even though it is a hand-tuned score, not a measured win rate.

A careful user who stays on one JJ Simon eval account, only replays the two JJ fixtures, copies MNQ brackets by hand, and personally enforces 11:00 / 4 trades / 2 losses can practice pieces of the method. That is not the same as the app keeping a novice inside the strategy.

### 2. Where does the app encode, omit, soften, or contradict those rules?

See the ranked findings. Short version:

- **Encoded:** JJ playbook detectors, 25/38 and 50/76, displacement definition, 15-point unfair-extension floor, opening-drive 15-minute window, indecisive opening-candle skip, no layering while a position is red, EOD vs intraday vs static drawdown modes, HITL copy-bracket flow.
- **Omitted:** live bar-close loop in the UI, automatic 8:30 expected-news playbook, unexpected-news detection, 1-minute confirmation as the default, session-transition breakeven, payout harvest workflow, eval-challenge simulation, sample-size gate, daily counter reset.
- **Softened:** 11:00 cutoff (profile field exists; UI path does not apply it), funded size cut (0.75x/0.90x instead of 50%), consistency (only near the eval target), news blackout (YAML field exists; evaluate-close never loads a calendar), session-anchor requirement (off by default).
- **Contradicted:** default replay trains ORB/VWAP/bull-flag; “All 5” mixes those with JJ setups; History leads with win rate; suitability/confidence numbers look like probabilities.

### 3. Can the same strategy be run across many prop accounts without mixing risk profiles, drawdown rules, consistency rules, payout constraints, or daily loss limits?

**The data model can keep profiles separate. The current product path does not make that safe for a novice.**

Each account can point at its own `RuleProfile`. The evaluator can size and skip per account. That is the right architecture.

In practice:

- Default mode is one active account.
- “Load 4 Accounts” / “1-Click: Load 4 Accounts & Run Opening Drive” seeds Topstep, Bulenox, and MFFU profiles that are **not** the JJ Simon eval profile: `$150` risk instead of `$500`, no 11:00 cutoff, no 4-trade cap, no 2-loss stop.
- Those demo accounts also mix eval and funded stages, EOD and intraday trailing, and 50% vs 40% consistency caps.
- Copying one MNQ plan across firms is easy. The corpus itself disagrees on whether copy trading is allowed.
- Daily loss, consistency, and payout fields exist, but several are incomplete or only fire in narrow stages.

Scaling now would mix rulebooks unless every account is manually given a verified, firm-specific profile **and** the JJ session rules.

### 4. Where would average math and stats skill cause a wrong decision?

The dangerous numbers are the ones that look precise:

- **“74% calibrated confidence”** is not a 74% chance the trade wins.
- **Win rate** after a handful of logged trades is not evidence the strategy works. JJ’s own material says a ~33% win rate can still be profitable at 1:1.5, and that you need hundreds of trades before judging.
- **`$500` risk on a `$2,000` drawdown** is 25% of the real account. Two losses are half the eval. Four losses end it.
- **NQ vs MNQ:** one NQ point is `$20`; one MNQ point is `$2`. A 25-point NQ stop is `$500` per contract. A fat-finger from MNQ to NQ is a 10x size error.
- **Drawdown remaining** in the app can disagree with the firm dashboard because EOD high-water marks update as soon as a win is logged.
- **Brier score** in History is easy to misread. A low Brier score would mean the probability forecasts matched outcomes. Today the “probabilities” are heuristics, so Brier is not a calibration certificate.
- **Risk of ruin** is not computed. The playbook’s formula `(1 − payout probability)^N` is the chance that **all N attempts fail**, not a full ruin model. Using it as “risk of ruin” understates path risk, fees, and correlated copy-trade losses.

### 5. What is the most likely way this app causes the trader to blow an eval or a funded account?

**The novice treats FastPath as a live JJ Simon copilot, takes the green verdict card as a high-probability trade, and sizes from the plan.**

The most likely sequence:

1. Live Watch is armed, but the user is actually replaying fixtures or later feeding incomplete bars.
2. A card appears with Grade A/A+ and ~70–80% “calibrated confidence.”
3. The plan says buy/sell N MNQ with a 25- or 50-point stop. The user copies it, or worse copies it onto several accounts, or selects NQ.
4. The 11:00 cutoff does not fire on the UI path. Midday UI text even talks about a 2× BOS rule, which the corpus reserves for a different, more advanced case.
5. Losses are not logged, so the 2-loss stop and 4-trade cap never trip.
6. After two `$500` losses the eval has `$1,000` left. A third similar trade, or one NQ-sized mistake, finishes the `$2,000` buffer.

A second path is quieter: the user loads the 4-account demo, thinks the matrix is “the same strategy, tailored,” and trades Topstep/Bulenox/MFFU rules that are not the JJ eval profile.

HITL prevents the **app** from sending the order. It does not prevent the **trader** from typing the plan into TopstepX, Tradovate, or NinjaTrader.

---

## What already fits the strategy

These are real, code-backed fits. They are useful. They are not sufficient.

1. **Human-in-the-loop, non-execution.** Watchman plans are locked for manual review. The live evaluator sets `order_ticket_draft` to empty and the UI hands off a copyable bracket. The app does not route live orders.
2. **Default single-account start is the JJ Simon 50K eval profile** (`prop_jjsimon_50k_eval`): `$50,000` start, `$2,000` EOD trailing drawdown, `$3,000` target, `$500` default risk, 1.5R eval target, 11:00 cutoff field, 4 trades/day, 2 consecutive losses, MNQ-friendly micro caps.
3. **Default playbook is JJ Simon Full Session:** `opening_drive_bos` + `fair_price_reversion`. That matches the core NY AM structure in the Master Playbook: continuation early, reversion back to fair price after.
4. **Volatility brackets.** For MNQ/NQ, opening range under 25 points uses a 25-point stop; 25 points or more uses 50. Target R on those patterns is 1.52, which is 38/25 and 76/50. ATM hints exist for 100/152 ticks and 200/304 ticks.
5. **Half-size on wide opens happens automatically if dollar risk stays `$500`.** A 25-point MNQ stop is `$50` per contract → 10 contracts. A 50-point stop is `$100` → 5 contracts. That matches “cut size in half” when the risk budget is held constant.
6. **Displacement candle rule** matches the deep dive: current body larger than the prior body, and close beyond the prior wick in the trade direction.
7. **Fair-price reversion requires at least 15 NQ/MNQ points of extension** and a displacement or break of structure. Blind fades are rejected.
8. **Opening-drive continuation expires after 15 minutes** and skips an indecisive opening candle.
9. **Unexpected-news toggle** can veto fair-price fades. That matches “do not fade unexpected repricing,” when the user actually turns it on.
10. **Layering is blocked while an open position is in unrealized loss.**
11. **Drawdown modes exist:** EOD realized, intraday unrealized, and static. Intraday trailing can ratchet from peak unrealized profit, which is the path-dependency JJ warns about.
12. **Per-account profiles and stages exist:** eval fresh, eval near target, funded building buffer, funded near floor, funded payout ready. Near-target evals downsize. Payout-ready accounts skip new trades.
13. **MNQ is the default symbol.** NQ can downshift to MNQ when the dollar budget cannot fit a mini.
14. **Proof records** store the bars and detector trace, which is the right audit trail if the user later journals properly.

---

## Ranked findings

Rank is by how badly the gap can hurt an eval or funded account, not by how easy it is to fix.

### 1. Critical — Live Watch is a fixture replay desk, not a live JJ session

**What the app does.** Live Watch evaluation always sends a `fixture_id`. The buttons are “Replay High-Vol Opening Drive,” “Replay Fair Price Reversion,” “Replay Clean MNQ ORB,” and similar. The frontend evaluate request has no live-bar payload. IBKR poll exists on the backend and defaults to `orb_15m`; the UI never calls that poll. Session-bar APIs exist; Live Watch does not drive them.

**Why it hurts.** A novice can spend a week “trading” December 18, 2026 fixture bars, log wins from planned targets, and believe the method is working. JJ’s edge is session timing on live NQ/MNQ. Replay skill is not eval skill. There is also no automatic scan at 9:30, 9:31, … 11:00.

**Corpus.** Master Playbook: 90-minute NY window, 9:30–11:00 ET. Deep dive: continuation only in the first 5–15 minutes; reversion after that, still inside the morning window. Note `undated_3L8xdh3oPm4.md`: 1-minute chart, or 5-minute only for low-volume sessions.

### 2. Critical — The 11:00 ET cutoff is stored, then skipped on the UI path

**What the app does.** `prop_jjsimon_50k_eval.yaml` sets `session_cutoff_time_et: "11:00"`. The account evaluator blocks new entries from 11:00 to 17:00 ET **only if** `clock_utc` is passed in. `/api/evaluate-close` passes `payload.clock_utc`. The UI request type has no `clock_utc` field and does not send one. Pattern detection uses the last bar’s timestamp, so a fixture stamped 10:05 ET still looks like morning. The offline fallback evaluator never checks `session_cutoff_time_et` at all.

Backend tests prove the cutoff works **when a clock is supplied**. That is not the path Live Watch uses.

**Why it hurts.** After 11:00, JJ’s core rule is stop. Midday mean reversion is the chop that eats the remaining eval buffer. The Live Watch session badge even labels midday as “2×BOS Rule,” which nudges the user to keep trading.

**Corpus contradiction — do not pick a silent winner.**  
- Master Playbook and notes such as `undated_7UXiI2arAlQ.md` and `undated_UVKVSWKFlvo.md`: stop at 11:00 AM ET.  
- `03_Contradictions_and_Evolution.md`: later videos allow trading past 11:00 **only** for managers of about 10–15 funded accounts, and only with double break-of-structure confirmation (`AoOlBZ09BKM`).  
- Resolution note in that file: hard 11:00 cutoff applies to standard single/dual account execution.

For Steve, a novice on one or a few accounts, the recommendation is the hard 11:00 stop. The app currently implements the advanced exception in the fair-price detector (`is_post_11am_rth`) and fails to implement the novice cutoff on the UI path.

### 3. Critical — One-click multi-account demo mixes rulebooks

**What the app does.** “Load 4 Accounts” seeds:

| Demo account | Profile | Stage | Drawdown mode | Default risk | 11:00 / 4 trades / 2 losses |
|---|---|---|---|---|---|
| Topstep 50K Fresh | `prop_topstep_50k` | EVAL_FRESH | EOD | $150 | none of these |
| Topstep 50K Near Target | `prop_topstep_50k` | EVAL_NEAR_TARGET | EOD | $150 | none of these |
| Bulenox 50K Funded Shield | `prop_bulenox_50k` | FUNDED_NEAR_FLOOR | **intraday** | $150 | none of these |
| MFFU 50K Payout Ready | `prop_mffu_50k` | FUNDED_PAYOUT_READY | EOD | $150 | none of these |

The JJ Simon profile is not in that demo. Seeded routing becomes `multi_account_tailored` with a correlated-account cap of 2 and a `$350` portfolio risk cap.

**Why it hurts.** The same setup can be actionable on an EOD eval and a trailing funded account with different size, different skip rules, and no JJ session stops. A novice who wanted “the same strategy on many accounts” gets four different products. Intraday trailing on Bulenox can lock a higher floor after an open winner that later comes back to breakeven — the exact path-dependency in the Master Playbook.

**Corpus.** JJ sizes evals and funded accounts differently, and treats trailing vs EOD as different games. Copy-trading guidance conflicts (see contradictions below). Until profiles are firm-true and session rules travel with every account, multi-account mode is how a single bad read becomes several breached accounts.

### 4. Critical — `$500` eval risk is 25% of the real account, and NQ/MNQ mix-up is 10x

**What the app does.** JJ eval default risk is `$500`. MNQ point value is `$2`. Standard 25-point stop → `$50` per MNQ → 10 MNQ. Daily loss on the profile is `$1,000` (two full losses). Max trailing drawdown is `$2,000` (four full losses). The UI can show NQ. NQ point value is `$20`.

**Why it hurts.** JJ’s eval model is intentionally aggressive because the eval fee is the planned loss. A novice with average math skill sees “`$50,000` account” and underestimates that the usable buffer is `$2,000`. Two undisciplined losses leave one more full-size try. One NQ contract with a 25-point stop is already `$500`; two NQ contracts is `$1,000`. The deep dive explicitly warns about confusing NQ minis with MNQ micros.

**Corpus.** Master Playbook: evals risk about `$500` to target `$750` on a `$2,000` / `$3,000` account, to leave 4–5 attempts. Deep dive: a nominal `$50,000` funded account has about `$2,000` of real risk buffer. Note `undated_wsKx7L9EJys.md` also cites wider eval risk ranges (`$500`–`$2,000`) on some 50K products — another corpus spread, not a reason to size up casually.

### 5. High — “Calibrated confidence” is a heuristic score shown as a win probability

**What the app does.** Stage 0 writes probabilities such as 0.68, 0.74, 0.78, 0.79 from grade/RVOL/displacement rules. Stage 1 blends in a VWAP/trend alignment score. The verdict card prints `74% calibrated confidence`. Suitability is `min(0.98, max(0.50, probability + 0.16))`, so a 0.74 setup can show as ~0.90 suitable. History then computes a Brier score from those predicted probabilities vs logged wins/losses.

**Why it hurts.** Average stats skill reads 74% as “this trade wins 74% of the time.” JJ’s eval math is built around 1:1.5 reward-to-risk, where a win rate near 40% can still pass, and a 33% win rate can still be +EV. A novice who only takes “high confidence” cards, or who sizes up because the card says 79%, is using a number the app has not measured.

The probabilities are also **not** the chance of passing the eval. Passing depends on the sequence of +1.5R / −1R results against a trailing floor, not on one trade’s score.

**Corpus.** Deep dive: do not confuse trade win rate with prop-firm profitability; never judge a strategy on small samples. Master Playbook: process over short-term win rate, 200–500 trade sample. Deep dive separately says 250–500. Those two sample-size floors are close but not identical.

### 6. High — Stop-rules only work if every live trade is logged, and daily counters never reset

**What the app does.** `trades_taken_today` and `consecutive_losses_today` increment when an outcome is recorded as taken. The 4-trade cap and 2-loss halt read those counters. There is no session-date rollover in the account evaluator or outcome route. Logging WIN/LOSS from the UI uses **planned** reward and planned dollar risk, with zero slippage and zero fees.

**Why it hurts.** If the user trades in TopstepX and forgets to log, FastPath still thinks the day is unused. The 2-loss “trend day” stop never fires. If the user logs, the counters can still be sitting at 4 the next morning and block a valid session — or the user may zero them by hand and also zero a real losing streak. Planned P&L can show a clean −1R / +1.5R journal that the broker statement does not match.

**Corpus.** Master Playbook: stop after 2 consecutive failed reversion entries, or after modifying a stop mid-trade. Deep dive: 1–4 trades max per account session. Those rules only protect the account if the day’s trade list is complete and true.

### 7. High — Default replay mode ignores the armed JJ playbook

**What the app does.** `simScope` defaults to `scenario_detector`. Playbook mode runs only if the user switches to “armed playbook” **and** more than one pattern is armed. Replay buttons also force the scenario’s own detector (`orb_15m`, `vwap_reclaim`, `bull_flag`, etc.). Configure offers Classic Momentum and All 5, which arm ORB, VWAP reclaim, and bull flag.

**Why it hurts.** JJ’s corpus rejects retail indicator trading as the core method. A novice who leaves defaults on, or who clicks the ORB/VWAP/flag replay buttons, is practicing a different strategy while the header still says JJ Simon Full Session is available. ORB uses VWAP alignment and structural stops, not 25/38. Those stops can be tighter or wider than the JJ bracket, which changes dollar risk.

**Corpus.** Master Playbook: Fair Price Theory, session opening ranges, news repricing; “rejects retail technical indicators.” VWAP rebound and bull flag are FastPath presets, not JJ Simon setups.

### 8. High — Consistency is only guarded near the eval target

**What the app does.** `SKIP_CONSISTENCY_GUARD` runs only in `EVAL_NEAR_TARGET`. The cap is `profit_target_usd * consistency_cap_pct`. On the JJ profile that is 50% of `$3,000` = `$1,500`. Two full 1.5R winners at `$500` risk are about `$1,500`. After the first winner, remaining-to-target is still above the `$500` near-target threshold, so the account can stay `EVAL_FRESH` and take another full-size trade.

**Why it hurts.** A consistency breach can fail an eval or block a payout even when the profit target is hit. The app can let a fresh eval print a day that is too large a share of total profit, then only start caring when `$500` remains.

Firm consistency rules also differ: some caps are a percent of **total profits**, some of the **profit target**, some apply on funded payouts rather than the combine. The YAML number is not a substitute for the firm’s current rule sheet.

**Corpus.** Deep dive: compute the daily consistency dollar cap **before** trading and keep the day’s winning target under it. Note `undated_MVP7X-3v8xk.md`: avoid winning more than half the profit target in one day.

### 9. High — News rules are manual, incomplete, and easy to invert

**What the app does.**

- Expected 8:30 reversion is not a first-class playbook. Session boundaries include 08:30, but Live Watch premarket text says ORB / opening drive / fair price “anchor at the 09:30 ET RTH Open.”
- Unexpected news is a user toggle: “Simulate Shock News Drift.” If it stays off, the detector will still fade a shock move.
- Profiles set `news_blackout_minutes: 5`, but evaluate-close never passes a catalyst calendar, so the blackout never runs.
- Fair-price logic can **relocate** the anchor to a later consolidation box after a 15-point displacement. That is closer to “new fair price after unexpected news,” but it can also move the target off the 9:29/9:30 anchor on an ordinary open.

**Why it hurts.** Fading unexpected news is a classic eval killer. Missing the 8:30 expected-news reversion is a missed JJ setup, which is less immediately fatal but means the app is not the full method. Auto-relocating fair price can make a “reversion to the open” trade into a different trade.

**Corpus.** Deep dive: expected red-folder news → revert to the 8:29 body; unexpected news → do not fade, wait for post-news consolidation, then continuation. Note `undated_8lbkj0PF1uM.md` is the news playbook. Master Playbook treats this distinction as a core principle.

### 10. High — Session anchor is optional, so a late start can invent a fake 9:30 open

**What the app does.** `requireSessionAnchor` defaults to **false**. If bars do not include a recognized open (09:30, 08:30, 18:00, 20:00), detectors can treat the first bar as the session open. There is a “Simulate 09:45 ET Late Start” control and an override form, but the safe requirement is off unless the user turns it on.

**Why it hurts.** Fair price and the 25 vs 50 bracket both depend on the true open. A 10:20 first bar used as “the open” produces the wrong anchor, the wrong extension, and possibly the wrong stop width. That is enough to take a 50-point-risk trade with 25-point-risk size, or the reverse.

**Corpus.** Deep dive: mark the 9:29 body or the session open. Note `undated_7UXiI2arAlQ.md`: 9:29 AM candle body is the fair-price benchmark.

### 11. Medium — Default timeframe is 5-minute; JJ’s confirmation is usually 1-minute

**What the app does.** Live Watch defaults to `5m`. Displacement and BOS are computed on whatever bars are loaded. The 15-minute opening-drive window on 5-minute bars is only three candles.

**Why it hurts.** A 5-minute displacement is a coarser event than a 1-minute displacement. The novice can enter later, with a worse price, while still using a fixed 25-point stop. That silently worsens reward-to-risk.

**Corpus contradiction.** Note `undated_3L8xdh3oPm4.md`: 1-minute chart, or 5-minute for low-volume sessions. Note `undated_KN7j6NXXAio.md`: 1-minute chart. Deep dive: lower-timeframe BOS and displacement. The app’s 5-minute default is the exception case, not the main case.

### 12. Medium — Funded sizing and targets drift away from the corpus

**What the app does.** On `FUNDED_BUILDING_BUFFER`, risk is 0.75x, or 0.90x on A+, with 1.75R or 2.0R targets. On `FUNDED_NEAR_FLOOR`, risk is 0.35x and size is capped at 1 contract. `FUNDED_PAYOUT_READY` skips all new trades. JJ eval profile `min_reward_to_risk` is 1.2, so clamped targets can fall below 1.5R.

**Why it hurts.** The deep dive says cut funded size by **50%** versus eval size until the profit buffer is **1.5× max drawdown**. 0.75x is a smaller cut. Raising funded targets to 2.0R may match the contradiction file’s “asymmetric funded targets” note, but it is not the 25/38 eval model, and it is not labeled as a corpus disagreement in the UI.

Payout-ready skip is conservative. It does not implement “request payout immediately, withdraw 50%, keep 50% as buffer.”

**Corpus contradiction.** `03_Contradictions_and_Evolution.md`: rigid 25/38 is for standard evals; 75–250 point targets appear in funded / trend-run discussions. Do not apply funded asymmetric targets to evals, and do not assume 2.0R is required on every funded trade.

### 13. Medium — EOD high-water mark updates as soon as a win is logged

**What the app does.** On a taken outcome, `high_water_mark_usd = max(old HWM, new balance)` for every profile, including `eod_realized`. Remaining drawdown then shrinks immediately.

**Why it hurts.** This is conservative for “how much can I still lose in the app,” so it is less likely to blow the account by itself. It **will** disagree with a true EOD firm, where the floor updates at the 4:00 PM ET close. A novice comparing FastPath to TopstepX can think the firm is wrong, or can stop trading a valid EOD eval because the app already trailed. Teaching the wrong drawdown clock is how people later ignore a real trail.

**Corpus.** Master Playbook and deep dive: EOD drawdown updates at the 4:00 PM ET close; intraday trailing follows unrealized peaks tick by tick.

### 14. Medium — History leads with win rate and has no sample-size brake

**What the app does.** History shows Win Rate, Avg R, Net PnL, Brier, and Stage-1 veto count. There is no “need 250+ trades” warning, no eval pass/fail simulator, and no risk-of-ruin or bankroll calculator.

**Why it hurts.** After 8–20 logged trades, a 60% win rate looks like proof. JJ’s process is the opposite: ignore short-term win rate, judge EV and eval pass rate over a large sample, and simulate whole challenges under firm rules.

**Corpus.** Deep dive: simulate at least 50 complete evaluation challenges; do not judge under 250 trades. Master Playbook: 200–500 trades. Note `undated_MtBZeAkYH8Q.md`: minimum 250 trades.

### 15. Medium — Several non-negotiable execution rules live only in the trader’s hands

Because FastPath is HITL, these corpus rules are **not enforced** after the copy-bracket step:

- Hard stop and target on the platform; no mental stops.
- Do not move the target farther away.
- Do not exit early and wreck the 1:1.5 expectancy.
- Move stop to breakeven when a new session opens while a trade is still on.
- Do not layer while red (the app can block a **new plan**; it cannot stop a manual add in the broker).
- Set a hard daily loss limit in the broker, not only in FastPath.

The app can remind. It cannot make the platform obey.

### 16. Lower — Evening, Asian, Friday-close, and 2:00 PM playbooks are incomplete

Detectors recognize 18:00 and 20:00 opens, and the fair-price YAML mentions those anchors. Live Watch overnight text still says setups measure against the 09:30 RTH open. Friday 15:00–16:00 reversion and the 14:00 FOMC window are not first-class. The JJ profile’s 11:00 cutoff, **when it works**, blocks 11:00–17:00 and would still allow evening trades after 17:00 — but the UI path does not apply that cutoff anyway.

This is lower rank for Steve’s stated goal (implement the NY AM method and scale evals). It becomes important if he later copies JJ’s overnight material.

### 17. Lower — Legacy percent-of-equity risk path still exists in the backend

The older `RiskEngine` sizes from `risk_per_trade_pct` of current equity and defaults `min_reward_to_risk` to 2.0. The live workstation uses `RuleProfile` dollar risk instead. If a later tool or MCP path uses the legacy engine with `prop_firm_50k.yaml` (0.5% of `$50,000` = `$250`, min R:R 2.0), it will both undersize vs JJ’s `$500` eval model and reject 1.5R trades. This is not the Live Watch default. It is a trap if someone “just uses the risk API.”

---

## Corpus contradictions that change the recommendations

These are unresolved in the corpus. The review does **not** pick a winner. It says which side is safer for Steve **right now**, and why.

| Topic | Side A | Side B | Why it matters for FastPath |
|---|---|---|---|
| 11:00 cutoff | Hard stop at 11:00 ET (`01_Master_Playbook.md`; `7UXiI2arAlQ`; `8lbkj0PF1uM`) | After 11:00 allowed for ~10–15 funded accounts with double BOS (`03_...`; `AoOlBZ09BKM`) | App detector allows post-11:00 reversion with double BOS. UI path does not enforce the JJ profile cutoff. For a novice, treat 11:00 as a hard stop until the corpus conflict is explicitly chosen. |
| Trades per day | Older: 1 trade/day (`aBVn6IUAjnM`); deep dive: 1–4 max | Later: 10–30+ trades across many accounts (`C-_0QhKZmA4`, `KN7j6NXXAio`) | JJ profile uses 4. Contradictions file says 1-trade rules are for novices on one funded account. Do not “unlock” high frequency because a later video allows it. |
| Copy trading | Forbidden, especially under `$10k` bankroll or mixed sizes (`wsKx7L9EJys`, `XhsbfEdJBAc`) | Encouraged across 3–10+ identical evals at high income (`VY-bO35-tjE`, `AoOlBZ09BKM`) | Multi-account matrix can become copy trading. For Steve now, do not copy one plan across firms. |
| Stops/targets | Rigid 25/38 (or 50/76) | Asymmetric 75–250 point targets; 12.5-point stops with more contracts; 50/75 on 150K accounts (`Lep139B5EbU`) | Keep evals on 25/38 or 50/76. Do not let funded 2.0R logic leak into evals. |
| Continuation window | Deep dive: first 5–15 minutes | `3L8xdh3oPm4`: first 0–10 minutes; `KN7j6NXXAio`: first 5 minutes | App uses 15 minutes. That is the loose end of the range. |
| Vol-bracket trigger | Playbook: opening candle **range** > 25 points | Note `xTxrtFKlQfc`: opening candle **body** > 25 points | App uses high−low range. A 26-point range with a small body would widen the stop even if the body rule would not. |
| Fair-price anchor | 9:30 open / session open | 9:29 (or 8:29) candle **body** (`7UXiI2arAlQ`, `8lbkj0PF1uM`) | App uses the pre-open bar midpoint when the prior bar is within 15 minutes; otherwise the open bar’s open. That is an approximation of the body rule. |
| Sample size | Master Playbook: 200–500 trades | Deep dive / `MtBZeAkYH8Q`: 250–500 | Either floor is far above what History can currently show. |
| Eval risk dollars | Master Playbook: about `$500` to `$750` | `wsKx7L9EJys`: `$500`–`$2,000` on some 50K evals | `$500` is the conservative JJ-eval default already in the profile. Do not treat `$2,000` as a starting size. |

Other corpus items that are easy to misuse even without a contradiction:

- Playbook risk-of-ruin formula `(1 − P)^N` is “all attempts fail,” not a full bankroll-ruin model.
- “Pass rate 25% → `$400` cost per funded account” is arithmetic, not a promise that Steve’s pass rate is 25%.
- Overnight grid / DLL-as-stop material is a different operating mode from the NY AM bracket method.

---

## Math traps, in plain language

**Drawdown.** Usable risk on the default eval is `$2,000`, not `$50,000`. `$500` per trade means four full losses end the eval. The daily `$1,000` pause is two full losses.

**1:1.5.** Risk `$500` to make `$750`. You can be wrong more often than right and still pass, **if** losers stay at −1R and winners stay at +1.5R. Early exits, moved targets, and skipped stops destroy that math.

**Confidence vs win rate vs pass rate.** These are three different numbers. The card shows the first. History shows the second. The eval cares about the third.

**Sample size.** Ten replay trades tell you almost nothing. JJ’s floor is hundreds of trades, plus whole-eval simulations.

**Copying size.** Ten MNQ on one account is `$500` risk. The same click on five accounts is `$2,500` of correlated risk. If the read is wrong, five evals can die together.

**NQ vs MNQ.** Multiply points by `$20` vs `$2` before every order. The deep dive lists this as a fat-finger trap.

**Consistency.** A great morning can still fail a 50% rule. `$1,500` on a `$3,000` target is the JJ-profile cap; some firms use 40% or 20%. Check the firm, not the YAML nickname.

**EOD vs trailing.** On intraday trailing, an open winner that comes back to breakeven can permanently raise the floor. On EOD, that same path may not. Using one mental model for both account types is how funded trailing accounts die.

---

## Prioritized changes

Do not implement these in this review. This is the order that most helps Steve implement and later scale the strategy.

1. **Make Live Watch run the armed JJ playbook on real or buffered session bars, on a clock.** Until that exists, label the current screen as replay-only so fixture results cannot be mistaken for a live session.
2. **Enforce the 11:00 ET hard stop on the same path the UI uses**, including offline fallback. Keep post-11:00 double-BOS as an explicit advanced mode, not the novice default. The corpus disagrees; the novice resolution in `03_Contradictions_and_Evolution.md` is the hard cutoff.
3. **Stop defaulting replay to “scenario’s own detector.”** If JJ Simon Full Session is armed, ORB / VWAP / bull-flag buttons should not silently switch the strategy.
4. **Turn on “require session anchor” by default** for opening-drive and fair-price. Refuse to score if the 9:29/9:30 (or chosen session) bars are missing.
5. **Rename confidence in the UI** to something like “setup score (not a win probability).” Show sample size next to win rate. Hide or heavily qualify Brier until scores are actually calibrated.
6. **Make daily counters honest:** reset on the ET session date, require outcome logging before the next plan, and record actual fill/exit rather than planned 1.5R / −1R.
7. **Apply consistency from the first trade of the day**, using each firm’s real rule (percent of profits vs percent of target), not only in `EVAL_NEAR_TARGET`.
8. **Keep multi-account off until every account has a verified firm profile** that includes that firm’s drawdown mode, daily loss, consistency, payout, and the JJ session stops. Remove or quarantine the mixed 4-account demo from the novice path.
9. **Add a hard NQ/MNQ confirmation** on the copy-bracket step, with dollar risk in large type.
10. **Wire news as two explicit modes:** expected 8:30 reversion vs unexpected-news no-fade. Do not rely on a simulation toggle. If a firm bans news trading, that belongs on the firm profile.
11. **Default JJ confirmation to 1-minute bars**, with 5-minute as an explicit low-volume option, matching the corpus notes.
12. **Add an eval-challenge simulator** (pass/fail under that account’s trailing/EOD/daily rules) before any scale-up. Do not add a risk-of-ruin number until the formula is defined in plain language.
13. **Encode funded rules as a separate profile:** 50% size until 1.5× drawdown buffer, stricter confirmation, payout state that tells the user to withdraw rather than only skipping trades.
14. **Verify every YAML firm number against the firm’s current rule sheet** before trusting Topstep / MFFU / Bulenox presets. This review did not treat those YAML files as live firm truth.

---

## Bottom line for Steve

FastPath already has a serious JJ Simon sketch: the right two setups, the right brackets, HITL, and a 50K eval profile that looks like the playbook. The workstation still behaves like a replay-and-score demo. The gaps that can blow an account are operational: no live session loop, 11:00 not actually enforced on the UI path, confidence that looks like a win rate, `$500` risk on a `$2,000` buffer, and a one-click multi-account demo that mixes firms and stages.

Use it, for now, as a **manual checklist and bracket calculator on one eval**, with the JJ playbook forced on, MNQ only, hard stop at 11:00 by your own clock, every trade logged, and no copy-trading. Do not scale it across prop accounts until the session clock, firm profiles, and logging are real.
