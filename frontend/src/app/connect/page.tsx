"use client";

import { useState } from "react";
import Link from "next/link";
import {
  ArrowLeft,
  ArrowRight,
  ChevronRight,
  Check,
  Loader2,
  CheckCircle2,
  XCircle,
  Zap,
  Database,
  Server,
  Snowflake,
  Upload,
  MessageSquare,
} from "lucide-react";
import {
  testConnection,
  createConnection,
  listSchemas,
  listDatabases,
  useDatabase,
  startProfiling,
  getProfilingStatus,
  downloadProfiledMetadata,
  ApiError,
  type ConnectionConfig,
  type ProfileStatus,
  type SchemaInfo,
  updateLLMSettings,
} from "@/lib/api";
import { useSession } from "@/stores/session";

type Dialect = "postgres" | "mysql" | "sqlserver" | "snowflake";

interface DialectOption {
  value: Dialect;
  label: string;
  icon: React.ReactNode;
  description: string;
  defaultPort: number;
}

const DIALECTS: DialectOption[] = [
  {
    value: "postgres",
    label: "PostgreSQL",
    icon: <Database className="w-7 h-7" />,
    description: "Open-source relational database",
    defaultPort: 5432,
  },
  {
    value: "mysql",
    label: "MySQL",
    icon: <Database className="w-7 h-7" />,
    description: "Popular open-source RDBMS",
    defaultPort: 3306,
  },
  {
    value: "sqlserver",
    label: "SQL Server",
    icon: <Server className="w-7 h-7" />,
    description: "Microsoft SQL Server",
    defaultPort: 1433,
  },
  {
    value: "snowflake",
    label: "Snowflake",
    icon: <Snowflake className="w-7 h-7" />,
    description: "Cloud data warehouse",
    defaultPort: 443,
  },
];

type TestStatus = "idle" | "testing" | "success" | "error";
type ConnectStatus = "idle" | "connecting" | "success" | "error";

