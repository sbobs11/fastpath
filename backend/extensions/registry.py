"""Central plugin registry and capability discovery across all 5 extension ports."""

from __future__ import annotations

import importlib.metadata
import logging

from backend.adapters.base import BrokerAdapter, ChartingAdapter, HITLViolationError
from backend.ai.gateway import LiteLLMGateway
from backend.core.schemas import (
    CapabilitiesManifest,
    ExtensionManifest,
    ExtensionPort,
    ExtensionTransport,
)
from backend.extensions.base import (
    DataProviderPlugin,
    ExtensionError,
    ModelScorerPlugin,
    VisualizationPlugin,
)
from backend.extensions.data_providers import SyntheticBarDataPlugin
from backend.extensions.scorers import (
    EnsembleScorerPlugin,
    HttpWebhookScorerPlugin,
    LiteLLMScorerPlugin,
    QuantBayesianScorerPlugin,
    SubprocessCLIScorerPlugin,
)
from backend.extensions.visualizers import PayoffDistributionVisualizerPlugin
from backend.mcp.manager import MCPClientManager

logger = logging.getLogger(__name__)


def _capabilities_to_extension_manifest(cap: CapabilitiesManifest) -> ExtensionManifest:
    """Convert a broker/charting/MCP CapabilitiesManifest into an ExtensionManifest."""
    if cap.adapter_type == "charting":
        port: ExtensionPort = "charting"
    elif cap.adapter_type == "broker":
        port = "broker"
    else:
        port = "broker" if (cap.can_draft_orders or cap.can_read_positions) else "charting"

    if cap.supports_mcp:
        transport: ExtensionTransport = "mcp"
    elif cap.can_receive_webhooks:
        transport = "http_webhook"
    else:
        transport = "builtin"

    capabilities: list[str] = []
    if cap.can_stream_quotes:
        capabilities.append("stream_quotes")
    if cap.can_receive_webhooks:
        capabilities.append("receive_webhooks")
    if cap.can_read_positions:
        capabilities.append("read_positions")
    if cap.can_draft_orders:
        capabilities.append("draft_orders")
    if cap.supports_mcp:
        capabilities.append("mcp")

    input_schema = (
        "TradeRecommendationCard" if port == "broker" else "RawChartPayload"
    )
    output_schema = (
        "OrderTicketDraft" if port == "broker" else "MarketContextPayload"
    )
    description = cap.notes or f"{cap.display_name} ({cap.adapter_type}) adapter"

    return ExtensionManifest(
        extension_id=cap.provider_id,
        display_name=cap.display_name,
        port=port,
        transport=transport,
        connection_state=cap.connection_state,
        description=description,
        input_schema_name=input_schema,
        output_schema_name=output_schema,
        capabilities=capabilities,
    )


