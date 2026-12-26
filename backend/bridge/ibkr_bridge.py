"""Minimal local IBKR Paper bar-close bridge for FastPath cloud or local ingestion."""

from __future__ import annotations

import platform
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import httpx

from backend.adapters.ibkr_paper import (
    IBAsyncPaperTransport,
    IBKRPaperAdapter,
    IBKRPaperTransport,
    mask_account_id,
    validate_paper_account_id,
    validate_paper_port,
)
from backend.core.schemas import (
    ClassicPatternId,
    FuturesRootSymbol,
    SetupGrade,
    SetupTimeframe,
)

HttpPoster = Callable[[str, dict[str, Any], dict[str, str]], dict[str, Any]]


@dataclass(frozen=True, slots=True)
class BridgeConfig:
    """Configuration for the local IBKR Paper bar-close bridge."""

    target_url: str
    account_id: str
    host: str = "127.0.0.1"
    port: int = 7497
    client_id: int = 41
    symbol: FuturesRootSymbol = "MNQ"
    timeframe: SetupTimeframe = "5m"
    poll_interval_sec: int = 15
    bar_count: int = 24
    pattern_id: ClassicPatternId = "orb_15m"
    min_grade: SetupGrade = "A"
    slack_enabled: bool = False
    bridge_token: str | None = None
    bridge_id: str | None = None


@dataclass(frozen=True, slots=True)
class BridgeCycleResult:
    """Outcome summary of one local bridge poll cycle."""

    pushed_bars: int
    latest_bar_utc: datetime | None
    proof_id: str | None
    detected: bool
    heartbeat_sent: bool


def _default_http_poster(
    url: str,
    payload: dict[str, Any],
    headers: dict[str, str],
) -> dict[str, Any]:
    with httpx.Client(timeout=20.0) as client:
        response = client.post(url, json=payload, headers=headers)
        response.raise_for_status()
        parsed = response.json()
        return parsed if isinstance(parsed, dict) else {}


