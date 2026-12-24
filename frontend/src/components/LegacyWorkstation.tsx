import { useEffect, useMemo, useState } from "react";
import { Lock } from "lucide-react";
import { ExtensionHubPanel } from "./ExtensionHubPanel";
import { ModelRoutingPanel } from "./ModelRoutingPanel";
import { ProviderCapabilitiesBar } from "./ProviderCapabilitiesBar";
import { RecommendationFeed } from "./RecommendationFeed";
import { StrategyRiskSelector } from "./StrategyRiskSelector";
import {
  ApiDataSource,
  OFFLINE_SEED_DATA,
  StrategyExportResult,
  draftOrderTicket,
  exportSanitizedStrategy,
  fetchExtensions,
  fetchProviderCapabilities,
  fetchRecommendations,
  fetchRoutingConfigs,
  fetchStrategiesCatalog,
  fetchVisualizationOverlay,
  registerScorerExtension,
  runEodReview,
  simulateTradingViewWebhook,
  updateRoutingConfig,
} from "../lib/apiClient";
import {
  AccountRiskProfile,
  CapabilitiesManifest,
  EODReviewSummary,
  ExtensionManifest,
  LLMRouteConfig,
  StrategyDefinition,
  TaskType,
  TradeRecommendationCard,
  TradeRecommendationCardSchema,
  VisualizationOverlayPayload,
} from "../types/contracts";

