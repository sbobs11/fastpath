"""Deterministic generator for golden 5m CME futures OHLCV test fixtures."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from backend.core.schemas import FuturesRootSymbol, OHLCVBar

REPO_ROOT = Path(__file__).resolve().parents[1]
FIXTURES_DIR = REPO_ROOT / "backend" / "tests" / "fixtures"

_BASE_SESSION_START_UTC = datetime(2026, 12, 18, 14, 30, tzinfo=UTC)  # 09:30 ET (EST)


def _build_bars(
    *,
    base_price: float,
    offsets: Sequence[tuple[float, float, float, float, float]],
) -> list[dict[str, Any]]:
    bars: list[dict[str, Any]] = []
    for idx, (open_off, high_off, low_off, close_off, volume) in enumerate(offsets):
        ts = _BASE_SESSION_START_UTC + timedelta(minutes=5 * idx)
        bar = OHLCVBar(
            timestamp_utc=ts,
            open=round(base_price + open_off, 2),
            high=round(base_price + high_off, 2),
            low=round(base_price + low_off, 2),
            close=round(base_price + close_off, 2),
            volume=volume,
        )
        bars.append(bar.model_dump(mode="json"))
    return bars


def build_fixtures() -> dict[str, dict[str, Any]]:
    """Build deterministic golden futures OHLCV fixture payloads."""
    mnq_clean_offsets: tuple[tuple[float, float, float, float, float], ...] = (
        (4.0, 16.0, 1.0, 12.0, 4200.0),
        (12.0, 20.0, 7.0, 9.0, 3600.0),
        (9.0, 22.0, 8.0, 19.0, 4100.0),
        (19.0, 21.0, 11.0, 14.0, 2900.0),
        (14.0, 23.0, 13.0, 22.0, 4400.0),
        (22.0, 26.0, 18.0, 25.0, 4900.0),
        (25.0, 27.0, 19.0, 21.0, 3100.0),
        (21.0, 31.0, 20.0, 30.0, 6450.0),
        (30.0, 34.0, 27.0, 33.0, 5800.0),
        (33.0, 37.0, 30.0, 35.0, 5200.0),
        (35.0, 41.0, 33.0, 40.0, 5500.0),
        (40.0, 45.0, 38.0, 43.0, 5100.0),
    )

    mnq_trap_offsets: tuple[tuple[float, float, float, float, float], ...] = (
        (12.0, 24.0, 4.0, 16.0, 2900.0),
        (16.0, 21.0, 9.0, 10.0, 2100.0),
        (10.0, 22.0, 8.0, 19.0, 2200.0),
        (19.0, 23.0, 11.0, 12.0, 1800.0),
        (12.0, 19.0, 7.0, 15.0, 1750.0),
        (15.0, 26.0, 13.0, 17.0, 1900.0),
        (17.0, 21.0, 10.0, 13.0, 1600.0),
        (13.0, 28.0, 12.0, 18.0, 2050.0),
        (18.0, 22.0, 11.0, 14.0, 1700.0),
        (14.0, 20.0, 9.0, 15.0, 1650.0),
        (15.0, 25.0, 12.0, 16.0, 1800.0),
        (16.0, 20.0, 10.0, 14.0, 1550.0),
    )

    nq_wide_offsets: tuple[tuple[float, float, float, float, float], ...] = (
        (6.0, 22.0, 2.0, 18.0, 4600.0),
        (18.0, 25.0, 10.0, 13.0, 3900.0),
        (13.0, 26.0, 9.0, 23.0, 4300.0),
        (23.0, 24.0, 12.0, 16.0, 3500.0),
        (16.0, 28.0, 14.0, 25.0, 4700.0),
        (25.0, 31.0, 19.0, 28.0, 5100.0),
        (28.0, 30.0, 21.0, 24.0, 3800.0),
        (24.0, 35.0, 22.0, 34.0, 6100.0),
        (34.0, 39.0, 29.0, 37.0, 5600.0),
        (37.0, 42.0, 33.0, 40.0, 5400.0),
        (40.0, 46.0, 36.0, 44.0, 5200.0),
        (44.0, 49.0, 40.0, 47.0, 5000.0),
    )

    mnq_vwap_reclaim_offsets: tuple[tuple[float, float, float, float, float], ...] = (
        (14.0, 20.0, 10.0, 17.0, 3400.0),
        (17.0, 22.0, 12.0, 15.0, 3200.0),
        (15.0, 19.0, 11.0, 16.0, 3100.0),
        (16.0, 20.0, 12.0, 14.0, 3000.0),
        (14.0, 17.0, 9.0, 11.0, 2900.0),
        (11.0, 13.0, 6.0, 8.0, 3100.0),
        (8.0, 11.0, 5.0, 9.0, 2800.0),
        (9.0, 21.0, 8.0, 20.0, 6200.0),
        (20.0, 25.0, 18.0, 24.0, 5400.0),
        (24.0, 29.0, 21.0, 28.0, 5000.0),
        (28.0, 33.0, 25.0, 31.0, 4800.0),
        (31.0, 36.0, 28.0, 34.0, 4600.0),
    )

    mnq_bull_flag_offsets: tuple[tuple[float, float, float, float, float], ...] = (
        (0.0, 10.0, -2.0, 9.0, 4100.0),
        (9.0, 18.0, 8.0, 17.0, 4500.0),
        (17.0, 26.0, 16.0, 25.0, 4800.0),
        (25.0, 32.0, 23.0, 30.0, 4200.0),
        (30.0, 31.0, 24.0, 26.0, 2400.0),
        (26.0, 29.0, 22.0, 24.0, 2200.0),
        (24.0, 28.0, 23.0, 27.0, 2300.0),
        (27.0, 37.0, 26.0, 36.0, 6500.0),
        (36.0, 42.0, 34.0, 41.0, 5600.0),
        (41.0, 46.0, 38.0, 44.0, 5200.0),
        (44.0, 50.0, 41.0, 48.0, 5000.0),
        (48.0, 53.0, 45.0, 51.0, 4900.0),
    )

    mnq_opening_drive_high_vol_offsets: tuple[tuple[float, float, float, float, float], ...] = (
        (1.0, 33.0, 1.0, 30.0, 6200.0),
        (30.0, 38.0, 27.0, 35.0, 5400.0),
        (35.0, 49.0, 34.0, 47.0, 7400.0),
        (47.0, 54.0, 44.0, 51.0, 5600.0),
        (51.0, 58.0, 48.0, 55.0, 5100.0),
        (55.0, 62.0, 52.0, 60.0, 4900.0),
        (60.0, 66.0, 57.0, 64.0, 4700.0),
        (64.0, 71.0, 61.0, 69.0, 4800.0),
        (69.0, 76.0, 66.0, 74.0, 4600.0),
        (74.0, 81.0, 71.0, 79.0, 4500.0),
        (79.0, 85.0, 76.0, 83.0, 4300.0),
        (83.0, 88.0, 80.0, 86.0, 4200.0),
    )

    mnq_fair_price_reversion_offsets: tuple[tuple[float, float, float, float, float], ...] = (
        (0.0, 14.0, -4.0, 10.0, 4200.0),
        (10.0, 26.0, 9.0, 24.0, 3900.0),
        (24.0, 36.0, 23.0, 34.0, 4100.0),
        (34.0, 42.0, 30.0, 39.0, 4400.0),
        (39.0, 44.0, 31.0, 41.0, 3800.0),
        (41.0, 43.0, 30.0, 33.0, 3700.0),
        (33.0, 38.0, 32.0, 35.0, 3600.0),
        (35.0, 36.0, 25.0, 26.0, 5800.0),
        (26.0, 28.0, 20.0, 21.0, 5100.0),
        (21.0, 23.0, 14.0, 15.0, 4900.0),
        (15.0, 17.0, 7.0, 8.0, 4700.0),
        (8.0, 10.0, 0.0, 2.0, 4600.0),
    )

    specs: list[tuple[str, FuturesRootSymbol, str, float, float, float, Sequence[tuple[float, float, float, float, float]]]] = [
        (
            "mnq_5m_orb_clean.json",
            "MNQ",
            "12 closed 5m RTH MNQ bars with decisive high-volume 15m ORB breakout above 21452.00.",
            21430.0,
            21452.0,
            21431.0,
            mnq_clean_offsets,
        ),
        (
            "mnq_5m_wick_trap_chop.json",
            "MNQ",
            "12 closed 5m RTH MNQ bars with weak-volume upper-wick fakeouts inside flat VWAP chop.",
            21430.0,
            21454.0,
            21434.0,
            mnq_trap_offsets,
        ),
        (
            "nq_5m_wide_atr_downshift.json",
            "NQ",
            "12 closed 5m RTH NQ bars with 17.50-pt (70-tick) structural stop triggering NQ -> MNQ downshift.",
            21430.0,
            21456.0,
            21432.0,
            nq_wide_offsets,
        ),
        (
            "mnq_5m_vwap_reclaim.json",
            "MNQ",
            "12 closed 5m RTH MNQ bars dipping below VWAP before decisive high-RVOL reclaim on bar 8.",
            21430.0,
            21452.0,
            21440.0,
            mnq_vwap_reclaim_offsets,
        ),
        (
            "mnq_5m_bull_flag.json",
            "MNQ",
            "12 closed 5m RTH MNQ bars with impulse leg, tight above-VWAP flag pullback, and bar 8 breakout.",
            21430.0,
            21456.0,
            21428.0,
            mnq_bull_flag_offsets,
        ),
        (
            "mnq_5m_opening_drive_high_vol.json",
            "MNQ",
            "12 closed 5m RTH MNQ bars opening with a 32-pt bullish drive candle triggering 50/76 expanded bracket on bar 3.",
            21430.0,
            21479.0,
            21431.0,
            mnq_opening_drive_high_vol_offsets,
        ),
        (
            "mnq_5m_fair_price_reversion.json",
            "MNQ",
            "12 closed 5m RTH MNQ bars extending +44 pts above 21430.0 open anchor before bearish displacement + BOS on bar 8.",
            21430.0,
            21466.0,
            21426.0,
            mnq_fair_price_reversion_offsets,
        ),
    ]

    fixtures: dict[str, dict[str, Any]] = {}
    for filename, symbol, desc, base_price, orb_high, orb_low, offsets in specs:
        fixtures[filename] = {
            "fixture_id": filename.removesuffix(".json"),
            "symbol": symbol,
            "timeframe": "5m",
            "description": desc,
            "expected_orb_high": orb_high,
            "expected_orb_low": orb_low,
            "bars": _build_bars(base_price=base_price, offsets=offsets),
        }
    return fixtures


def main(argv: Sequence[str] | None = None) -> int:
    """Write golden fixtures or verify byte-equality when --check is passed."""
    parser = argparse.ArgumentParser(description="Generate deterministic golden futures OHLCV fixtures.")
    parser.add_argument(
        "--check",
        action="store_true",
        help="Verify committed fixtures match generator output byte-for-byte without writing.",
    )
    parser.add_argument("--quiet", action="store_true", help="Suppress verbose pass output.")
    args = parser.parse_args(list(argv) if argv is not None else None)

    fixtures = build_fixtures()
    if args.check:
        mismatches: list[str] = []
        for filename, payload in sorted(fixtures.items()):
            path = FIXTURES_DIR / filename
            expected = json.dumps(payload, indent=2) + "\n"
            if not path.exists():
                mismatches.append(f"Missing fixture: {path}")
            elif path.read_text(encoding="utf-8") != expected:
                mismatches.append(f"Fixture drift detected: {path}")
        if mismatches:
            for msg in mismatches:
                print(msg, file=sys.stderr)
            return 1
        if not args.quiet:
            print(f"Golden fixtures OK: {len(fixtures)} files verified.")
        return 0

    FIXTURES_DIR.mkdir(parents=True, exist_ok=True)
    for filename, payload in sorted(fixtures.items()):
        path = FIXTURES_DIR / filename
        path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    if not args.quiet:
        print(f"Generated {len(fixtures)} golden fixtures in {FIXTURES_DIR}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