class IBKRBridgeRunner:
    """Polls closed CME bars from local IBKR Paper TWS and pushes them to FastPath API."""

    def __init__(
        self,
        config: BridgeConfig,
        *,
        transport: IBKRPaperTransport | None = None,
        http_poster: HttpPoster | None = None,
    ) -> None:
        safe_account = validate_paper_account_id(config.account_id)
        safe_port = validate_paper_port(config.port)
        self.config = config
        self._safe_account_id = safe_account
        self._safe_account_masked = mask_account_id(safe_account)
        self._safe_port = safe_port
        self._clean_host = config.host.strip() or "127.0.0.1"
        self._target_base = config.target_url.strip().rstrip("/")
        self._bridge_id = (
            config.bridge_id.strip()
            if config.bridge_id and config.bridge_id.strip()
            else f"ibkr-bridge-{platform.node() or 'local'}"
        )
        self._injected_transport = transport
        self._http_poster: HttpPoster = http_poster or _default_http_poster
        self._last_pushed_bar_ts: datetime | None = None
        self._adapter = IBKRPaperAdapter(
            account_id=safe_account,
            host=self._clean_host,
            port=safe_port,
            client_id=config.client_id,
            transport=transport,
        )

    @property
    def account_id_masked(self) -> str:
        """Return non-sensitive masked DU... account display token."""
        return self._safe_account_masked

    @property
    def bridge_id(self) -> str:
        """Return the identifier reported in bridge heartbeats and bar ingests."""
        return self._bridge_id

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if self.config.bridge_token and self.config.bridge_token.strip():
            headers["X-FastPath-Bridge-Token"] = self.config.bridge_token.strip()
        return headers

    def _post_heartbeat(self, *, connected: bool = True, last_error: str | None = None) -> None:
        url = f"{self._target_base}/api/watchman/bridge/heartbeat"
        payload: dict[str, Any] = {
            "bridge_id": self._bridge_id,
            "account_id_masked": self._safe_account_masked,
            "host": self._clean_host,
            "port": self._safe_port,
            "symbol": self.config.symbol,
            "timeframe": self.config.timeframe,
            "connected": connected,
            "last_error": last_error,
        }
        self._http_poster(url, payload, self._headers())

    def run_cycle(self) -> BridgeCycleResult:
        """Fetch closed bars from IBKR Paper and ingest only when a new bar has closed."""
        bars = self._adapter.fetch_closed_bars(
            self.config.symbol,
            timeframe=self.config.timeframe,
            bar_count=self.config.bar_count,
        )
        if not bars:
            self._post_heartbeat(connected=True, last_error="IBKR returned zero bars.")
            return BridgeCycleResult(
                pushed_bars=0,
                latest_bar_utc=None,
                proof_id=None,
                detected=False,
                heartbeat_sent=True,
            )

        latest_ts = bars[-1].timestamp_utc
        if self._last_pushed_bar_ts is None or latest_ts > self._last_pushed_bar_ts:
            url = f"{self._target_base}/api/watchman/bridge/ingest"
            payload: dict[str, Any] = {
                "bridge_id": self._bridge_id,
                "account_id_masked": self._safe_account_masked,
                "host": self._clean_host,
                "port": self._safe_port,
                "symbol": self.config.symbol,
                "timeframe": self.config.timeframe,
                "bars": [bar.model_dump(mode="json") for bar in bars],
                "pattern_id": self.config.pattern_id,
                "min_grade": self.config.min_grade,
                "slack_enabled": self.config.slack_enabled,
            }
            resp = self._http_poster(url, payload, self._headers())
            self._last_pushed_bar_ts = latest_ts
            proof_raw = resp.get("proof_id")
            proof_id = str(proof_raw) if proof_raw is not None else None
            return BridgeCycleResult(
                pushed_bars=len(bars),
                latest_bar_utc=latest_ts,
                proof_id=proof_id,
                detected=bool(resp.get("detected", False)),
                heartbeat_sent=False,
            )

        self._post_heartbeat(connected=True)
        return BridgeCycleResult(
            pushed_bars=0,
            latest_bar_utc=latest_ts,
            proof_id=None,
            detected=False,
            heartbeat_sent=True,
        )

    def run_forever(
        self,
        *,
        once: bool = False,
        on_status: Callable[[str], None] | None = None,
    ) -> int:
        """Connect to local TWS/Gateway if needed and run the bar-close forwarding loop."""
        emit = on_status or print
        owns_transport = self._injected_transport is None
        live_transport: IBAsyncPaperTransport | None = None

        try:
            if owns_transport:
                live_transport = IBAsyncPaperTransport(
                    host=self._clean_host,
                    port=self._safe_port,
                    client_id=self.config.client_id,
                )
                live_transport.connect()
                self._adapter = IBKRPaperAdapter(
                    account_id=self._safe_account_id,
                    host=self._clean_host,
                    port=self._safe_port,
                    client_id=self.config.client_id,
                    transport=live_transport,
                )
            emit(
                f"[ibkr-bridge] Connected {self._safe_account_masked} at "
                f"{self._clean_host}:{self._safe_port} -> {self._target_base} "
                f"({self.config.symbol} {self.config.timeframe}, every "
                f"{self.config.poll_interval_sec}s)"
            )
            while True:
                result = self.run_cycle()
                if result.pushed_bars > 0:
                    ts_str = result.latest_bar_utc.isoformat() if result.latest_bar_utc else "n/a"
                    emit(
                        f"[ibkr-bridge] Pushed {result.pushed_bars} bars "
                        f"(latest={ts_str}) proof={result.proof_id} detected={result.detected}"
                    )
                else:
                    emit(
                        f"[ibkr-bridge] Heartbeat ok "
                        f"(waiting for new {self.config.timeframe} close)"
                    )
                if once:
                    return 0
                time.sleep(max(5, self.config.poll_interval_sec))
        except KeyboardInterrupt:
            emit("[ibkr-bridge] Stopping on Ctrl+C.")
            try:
                self._post_heartbeat(connected=False, last_error="Bridge stopped by user.")
            except Exception:
                pass
            return 0
        finally:
            if live_transport is not None:
                live_transport.disconnect()
