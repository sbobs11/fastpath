"""Grade-gated notification dispatcher for Browser Push, Slack, and Discord webhooks."""

from __future__ import annotations

import json
import os
import re
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, ConfigDict, field_validator

from backend.core.schemas import AlertChannelKind, SetupEvaluationEnvelope, SetupGrade

HttpPoster = Callable[[str, dict[str, Any]], int]

_GRADE_RANK: dict[SetupGrade, int] = {
    "PASS": 0,
    "B+": 1,
    "A": 2,
    "A+": 3,
}

_ENV_VAR_RE = re.compile(r"^[A-Z][A-Z0-9_]*$")


def grade_meets_threshold(actual: SetupGrade, minimum: SetupGrade) -> bool:
    """Return True when ``actual`` grade meets or exceeds ``minimum`` threshold."""
    return _GRADE_RANK[actual] >= _GRADE_RANK[minimum]


class NotificationPolicy(BaseModel):
    """Alert gating and env-var-only webhook routing settings (no raw URLs or secrets)."""

    model_config = ConfigDict(extra="forbid")

    min_grade: SetupGrade = "A"
    browser_push_enabled: bool = True
    slack_enabled: bool = False
    discord_enabled: bool = False
    slack_webhook_env_var: str = "FASTPATH_SLACK_WEBHOOK_URL"
    discord_webhook_env_var: str = "FASTPATH_DISCORD_WEBHOOK_URL"

    @field_validator("slack_webhook_env_var", "discord_webhook_env_var")
    @classmethod
    def _validate_env_var(cls, value: str) -> str:
        if not _ENV_VAR_RE.fullmatch(value):
            raise ValueError(
                "Webhook env var must be an uppercase identifier (e.g. FASTPATH_SLACK_WEBHOOK_URL)."
            )
        return value


def _build_verdict_summary(envelope: SetupEvaluationEnvelope) -> str:
    setup = envelope.setup
    plan = envelope.account_plans[0]
    action = "SELL" if setup.direction == "short" else "BUY"
    if plan.recommended_contracts >= 1:
        size_line = (
            f"{action} {plan.recommended_contracts}x {plan.execution_symbol} "
            f"@ {plan.entry_price:.2f} | SL {plan.stop_loss_price:.2f} (-{plan.stop_ticks}t) | "
            f"TP {plan.take_profit_price:.2f} (+{plan.target_ticks}t) | "
            f"Risk ${plan.dollar_risk_usd:.2f}"
        )
    else:
        size_line = f"STAND ASIDE ({plan.routing_decision}) — {plan.tailoring_rationale}"
    return (
        f"[FastPath Grade {setup.setup_grade}] {setup.symbol} {setup.timeframe} "
        f"({setup.pattern_id}, p={setup.calibrated_probability:.0%}) — {size_line} "
        f"[proof: {setup.proof_id}]"
    )


def format_slack_webhook_payload(envelope: SetupEvaluationEnvelope) -> dict[str, Any]:
    """Format a credential-free Slack incoming webhook Block Kit payload."""
    summary = _build_verdict_summary(envelope)
    return {
        "text": summary,
        "blocks": [
            {
                "type": "section",
                "text": {"type": "mrkdwn", "text": f"*{summary}*"},
            },
            {
                "type": "context",
                "elements": [
                    {
                        "type": "mrkdwn",
                        "text": "HITL Non-Executing Advisory · Manual review required.",
                    }
                ],
            },
        ],
    }


def format_discord_webhook_payload(envelope: SetupEvaluationEnvelope) -> dict[str, Any]:
    """Format a credential-free Discord incoming webhook embed payload."""
    setup = envelope.setup
    plan = envelope.account_plans[0]
    summary = _build_verdict_summary(envelope)
    color = 0x10B981 if plan.recommended_contracts >= 1 else 0xF59E0B
    return {
        "content": summary,
        "embeds": [
            {
                "title": f"FastPath Grade {setup.setup_grade} · {setup.symbol} {setup.timeframe}",
                "description": summary,
                "color": color,
                "fields": [
                    {"name": "Pattern", "value": setup.pattern_id, "inline": True},
                    {
                        "name": "Confidence",
                        "value": f"{setup.calibrated_probability:.0%}",
                        "inline": True,
                    },
                    {"name": "Proof ID", "value": setup.proof_id, "inline": True},
                ],
                "footer": {"text": "HITL Non-Executing Advisory"},
            }
        ],
    }


def _default_http_post(url: str, payload: dict[str, Any]) -> int:
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=5.0) as resp:
        return int(resp.status)


@dataclass(frozen=True, slots=True)
class NotificationDispatchResult:
    """Outcome of evaluating grade gating and formatting/sending alert payloads."""

    qualified: bool
    channels_notified: list[AlertChannelKind] = field(default_factory=list)
    preview_text: str | None = None
    payloads: dict[str, dict[str, Any]] = field(default_factory=dict)


class NotificationDispatcher:
    """Evaluates alert grade threshold and formats/posts Slack, Discord, and Push alerts."""

    def __init__(self, http_post: HttpPoster | None = None) -> None:
        self._http_post: HttpPoster = http_post or _default_http_post

    def dispatch(
        self,
        envelope: SetupEvaluationEnvelope,
        policy: NotificationPolicy,
        *,
        deliver_live: bool = False,
    ) -> NotificationDispatchResult:
        """Gate on ``policy.min_grade`` and optionally deliver to configured env-var webhooks."""
        if not grade_meets_threshold(envelope.setup.setup_grade, policy.min_grade):
            return NotificationDispatchResult(qualified=False)

        preview = _build_verdict_summary(envelope)
        channels: list[AlertChannelKind] = []
        payloads: dict[str, dict[str, Any]] = {}

        if policy.browser_push_enabled:
            channels.append("browser_push")

        if policy.slack_enabled:
            slack_payload = format_slack_webhook_payload(envelope)
            payloads["slack_webhook"] = slack_payload
            channels.append("slack_webhook")
            if deliver_live:
                webhook_url = os.environ.get(policy.slack_webhook_env_var, "")
                if webhook_url:
                    self._http_post(webhook_url, slack_payload)

        if policy.discord_enabled:
            discord_payload = format_discord_webhook_payload(envelope)
            payloads["discord_webhook"] = discord_payload
            channels.append("discord_webhook")
            if deliver_live:
                webhook_url = os.environ.get(policy.discord_webhook_env_var, "")
                if webhook_url:
                    self._http_post(webhook_url, discord_payload)

        return NotificationDispatchResult(
            qualified=True,
            channels_notified=channels,
            preview_text=preview,
            payloads=payloads,
        )
