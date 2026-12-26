"""Agent- and pipeline-friendly CLI for FastPath."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

from pydantic import ValidationError

from backend.core.analytics import compute_analytics_summary
from backend.core.schemas import (
    AnalyticsSummary,
    BatchEvaluationRequest,
    BatchEvaluationResponse,
    BatchSetupItem,
    ExtensionPort,
    MarketContextPayload,
    ProvenanceRecord,
    TradeDirection,
    TradeOutcome,
    TradeRecommendationCard,
)
from backend.db.models import ProvenanceRow, TradeOutcomeRow
from backend.extensions.base import ExtensionError
from backend.mcp.server import (
    SetupLookupError,
    evaluate_and_store_setup,
    get_schemas_catalog,
    summarize_batch_cards,
)

if TYPE_CHECKING:
    from backend.api.routes import AppContainer


def _resolve_db_url(sub_db_url: str | None, global_db_url: str | None) -> str:
    return (
        sub_db_url
        or global_db_url
        or os.environ.get("FASTPATH_DB_URL")
        or os.environ.get("ROCKSON_DB_URL")
        or "sqlite:///:memory:"
    )


def _load_container(db_url: str) -> AppContainer:
    already_loaded = "backend.api.main" in sys.modules
    had_env = "FASTPATH_DB_URL" in os.environ
    prev_env = os.environ.get("FASTPATH_DB_URL")
    if not already_loaded and not had_env:
        os.environ["FASTPATH_DB_URL"] = db_url
    try:
        from backend.api.main import create_app
    finally:
        if not already_loaded and not had_env:
            if prev_env is None:
                os.environ.pop("FASTPATH_DB_URL", None)
            else:
                os.environ["FASTPATH_DB_URL"] = prev_env

    application = create_app(db_url=db_url)
    return application.state.container  # type: ignore[no-any-return]


def _read_text_source(input_path: str) -> str:
    if input_path == "-":
        return sys.stdin.read()
    path = Path(input_path)
    return path.read_text(encoding="utf-8")


def _parse_market_context_text(raw_text: str) -> MarketContextPayload:
    parsed = json.loads(raw_text)
    if not isinstance(parsed, Mapping):
        raise ValueError("Input JSON must be an object.")
    if "market_context" in parsed and "symbol" not in parsed:
        return MarketContextPayload.model_validate(parsed["market_context"])
    return MarketContextPayload.model_validate(parsed)


def _parse_batch_item(raw_obj: Any) -> BatchSetupItem:
    if not isinstance(raw_obj, Mapping):
        raise ValueError("Each batch item must be a JSON object.")
    if "market_context" in raw_obj:
        return BatchSetupItem.model_validate(raw_obj)
    mutable = dict(raw_obj)
    realized_outcome = mutable.pop("realized_outcome", None)
    market_context = MarketContextPayload.model_validate(mutable)
    return BatchSetupItem(
        market_context=market_context,
        realized_outcome=realized_outcome,
    )


def _parse_batch_request(
    raw_text: str,
    *,
    strategy_id: str | None,
    risk_profile_id: str | None,
    scorer_extension_id: str | None,
) -> BatchEvaluationRequest:
    stripped = raw_text.strip()
    if not stripped:
        raise ValueError("Batch input is empty.")

    try:
        parsed = json.loads(stripped)
    except json.JSONDecodeError:
        items = [
            _parse_batch_item(json.loads(line))
            for line in stripped.splitlines()
            if line.strip()
        ]
        if not items:
            raise ValueError("Batch NDJSON input contained no items.") from None
        return BatchEvaluationRequest(
            items=items,
            strategy_id=strategy_id or "orb_breakout",
            risk_profile_id=risk_profile_id or "prop_firm_50k",
            scorer_extension_id=scorer_extension_id,
        )

    if isinstance(parsed, Mapping) and "items" in parsed:
        merged = dict(parsed)
        if strategy_id is not None:
            merged["strategy_id"] = strategy_id
        if risk_profile_id is not None:
            merged["risk_profile_id"] = risk_profile_id
        if scorer_extension_id is not None:
            merged["scorer_extension_id"] = scorer_extension_id
        return BatchEvaluationRequest.model_validate(merged)

    if isinstance(parsed, list):
        items = [_parse_batch_item(entry) for entry in parsed]
        return BatchEvaluationRequest(
            items=items,
            strategy_id=strategy_id or "orb_breakout",
            risk_profile_id=risk_profile_id or "prop_firm_50k",
            scorer_extension_id=scorer_extension_id,
        )

    if isinstance(parsed, Mapping):
        return BatchEvaluationRequest(
            items=[_parse_batch_item(parsed)],
            strategy_id=strategy_id or "orb_breakout",
            risk_profile_id=risk_profile_id or "prop_firm_50k",
            scorer_extension_id=scorer_extension_id,
        )

    raise ValueError("Unsupported batch input format.")


async def _run_single_evaluate(
    container: AppContainer,
    *,
    market_context: MarketContextPayload,
    strategy_id: str,
    risk_profile_id: str,
    scorer_extension_id: str | None,
) -> TradeRecommendationCard:
    return await evaluate_and_store_setup(
        extension_registry=container.extension_registry,
        gateway=container.gateway,
        broker=container.broker,
        risk_engine=container.risk_engine,
        session_factory=container.session_factory,
        strategies=container.strategies,
        risk_profiles=container.risk_profiles,
        market_context=market_context,
        strategy_id=strategy_id,
        risk_profile_id=risk_profile_id,
        scorer_extension_id=scorer_extension_id,
    )


async def _run_batch_evaluate(
    container: AppContainer,
    batch_req: BatchEvaluationRequest,
) -> BatchEvaluationResponse:
    cards: list[TradeRecommendationCard] = []
    for item in batch_req.items:
        card = await evaluate_and_store_setup(
            extension_registry=container.extension_registry,
            gateway=container.gateway,
            broker=container.broker,
            risk_engine=container.risk_engine,
            session_factory=container.session_factory,
            strategies=container.strategies,
            risk_profiles=container.risk_profiles,
            market_context=item.market_context,
            strategy_id=batch_req.strategy_id,
            risk_profile_id=batch_req.risk_profile_id,
            scorer_extension_id=batch_req.scorer_extension_id,
        )
        cards.append(card)
    return summarize_batch_cards(batch_req, cards)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="fastpath",
        description=(
            "FastPath CLI — extension discovery, schema export, "
            "deterministic risk checks, setup scoring, and inbound MCP stdio server."
        ),
    )
    parser.add_argument(
        "--db-url",
        dest="global_db_url",
        default=None,
        help="Optional SQLAlchemy database URL (defaults to ROCKSON_DB_URL or in-memory SQLite).",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    # extensions list
    ext_parser = subparsers.add_parser("extensions", help="Inspect registered extensions.")
    ext_sub = ext_parser.add_subparsers(dest="extensions_command", required=True)
    ext_list = ext_sub.add_parser("list", help="List registered extension manifests.")
    ext_list.add_argument(
        "--port",
        choices=["data", "model_scorer", "visualization", "broker", "charting"],
        default=None,
        help="Filter by extension port.",
    )
    ext_list.add_argument("--json", action="store_true", help="Emit JSON output.")
    ext_list.add_argument("--db-url", dest="sub_db_url", default=None)

    # schema dump
    schema_parser = subparsers.add_parser("schema", help="Inspect domain JSON Schemas.")
    schema_sub = schema_parser.add_subparsers(dest="schema_command", required=True)
    schema_dump = schema_sub.add_parser("dump", help="Dump JSON Schemas for core contracts.")
    schema_dump.add_argument("--model", default=None, help="Optional single model name.")
    schema_dump.add_argument("--json", action="store_true", help="Emit JSON output.")

    # evaluate
    eval_parser = subparsers.add_parser("evaluate", help="Evaluate a single market setup.")
    eval_parser.add_argument(
        "--input",
        dest="input_path",
        default=None,
        help="Path to MarketContextPayload JSON file or '-' for stdin.",
    )
    eval_parser.add_argument("--symbol", default="MNQ", help="Symbol when synthesizing context.")
    eval_parser.add_argument("--timeframe", default="5m", help="Timeframe when synthesizing.")
    eval_parser.add_argument("--strategy", default="orb_breakout", help="Strategy ID.")
    eval_parser.add_argument("--risk", default="prop_firm_50k", help="Risk profile ID.")
    eval_parser.add_argument("--scorer", default=None, help="Optional ModelScorer extension_id.")
    eval_parser.add_argument(
        "--fail-on-risk-block",
        action="store_true",
        help="Exit with status 2 if card action_status is BLOCKED_BY_RISK_ENGINE.",
    )
    eval_parser.add_argument("--json", action="store_true", help="Emit JSON output.")
    eval_parser.add_argument("--db-url", dest="sub_db_url", default=None)

    # batch-score
    batch_parser = subparsers.add_parser(
        "batch-score",
        help="Evaluate a JSON/NDJSON batch of setups and compute calibration Brier score.",
    )
    batch_parser.add_argument(
        "--input",
        dest="input_path",
        required=True,
        help="Path to JSON array, BatchEvaluationRequest JSON, or NDJSON file (or '-' for stdin).",
    )
    batch_parser.add_argument("--strategy", default=None, help="Strategy ID.")
    batch_parser.add_argument("--risk", default=None, help="Risk profile ID.")
    batch_parser.add_argument("--scorer", default=None, help="Optional ModelScorer extension_id.")
    batch_parser.add_argument("--json", action="store_true", help="Emit JSON output.")
    batch_parser.add_argument("--db-url", dest="sub_db_url", default=None)

    # risk-check
    risk_parser = subparsers.add_parser(
        "risk-check",
        help="Run deterministic position sizing and personal/prop-firm circuit breaker check.",
    )
    risk_parser.add_argument("--entry", type=float, required=True, help="Entry price.")
    risk_parser.add_argument("--stop", type=float, required=True, help="Stop loss price.")
    risk_parser.add_argument("--target", type=float, required=True, help="Primary take-profit.")
    risk_parser.add_argument(
        "--direction",
        choices=["long", "short", "flat_stand_aside"],
        required=True,
        help="Trade direction.",
    )
    risk_parser.add_argument("--point-value", type=float, default=1.0, help="Point value in USD.")
    risk_parser.add_argument("--risk", default="prop_firm_50k", help="Risk profile ID.")
    risk_parser.add_argument("--json", action="store_true", help="Emit JSON output.")
    risk_parser.add_argument("--db-url", dest="sub_db_url", default=None)

    # proof
    proof_parser = subparsers.add_parser(
        "proof",
        help="Retrieve an immutable ProvenanceRecord by proof_id.",
    )
    proof_parser.add_argument("proof_id", help="ProvenanceRecord identifier (e.g. prf-...).")
    proof_parser.add_argument("--json", action="store_true", help="Emit JSON output.")
    proof_parser.add_argument("--db-url", dest="sub_db_url", default=None)

    # analytics
    analytics_parser = subparsers.add_parser(
        "analytics",
        help="Summarize strategy win rate, slippage, Stage 1 vetoes, and Brier calibration.",
    )
    analytics_parser.add_argument("--json", action="store_true", help="Emit JSON output.")
    analytics_parser.add_argument("--db-url", dest="sub_db_url", default=None)

    # dev scaffold-pattern
    dev_parser = subparsers.add_parser("dev", help="Developer scaffolding utilities.")
    dev_sub = dev_parser.add_subparsers(dest="dev_command", required=True)
    scaffold_parser = dev_sub.add_parser(
        "scaffold-pattern",
        help="Print a deterministic Stage 0 pattern detector + pytest template.",
    )
    scaffold_parser.add_argument("pattern_id", help="Snake_case pattern identifier.")

    # mcp-serve
    mcp_parser = subparsers.add_parser(
        "mcp-serve",
        help="Serve FastPath inbound MCP JSON-RPC 2.0 over stdio.",
    )
    mcp_parser.add_argument("--db-url", dest="sub_db_url", default=None)

    # ibkr-bridge
    bridge_parser = subparsers.add_parser(
        "ibkr-bridge",
        help="Run the minimal local IBKR Paper (DU...) bar-close bridge forwarding to FastPath.",
    )
    bridge_parser.add_argument(
        "--target",
        default=os.environ.get("FASTPATH_BRIDGE_TARGET", "http://127.0.0.1:8000"),
        help="FastPath backend origin (e.g. https://fastpath-api.fly.dev).",
    )
    bridge_parser.add_argument(
        "--account",
        default=os.environ.get("IBKR_ACCOUNT_ID", ""),
        help="IBKR Paper account ID (MUST start with DU...). Defaults to $IBKR_ACCOUNT_ID.",
    )
    bridge_parser.add_argument(
        "--host",
        default=os.environ.get("IBKR_HOST", "127.0.0.1"),
        help="Local TWS/IB Gateway host (default: 127.0.0.1).",
    )
    bridge_parser.add_argument(
        "--port",
        type=int,
        default=int(os.environ.get("IBKR_PORT", "7497")),
        help="Paper socket port: 7497 (TWS Paper) or 4002 (Gateway Paper). Live ports blocked.",
    )
    bridge_parser.add_argument(
        "--client-id",
        type=int,
        default=int(os.environ.get("IBKR_CLIENT_ID", "41")),
        help="IBKR API client ID (default: 41).",
    )
    bridge_parser.add_argument(
        "--symbol",
        choices=["MNQ", "NQ", "MES", "ES"],
        default="MNQ",
        help="Futures root symbol to poll (default: MNQ).",
    )
    bridge_parser.add_argument(
        "--timeframe",
        choices=["1m", "5m", "15m"],
        default="5m",
        help="Bar timeframe (default: 5m).",
    )
    bridge_parser.add_argument(
        "--interval",
        type=int,
        default=15,
        help="Poll interval in seconds (default: 15).",
    )
    bridge_parser.add_argument(
        "--bar-count",
        type=int,
        default=24,
        help="Closed bars to fetch per poll (default: 24).",
    )
    bridge_parser.add_argument(
        "--pattern",
        choices=[
            "orb_15m",
            "vwap_reclaim",
            "bull_flag",
            "opening_drive_bos",
            "fair_price_reversion",
        ],
        default="orb_15m",
        help="Default pattern_id sent on bar-close ingest.",
    )
    bridge_parser.add_argument(
        "--token-env",
        default="FASTPATH_BRIDGE_TOKEN",
        help="Env var name holding optional bridge auth token (default: FASTPATH_BRIDGE_TOKEN).",
    )
    bridge_parser.add_argument(
        "--bridge-id",
        default=None,
        help="Optional display identifier for this bridge instance.",
    )
    bridge_parser.add_argument(
        "--once",
        action="store_true",
        help="Run a single poll cycle and exit.",
    )

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point returning POSIX process exit code."""
    parser = _build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)

    if args.command == "schema" and args.schema_command == "dump":
        catalog = get_schemas_catalog()
        if args.model is not None:
            selected = catalog.get(args.model)
            if selected is None:
                print(f"Error: Unknown schema model '{args.model}'.", file=sys.stderr)
                return 1
            print(json.dumps(selected, indent=2))
            return 0
        print(json.dumps(catalog, indent=2))
        return 0

    if args.command == "dev" and args.dev_command == "scaffold-pattern":
        pat = args.pattern_id.strip().lower().replace("-", "_")
        template = (
            f'"""Deterministic Stage 0 detector scaffold for pattern \'{pat}\'."""\n\n'
            "from collections.abc import Sequence\n\n"
            "from backend.core.patterns import ORBDetectionResult\n"
            "from backend.core.schemas import FuturesRootSymbol, OHLCVBar, SetupTimeframe\n\n\n"
            f"def detect_{pat}(\n"
            "    bars: Sequence[OHLCVBar],\n"
            "    *,\n"
            "    symbol: FuturesRootSymbol,\n"
            '    timeframe: SetupTimeframe = "5m",\n'
            "    min_rvol: float = 1.2,\n"
            ") -> ORBDetectionResult:\n"
            f'    """Implement Stage 0 rules for {pat} (0 tokens, account-agnostic)."""\n'
            f'    raise NotImplementedError("Implement detect_{pat}")\n'
        )
        print(template)
        return 0

    if args.command == "ibkr-bridge":
        from backend.adapters.base import CapabilityUnsupportedError, HITLViolationError
        from backend.bridge.ibkr_bridge import BridgeConfig, IBKRBridgeRunner

        if not str(args.account).strip():
            print(
                "Error: --account DU... (or IBKR_ACCOUNT_ID env var) is required for ibkr-bridge.",
                file=sys.stderr,
            )
            return 1
        token_env_name = str(args.token_env).strip()
        bridge_token = os.environ.get(token_env_name, "").strip() or None
        cfg = BridgeConfig(
            target_url=args.target,
            account_id=args.account,
            host=args.host,
            port=args.port,
            client_id=args.client_id,
            symbol=args.symbol,
            timeframe=args.timeframe,
            poll_interval_sec=args.interval,
            bar_count=args.bar_count,
            pattern_id=args.pattern,
            bridge_token=bridge_token,
            bridge_id=args.bridge_id,
        )
        try:
            runner = IBKRBridgeRunner(cfg)
            return runner.run_forever(once=bool(args.once))
        except (HITLViolationError, CapabilityUnsupportedError, ValueError, RuntimeError) as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1
        except ModuleNotFoundError:
            print(
                "Error: Optional dependency 'ib-async' is required on the bridge host. "
                "Install it with: backend/.venv/bin/pip install 'ib-async>=1.0.3'",
                file=sys.stderr,
            )
            return 1
        except Exception as exc:
            print(f"Error: IBKR bridge failed: {exc}", file=sys.stderr)
            return 1

    db_url = _resolve_db_url(
        getattr(args, "sub_db_url", None),
        getattr(args, "global_db_url", None),
    )
    container = _load_container(db_url)

    if args.command == "extensions" and args.extensions_command == "list":
        port: ExtensionPort | None = args.port
        manifests = container.extension_registry.list_manifests(port=port)
        if args.json:
            print(json.dumps([item.model_dump(mode="json") for item in manifests], indent=2))
        else:
            for item in manifests:
                print(
                    f"{item.extension_id}\t{item.port}\t{item.transport}\t"
                    f"{item.connection_state}\t{item.display_name}"
                )
        return 0

    if args.command == "evaluate":
        try:
            if args.input_path is not None:
                raw_text = _read_text_source(args.input_path)
                market_context = _parse_market_context_text(raw_text)
            else:
                provider = container.extension_registry.get_data_provider("synthetic_market_feed")
                market_context = provider.fetch_market_context(args.symbol, args.timeframe)

            card = asyncio.run(
                _run_single_evaluate(
                    container,
                    market_context=market_context,
                    strategy_id=args.strategy,
                    risk_profile_id=args.risk,
                    scorer_extension_id=args.scorer,
                )
            )
        except (
            OSError,
            json.JSONDecodeError,
            ValidationError,
            SetupLookupError,
            ExtensionError,
            KeyError,
            ValueError,
        ) as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1

        if args.json:
            print(card.model_dump_json(indent=2))
        else:
            print(
                f"{card.card_id} | {card.symbol} | {card.direction} | "
                f"status={card.action_status} | confidence={card.confidence_score:.3f} | "
                f"qty={card.recommended_quantity} | route={card.llm_route_used}"
            )

        if args.fail_on_risk_block and card.action_status == "BLOCKED_BY_RISK_ENGINE":
            return 2
        return 0

    if args.command == "batch-score":
        try:
            raw_text = _read_text_source(args.input_path)
            batch_req = _parse_batch_request(
                raw_text,
                strategy_id=args.strategy,
                risk_profile_id=args.risk,
                scorer_extension_id=args.scorer,
            )
            batch_resp = asyncio.run(_run_batch_evaluate(container, batch_req))
        except (
            OSError,
            json.JSONDecodeError,
            ValidationError,
            SetupLookupError,
            ExtensionError,
            KeyError,
            ValueError,
        ) as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1

        if args.json:
            print(batch_resp.model_dump_json(indent=2))
        else:
            brier_str = (
                f"{batch_resp.brier_score:.6f}"
                if batch_resp.brier_score is not None
                else "n/a"
            )
            print(
                f"evaluated={batch_resp.total_evaluated} approved={batch_resp.approved_count} "
                f"blocked={batch_resp.blocked_count} "
                f"mean_confidence={batch_resp.mean_confidence_score:.4f} "
                f"brier={brier_str} scorer={batch_resp.scorer_used}"
            )
        return 0

    if args.command == "risk-check":
        profile = container.risk_profiles.get(args.risk)
        if profile is None:
            print(f"Error: Unknown risk_profile_id '{args.risk}'.", file=sys.stderr)
            return 1
        direction: TradeDirection = args.direction
        account = container.broker.get_account_snapshot()
        result = container.risk_engine.evaluate_trade(
            profile=profile,
            account=account,
            entry_price=args.entry,
            stop_loss_price=args.stop,
            take_profit_targets=[args.target],
            direction=direction,
            point_value_usd=args.point_value,
        )
        if args.json:
            print(result.model_dump_json(indent=2))
        else:
            print(
                f"approved={result.approved} qty={result.recommended_quantity} "
                f"risk_usd=${result.dollar_risk_usd:.2f} r:r={result.reward_to_risk:.3f} "
                f"breaker={result.circuit_breaker_triggered}"
            )
        return 0

    if args.command == "proof":
        with container.session_factory() as session:
            row = session.get(ProvenanceRow, args.proof_id)
        if row is None:
            print(f"Error: Proof record '{args.proof_id}' not found.", file=sys.stderr)
            return 1
        record = ProvenanceRecord.model_validate_json(row.payload_json)
        if args.json:
            print(record.model_dump_json(indent=2))
        else:
            print(
                f"{record.proof_id} | {record.symbol} {record.timeframe} | "
                f"pattern={record.pattern_id} | stage0_passed={record.stage0_passed} | "
                f"bars={len(record.input_bars)} | tokens={record.tokens_spent}"
            )
        return 0

    if args.command == "analytics":
        from sqlalchemy import select as sa_select

        with container.session_factory() as session:
            proof_rows = session.scalars(sa_select(ProvenanceRow)).all()
            outcome_rows = session.scalars(sa_select(TradeOutcomeRow)).all()
        proofs = [ProvenanceRecord.model_validate_json(r.payload_json) for r in proof_rows]
        outcomes = [TradeOutcome.model_validate_json(r.payload_json) for r in outcome_rows]
        summary: AnalyticsSummary = compute_analytics_summary(proofs, outcomes)
        if args.json:
            print(summary.model_dump_json(indent=2))
        else:
            brier_str = f"{summary.brier_score:.4f}" if summary.brier_score is not None else "n/a"
            print(
                f"evals={summary.total_evaluations} stage0={summary.stage0_pass_count} "
                f"vetoes={summary.stage1_veto_count} taken={summary.taken_trades} "
                f"win_rate={summary.win_rate:.1%} avg_r={summary.avg_realized_r:.2f} "
                f"pnl=${summary.net_realized_pnl_usd:.2f} brier={brier_str}"
            )
        return 0

    if args.command == "mcp-serve":
        asyncio.run(container.mcp_server.serve_stdio())
        return 0

    parser.print_help()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