export default function ConnectPage() {
  const { setConnection, setActiveMetadata, sessionId, llmProvider, llmModel, llmApiKey, llmConfigured } = useSession();

  const [step, setStep] = useState(1);

  // Step 1: dialect
  const [dialect, setDialect] = useState<Dialect | null>(null);

  // Step 2: connection fields
  const [host, setHost] = useState("");
  const [port, setPort] = useState("");
  const [database, setDatabase] = useState("");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [account, setAccount] = useState("");
  const [warehouse, setWarehouse] = useState("");
  const [role, setRole] = useState("");
  const [schemaName, setSchemaName] = useState("");

  // Snowflake auth mode
  const [snowflakeAuth, setSnowflakeAuth] = useState<"mfa" | "service">("mfa");
  const [passcode, setPasscode] = useState("");
  const [privateKeyPem, setPrivateKeyPem] = useState("");
  const [privateKeyPassphrase, setPrivateKeyPassphrase] = useState("");

  // Test state
  const [testStatus, setTestStatus] = useState<TestStatus>("idle");
  const [testMessage, setTestMessage] = useState("");
  const [testTableCount, setTestTableCount] = useState<number | null>(null);

  // Connect state
  const [connectStatus, setConnectStatus] = useState<ConnectStatus>("idle");
  const [connectMessage, setConnectMessage] = useState("");
  const [connectedResult, setConnectedResult] = useState<{
    session_id: string;
    dialect: string;
    display_name: string;
    table_count: number;
  } | null>(null);

  // Profiling state (Step 4)
  const [profilingLevel, setProfilingLevel] = useState<"none" | "basic" | "full">("basic");
  const [maxSampleValues, setMaxSampleValues] = useState(20);
  const [profileStatus, setProfileStatus] = useState<ProfileStatus | null>(null);
  const [profileError, setProfileError] = useState("");
  const [isStartingProfile, setIsStartingProfile] = useState(false);
  const [schemas, setSchemas] = useState<SchemaInfo[]>([]);
  const [selectedTables, setSelectedTables] = useState<Record<string, boolean>>({});
  const [tableFilter, setTableFilter] = useState("");

  // Multi-database selection (all dialects)
  const [availableDatabases, setAvailableDatabases] = useState<string[]>([]);
  const [dbSelect, setDbSelect] = useState("");
  const [dbListError, setDbListError] = useState("");
  const [dbSetting, setDbSetting] = useState(false);

  // LLM description generation
  const [enrichWithLlm, setEnrichWithLlm] = useState(false);
  const [descriptionConcurrency, setDescriptionConcurrency] = useState(5);

  const selectedDialect = DIALECTS.find((d) => d.value === dialect);

  const buildConfig = (): ConnectionConfig => ({
    dialect: dialect || "",
    host,
    port: parseInt(port, 10) || selectedDialect?.defaultPort || 5432,
    database,
    username,
    password,
    ...(dialect === "snowflake"
      ? {
        account,
        warehouse,
        role,
        schema_name: schemaName,
        passcode: snowflakeAuth === "mfa" ? passcode : "",
        private_key_pem: snowflakeAuth === "service" ? privateKeyPem : "",
        private_key_passphrase:
          snowflakeAuth === "service" ? privateKeyPassphrase : "",
      }
      : {}),
  });

  const isStep2Valid = (): boolean => {
    if (dialect === "snowflake") {
      if (!account || !username) return false;
      if (snowflakeAuth === "mfa" && !password) return false;
      // Passcode is optional (e.g. for Duo Push)
      // if (snowflakeAuth === "mfa" && passcode.trim().length !== 6) return false;
      if (snowflakeAuth === "service" && !privateKeyPem) return false;
      return true;
    }
    if (!host || !username) return false;
    return true;
  };

  const handleTest = async () => {
    setTestStatus("testing");
    setTestMessage("");
    setTestTableCount(null);

    try {
      const result = await testConnection(buildConfig());
      if (result.success) {
        setTestStatus("success");
        setTestMessage(result.message);
        setTestTableCount(result.table_count);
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

  const handleConnect = async () => {
    setConnectStatus("connecting");
    setConnectMessage("");

    try {
      const result = await createConnection(buildConfig(), sessionId);
      setConnectStatus("success");
      setConnectedResult(result);
      setConnection(result.session_id, result.dialect, result.display_name);

      // Restore LLM settings to the active session (in case backend restarted and session was lost)
      if (llmConfigured) {
        await updateLLMSettings({
          provider: llmProvider,
          model: llmModel,
          api_key: llmApiKey,
          session_id: result.session_id,
        });
      }

      // MFA passcode is one-time; clear it from the UI after successful connect.
      if (dialect === "snowflake" && snowflakeAuth === "mfa") {
        setPasscode("");
      }

      // Fetch databases list for ALL dialects so user can pick one.
      try {
        const dbs = await listDatabases(result.session_id);
        setAvailableDatabases(dbs.databases || []);
        // Pre-select current database if specified, otherwise first in list
        setDbSelect(database.trim() || (dbs.databases && dbs.databases[0]) || "");
      } catch (e) {
        setDbListError(e instanceof ApiError ? e.detail : "Failed to list databases");
      }

      // If a database is already specified, load schemas/tables right away.
      if (database.trim()) {
        try {
          const schemaList = await listSchemas(result.session_id);
          setSchemas(schemaList);
          const all: Record<string, boolean> = {};
          schemaList.forEach((s) => s.tables.forEach((t) => (all[t] = true)));
          setSelectedTables(all);
        } catch {
          setSchemas([]);
        }
      }

      // If connecting from Step 2 (e.g. Snowflake MFA), advance to Step 3 to show the success UI.
      // The user wants to see the "Connection Successful" screen with options.
      if (step === 2) {
        setStep(3);
      }

      // Do NOT auto-advance to profiling config (step 4).
      // Let the user choose between Generate/Chat/Upload in the success UI (step 2).
      // setStep(4);
    } catch (err) {
      setConnectStatus("error");
      if (err instanceof ApiError) {
        setConnectMessage(err.detail);
      } else if (err instanceof Error) {
        setConnectMessage(err.message);
      } else {
        setConnectMessage("Failed to create connection.");
      }
    }
  };

  const handleStartProfiling = async () => {
    if (!connectedResult) return;
    setProfileError("");
    setProfileStatus(null);
    setIsStartingProfile(true);

    const includeTables = Object.entries(selectedTables)
      .filter(([, checked]) => checked)
      .map(([name]) => name);

    if (schemas.length > 0 && includeTables.length === 0) {
      setProfileError("Select at least one table to profile.");
      setIsStartingProfile(false);
      return;
    }

    try {
      const { job_id } = await startProfiling({
        session_id: connectedResult.session_id,
        profiling_level: profilingLevel,
        max_sample_values: maxSampleValues,
        sample_rows: 10000,
        include_schemas: schemas.map((s) => s.schema_name),
        include_tables: includeTables,
        exclude_tables: "",
        exclude_columns: "",
        enrich_with_llm: enrichWithLlm,
        description_concurrency: descriptionConcurrency,
      });

      // Optimistic update to show UI immediately
      setProfileStatus({
        job_id,
        status: "running",
        phase: "extraction",
        total_tables: includeTables.length || 0,
        completed_tables: 0,
        current_table: "",
        metadata_id: "",
        error: "",
        descriptions_total: 0,
        descriptions_completed: 0,
        elapsed_seconds: 0
      });
      setIsStartingProfile(false);

      // Poll for progress
      const poll = setInterval(async () => {
        try {
          const status = await getProfilingStatus(job_id);
          setProfileStatus(status);

          if (status.status === "completed") {
            clearInterval(poll);
            if (status.metadata_id) {
              setActiveMetadata(status.metadata_id);
            }
          } else if (status.status === "error") {
            clearInterval(poll);
            setProfileError(status.error || "Profiling failed");
          }
        } catch {
          clearInterval(poll);
          setProfileError("Profiler job not found. The server may have restarted. Start generation again.");
        }
      }, 1000);
    } catch (err) {
      setIsStartingProfile(false);
      if (err instanceof ApiError) {
        setProfileError(err.detail);
      } else if (err instanceof Error) {
        setProfileError(err.message);
      } else {
        setProfileError("Failed to start profiling");
      }
    }
  };

  const handleDownloadMetadata = async () => {
    if (!profileStatus?.job_id) return;
    try {
      const result = await downloadProfiledMetadata(profileStatus.job_id, "yaml");
      const blob = new Blob([result.content], { type: "text/yaml" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `${connectedResult?.dialect || "db"}_metadata.yaml`;
      a.click();
      URL.revokeObjectURL(url);
    } catch { }
  };

  const handleSetDatabase = async () => {
    if (!connectedResult) return;
    if (!dbSelect.trim()) {
      setDbListError("Select a database");
      return;
    }
    setDbSetting(true);
    setDbListError("");
    try {
      await useDatabase(connectedResult.session_id, dbSelect);
      // Now load schemas/tables
      const schemaList = await listSchemas(connectedResult.session_id);
      setSchemas(schemaList);
      const all: Record<string, boolean> = {};
      schemaList.forEach((s) => s.tables.forEach((t) => (all[t] = true)));
      setSelectedTables(all);
    } catch (err) {
      setDbListError(err instanceof ApiError ? err.detail : "Failed to set database");
    } finally {
      setDbSetting(false);
    }
  };

  const goToStep = (target: number) => {
    if (target < step) {
      setStep(target);
      if (target <= 2) {
        setTestStatus("idle");
        setConnectStatus("idle");
        setConnectedResult(null);
      }
      if (target < 4) {
        setProfileStatus(null);
        setProfileError("");
      }
    }
  };

  const handleSelectDialect = (d: Dialect) => {
    const dialectOption = DIALECTS.find((opt) => opt.value === d);
    setDialect(d);
    if (dialectOption && !port) {
      setPort(String(dialectOption.defaultPort));
    }
    setTestStatus("idle");
    setConnectStatus("idle");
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
              Connect Database
            </span>
          </div>
        </div>
      </header>

      {/* Progress Steps */}
      <div className="max-w-3xl mx-auto w-full px-6 pt-8 pb-2">
        <div className="flex items-center gap-0">
          {[
            { num: 1, label: "Choose Database" },
            { num: 2, label: "Connection Details" },
            { num: 3, label: "Connect" },
            { num: 4, label: "Generate Metadata" },
          ].map((s, idx) => (
            <div key={s.num} className="flex items-center flex-1 last:flex-initial">
              <button
                onClick={() => goToStep(s.num)}
                disabled={s.num > step}
                className="flex items-center gap-2 group disabled:cursor-default"
              >
                <div
                  className={`
                    w-8 h-8 rounded-full flex items-center justify-center text-sm font-semibold transition-colors flex-shrink-0
                    ${step > s.num
                      ? "bg-success text-white"
                      : step === s.num
                        ? "bg-accent text-white"
                        : "bg-background border border-border text-text-muted"
                    }
                  `}
                >
                  {step > s.num ? <Check className="w-4 h-4" /> : s.num}
                </div>
                <span
                  className={`text-sm font-medium hidden sm:inline ${step >= s.num ? "text-text-primary" : "text-text-muted"
                    }`}
                >
                  {s.label}
                </span>
              </button>
              {idx < 3 && (
                <div
                  className={`flex-1 h-px mx-3 ${step > s.num ? "bg-success" : "bg-border"
                    }`}
                />
              )}
            </div>
          ))}
        </div>
      </div>

      {/* Main */}
      <main className="flex-1 max-w-3xl mx-auto w-full px-6 py-8">
        {/* Step 1: Choose Database */}
        {step === 1 && (
          <div className="space-y-6">
            <div>
              <h2 className="text-xl font-semibold text-text-primary">
                Choose your database
              </h2>
              <p className="text-sm text-text-secondary mt-1">
                Select the type of database you want to connect to.
              </p>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              {DIALECTS.map((d) => (
                <button
                  key={d.value}
                  onClick={() => handleSelectDialect(d.value)}
                  className={`
                    relative p-6 rounded-card border-2 text-left transition-all
                    hover:shadow-medium
                    ${dialect === d.value
                      ? "border-accent bg-accent-light shadow-soft"
                      : "border-border bg-surface hover:border-text-muted"
                    }
                  `}
                >
                  {dialect === d.value && (
                    <div className="absolute top-3 right-3">
                      <CheckCircle2 className="w-5 h-5 text-accent" />
                    </div>
                  )}
                  <div
                    className={`mb-3 ${dialect === d.value ? "text-accent" : "text-text-muted"
                      }`}
                  >
                    {d.icon}
                  </div>
                  <h3 className="text-base font-semibold text-text-primary">
                    {d.label}
                  </h3>
                  <p className="text-xs text-text-secondary mt-1">
                    {d.description}
                  </p>
                  <p className="text-[11px] text-text-muted mt-2 font-mono">
                    Default port: {d.defaultPort}
                  </p>
                </button>
              ))}
            </div>

            <div className="flex justify-end pt-2">
              <button
                onClick={() => setStep(2)}
                disabled={!dialect}
                className="inline-flex items-center gap-2 px-5 py-2.5 bg-accent text-white rounded-button text-sm font-medium hover:bg-accent-hover disabled:opacity-50 disabled:cursor-not-allowed shadow-soft transition-colors"
              >
                Next
                <ArrowRight className="w-4 h-4" />
              </button>
            </div>
          </div>
        )}

        {/* Step 2: Connection Details */}
        {step === 2 && (
          <div className="space-y-6">
            <div className="flex items-center justify-between">
              <div>
                <h2 className="text-xl font-semibold text-text-primary">
                  Connection details
                </h2>
                <p className="text-sm text-text-secondary mt-1">
                  Enter your {selectedDialect?.label} connection information.
                </p>
              </div>
              <button
                onClick={() => goToStep(1)}
                className="text-sm text-text-secondary hover:text-text-primary flex items-center gap-1"
              >
                <ArrowLeft className="w-4 h-4" />
                Back
              </button>
            </div>

            <div className="bg-surface border border-border rounded-card shadow-soft overflow-hidden">
              <div className="px-6 py-6 space-y-5">
                {/* Snowflake-specific: account */}
                {dialect === "snowflake" && (
                  <div>
                    <label
                      htmlFor="account"
                      className="block text-sm font-medium text-text-primary mb-1.5"
                    >
                      Account
                      <span className="text-accent ml-1">*</span>
                    </label>
                    <input
                      id="account"
                      type="text"
                      value={account}
                      onChange={(e) => setAccount(e.target.value)}
                      placeholder="xy12345.us-east-1"
                      className="w-full px-4 py-2.5 bg-background border border-border rounded-button text-sm text-text-primary placeholder:text-text-muted focus:outline-none focus:border-accent focus:ring-1 focus:ring-accent/30"
                    />
                    <p className="text-xs text-text-muted mt-1">
                      Your Snowflake account identifier (e.g.
                      xy12345.us-east-1)
                    </p>
                  </div>
                )}

                {/* Host */}
                {dialect !== "snowflake" && (
                  <div>
                    <label
                      htmlFor="host"
                      className="block text-sm font-medium text-text-primary mb-1.5"
                    >
                      Host
                      <span className="text-accent ml-1">*</span>
                    </label>
                    <input
                      id="host"
                      type="text"
                      value={host}
                      onChange={(e) => {
                        setHost(e.target.value);
                        setTestStatus("idle");
                      }}
                      placeholder="localhost"
                      className="w-full px-4 py-2.5 bg-background border border-border rounded-button text-sm text-text-primary placeholder:text-text-muted focus:outline-none focus:border-accent focus:ring-1 focus:ring-accent/30"
                    />
                  </div>
                )}

                {/* Port/Database vs Snowflake Database/Warehouse */}
                {dialect !== "snowflake" ? (
                  <div className="grid grid-cols-3 gap-4">
                    <div>
                      <label
                        htmlFor="port"
                        className="block text-sm font-medium text-text-primary mb-1.5"
                      >
                        Port
                      </label>
                      <input
                        id="port"
                        type="text"
                        value={port}
                        onChange={(e) => {
                          setPort(e.target.value.replace(/[^0-9]/g, ""));
                          setTestStatus("idle");
                        }}
                        placeholder={String(selectedDialect?.defaultPort || 5432)}
                        className="w-full px-4 py-2.5 bg-background border border-border rounded-button text-sm text-text-primary placeholder:text-text-muted focus:outline-none focus:border-accent focus:ring-1 focus:ring-accent/30 font-mono"
                      />
                    </div>
                    <div className="col-span-2">
                      <label
                        htmlFor="database"
                        className="block text-sm font-medium text-text-primary mb-1.5"
                      >
                        Database
                        <span className="text-text-muted ml-1 text-xs font-normal">(optional — pick after connect)</span>
                      </label>
                      <input
                        id="database"
                        type="text"
                        value={database}
                        onChange={(e) => {
                          setDatabase(e.target.value);
                          setTestStatus("idle");
                        }}
                        placeholder="leave empty to browse databases"
                        className="w-full px-4 py-2.5 bg-background border border-border rounded-button text-sm text-text-primary placeholder:text-text-muted focus:outline-none focus:border-accent focus:ring-1 focus:ring-accent/30"
                      />
                    </div>
                  </div>
                ) : (
                  <div className="grid grid-cols-2 gap-4">
                    <div>
                      <label
                        htmlFor="database"
                        className="block text-sm font-medium text-text-primary mb-1.5"
                      >
                        Database
                        <span className="text-text-muted ml-1 text-xs font-normal">(optional)</span>
                      </label>
                      <input
                        id="database"
                        type="text"
                        value={database}
                        onChange={(e) => {
                          setDatabase(e.target.value);
                          setTestStatus("idle");
                        }}
                        placeholder="pick after connect"
                        className="w-full px-4 py-2.5 bg-background border border-border rounded-button text-sm"
                      />
                    </div>
                    <div>
                      <label
                        htmlFor="warehouse"
                        className="block text-sm font-medium text-text-primary mb-1.5"
                      >
                        Warehouse
                      </label>
                      <input
                        id="warehouse"
                        type="text"
                        value={warehouse}
                        onChange={(e) => setWarehouse(e.target.value)}
                        placeholder="COMPUTE_WH"
                        className="w-full px-4 py-2.5 bg-background border border-border rounded-button text-sm"
                      />
                    </div>
                  </div>
                )}

                {/* Credentials */}
                {dialect !== "snowflake" ? (
                  <div className="grid grid-cols-2 gap-4">
                    <div>
                      <label
                        htmlFor="username"
                        className="block text-sm font-medium text-text-primary mb-1.5"
                      >
                        Username
                        <span className="text-accent ml-1">*</span>
                      </label>
                      <input
                        id="username"
                        type="text"
                        value={username}
                        onChange={(e) => {
                          setUsername(e.target.value);
                          setTestStatus("idle");
                        }}
                        placeholder="db_user"
                        className="w-full px-4 py-2.5 bg-background border border-border rounded-button text-sm text-text-primary placeholder:text-text-muted focus:outline-none focus:border-accent focus:ring-1 focus:ring-accent/30"
                      />
                    </div>
                    <div>
                      <label
                        htmlFor="password"
                        className="block text-sm font-medium text-text-primary mb-1.5"
                      >
                        Password
                      </label>
                      <input
                        id="password"
                        type="password"
                        value={password}
                        onChange={(e) => {
                          setPassword(e.target.value);
                          setTestStatus("idle");
                        }}
                        placeholder="********"
                        className="w-full px-4 py-2.5 bg-background border border-border rounded-button text-sm text-text-primary placeholder:text-text-muted focus:outline-none focus:border-accent focus:ring-1 focus:ring-accent/30"
                      />
                    </div>
                  </div>
                ) : (
                  <div className="space-y-4">
                    <div className="flex items-center gap-2">
                      <button
                        type="button"
                        onClick={() => setSnowflakeAuth("mfa")}
                        className={`px-3 py-2 rounded-button border text-sm font-medium ${snowflakeAuth === "mfa"
                          ? "border-accent bg-accent-light"
                          : "border-border bg-background hover:bg-surface-hover"
                          }`}
                      >
                        User + Password (MFA)
                      </button>
                      <button
                        type="button"
                        onClick={() => setSnowflakeAuth("service")}
                        className={`px-3 py-2 rounded-button border text-sm font-medium ${snowflakeAuth === "service"
                          ? "border-accent bg-accent-light"
                          : "border-border bg-background hover:bg-surface-hover"
                          }`}
                      >
                        Service Account (Key Pair)
                      </button>
                    </div>

                    <div className="grid grid-cols-2 gap-4">
                      <div>
                        <label className="block text-sm font-medium text-text-primary mb-1.5">
                          User
                          <span className="text-accent ml-1">*</span>
                        </label>
                        <input
                          type="text"
                          value={username}
                          onChange={(e) => {
                            setUsername(e.target.value);
                            setTestStatus("idle");
                          }}
                          placeholder="MKhere"
                          className="w-full px-4 py-2.5 bg-background border border-border rounded-button text-sm"
                        />
                      </div>

                      {snowflakeAuth === "mfa" ? (
                        <div>
                          <label className="block text-sm font-medium text-text-primary mb-1.5">
                            Password
                            <span className="text-accent ml-1">*</span>
                          </label>
                          <input
                            type="password"
                            value={password}
                            onChange={(e) => {
                              setPassword(e.target.value);
                              setTestStatus("idle");
                            }}
                            placeholder="********"
                            className="w-full px-4 py-2.5 bg-background border border-border rounded-button text-sm"
                          />
                        </div>
                      ) : (
                        <div>
                          <label className="block text-sm font-medium text-text-primary mb-1.5">
                            Private key passphrase (optional)
                          </label>
                          <input
                            type="password"
                            value={privateKeyPassphrase}
                            onChange={(e) => setPrivateKeyPassphrase(e.target.value)}
                            placeholder="(optional)"
                            className="w-full px-4 py-2.5 bg-background border border-border rounded-button text-sm"
                          />
                        </div>
                      )}
                    </div>

                    {snowflakeAuth === "mfa" && (
                      <div>
                        <label className="block text-sm font-medium text-text-primary mb-1.5">
                          MFA passcode (TOTP)
                        </label>
                        <input
                          type="text"
                          value={passcode}
                          onChange={(e) => setPasscode(e.target.value.replace(/[^0-9]/g, "").slice(0, 6))}
                          placeholder="6-digit code"
                          className="w-full px-4 py-2.5 bg-background border border-border rounded-button text-sm font-mono"
                        />
                        <p className="text-xs text-text-muted mt-1">
                          Enter your 6-digit authenticator code before each connect.
                        </p>
                      </div>
                    )}

                    {snowflakeAuth === "service" && (
                      <div>
                        <label className="block text-sm font-medium text-text-primary mb-1.5">
                          Private key (PEM)
                          <span className="text-accent ml-1">*</span>
                        </label>
                        <textarea
                          value={privateKeyPem}
                          onChange={(e) => setPrivateKeyPem(e.target.value)}
                          placeholder="-----BEGIN PRIVATE KEY-----\n...\n-----END PRIVATE KEY-----"
                          className="w-full min-h-[140px] px-4 py-3 bg-background border border-border rounded-button text-sm font-mono"
                        />
                      </div>
                    )}

                    <div className="grid grid-cols-2 gap-4">
                      <div>
                        <label className="block text-sm font-medium text-text-primary mb-1.5">
                          Schema (optional)
                        </label>
                        <input
                          type="text"
                          value={schemaName}
                          onChange={(e) => setSchemaName(e.target.value)}
                          placeholder="(optional)"
                          className="w-full px-4 py-2.5 bg-background border border-border rounded-button text-sm"
                        />
                      </div>
                      <div>
                        <label className="block text-sm font-medium text-text-primary mb-1.5">
                          Role (optional)
                        </label>
                        <input
                          type="text"
                          value={role}
                          onChange={(e) => setRole(e.target.value)}
                          placeholder="(optional)"
                          className="w-full px-4 py-2.5 bg-background border border-border rounded-button text-sm"
                        />
                      </div>
                    </div>
                  </div>
                )}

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
                      {testTableCount !== null && (
                        <p className="text-xs text-text-muted mt-1 font-mono">
                          {testTableCount} table
                          {testTableCount !== 1 ? "s" : ""} found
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
              </div>

              {/* Step 2 Actions */}
              <div className="px-6 py-4 border-t border-border bg-background flex items-center justify-between gap-3">
                <button
                  onClick={dialect === "snowflake" && snowflakeAuth === "mfa" ? handleConnect : handleTest}
                  disabled={testStatus === "testing" || !isStep2Valid()}
                  className="inline-flex items-center gap-2 px-4 py-2.5 bg-background border border-border rounded-button text-sm font-medium text-text-primary hover:bg-surface-hover disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
                >
                  {testStatus === "testing" ? (
                    <Loader2 className="w-4 h-4 animate-spin" />
                  ) : (
                    <Zap className="w-4 h-4 text-teal" />
                  )}
                  {testStatus === "testing"
                    ? "Testing..."
                    : dialect === "snowflake" && snowflakeAuth === "mfa"
                      ? "Connect (MFA)"
                      : "Test Connection"}
                </button>

                <button
                  onClick={() => setStep(3)}
                  disabled={!isStep2Valid()}
                  className="inline-flex items-center gap-2 px-5 py-2.5 bg-accent text-white rounded-button text-sm font-medium hover:bg-accent-hover disabled:opacity-50 disabled:cursor-not-allowed shadow-soft transition-colors"
                >
                  Next
                  <ArrowRight className="w-4 h-4" />
                </button>
              </div>
            </div>
          </div>
        )}

        {/* Step 3: Summary + Connect */}
        {step === 3 && (
          <div className="space-y-6">
            <div className="flex items-center justify-between">
              <div>
                <h2 className="text-xl font-semibold text-text-primary">
                  Review &amp; Connect
                </h2>
                <p className="text-sm text-text-secondary mt-1">
                  Confirm your connection details and connect.
                </p>
              </div>
              <button
                onClick={() => goToStep(2)}
                className="text-sm text-text-secondary hover:text-text-primary flex items-center gap-1"
              >
                <ArrowLeft className="w-4 h-4" />
                Back
              </button>
            </div>

            {/* Summary Card */}
            <div className="bg-surface border border-border rounded-card shadow-soft overflow-hidden">
              <div className="px-6 py-5 border-b border-border flex items-center gap-3">
                <div className="w-10 h-10 rounded-card bg-teal-light flex items-center justify-center text-teal">
                  {selectedDialect?.icon}
                </div>
                <div>
                  <h3 className="text-base font-semibold text-text-primary">
                    {selectedDialect?.label}
                  </h3>
                  <p className="text-xs text-text-muted">
                    {selectedDialect?.description}
                  </p>
                </div>
              </div>

              <div className="px-6 py-5">
                <div className="grid grid-cols-2 gap-x-8 gap-y-3">
                  {dialect !== "snowflake" ? (
                    <>
                      <SummaryRow label="Host" value={host} />
                      <SummaryRow
                        label="Port"
                        value={port || String(selectedDialect?.defaultPort || "")}
                      />
                      <SummaryRow label="Database" value={database} />
                      <SummaryRow label="Username" value={username} />
                      <SummaryRow
                        label="Password"
                        value={password ? "********" : "(none)"}
                      />
                    </>
                  ) : (
                    <>
                      <SummaryRow label="Account" value={account} />
                      <SummaryRow label="Database" value={database} />
                      <SummaryRow label="User" value={username} />
                      <SummaryRow
                        label="Warehouse"
                        value={warehouse || "(default)"}
                      />
                      <SummaryRow
                        label="Schema"
                        value={schemaName || "(all)"}
                      />
                      <SummaryRow label="Role" value={role || "(default)"} />
                      <SummaryRow
                        label="Auth"
                        value={
                          snowflakeAuth === "mfa"
                            ? `MFA${passcode ? " (passcode set)" : ""}`
                            : "Key pair"
                        }
                      />
                      <SummaryRow
                        label="Secret"
                        value={
                          snowflakeAuth === "service"
                            ? privateKeyPem
                              ? "private key provided"
                              : "(missing)"
                            : password
                              ? "password provided"
                              : "(missing)"
                        }
                      />
                    </>
                  )}
                </div>
              </div>

              {/* Connect Result */}
              {connectStatus === "success" && connectedResult && (
                <div className="mx-6 mb-5 p-5 bg-green-50 border border-success/30 rounded-button space-y-4">
                  <div className="flex items-start gap-3">
                    <CheckCircle2 className="w-5 h-5 text-success flex-shrink-0 mt-0.5" />
                    <div>
                      <p className="text-sm font-medium text-success">
                        Connected successfully
                      </p>
                      <p className="text-sm text-text-secondary mt-0.5">
                        {connectedResult.display_name}
                      </p>
                    </div>
                  </div>

                  <div className="grid grid-cols-3 gap-3">
                    <div className="bg-white rounded-button border border-border p-3 text-center">
                      <p className="text-2xl font-semibold text-text-primary">
                        {connectedResult.table_count}
                      </p>
                      <p className="text-xs text-text-muted mt-0.5">
                        Tables Found
                      </p>
                    </div>
                    <div className="bg-white rounded-button border border-border p-3 text-center">
                      <p className="text-sm font-semibold text-text-primary font-mono">
                        {connectedResult.dialect}
                      </p>
                      <p className="text-xs text-text-muted mt-0.5">Dialect</p>
                    </div>
                    <div className="bg-white rounded-button border border-border p-3 text-center">
                      <p className="text-sm font-semibold text-teal truncate font-mono">
                        {connectedResult.session_id.slice(0, 8)}...
                      </p>
                      <p className="text-xs text-text-muted mt-0.5">
                        Session
                      </p>
                    </div>
                  </div>

                  <div className="pt-2 space-y-3">
                    <p className="text-xs text-text-muted">
                      Connection created. You can generate new metadata or use existing.
                    </p>
                    <div className="flex items-center gap-3 flex-wrap">
                      <button
                        onClick={() => setStep(4)}
                        className="inline-flex items-center gap-2 px-5 py-2.5 bg-accent text-white rounded-button text-sm font-medium hover:bg-accent-hover shadow-soft transition-colors"
                      >
                        Generate New Metadata
                        <ArrowRight className="w-4 h-4" />
                      </button>
                      <Link
                        href={`/chat?dialect=${connectedResult.dialect}`}
                        className="inline-flex items-center gap-2 px-4 py-2.5 bg-gradient-to-r from-purple-600 to-indigo-600 text-white rounded-button text-sm font-medium hover:from-purple-700 hover:to-indigo-700 shadow-soft transition-colors"
                      >
                        <MessageSquare className="w-4 h-4" />
                        Chat with Existing {connectedResult.dialect} Data
                      </Link>
                      <Link
                        href="/upload"
                        className="inline-flex items-center gap-2 px-4 py-2.5 bg-background border border-border rounded-button text-sm font-medium text-text-primary hover:bg-surface-hover transition-colors"
                      >
                        <Upload className="w-4 h-4" />
                        Upload Metadata File
                      </Link>
                    </div>
                  </div>
                </div>
              )}

              {connectStatus === "error" && (
                <div className="mx-6 mb-5 flex items-start gap-3 p-4 bg-red-50 border border-error/30 rounded-button">
                  <XCircle className="w-5 h-5 text-error flex-shrink-0 mt-0.5" />
                  <div>
                    <p className="text-sm font-medium text-error">
                      Connection failed
                    </p>
                    <p className="text-sm text-text-secondary mt-0.5">
                      {connectMessage}
                    </p>
                  </div>
                </div>
              )}

              {/* Step 3 Actions */}
              {connectStatus !== "success" && (
                <div className="px-6 py-4 border-t border-border bg-background flex items-center justify-between gap-3">
                  <button
                    onClick={() => goToStep(2)}
                    className="inline-flex items-center gap-2 px-4 py-2.5 bg-background border border-border rounded-button text-sm font-medium text-text-primary hover:bg-surface-hover transition-colors"
                  >
                    <ArrowLeft className="w-4 h-4" />
                    Edit Details
                  </button>

                  <button
                    onClick={handleConnect}
                    disabled={connectStatus === "connecting"}
                    className="inline-flex items-center gap-2 px-6 py-2.5 bg-accent text-white rounded-button text-sm font-medium hover:bg-accent-hover disabled:opacity-50 disabled:cursor-not-allowed shadow-soft transition-colors"
                  >
                    {connectStatus === "connecting" ? (
                      <Loader2 className="w-4 h-4 animate-spin" />
                    ) : (
                      <Database className="w-4 h-4" />
                    )}
                    {connectStatus === "connecting"
                      ? "Connecting..."
                      : "Connect"}
                  </button>
                </div>
              )}
            </div>
          </div>
        )}

        {/* Step 4: Generate Metadata */}
        {step === 4 && connectedResult && (
          <div className="space-y-6">
            <div className="flex items-center justify-between">
              <div>
                <h2 className="text-xl font-semibold text-text-primary">
                  Generate metadata files
                </h2>
                <p className="text-sm text-text-secondary mt-1">
                  Extract schema and optional value profiles from your connected database.
                </p>
              </div>
              <button
                onClick={() => setStep(2)}
                className="text-sm text-text-secondary hover:text-text-primary flex items-center gap-1"
              >
                <ArrowLeft className="w-4 h-4" />
                Back
              </button>
            </div>

            <div className="bg-surface border border-border rounded-card shadow-soft overflow-hidden">
              <div className="px-6 py-5 border-b border-border">
                <p className="text-sm text-text-secondary">
                  Connected: <span className="text-text-primary font-medium">{connectedResult.display_name}</span>
                </p>
              </div>

              <div className="px-6 py-6 space-y-6">
                {availableDatabases.length > 0 && (
                  <div className="rounded-button border border-border bg-background p-4 space-y-3">
                    <p className="text-sm font-medium text-text-primary">Select database</p>
                    <p className="text-xs text-text-muted">
                      Pick a database to load schemas/tables and generate metadata.
                    </p>
                    <div className="flex flex-wrap items-center gap-3">
                      <select
                        value={dbSelect}
                        onChange={(e) => setDbSelect(e.target.value)}
                        className="flex-1 min-w-[220px] px-3 py-2 bg-background border border-border rounded-button text-sm"
                      >
                        {availableDatabases.map((d) => (
                          <option key={d} value={d}>
                            {d}
                          </option>
                        ))}
                      </select>
                      <button
                        type="button"
                        onClick={handleSetDatabase}
                        disabled={dbSetting}
                        className="inline-flex items-center gap-2 px-4 py-2 bg-accent text-white rounded-button text-sm font-medium hover:bg-accent-hover disabled:opacity-50"
                      >
                        {dbSetting ? <Loader2 className="w-4 h-4 animate-spin" /> : null}
                        Use database
                      </button>
                    </div>
                    {dbListError && <p className="text-xs text-error">{dbListError}</p>}
                  </div>
                )}

                <div>
                  <p className="text-sm font-medium text-text-primary mb-3">Profiling Level</p>
                  <div className="grid sm:grid-cols-3 gap-3">
                    {[
                      {
                        value: "none",
                        title: "Schema only",
                        desc: "Tables, columns, PK/FK only",
                      },
                      {
                        value: "basic",
                        title: "Basic",
                        desc: "Schema + stats + top values",
                      },
                      {
                        value: "full",
                        title: "Full",
                        desc: "Basic + samples + semantics",
                      },
                    ].map((opt) => (
                      <button
                        key={opt.value}
                        onClick={() => setProfilingLevel(opt.value as "none" | "basic" | "full")}
                        className={`text-left rounded-button border p-4 transition-colors ${profilingLevel === opt.value
                          ? "border-accent bg-accent-light"
                          : "border-border bg-background hover:bg-surface-hover"
                          }`}
                      >
                        <p className="text-sm font-semibold text-text-primary">{opt.title}</p>
                        <p className="text-xs text-text-secondary mt-1">{opt.desc}</p>
                      </button>
                    ))}
                  </div>
                </div>

                <div>
                  <div className="flex items-center justify-between mb-2">
                    <p className="text-sm font-medium text-text-primary">Max Sample Values</p>
                    <span className="text-sm text-teal font-mono">{maxSampleValues}</span>
                  </div>
                  <input
                    type="range"
                    min={5}
                    max={200}
                    step={5}
                    value={maxSampleValues}
                    onChange={(e) => setMaxSampleValues(parseInt(e.target.value, 10))}
                    className="w-full"
                  />
                </div>

                <div className="rounded-button border border-border bg-background p-4 space-y-3">
                  <label className="flex items-center gap-3 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={enrichWithLlm}
                      onChange={(e) => setEnrichWithLlm(e.target.checked)}
                      className="w-4 h-4 rounded border-border text-accent focus:ring-accent/30"
                    />
                    <div>
                      <p className="text-sm font-medium text-text-primary">Generate descriptions with AI</p>
                      <p className="text-xs text-text-muted">
                        Uses your configured LLM to auto-generate table and column descriptions from schema + sample data.
                      </p>
                    </div>
                  </label>

                  {enrichWithLlm && (
                    <div className="ml-7 space-y-2">
                      <div className="flex items-center justify-between">
                        <p className="text-xs text-text-secondary">Parallel LLM calls</p>
                        <span className="text-xs text-teal font-mono">{descriptionConcurrency}</span>
                      </div>
                      <input
                        type="range"
                        min={1}
                        max={10}
                        step={1}
                        value={descriptionConcurrency}
                        onChange={(e) => setDescriptionConcurrency(parseInt(e.target.value, 10))}
                        className="w-full"
                      />
                      <p className="text-xs text-text-muted">
                        Higher parallelism is faster but uses more API calls simultaneously.
                      </p>
                    </div>
                  )}
                </div>

                <div>
                  <div className="flex flex-wrap items-center justify-between gap-2 mb-2">
                    <p className="text-sm font-medium text-text-primary">Table Selection</p>
                    <div className="flex items-center gap-2">
                      <button
                        type="button"
                        onClick={() => {
                          const all: Record<string, boolean> = {};
                          schemas.forEach((s) => s.tables.forEach((t) => (all[t] = true)));
                          setSelectedTables(all);
                        }}
                        className="text-xs px-2 py-1 rounded border border-border bg-background hover:bg-surface-hover"
                      >
                        Select all
                      </button>
                      <button
                        type="button"
                        onClick={() => {
                          const none: Record<string, boolean> = {};
                          schemas.forEach((s) => s.tables.forEach((t) => (none[t] = false)));
                          setSelectedTables(none);
                        }}
                        className="text-xs px-2 py-1 rounded border border-border bg-background hover:bg-surface-hover"
                      >
                        Clear all
                      </button>
                    </div>
                  </div>

                  <input
                    type="text"
                    value={tableFilter}
                    onChange={(e) => setTableFilter(e.target.value)}
                    placeholder="Filter tables..."
                    className="w-full mb-2 px-3 py-2 bg-background border border-border rounded-button text-sm"
                  />

                  <div className="max-h-56 overflow-auto rounded-button border border-border bg-background p-3 space-y-3">
                    {schemas.length === 0 ? (
                      <p className="text-xs text-text-muted">
                        Could not load schema list. Profiling will run on all accessible tables.
                      </p>
                    ) : (
                      schemas.map((schema) => {
                        const tables = schema.tables.filter((t) =>
                          t.toLowerCase().includes(tableFilter.toLowerCase())
                        );
                        if (tables.length === 0) return null;
                        return (
                          <div key={schema.schema_name}>
                            <p className="text-xs font-semibold text-text-secondary mb-1">
                              {schema.schema_name}
                            </p>
                            <div className="grid sm:grid-cols-2 gap-1">
                              {tables.map((table) => (
                                <label key={`${schema.schema_name}.${table}`} className="flex items-center gap-2 text-xs text-text-primary">
                                  <input
                                    type="checkbox"
                                    checked={!!selectedTables[table]}
                                    onChange={(e) =>
                                      setSelectedTables((prev) => ({ ...prev, [table]: e.target.checked }))
                                    }
                                  />
                                  <span className="font-mono">{table}</span>
                                </label>
                              ))}
                            </div>
                          </div>
                        );
                      })
                    )}
                  </div>
                  <p className="text-xs text-text-muted mt-2">
                    Selected {Object.values(selectedTables).filter(Boolean).length} table(s)
                  </p>
                </div>

                {profileStatus?.status === "running" && (
                  <div className="rounded-button border border-border bg-background p-4 space-y-3">
                    {profileStatus.phase === "descriptions" ? (
                      <>
                        <div className="flex items-center justify-between">
                          <p className="text-sm font-medium text-text-primary">
                            Generating AI descriptions...
                          </p>
                          <p className="text-xs text-text-muted">
                            {profileStatus.descriptions_completed} / {profileStatus.descriptions_total}
                          </p>
                        </div>
                        <div className="w-full h-2 bg-surface rounded-full overflow-hidden">
                          <div
                            className="h-full bg-teal transition-all"
                            style={{
                              width: `${profileStatus.descriptions_total > 0
                                ? (profileStatus.descriptions_completed / profileStatus.descriptions_total) * 100
                                : 0
                                }%`,
                            }}
                          />
                        </div>
                        <p className="text-xs text-text-muted">
                          Schema extraction complete ({profileStatus.completed_tables} tables).
                          {profileStatus.current_table && (
                            <> Describing: <span className="font-mono">{profileStatus.current_table}</span></>
                          )}
                        </p>
                      </>
                    ) : (
                      <>
                        <div className="flex items-center justify-between">
                          <p className="text-sm font-medium text-text-primary">
                            Generating metadata...
                          </p>
                          <p className="text-xs text-text-muted">
                            {profileStatus.completed_tables} / {profileStatus.total_tables}
                          </p>
                        </div>
                        <div className="w-full h-2 bg-surface rounded-full overflow-hidden">
                          <div
                            className="h-full bg-accent transition-all"
                            style={{
                              width: `${profileStatus.total_tables > 0
                                ? (profileStatus.completed_tables / profileStatus.total_tables) * 100
                                : 0
                                }%`,
                            }}
                          />
                        </div>
                        {profileStatus.current_table && (
                          <p className="text-xs text-text-secondary">
                            Current table: <span className="font-mono">{profileStatus.current_table}</span>
                          </p>
                        )}
                      </>
                    )}
                  </div>
                )}

                {profileError && (
                  <div className="rounded-button border border-error/30 bg-red-50 p-4">
                    <p className="text-sm font-medium text-error">Profiling failed</p>
                    <p className="text-sm text-text-secondary mt-1">{profileError}</p>
                  </div>
                )}

                {profileStatus?.status === "completed" && (
                  <div className="rounded-button border border-success/30 bg-green-50 p-4 space-y-3">
                    <p className="text-sm font-medium text-success">Metadata generated successfully</p>
                    <p className="text-xs text-text-secondary">
                      {profileStatus.total_tables} tables profiled in {profileStatus.elapsed_seconds}s
                      {profileStatus.descriptions_completed > 0 && ` \u00b7 ${profileStatus.descriptions_completed} descriptions generated`}
                    </p>
                    <div className="flex flex-wrap gap-3">
                      <button
                        onClick={handleDownloadMetadata}
                        className="inline-flex items-center gap-2 px-4 py-2 bg-background border border-border rounded-button text-sm font-medium text-text-primary hover:bg-surface-hover"
                      >
                        Download YAML
                      </button>
                      <Link
                        href={profileStatus.metadata_id ? `/review?id=${profileStatus.metadata_id}` : "/review"}
                        className="inline-flex items-center gap-2 px-4 py-2 bg-accent text-white rounded-button text-sm font-medium hover:bg-accent-hover"
                      >
                        <Check className="w-4 h-4" />
                        Review and Approve
                      </Link>
                    </div>
                  </div>
                )}
              </div>

              <div className="px-6 py-4 border-t border-border bg-background flex items-center justify-between gap-3">
                <button
                  onClick={() => setStep(2)}
                  className="inline-flex items-center gap-2 px-4 py-2.5 bg-background border border-border rounded-button text-sm font-medium text-text-primary hover:bg-surface-hover"
                >
                  <ArrowLeft className="w-4 h-4" />
                  Back
                </button>

                <button
                  onClick={handleStartProfiling}
                  disabled={isStartingProfile || profileStatus?.status === "running"}
                  className="inline-flex items-center gap-2 px-6 py-2.5 bg-accent text-white rounded-button text-sm font-medium hover:bg-accent-hover disabled:opacity-50 disabled:cursor-not-allowed"
                >
                  {isStartingProfile || profileStatus?.status === "running" ? (
                    <>
                      <Loader2 className="w-4 h-4 animate-spin" />
                      Generating...
                    </>
                  ) : (
                    <>
                      Generate Metadata
                      <ArrowRight className="w-4 h-4" />
                    </>
                  )}
                </button>
              </div>
            </div>
          </div>
        )}
      </main>
    </div>
  );
}

function SummaryRow({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <p className="text-xs text-text-muted uppercase tracking-wider">
        {label}
      </p>
      <p className="text-sm font-medium text-text-primary mt-0.5 truncate font-mono">
        {value || "-"}
      </p>
    </div>
  );
}
