"use client";

import { useState, useEffect } from "react";
import Link from "next/link";
import {
  ArrowLeft,
  ChevronRight,
  Eye,
  EyeOff,
  Loader2,
  CheckCircle2,
  XCircle,
  Zap,
  Save,
  ExternalLink,
  Info,
} from "lucide-react";
import {
  getSettings,
  updateLLMSettings,
  testLLM,
  ApiError,
  type LLMSettings,
} from "@/lib/api";
import { useSession } from "@/stores/session";

const PROVIDERS = [
  { value: "openai", label: "OpenAI" },
  { value: "anthropic", label: "Anthropic" },
  { value: "google", label: "Google" },
  { value: "ollama", label: "Ollama / Local" },
  { value: "other", label: "Other" },
] as const;

const MODEL_PLACEHOLDERS: Record<string, string> = {
  openai: "gpt-4o, gpt-4o-mini, gpt-3.5-turbo",
  anthropic: "claude-sonnet-4-20250514, claude-3-haiku-20240307",
  google: "gemini-1.5-pro, gemini-1.5-flash",
  ollama: "llama3, codellama, mistral",
  other: "model-name",
};

type TestStatus = "idle" | "testing" | "success" | "error";
type SaveStatus = "idle" | "saving" | "success" | "error";

export default function SettingsPage() {
  const { sessionId, llmProvider, llmModel, llmApiKey, setLLM, setSessionId } = useSession();

  const [provider, setProvider] = useState(llmProvider || "openai");
  const [model, setModel] = useState(llmModel || "");
  const [apiKey, setApiKey] = useState(llmApiKey || "");
  const [showApiKey, setShowApiKey] = useState(false);

  const [testStatus, setTestStatus] = useState<TestStatus>("idle");
  const [testMessage, setTestMessage] = useState("");
  const [testModelUsed, setTestModelUsed] = useState("");

  const [saveStatus, setSaveStatus] = useState<SaveStatus>("idle");
  const [saveMessage, setSaveMessage] = useState("");

  const [loading, setLoading] = useState(true);
  const [metadataSets, setMetadataSets] = useState(0);
  const [activeSessions, setActiveSessions] = useState(0);

  useEffect(() => {
    let cancelled = false;
    async function load() {
      try {
        const settings = await getSettings();
        if (cancelled) return;
        if (settings.llm.provider && !llmProvider) {
          setProvider(settings.llm.provider);
        }
        if (settings.llm.model && !llmModel) {
          setModel(settings.llm.model);
        }
        setMetadataSets(settings.metadata_sets);
        setActiveSessions(settings.active_sessions);
      } catch {
        // settings endpoint may not be available yet
      } finally {
        if (!cancelled) setLoading(false);
      }
    }
    load();
    return () => {
      cancelled = true;
    };
  }, [llmProvider, llmModel]);

  const buildSettings = (): LLMSettings => ({
    provider,
    model,
    api_key: apiKey,
    session_id: sessionId,
  });

  const handleTest = async () => {
    setTestStatus("testing");
    setTestMessage("");
    setTestModelUsed("");

    try {
      const result = await testLLM(buildSettings());
      if (result.success) {
        setTestStatus("success");
        setTestMessage(result.message);
        setTestModelUsed(result.model_used);
      } else {
        setTestStatus("error");
        setTestMessage(result.message);
      }
    } catch (err) {
      setTestStatus("error");
      if (err instanceof ApiError) {
        setTestMessage(err.detail);
      } else if (err instanceof Error) {
        setTestMessage(err.message);
      } else {
        setTestMessage("Connection test failed unexpectedly.");
      }
    }
  };

  const handleSave = async () => {
    setSaveStatus("saving");
    setSaveMessage("");

    try {
      const result = await updateLLMSettings(buildSettings());
      if (result.success) {
        setSaveStatus("success");
        setSaveMessage(result.message);
        if (result.session_id) {
          setSessionId(result.session_id);
        }
        setLLM(provider, model, apiKey);
      } else {
        setSaveStatus("error");
        setSaveMessage(result.message);
      }
    } catch (err) {
      setSaveStatus("error");
      if (err instanceof ApiError) {
        setSaveMessage(err.detail);
      } else if (err instanceof Error) {
        setSaveMessage(err.message);
      } else {
        setSaveMessage("Failed to save settings.");
      }
    }
  };

  return (
    <div className="min-h-screen bg-background flex flex-col">
      {/* Header */}
      <header className="w-full border-b border-border bg-surface/60 backdrop-blur-sm">
        <div className="max-w-3xl mx-auto px-6 h-16 flex items-center justify-between">
          <div className="flex items-center gap-2">
            <Link
              href="/"
              className="p-2 -ml-2 rounded-button text-text-secondary hover:text-text-primary hover:bg-surface-hover"
              aria-label="Back to home"
            >
              <ArrowLeft className="w-5 h-5" />
            </Link>
            <Link
              href="/"
              className="flex items-center gap-2 text-text-secondary hover:text-text-primary"
            >
              <div className="w-6 h-6 rounded-[4px] bg-accent flex items-center justify-center">
                <span className="text-white font-bold text-[10px]">FQ</span>
              </div>
              <span className="text-sm font-medium">FileQL</span>
            </Link>
            <ChevronRight className="w-4 h-4 text-text-muted" />
            <span className="text-sm font-semibold text-text-primary">
              Settings
            </span>
          </div>
        </div>
      </header>

      {/* Main */}
      <main className="flex-1 max-w-3xl mx-auto w-full px-6 py-10 space-y-8">
        {/* LLM Configuration Card */}
        <section className="bg-surface border border-border rounded-card shadow-soft overflow-hidden">
          <div className="px-6 py-5 border-b border-border">
            <h2 className="text-lg font-semibold text-text-primary">
              LLM Configuration
            </h2>
            <p className="text-sm text-text-secondary mt-1">
              Configure the language model that powers SQL generation.
            </p>
          </div>

          <div className="px-6 py-6 space-y-5">
            {/* Provider */}
            <div>
              <label
                htmlFor="provider"
                className="block text-sm font-medium text-text-primary mb-1.5"
              >
                Provider
              </label>
              <select
                id="provider"
                value={provider}
                onChange={(e) => {
                  setProvider(e.target.value);
                  setTestStatus("idle");
                  setSaveStatus("idle");
                }}
                className="w-full px-4 py-2.5 bg-background border border-border rounded-button text-sm text-text-primary focus:outline-none focus:border-accent focus:ring-1 focus:ring-accent/30 appearance-none cursor-pointer"
              >
                {PROVIDERS.map((p) => (
                  <option key={p.value} value={p.value}>
                    {p.label}
                  </option>
                ))}
              </select>
            </div>

            {/* Model */}
            <div>
              <label
                htmlFor="model"
                className="block text-sm font-medium text-text-primary mb-1.5"
              >
                Model
              </label>
              <input
                id="model"
                type="text"
                value={model}
                onChange={(e) => {
                  setModel(e.target.value);
                  setTestStatus("idle");
                  setSaveStatus("idle");
                }}
                placeholder={MODEL_PLACEHOLDERS[provider] || "model-name"}
                className="w-full px-4 py-2.5 bg-background border border-border rounded-button text-sm text-text-primary placeholder:text-text-muted focus:outline-none focus:border-accent focus:ring-1 focus:ring-accent/30"
              />
              <p className="text-xs text-text-muted mt-1.5">
                Enter the exact model identifier your provider expects.
              </p>
            </div>

            {/* API Key */}
            <div>
              <label
                htmlFor="apiKey"
                className="block text-sm font-medium text-text-primary mb-1.5"
              >
                API Key
              </label>
              <div className="relative">
                <input
                  id="apiKey"
                  type={showApiKey ? "text" : "password"}
                  value={apiKey}
                  onChange={(e) => {
                    setApiKey(e.target.value);
                    setTestStatus("idle");
                    setSaveStatus("idle");
                  }}
                  placeholder={
                    provider === "ollama"
                      ? "Not required for local models"
                      : "sk-... or your provider key"
                  }
                  className="w-full px-4 py-2.5 pr-12 bg-background border border-border rounded-button text-sm text-text-primary placeholder:text-text-muted focus:outline-none focus:border-accent focus:ring-1 focus:ring-accent/30 font-mono"
                />
                <button
                  type="button"
                  onClick={() => setShowApiKey(!showApiKey)}
                  className="absolute right-3 top-1/2 -translate-y-1/2 p-1 rounded-button text-text-muted hover:text-text-primary hover:bg-surface-hover"
                  aria-label={showApiKey ? "Hide API key" : "Show API key"}
                >
                  {showApiKey ? (
                    <EyeOff className="w-4 h-4" />
                  ) : (
                    <Eye className="w-4 h-4" />
                  )}
                </button>
              </div>
              {provider === "ollama" && (
                <p className="text-xs text-text-muted mt-1.5">
                  Local models typically don&apos;t require an API key. Leave
                  blank if running locally.
                </p>
              )}
            </div>

            {/* Test Result */}
            {testStatus === "success" && (
              <div className="flex items-start gap-3 p-4 bg-green-50 border border-success/30 rounded-button">
                <CheckCircle2 className="w-5 h-5 text-success flex-shrink-0 mt-0.5" />
                <div>
                  <p className="text-sm font-medium text-success">
                    Connection successful
                  </p>
                  <p className="text-sm text-text-secondary mt-0.5">
                    {testMessage}
                  </p>
                  {testModelUsed && (
                    <p className="text-xs text-text-muted mt-1 font-mono">
                      Model: {testModelUsed}
                    </p>
                  )}
                </div>
              </div>
            )}

            {testStatus === "error" && (
              <div className="flex items-start gap-3 p-4 bg-red-50 border border-error/30 rounded-button">
                <XCircle className="w-5 h-5 text-error flex-shrink-0 mt-0.5" />
                <div>
                  <p className="text-sm font-medium text-error">
                    Connection failed
                  </p>
                  <p className="text-sm text-text-secondary mt-0.5">
                    {testMessage}
                  </p>
                </div>
              </div>
            )}

            {/* Save Result */}
            {saveStatus === "success" && (
              <div className="flex items-start gap-3 p-4 bg-green-50 border border-success/30 rounded-button">
                <CheckCircle2 className="w-5 h-5 text-success flex-shrink-0 mt-0.5" />
                <div>
                  <p className="text-sm font-medium text-success">
                    Settings saved
                  </p>
                  <p className="text-sm text-text-secondary mt-0.5">
                    {saveMessage}
                  </p>
                </div>
              </div>
            )}

            {saveStatus === "error" && (
              <div className="flex items-start gap-3 p-4 bg-red-50 border border-error/30 rounded-button">
                <XCircle className="w-5 h-5 text-error flex-shrink-0 mt-0.5" />
                <div>
                  <p className="text-sm font-medium text-error">
                    Failed to save
                  </p>
                  <p className="text-sm text-text-secondary mt-0.5">
                    {saveMessage}
                  </p>
                </div>
              </div>
            )}
          </div>

          {/* Actions */}
          <div className="px-6 py-4 border-t border-border bg-background flex items-center justify-between gap-3">
            <button
              onClick={handleTest}
              disabled={testStatus === "testing" || !model}
              className="inline-flex items-center gap-2 px-4 py-2.5 bg-background border border-border rounded-button text-sm font-medium text-text-primary hover:bg-surface-hover disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
            >
              {testStatus === "testing" ? (
                <Loader2 className="w-4 h-4 animate-spin" />
              ) : (
                <Zap className="w-4 h-4 text-teal" />
              )}
              {testStatus === "testing" ? "Testing..." : "Test Connection"}
            </button>

            <button
              onClick={handleSave}
              disabled={saveStatus === "saving" || !model || !provider}
              className="inline-flex items-center gap-2 px-5 py-2.5 bg-accent text-white rounded-button text-sm font-medium hover:bg-accent-hover disabled:opacity-50 disabled:cursor-not-allowed shadow-soft transition-colors"
            >
              {saveStatus === "saving" ? (
                <Loader2 className="w-4 h-4 animate-spin" />
              ) : (
                <Save className="w-4 h-4" />
              )}
              {saveStatus === "saving" ? "Saving..." : "Save Settings"}
            </button>
          </div>
        </section>

        {/* App Info Card */}
        <section className="bg-surface border border-border rounded-card shadow-soft overflow-hidden">
          <div className="px-6 py-5 border-b border-border">
            <h2 className="text-lg font-semibold text-text-primary">
              About FileQL
            </h2>
          </div>

          <div className="px-6 py-6 space-y-4">
            <div className="grid grid-cols-2 gap-4">
              <div className="bg-background border border-border rounded-button p-4">
                <p className="text-xs text-text-muted uppercase tracking-wider mb-1">
                  Version
                </p>
                <p className="text-sm font-semibold text-text-primary">
                  0.1.0-alpha
                </p>
              </div>
              <div className="bg-background border border-border rounded-button p-4">
                <p className="text-xs text-text-muted uppercase tracking-wider mb-1">
                  Metadata Sets
                </p>
                <p className="text-sm font-semibold text-text-primary">
                  {loading ? (
                    <span className="inline-block w-8 h-4 bg-border/50 rounded animate-pulse" />
                  ) : (
                    metadataSets
                  )}
                </p>
              </div>
              <div className="bg-background border border-border rounded-button p-4">
                <p className="text-xs text-text-muted uppercase tracking-wider mb-1">
                  Active Sessions
                </p>
                <p className="text-sm font-semibold text-text-primary">
                  {loading ? (
                    <span className="inline-block w-8 h-4 bg-border/50 rounded animate-pulse" />
                  ) : (
                    activeSessions
                  )}
                </p>
              </div>
              <div className="bg-background border border-border rounded-button p-4">
                <p className="text-xs text-text-muted uppercase tracking-wider mb-1">
                  License
                </p>
                <p className="text-sm font-semibold text-text-primary">MIT</p>
              </div>
            </div>

            <div className="flex items-center gap-2 pt-2">
              <Info className="w-4 h-4 text-text-muted flex-shrink-0" />
              <p className="text-xs text-text-muted">
                FileQL is a file-based Text-to-SQL engine. Bring your schema
                metadata or connect directly to generate precise SQL from
                natural language.
              </p>
            </div>

            <div className="flex items-center gap-4 pt-1">
              <a
                href="https://github.com/fileql/fileql"
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex items-center gap-1.5 text-sm text-teal hover:text-teal-hover transition-colors"
              >
                GitHub
                <ExternalLink className="w-3.5 h-3.5" />
              </a>
              <a
                href="https://fileql.dev/docs"
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex items-center gap-1.5 text-sm text-teal hover:text-teal-hover transition-colors"
              >
                Documentation
                <ExternalLink className="w-3.5 h-3.5" />
              </a>
              <a
                href="https://github.com/fileql/fileql/issues"
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex items-center gap-1.5 text-sm text-teal hover:text-teal-hover transition-colors"
              >
                Report Issue
                <ExternalLink className="w-3.5 h-3.5" />
              </a>
            </div>
          </div>
        </section>
      </main>
    </div>
  );
}
