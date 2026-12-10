import { useEffect, useState } from "react";
import { Check, Cpu, KeyRound, Save } from "lucide-react";
import {
  LLMProviderName,
  LLMProviderNameSchema,
  LLMRouteConfig,
  LLMRouteConfigSchema,
  TaskType,
} from "../types/contracts";

interface ModelRoutingPanelProps {
  routes: LLMRouteConfig[];
  savingTaskType: TaskType | null;
  lastSavedTaskType: TaskType | null;
  serverError: string | null;
  onSaveRoute: (route: LLMRouteConfig) => Promise<void>;
}

const TASK_ORDER: readonly TaskType[] = ["triage", "chart_vision", "eod_review"];

const TASK_LABELS: Record<TaskType, { title: string; subtitle: string }> = {
  triage: {
    title: "Triage",
    subtitle: "Fast quantitative + qualitative setup grading",
  },
  chart_vision: {
    title: "Chart Vision",
    subtitle: "Multimodal chart snapshot inspection",
  },
  eod_review: {
    title: "EOD Review",
    subtitle: "End-of-day discipline & edge synthesis",
  },
};

const PROVIDER_DEFAULTS: Record<
  LLMProviderName,
  { modelId: string; envVar: string | null }
> = {
  gemini: { modelId: "gemini/gemini-2.5-flash", envVar: "GEMINI_API_KEY" },
  anthropic: { modelId: "anthropic/claude-sonnet-4-20250514", envVar: "ANTHROPIC_API_KEY" },
  openai: { modelId: "openai/gpt-4o", envVar: "OPENAI_API_KEY" },
  openrouter: { modelId: "openrouter/anthropic/claude-3.7-sonnet", envVar: "OPENROUTER_API_KEY" },
  ollama: { modelId: "ollama/qwen2.5:14b", envVar: null },
  mock: { modelId: "mock-triage-v1", envVar: null },
};

const KNOWN_DEFAULT_MODELS = new Set(
  Object.values(PROVIDER_DEFAULTS).map((entry) => entry.modelId)
);
KNOWN_DEFAULT_MODELS.add("gemini/gemini-2.5-pro");

const KNOWN_DEFAULT_ENV_VARS = new Set(
  Object.values(PROVIDER_DEFAULTS)
    .map((entry) => entry.envVar)
    .filter((val): val is string => val !== null)
);

interface RouteDraftState {
  provider: LLMProviderName;
  model_id: string;
  api_key_env_var: string;
}

function buildDraftMap(routes: LLMRouteConfig[]): Record<TaskType, RouteDraftState> {
  const map = {} as Record<TaskType, RouteDraftState>;
  for (const task of TASK_ORDER) {
    const existing = routes.find((r) => r.task_type === task);
    if (existing) {
      map[task] = {
        provider: existing.provider,
        model_id: existing.model_id,
        api_key_env_var: existing.api_key_env_var ?? "",
      };
    } else {
      map[task] = {
        provider: "mock",
        model_id: PROVIDER_DEFAULTS.mock.modelId,
        api_key_env_var: "",
      };
    }
  }
  return map;
}