export function LegacyWorkstation() {
  const [providers, setProviders] = useState<CapabilitiesManifest[]>(
    () => OFFLINE_SEED_DATA.providers
  );
  const [strategies, setStrategies] = useState<StrategyDefinition[]>(
    () => OFFLINE_SEED_DATA.catalog.strategies
  );
  const [riskProfiles, setRiskProfiles] = useState<AccountRiskProfile[]>(
    () => OFFLINE_SEED_DATA.catalog.risk_profiles
  );
  const [routingConfigs, setRoutingConfigs] = useState<LLMRouteConfig[]>(
    () => OFFLINE_SEED_DATA.routing
  );
  const [recommendations, setRecommendations] = useState<TradeRecommendationCard[]>(
    () => OFFLINE_SEED_DATA.recommendations
  );
  const [extensions, setExtensions] = useState<ExtensionManifest[]>(
    () => OFFLINE_SEED_DATA.extensions
  );
  const [visualizationOverlay, setVisualizationOverlay] =
    useState<VisualizationOverlayPayload | null>(() => OFFLINE_SEED_DATA.visualizationOverlay);

  const [selectedStrategyId, setSelectedStrategyId] = useState<string>(
    OFFLINE_SEED_DATA.catalog.strategies[0]?.strategy_id ?? "orb_breakout"
  );
  const [selectedRiskProfileId, setSelectedRiskProfileId] = useState<string>(
    OFFLINE_SEED_DATA.catalog.risk_profiles[0]?.profile_id ?? "prop_firm_50k"
  );
  const [selectedScorerId, setSelectedScorerId] = useState<string>("litellm_gateway");
  const [selectedCardId, setSelectedCardId] = useState<string | null>(
    OFFLINE_SEED_DATA.recommendations[0]?.card_id ?? null
  );

  const [dataSource, setDataSource] = useState<ApiDataSource>("offline");
  const [isBootstrapping, setIsBootstrapping] = useState<boolean>(true);
  const [isSimulating, setIsSimulating] = useState<boolean>(false);
  const [draftingCardId, setDraftingCardId] = useState<string | null>(null);
  const [isRunningEod, setIsRunningEod] = useState<boolean>(false);
  const [isExporting, setIsExporting] = useState<boolean>(false);
  const [isRefreshingOverlay, setIsRefreshingOverlay] = useState<boolean>(false);
  const [isRegisteringExtension, setIsRegisteringExtension] = useState<boolean>(false);
  const [savingTaskType, setSavingTaskType] = useState<TaskType | null>(null);
  const [lastSavedTaskType, setLastSavedTaskType] = useState<TaskType | null>(null);

  const [eodReview, setEodReview] = useState<EODReviewSummary | null>(null);
  const [exportedYaml, setExportedYaml] = useState<StrategyExportResult | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [routingError, setRoutingError] = useState<string | null>(null);
  const [extensionError, setExtensionError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;

    async function loadWorkstation() {
      try {
        const [provRes, stratRes, routeRes, recRes, extRes] = await Promise.all([
          fetchProviderCapabilities(),
          fetchStrategiesCatalog(),
          fetchRoutingConfigs(),
          fetchRecommendations(),
          fetchExtensions(),
        ]);

        if (!active) {
          return;
        }

        const topCard = recRes.data[0] ?? null;
        const vizExt = extRes.data.find((ext) => ext.port === "visualization");
        const overlayRes = await fetchVisualizationOverlay({
          symbol: topCard?.symbol ?? stratRes.data.strategies[0]?.instruments[0] ?? "ES",
          timeframe: stratRes.data.strategies[0]?.timeframes[0] ?? "5m",
          cardId: topCard?.card_id ?? null,
          extensionId: vizExt?.extension_id ?? "fastpath_payoff_band",
        });

        if (!active) {
          return;
        }

        setProviders(provRes.data);
        setStrategies(stratRes.data.strategies);
        setRiskProfiles(stratRes.data.risk_profiles);
        setRoutingConfigs(routeRes.data);
        setRecommendations(recRes.data);
        setExtensions(extRes.data);
        setVisualizationOverlay(overlayRes.data);
        setSelectedCardId(topCard?.card_id ?? null);

        if (stratRes.data.strategies.length > 0) {
          setSelectedStrategyId((prev) =>
            stratRes.data.strategies.some((s) => s.strategy_id === prev)
              ? prev
              : stratRes.data.strategies[0].strategy_id
          );
        }
        if (stratRes.data.risk_profiles.length > 0) {
          setSelectedRiskProfileId((prev) =>
            stratRes.data.risk_profiles.some((p) => p.profile_id === prev)
              ? prev
              : stratRes.data.risk_profiles[0].profile_id
          );
        }
        const scorers = extRes.data.filter((ext) => ext.port === "model_scorer");
        if (scorers.length > 0) {
          setSelectedScorerId((prev) =>
            scorers.some((s) => s.extension_id === prev) ? prev : scorers[0].extension_id
          );
        }

        const anyLive =
          provRes.source === "live" ||
          stratRes.source === "live" ||
          routeRes.source === "live" ||
          recRes.source === "live" ||
          extRes.source === "live" ||
          overlayRes.source === "live";
        setDataSource(anyLive ? "live" : "offline");
      } catch (err) {
        if (!active) {
          return;
        }
        setActionError(
          err instanceof Error ? err.message : "Failed to load workstation state."
        );
      } finally {
        if (active) {
          setIsBootstrapping(false);
        }
      }
    }

    void loadWorkstation();

    return () => {
      active = false;
    };
  }, []);

  const activeStrategy = useMemo(
    () => strategies.find((s) => s.strategy_id === selectedStrategyId) ?? strategies[0],
    [strategies, selectedStrategyId]
  );

  const activeRiskProfile = useMemo(
    () =>
      riskProfiles.find((p) => p.profile_id === selectedRiskProfileId) ?? riskProfiles[0],
    [riskProfiles, selectedRiskProfileId]
  );

  const activeOverlayCard = useMemo(
    () => recommendations.find((c) => c.card_id === selectedCardId) ?? recommendations[0] ?? null,
    [recommendations, selectedCardId]
  );

  const draftingBroker = useMemo(
    () =>
      providers.find(
        (provider) => provider.can_draft_orders && provider.connection_state !== "disconnected"
      ) ?? providers.find((provider) => provider.can_draft_orders),
    [providers]
  );

  const canDraftOrders = Boolean(draftingBroker);

  const refreshOverlayForCard = async (
    card: TradeRecommendationCard | null,
    updateDataSource = false
  ) => {
    setExtensionError(null);
    setIsRefreshingOverlay(true);
    try {
      const vizExt = extensions.find((ext) => ext.port === "visualization");
      const overlayRes = await fetchVisualizationOverlay({
        symbol: card?.symbol ?? activeStrategy?.instruments[0] ?? "ES",
        timeframe: activeStrategy?.timeframes[0] ?? "5m",
        cardId: card?.card_id ?? null,
        extensionId: vizExt?.extension_id ?? "fastpath_payoff_band",
      });
      setVisualizationOverlay(overlayRes.data);
      if (updateDataSource) {
        setDataSource(overlayRes.source);
      }
    } catch (err) {
      setExtensionError(
        err instanceof Error ? err.message : "Failed to refresh visualization overlay."
      );
    } finally {
      setIsRefreshingOverlay(false);
    }
  };

  const handleSimulateWebhook = async () => {
    if (!activeStrategy || !activeRiskProfile) {
      return;
    }
    setActionError(null);
    setIsSimulating(true);
    try {
      const result = await simulateTradingViewWebhook({
        strategy: activeStrategy,
        riskProfile: activeRiskProfile,
        routingConfigs,
        scorerExtensionId: selectedScorerId,
      });
      setRecommendations((prev) => [result.data, ...prev]);
      setSelectedCardId(result.data.card_id);
      setDataSource(result.source);
      await refreshOverlayForCard(result.data, false);
    } catch (err) {
      setActionError(
        err instanceof Error ? err.message : "Failed to simulate TradingView setup."
      );
    } finally {
      setIsSimulating(false);
    }
  };

  const handleDraftTicket = async (cardId: string) => {
    const targetCard = recommendations.find((c) => c.card_id === cardId);
    if (!targetCard || !draftingBroker) {
      return;
    }
    setActionError(null);
    setDraftingCardId(cardId);
    try {
      const result = await draftOrderTicket({
        card: targetCard,
        brokerProviderId: draftingBroker.provider_id,
      });
      setRecommendations((prev) =>
        prev.map((card) => {
          if (card.card_id !== cardId) {
            return card;
          }
          if (result.data.updatedCard) {
            return result.data.updatedCard;
          }
          return TradeRecommendationCardSchema.parse({
            ...card,
            action_status: "DRAFTED_NON_EXECUTING",
            order_ticket_draft: result.data.draft,
          });
        })
      );
      setDataSource(result.source);
    } catch (err) {
      setActionError(
        err instanceof Error ? err.message : "Failed to stage non-executing ticket draft."
      );
    } finally {
      setDraftingCardId(null);
    }
  };

  const handleRunEodReview = async () => {
    setActionError(null);
    setIsRunningEod(true);
    try {
      const result = await runEodReview();
      setEodReview(result.data);
      setDataSource(result.source);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Failed to run EOD review.");
    } finally {
      setIsRunningEod(false);
    }
  };

  const handleExportStrategy = async () => {
    if (!activeStrategy) {
      return;
    }
    setActionError(null);
    setIsExporting(true);
    try {
      const result = await exportSanitizedStrategy({
        strategy: activeStrategy,
        riskProfile: null,
      });
      setExportedYaml(result.data);
      setDataSource(result.source);
    } catch (err) {
      setActionError(
        err instanceof Error ? err.message : "Failed to export sanitized strategy YAML."
      );
    } finally {
      setIsExporting(false);
    }
  };

  const handleSaveRoute = async (updatedRoute: LLMRouteConfig) => {
    setRoutingError(null);
    setSavingTaskType(updatedRoute.task_type);
    try {
      const result = await updateRoutingConfig(updatedRoute);
      setRoutingConfigs(result.data);
      setLastSavedTaskType(updatedRoute.task_type);
      setDataSource(result.source);
    } catch (err) {
      setRoutingError(
        err instanceof Error ? err.message : "Failed to save LiteLLM routing config."
      );
    } finally {
      setSavingTaskType(null);
    }
  };

  const handleRegisterExtension = async (manifest: ExtensionManifest) => {
    setExtensionError(null);
    setIsRegisteringExtension(true);
    try {
      const result = await registerScorerExtension(manifest);
      setExtensions((prev) => {
        const exists = prev.some((ext) => ext.extension_id === result.data.extension_id);
        if (exists) {
          return prev.map((ext) =>
            ext.extension_id === result.data.extension_id ? result.data : ext
          );
        }
        return [...prev, result.data];
      });
      if (result.data.port === "model_scorer") {
        setSelectedScorerId(result.data.extension_id);
      }
      setDataSource(result.source);
    } catch (err) {
      setExtensionError(
        err instanceof Error ? err.message : "Failed to register extension."
      );
      throw err;
    } finally {
      setIsRegisteringExtension(false);
    }
  };

  return (
    <div className="min-h-screen bg-[#06090f] text-slate-100">
      <header className="border-b border-slate-800 bg-[#06090f]">
        <div className="mx-auto flex w-full max-w-[1440px] flex-wrap items-center justify-between gap-3 px-4 py-3 sm:px-6">
          <div className="flex items-center gap-3">
            <svg
              width="28"
              height="28"
              viewBox="0 0 28 28"
              fill="none"
              aria-hidden="true"
              className="shrink-0"
            >
              <rect
                x="1"
                y="1"
                width="26"
                height="26"
                rx="4"
                stroke="#1e293b"
                strokeWidth="1.5"
                fill="#0b111d"
              />
              <path
                d="M7 18.5V13.5M12 18.5V9.5M17 18.5V12M22 18.5V7.5"
                stroke="#10b981"
                strokeWidth="2"
                strokeLinecap="round"
              />
            </svg>
            <div className="flex flex-wrap items-center gap-3">
              <h1 className="flex items-baseline gap-1.5 text-lg tracking-tight">
                <span className="font-semibold text-slate-50">FastPath</span>
                <span className="text-sm font-normal text-slate-400">Trading</span>
              </h1>
              <img
                src="/branding/rock-prob-logo-w-name-landscape-transparent.png"
                alt="Rockson Probabilities"
                className="h-5 w-auto select-none opacity-75"
              />
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <span className="inline-flex items-center gap-1.5 rounded border border-amber-500/35 bg-amber-500/10 px-2.5 py-1 font-mono text-[11px] font-medium text-amber-300">
              <Lock className="h-3 w-3" aria-hidden="true" />
              HITL NON-EXECUTING WORKSTATION
            </span>
            <span
              data-testid="connection-mode-badge"
              data-mode={dataSource}
              className={
                dataSource === "live"
                  ? "hidden"
                  : "rounded border border-slate-700 bg-slate-900 px-2.5 py-1 font-mono text-[11px] text-slate-300"
              }
            >
              {dataSource === "offline" ? "Standalone Offline Mode" : null}
            </span>
          </div>
        </div>
      </header>

      <main className="mx-auto flex w-full max-w-[1440px] flex-col gap-4 px-4 py-4 sm:px-6">
        <ProviderCapabilitiesBar providers={providers} isLoading={isBootstrapping} />

        <div className="grid grid-cols-1 items-start gap-4 lg:grid-cols-12">
          <div className="lg:col-span-8">
            <RecommendationFeed
              recommendations={recommendations}
              canDraftOrders={canDraftOrders}
              draftingCardId={draftingCardId}
              isSimulating={isSimulating}
              isRunningEod={isRunningEod}
              eodReview={eodReview}
              activeStrategyName={activeStrategy?.name ?? selectedStrategyId}
              activeRiskProfileName={activeRiskProfile?.name ?? selectedRiskProfileId}
              actionError={actionError}
              onSimulateWebhook={() => void handleSimulateWebhook()}
              onDraftTicket={(cardId) => void handleDraftTicket(cardId)}
              onRunEodReview={() => void handleRunEodReview()}
            />
          </div>

          <div className="flex flex-col gap-4 lg:col-span-4">
            <StrategyRiskSelector
              strategies={strategies}
              riskProfiles={riskProfiles}
              selectedStrategyId={selectedStrategyId}
              selectedRiskProfileId={selectedRiskProfileId}
              onSelectStrategy={(id) => {
                setSelectedStrategyId(id);
                setExportedYaml(null);
              }}
              onSelectRiskProfile={(id) => setSelectedRiskProfileId(id)}
              onExportStrategy={() => void handleExportStrategy()}
              exportedYaml={exportedYaml}
              isExporting={isExporting}
            />

            <ModelRoutingPanel
              routes={routingConfigs}
              savingTaskType={savingTaskType}
              lastSavedTaskType={lastSavedTaskType}
              serverError={routingError}
              onSaveRoute={handleSaveRoute}
            />
          </div>
        </div>

        <ExtensionHubPanel
          extensions={extensions}
          selectedScorerId={selectedScorerId}
          overlay={visualizationOverlay}
          activeSymbol={activeOverlayCard?.symbol ?? activeStrategy?.instruments[0] ?? "ES"}
          activeCardId={activeOverlayCard?.card_id ?? null}
          isRefreshingOverlay={isRefreshingOverlay}
          isRegistering={isRegisteringExtension}
          serverError={extensionError}
          onSelectScorer={(extensionId) => setSelectedScorerId(extensionId)}
          onRefreshOverlay={() => void refreshOverlayForCard(activeOverlayCard, true)}
          onRegisterExtension={handleRegisterExtension}
        />
      </main>
    </div>
  );
}

export default LegacyWorkstation;