class ExtensionRegistry:
    """Registry managing data, model_scorer, visualization, broker, and charting extensions."""

    def __init__(
        self,
        *,
        gateway: LiteLLMGateway,
        broker: BrokerAdapter | None = None,
        charting: ChartingAdapter | None = None,
        mcp_manager: MCPClientManager | None = None,
    ) -> None:
        self._data_providers: dict[str, DataProviderPlugin] = {}
        self._model_scorers: dict[str, ModelScorerPlugin] = {}
        self._visualizers: dict[str, VisualizationPlugin] = {}
        self._broker = broker
        self._charting = charting
        self._mcp_manager = mcp_manager

        quant_scorer = QuantBayesianScorerPlugin()
        llm_scorer = LiteLLMScorerPlugin(gateway)
        ensemble_scorer = EnsembleScorerPlugin(
            quant_scorer=quant_scorer,
            llm_scorer=llm_scorer,
        )

        self.register_model_scorer(llm_scorer)
        self.register_model_scorer(quant_scorer)
        self.register_model_scorer(ensemble_scorer)
        self.register_data_provider(SyntheticBarDataPlugin())
        self.register_visualizer(PayoffDistributionVisualizerPlugin())
        self.discover_python_entrypoints()

    def register_data_provider(self, plugin: DataProviderPlugin) -> None:
        """Register a DataProviderPlugin instance."""
        if not isinstance(plugin, DataProviderPlugin):
            raise ExtensionError(
                f"Expected DataProviderPlugin instance, got {type(plugin).__name__}."
            )
        manifest = plugin.get_manifest()
        if manifest.port != "data":
            raise ExtensionError(
                f"DataProviderPlugin '{manifest.extension_id}' declared invalid port "
                f"{manifest.port!r}."
            )
        self._data_providers[manifest.extension_id] = plugin

    def register_model_scorer(self, plugin: ModelScorerPlugin) -> None:
        """Register a ModelScorerPlugin instance."""
        if not isinstance(plugin, ModelScorerPlugin):
            raise ExtensionError(
                f"Expected ModelScorerPlugin instance, got {type(plugin).__name__}."
            )
        manifest = plugin.get_manifest()
        if manifest.port != "model_scorer":
            raise ExtensionError(
                f"ModelScorerPlugin '{manifest.extension_id}' declared invalid port "
                f"{manifest.port!r}."
            )
        self._model_scorers[manifest.extension_id] = plugin

    def register_visualizer(self, plugin: VisualizationPlugin) -> None:
        """Register a VisualizationPlugin instance."""
        if not isinstance(plugin, VisualizationPlugin):
            raise ExtensionError(
                f"Expected VisualizationPlugin instance, got {type(plugin).__name__}."
            )
        manifest = plugin.get_manifest()
        if manifest.port != "visualization":
            raise ExtensionError(
                f"VisualizationPlugin '{manifest.extension_id}' declared invalid port "
                f"{manifest.port!r}."
            )
        self._visualizers[manifest.extension_id] = plugin

    def register_external_scorer(self, manifest: ExtensionManifest) -> ModelScorerPlugin:
        """Instantiate, validate, and register an external HTTP or CLI scorer plugin."""
        if manifest.port != "model_scorer":
            raise ExtensionError(
                f"External scorer registration requires port='model_scorer', "
                f"got {manifest.port!r}."
            )
        plugin: ModelScorerPlugin
        if manifest.transport == "http_webhook":
            plugin = HttpWebhookScorerPlugin(manifest)
        elif manifest.transport == "cli_subprocess":
            plugin = SubprocessCLIScorerPlugin(manifest)
        else:
            raise ExtensionError(
                f"External scorer registration supports 'http_webhook' or 'cli_subprocess' "
                f"transports, got {manifest.transport!r}."
            )
        self.register_model_scorer(plugin)
        return plugin

    def get_model_scorer(self, extension_id: str | None = None) -> ModelScorerPlugin:
        """Fetch a registered ModelScorerPlugin by ID (defaults to 'litellm_gateway')."""
        resolved_id = "litellm_gateway" if extension_id is None else extension_id
        plugin = self._model_scorers.get(resolved_id)
        if plugin is None:
            raise KeyError(f"Unknown model_scorer extension '{resolved_id}'.")
        return plugin

    def get_data_provider(
        self, extension_id: str = "synthetic_market_feed"
    ) -> DataProviderPlugin:
        """Fetch a registered DataProviderPlugin by ID."""
        plugin = self._data_providers.get(extension_id)
        if plugin is None:
            raise KeyError(f"Unknown data extension '{extension_id}'.")
        return plugin

    def get_visualizer(
        self, extension_id: str = "fastpath_payoff_band"
    ) -> VisualizationPlugin:
        """Fetch a registered VisualizationPlugin by ID."""
        plugin = self._visualizers.get(extension_id)
        if plugin is None:
            raise KeyError(f"Unknown visualization extension '{extension_id}'.")
        return plugin

    def list_manifests(self, port: ExtensionPort | None = None) -> list[ExtensionManifest]:
        """List manifests across data, model_scorer, visualization, broker, and charting ports."""
        manifests: list[ExtensionManifest] = [
            *(plugin.get_manifest() for plugin in self._data_providers.values()),
            *(plugin.get_manifest() for plugin in self._model_scorers.values()),
            *(plugin.get_manifest() for plugin in self._visualizers.values()),
        ]

        if self._broker is not None:
            manifests.append(_capabilities_to_extension_manifest(self._broker.get_capabilities()))
        if self._charting is not None:
            manifests.append(_capabilities_to_extension_manifest(self._charting.get_capabilities()))
        if self._mcp_manager is not None:
            for cap in self._mcp_manager.discover_capabilities():
                manifests.append(_capabilities_to_extension_manifest(cap))

        if port is not None:
            return [manifest for manifest in manifests if manifest.port == port]
        return manifests

    def discover_python_entrypoints(self, group: str = "rockson.extensions") -> list[str]:
        """Safely discover and register installed Python entry points for the given group."""
        discovered: list[str] = []
        entry_points_result = importlib.metadata.entry_points(group=group)

        for entry_point in entry_points_result:
            try:
                loaded = entry_point.load()
                if isinstance(loaded, type) and issubclass(
                    loaded,
                    (DataProviderPlugin, ModelScorerPlugin, VisualizationPlugin),
                ):
                    candidate = loaded()
                elif callable(loaded) and not isinstance(
                    loaded,
                    (DataProviderPlugin, ModelScorerPlugin, VisualizationPlugin),
                ):
                    candidate = loaded()
                else:
                    candidate = loaded

                if isinstance(candidate, DataProviderPlugin):
                    self.register_data_provider(candidate)
                    discovered.append(candidate.get_manifest().extension_id)
                elif isinstance(candidate, ModelScorerPlugin):
                    self.register_model_scorer(candidate)
                    discovered.append(candidate.get_manifest().extension_id)
                elif isinstance(candidate, VisualizationPlugin):
                    self.register_visualizer(candidate)
                    discovered.append(candidate.get_manifest().extension_id)
                else:
                    logger.warning(
                        "Ignoring entry point '%s': unsupported plugin type %s.",
                        entry_point.name,
                        type(candidate).__name__,
                    )
            except HITLViolationError:
                raise
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "Failed to load extension entry point '%s': %s",
                    entry_point.name,
                    exc,
                )

        return discovered