export function ModelRoutingPanel({
  routes,
  savingTaskType,
  lastSavedTaskType,
  serverError,
  onSaveRoute,
}: ModelRoutingPanelProps) {
  const [drafts, setDrafts] = useState<Record<TaskType, RouteDraftState>>(() =>
    buildDraftMap(routes)
  );
  const [validationErrors, setValidationErrors] = useState<Partial<Record<TaskType, string>>>({});

  useEffect(() => {
    setDrafts(buildDraftMap(routes));
  }, [routes]);

  const handleProviderChange = (task: TaskType, nextProviderValue: string) => {
    const parsedProvider = LLMProviderNameSchema.parse(nextProviderValue);
    const defaults = PROVIDER_DEFAULTS[parsedProvider];

    setDrafts((prev) => {
      const current = prev[task];
      const nextModel =
        current.model_id.trim() === "" || KNOWN_DEFAULT_MODELS.has(current.model_id.trim())
          ? defaults.modelId
          : current.model_id;
      const nextEnvVar =
        current.api_key_env_var.trim() === "" ||
        KNOWN_DEFAULT_ENV_VARS.has(current.api_key_env_var.trim())
          ? (defaults.envVar ?? "")
          : current.api_key_env_var;

      return {
        ...prev,
        [task]: {
          provider: parsedProvider,
          model_id: nextModel,
          api_key_env_var: nextEnvVar,
        },
      };
    });

    setValidationErrors((prev) => ({ ...prev, [task]: undefined }));
  };

  const handleFieldChange = (
    task: TaskType,
    field: "model_id" | "api_key_env_var",
    value: string
  ) => {
    setDrafts((prev) => ({
      ...prev,
      [task]: {
        ...prev[task],
        [field]: value,
      },
    }));
    setValidationErrors((prev) => ({ ...prev, [task]: undefined }));
  };

  const handleSave = async (task: TaskType) => {
    const baseRoute = routes.find((r) => r.task_type === task);
    const draft = drafts[task];
    const trimmedEnvVar = draft.api_key_env_var.trim();

    const candidate: LLMRouteConfig = {
      task_type: task,
      provider: draft.provider,
      model_id: draft.model_id.trim(),
      temperature: baseRoute?.temperature ?? 0.1,
      max_tokens: baseRoute?.max_tokens ?? 1024,
      timeout_seconds: baseRoute?.timeout_seconds ?? 15.0,
      api_base: baseRoute?.api_base ?? null,
      api_key_env_var: trimmedEnvVar === "" ? null : trimmedEnvVar,
    };

    const parsed = LLMRouteConfigSchema.safeParse(candidate);
    if (!parsed.success) {
      const firstIssue = parsed.error.issues[0];
      setValidationErrors((prev) => ({
        ...prev,
        [task]: firstIssue?.message ?? "Invalid LiteLLM route configuration.",
      }));
      return;
    }

    setValidationErrors((prev) => ({ ...prev, [task]: undefined }));
    await onSaveRoute(parsed.data);
  };

  return (
    <section
      aria-label="LiteLLM Model Routing"
      className="rounded-md border border-slate-800 bg-slate-900/50"
    >
      <div className="border-b border-slate-800 px-4 py-3">
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-1.5">
            <Cpu className="h-4 w-4 text-emerald-400" aria-hidden="true" />
            <h2 className="text-sm font-semibold tracking-tight text-slate-100">
              Swappable AI Gateway (LiteLLM)
            </h2>
          </div>
          <span className="font-mono text-[11px] text-slate-400">Task-Scoped</span>
        </div>
        <p className="mt-0.5 flex items-center gap-1.5 text-[11px] text-slate-400">
          <KeyRound className="h-3 w-3 text-slate-500" aria-hidden="true" />
          Reference environment variable names only — raw API keys are prohibited.
        </p>
      </div>

      {serverError ? (
        <div
          role="alert"
          className="border-b border-rose-500/30 bg-rose-950/30 px-4 py-2 text-xs text-rose-200"
        >
          {serverError}
        </div>
      ) : null}

      <div className="divide-y divide-slate-800">
        {TASK_ORDER.map((task) => {
          const draft = drafts[task];
          const meta = TASK_LABELS[task];
          const isSaving = savingTaskType === task;
          const isSaved = lastSavedTaskType === task && !isSaving;
          const validationError = validationErrors[task];

          return (
            <div key={task} data-route-task={task} className="space-y-2.5 px-4 py-3">
              <div className="flex items-center justify-between gap-2">
                <div>
                  <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-200">
                    {meta.title}
                  </h3>
                  <p className="text-[11px] text-slate-400">{meta.subtitle}</p>
                </div>

                <button
                  id={`btn-save-route-${task}`}
                  type="button"
                  disabled={isSaving}
                  onClick={() => void handleSave(task)}
                  className="inline-flex items-center gap-1 rounded border border-slate-700 bg-slate-800 px-2.5 py-1 text-[11px] font-medium text-slate-200 transition-colors hover:border-emerald-500/50 hover:text-emerald-200 disabled:cursor-not-allowed disabled:opacity-50"
                >
                  {isSaved ? (
                    <>
                      <Check className="h-3 w-3 text-emerald-400" aria-hidden="true" />
                      Saved
                    </>
                  ) : (
                    <>
                      <Save className="h-3 w-3" aria-hidden="true" />
                      {isSaving ? "Saving..." : "Save Route"}
                    </>
                  )}
                </button>
              </div>

              <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                <div>
                  <label
                    htmlFor={`select-provider-${task}`}
                    className="block text-[11px] text-slate-400"
                  >
                    Provider
                  </label>
                  <select
                    id={`select-provider-${task}`}
                    value={draft.provider}
                    onChange={(event) => handleProviderChange(task, event.target.value)}
                    className="mt-1 block w-full rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5 font-mono text-xs text-slate-100 focus:border-emerald-500 focus:outline-none"
                  >
                    {LLMProviderNameSchema.options.map((providerName) => (
                      <option key={providerName} value={providerName}>
                        {providerName}
                      </option>
                    ))}
                  </select>
                </div>

                <div>
                  <label
                    htmlFor={`input-model-${task}`}
                    className="block text-[11px] text-slate-400"
                  >
                    Model ID
                  </label>
                  <input
                    id={`input-model-${task}`}
                    type="text"
                    value={draft.model_id}
                    onChange={(event) =>
                      handleFieldChange(task, "model_id", event.target.value)
                    }
                    className="mt-1 block w-full rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5 font-mono text-xs text-slate-100 focus:border-emerald-500 focus:outline-none"
                  />
                </div>
              </div>

              <div>
                <label
                  htmlFor={`input-env-${task}`}
                  className="block text-[11px] text-slate-400"
                >
                  API Key Env Var Name (Never Raw Secret)
                </label>
                <input
                  id={`input-env-${task}`}
                  type="text"
                  value={draft.api_key_env_var}
                  placeholder="Optional (e.g. GEMINI_API_KEY)"
                  onChange={(event) =>
                    handleFieldChange(task, "api_key_env_var", event.target.value)
                  }
                  className="mt-1 block w-full rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5 font-mono text-xs text-slate-100 placeholder:text-slate-600 focus:border-emerald-500 focus:outline-none"
                />
              </div>

              {validationError ? (
                <p role="alert" className="text-[11px] text-rose-400">
                  {validationError}
                </p>
              ) : null}
            </div>
          );
        })}
      </div>
    </section>
  );
}
