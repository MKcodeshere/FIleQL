"use client";

import {
  useState,
  useEffect,
  useRef,
  useCallback,
  useMemo,
  type KeyboardEvent,
} from "react";
import Link from "next/link";
import {
  ChevronRight,
  Send,
  Copy,
  Check,
  Pencil,
  Clock,
  Rows3,
  AlertCircle,
  Loader2,
  PanelLeftClose,
  PanelLeftOpen,
  MessageSquare,
  Wifi,
  WifiOff,
  ArrowUpDown,
  ChevronDown,
  ChevronUp,
  Sparkles,
  Database,
} from "lucide-react";
import { Light as SyntaxHighlighter } from "react-syntax-highlighter";
import sql from "react-syntax-highlighter/dist/esm/languages/hljs/sql";
import { githubGist } from "react-syntax-highlighter/dist/esm/styles/hljs";
import {
  submitQuery,
  listMetadataSets,
  type QueryResponse,
  type QueryResult,
  ApiError,
} from "@/lib/api";
import { useSession } from "@/stores/session";
import { cn, formatMs, formatNumber } from "@/lib/utils";

SyntaxHighlighter.registerLanguage("sql", sql);

// ── Main Chat Page ──────────────────────────────────────────────────────────

export default function ChatPage() {
  const [metadataIdParam, setMetadataIdParam] = useState("");

  const {
    sessionId,
    isConnected,
    llmModel,
    llmConfigured,
    activeMetadataId,
    setActiveMetadata,
    chatHistory,
    addChatResponse,
  } = useSession();

  const [inputValue, setInputValue] = useState("");
  const [sending, setSending] = useState(false);
  const [sidebarOpen, setSidebarOpen] = useState(true);
  const messagesEndRef = useRef<HTMLDivElement>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const [sendError, setSendError] = useState("");
  const [metadataSets, setMetadataSets] = useState<
    Array<{ id: string; database_name: string; dialect: string; created_at: string }>
  >([]);
  const [dialectFilter, setDialectFilter] = useState<string>("");

  // Load available databases (metadata sets) from SQLite
  useEffect(() => {
    (async () => {
      try {
        const sets = await listMetadataSets();
        setMetadataSets(sets as any);
      } catch {
        setMetadataSets([]);
      }
    })();
  }, []);

  // Set active metadata and dialect filter from URL if present
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const metaIdParam = params.get("metadata_id") ?? "";
    const dialectParam = params.get("dialect") ?? "";

    setMetadataIdParam(metaIdParam);
    if (dialectParam) {
      setDialectFilter(dialectParam);
    }
  }, []);

  // Auto-select metadata when filter/data changes
  useEffect(() => {
    if (metadataSets.length === 0) return;

    // If URL has metadata_id, use that
    if (metadataIdParam && metadataIdParam !== activeMetadataId) {
      setActiveMetadata(metadataIdParam);
      return;
    }

    // Otherwise, if dialect filter is set, pick first matching
    if (dialectFilter && !activeMetadataId) {
      const match = metadataSets.find(s => s.dialect === dialectFilter);
      if (match) {
        setActiveMetadata(match.id);
        const url = new URL(window.location.href);
        url.searchParams.set("metadata_id", match.id);
        window.history.replaceState({}, "", url.toString());
      }
    } else if (!activeMetadataId) {
      // No filter, just pick first
      const firstId = metadataSets[0].id;
      setActiveMetadata(firstId);
      const url = new URL(window.location.href);
      url.searchParams.set("metadata_id", firstId);
      window.history.replaceState({}, "", url.toString());
    }
  }, [metadataSets, metadataIdParam, dialectFilter, activeMetadataId, setActiveMetadata]);

  // Scroll to bottom on new messages
  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [chatHistory, sending]);

  // Auto-resize textarea
  useEffect(() => {
    if (textareaRef.current) {
      textareaRef.current.style.height = "auto";
      textareaRef.current.style.height = `${Math.min(textareaRef.current.scrollHeight, 160)}px`;
    }
  }, [inputValue]);

  // Send handler
  const handleSend = useCallback(async () => {
    const question = inputValue.trim();
    if (!question || sending) return;

    setSending(true);
    setSendError("");
    setInputValue("");

    // Reset textarea height
    if (textareaRef.current) {
      textareaRef.current.style.height = "auto";
    }

    try {
      const doExecute = Boolean(sessionId) && isConnected;
      const response = await submitQuery(question, sessionId, doExecute, activeMetadataId);
      addChatResponse(response);
    } catch (err) {
      if (err instanceof ApiError) {
        setSendError(err.detail);
      } else if (err instanceof Error) {
        setSendError(err.message);
      } else {
        setSendError("Failed to process query.");
      }
    } finally {
      setSending(false);
      // refocus
      textareaRef.current?.focus();
    }
  }, [inputValue, sending, sessionId, isConnected, activeMetadataId, addChatResponse]);

  // Key handler
  const handleKeyDown = useCallback(
    (e: KeyboardEvent<HTMLTextAreaElement>) => {
      if (e.key === "Enter" && !e.shiftKey) {
        e.preventDefault();
        handleSend();
      }
    },
    [handleSend]
  );

  return (
    <div className="h-screen bg-background flex flex-col overflow-hidden">
      {/* Header */}
      <header className="w-full border-b border-border bg-surface/60 backdrop-blur-sm flex-shrink-0 z-10">
        <div className="px-4 h-14 flex items-center justify-between">
          <div className="flex items-center gap-2">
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
              Chat
            </span>
          </div>
          <div className="flex items-center gap-4">
            {/* Dialect filter + Active database (metadata set) */}
            {metadataSets.length > 0 && (
              <div className="flex items-center gap-2">
                <select
                  value={(metadataSets.find(s => s.id === activeMetadataId)?.dialect) || "all"}
                  onChange={(e) => {
                    const dialect = e.target.value;
                    // Find first metadata matching this dialect
                    const match = metadataSets.find(s => dialect === "all" || s.dialect === dialect);
                    if (match && match.id !== activeMetadataId) {
                      setActiveMetadata(match.id);
                      const url = new URL(window.location.href);
                      url.searchParams.set("metadata_id", match.id);
                      window.history.replaceState({}, "", url.toString());
                    }
                  }}
                  className="px-2.5 py-1.5 bg-gradient-to-r from-purple-50 to-indigo-50 border border-purple-200 rounded-button text-xs font-medium text-purple-700"
                  title="Filter by database type"
                >
                  <option value="all">All Dialects</option>
                  {[...new Set(metadataSets.map(s => s.dialect))].map(d => (
                    <option key={d} value={d}>{d}</option>
                  ))}
                </select>
                <select
                  value={activeMetadataId}
                  onChange={(e) => {
                    const id = e.target.value;
                    setActiveMetadata(id);
                    const url = new URL(window.location.href);
                    url.searchParams.set("metadata_id", id);
                    window.history.replaceState({}, "", url.toString());
                  }}
                  className="max-w-[280px] px-2.5 py-1.5 bg-background border border-border rounded-button text-xs"
                  title="Select database"
                >
                  {metadataSets
                    .filter(s => {
                      const currentDialect = metadataSets.find(m => m.id === activeMetadataId)?.dialect;
                      return !currentDialect || s.dialect === currentDialect;
                    })
                    .map((s) => (
                      <option key={s.id} value={s.id}>
                        {(s.database_name || s.id.slice(0, 8)) + " · " + s.dialect}
                      </option>
                    ))}
                </select>
              </div>
            )}
            {/* Model name */}
            {llmConfigured && llmModel && (
              <span className="text-xs font-mono text-text-muted bg-background border border-border px-2 py-1 rounded-button">
                {llmModel}
              </span>
            )}
            {/* Connection status */}
            <div className="flex items-center gap-1.5">
              {isConnected ? (
                <>
                  <Wifi className="w-3.5 h-3.5 text-success" />
                  <span className="text-xs text-success font-medium">
                    Connected
                  </span>
                </>
              ) : (
                <>
                  <WifiOff className="w-3.5 h-3.5 text-text-muted" />
                  <span className="text-xs text-text-muted">File mode</span>
                </>
              )}
            </div>
            {/* Manage Metadata */}
            <Link
              href="/manage"
              className="flex items-center gap-1.5 px-2.5 py-1.5 text-xs text-text-secondary hover:text-text-primary hover:bg-surface/80 rounded-button transition-colors"
              title="Manage metadata sets"
            >
              <Database className="w-3.5 h-3.5" />
              Manage
            </Link>
          </div>
        </div>
      </header>

      <div className="flex flex-1 overflow-hidden">
        {/* ── LEFT: Sidebar (Query history) ── */}
        <aside
          className={cn(
            "border-r border-border bg-surface flex-shrink-0 flex flex-col transition-all duration-200",
            sidebarOpen ? "w-72" : "w-0"
          )}
        >
          {sidebarOpen && (
            <>
              <div className="px-4 py-3 border-b border-border flex items-center justify-between">
                <h2 className="text-xs font-semibold text-text-muted uppercase tracking-wider">
                  History
                </h2>
                <button
                  onClick={() => setSidebarOpen(false)}
                  className="p-1 rounded-button text-text-muted hover:text-text-primary hover:bg-surface-hover"
                >
                  <PanelLeftClose className="w-4 h-4" />
                </button>
              </div>
              <div className="flex-1 overflow-y-auto">
                {chatHistory.length === 0 ? (
                  <div className="p-4 text-center">
                    <MessageSquare className="w-8 h-8 text-text-muted mx-auto mb-2 opacity-40" />
                    <p className="text-xs text-text-muted">
                      Your query history will appear here.
                    </p>
                  </div>
                ) : (
                  <HistoryList chatHistory={chatHistory} />
                )}
              </div>
            </>
          )}
        </aside>

        {/* ── RIGHT: Main conversation area ── */}
        <main className="flex-1 flex flex-col overflow-hidden min-w-0">
          {/* Sidebar toggle when closed */}
          {!sidebarOpen && (
            <button
              onClick={() => setSidebarOpen(true)}
              className="absolute left-2 top-[72px] z-10 p-1.5 rounded-button bg-surface border border-border text-text-muted hover:text-text-primary hover:bg-surface-hover shadow-soft"
            >
              <PanelLeftOpen className="w-4 h-4" />
            </button>
          )}

          {/* Messages */}
          <div className="flex-1 overflow-y-auto px-4 md:px-8 py-6">
            <div className="max-w-4xl mx-auto space-y-8">
              {chatHistory.length === 0 && !sending && (
                <EmptyState />
              )}

              {chatHistory.map((response, idx) => (
                <ConversationTurn key={idx} response={response} />
              ))}

              {/* Loading state */}
              {sending && <ThinkingSkeleton />}

              {/* Send error */}
              {sendError && !sending && (
                <div className="bg-error/5 border border-error/20 rounded-card p-4 flex items-start gap-3">
                  <AlertCircle className="w-5 h-5 text-error flex-shrink-0 mt-0.5" />
                  <div>
                    <p className="text-sm font-medium text-error">
                      Query failed
                    </p>
                    <p className="text-sm text-text-secondary mt-0.5">
                      {sendError}
                    </p>
                  </div>
                </div>
              )}

              <div ref={messagesEndRef} />
            </div>
          </div>

          {/* Input bar */}
          <div className="flex-shrink-0 border-t border-border bg-surface/60 backdrop-blur-sm px-4 md:px-8 py-4">
            <div className="max-w-4xl mx-auto">
              <div className="flex items-end gap-3 bg-background border border-border rounded-card shadow-soft p-3">
                <textarea
                  ref={textareaRef}
                  value={inputValue}
                  onChange={(e) => setInputValue(e.target.value)}
                  onKeyDown={handleKeyDown}
                  placeholder="Ask a question about your data..."
                  rows={1}
                  className="flex-1 resize-none bg-transparent text-sm text-text-primary placeholder:text-text-muted focus:outline-none min-h-[36px] max-h-[160px] py-2 px-1"
                />
                <button
                  onClick={handleSend}
                  disabled={!inputValue.trim() || sending}
                  className={cn(
                    "flex-shrink-0 p-2.5 rounded-button transition-colors",
                    inputValue.trim() && !sending
                      ? "bg-accent text-white hover:bg-accent-hover"
                      : "bg-background text-text-muted border border-border"
                  )}
                >
                  {sending ? (
                    <Loader2 className="w-4 h-4 animate-spin" />
                  ) : (
                    <Send className="w-4 h-4" />
                  )}
                </button>
              </div>
              <p className="text-[11px] text-text-muted mt-2 text-center">
                Press Enter to send, Shift+Enter for a new line
              </p>
            </div>
          </div>
        </main>
      </div>
    </div>
  );
}

// ── Empty state ─────────────────────────────────────────────────────────────

function EmptyState() {
  return (
    <div className="flex flex-col items-center justify-center py-20 text-center">
      <div className="w-16 h-16 rounded-full bg-accent-light flex items-center justify-center mb-4">
        <Sparkles className="w-8 h-8 text-accent" />
      </div>
      <h2 className="text-xl font-semibold text-text-primary mb-2">
        Ask anything about your data
      </h2>
      <p className="text-sm text-text-secondary max-w-md">
        Type a question in natural language and FileQL will generate the SQL
        query. Try something like &ldquo;Show me the top 10 customers by total
        revenue&rdquo;.
      </p>
      <div className="flex flex-wrap gap-2 mt-6 justify-center">
        {[
          "How many records are in each table?",
          "Show me the schema relationships",
          "What are the most common values in the status column?",
        ].map((q) => (
          <span
            key={q}
            className="px-3 py-1.5 rounded-button bg-surface border border-border text-xs text-text-secondary cursor-default"
          >
            {q}
          </span>
        ))}
      </div>
    </div>
  );
}

// ── Thinking skeleton ───────────────────────────────────────────────────────

function ThinkingSkeleton() {
  return (
    <div className="space-y-4">
      <div className="flex justify-end">
        <div className="bg-accent/10 rounded-card rounded-br-sm px-4 py-3 max-w-md">
          <div className="h-4 w-48 bg-accent/20 rounded animate-pulse" />
        </div>
      </div>
      <div className="bg-surface border border-border rounded-card p-5 space-y-4">
        <div className="flex items-center gap-2">
          <Loader2 className="w-4 h-4 text-accent animate-spin" />
          <span className="text-sm text-accent font-medium">Thinking...</span>
        </div>
        <div className="space-y-2">
          <div className="h-3 w-full bg-border/50 rounded animate-pulse" />
          <div className="h-3 w-3/4 bg-border/50 rounded animate-pulse" />
          <div className="h-3 w-5/6 bg-border/50 rounded animate-pulse" />
        </div>
      </div>
    </div>
  );
}

// ── History List ────────────────────────────────────────────────────────────

function HistoryList({ chatHistory }: { chatHistory: QueryResponse[] }) {
  // Group by today / earlier (simple approach)
  const today = new Date().toDateString();
  const grouped = useMemo(() => {
    const items = chatHistory.map((r, idx) => ({
      response: r,
      idx,
    }));
    // Reverse so most recent first
    return [...items].reverse();
  }, [chatHistory]);

  return (
    <ul className="py-2">
      {grouped.map(({ response, idx }) => (
        <li key={idx}>
          <button
            className="w-full text-left px-4 py-2.5 text-sm text-text-secondary hover:bg-surface-hover hover:text-text-primary transition-colors truncate flex items-center gap-2"
            onClick={() => {
              const el = document.getElementById(`turn-${idx}`);
              el?.scrollIntoView({ behavior: "smooth", block: "start" });
            }}
          >
            <MessageSquare className="w-3.5 h-3.5 flex-shrink-0 text-text-muted" />
            <span className="truncate">{response.question}</span>
          </button>
        </li>
      ))}
    </ul>
  );
}

// ── Conversation Turn ───────────────────────────────────────────────────────

function ConversationTurn({
  response,
}: {
  response: QueryResponse;
}) {
  const [activeTab, setActiveTab] = useState<"sql" | "explanation">("sql");
  const [copiedSQL, setCopiedSQL] = useState(false);
  const [editingSQL, setEditingSQL] = useState(false);
  const [sqlDraft, setSqlDraft] = useState(response.generated_sql.sql);
  const idx = useSession((s) => s.chatHistory.indexOf(response));

  const handleCopySQL = useCallback(() => {
    const text = editingSQL ? sqlDraft : response.generated_sql.sql;
    navigator.clipboard.writeText(text).then(() => {
      setCopiedSQL(true);
      setTimeout(() => setCopiedSQL(false), 2000);
    });
  }, [response.generated_sql.sql, editingSQL, sqlDraft]);

  return (
    <div id={`turn-${idx}`} className="space-y-4">
      {/* User bubble */}
      <div className="flex justify-end">
        <div className="bg-accent/10 border border-accent/20 rounded-card rounded-br-sm px-4 py-3 max-w-lg">
          <p className="text-sm text-text-primary whitespace-pre-wrap">
            {response.question}
          </p>
        </div>
      </div>

      {/* Assistant response */}
      <div className="bg-surface border border-border rounded-card shadow-soft overflow-hidden">
        {/* Error display */}
        {response.error && (
          <div className="px-5 py-4 bg-error/5 border-b border-error/20 flex items-start gap-3">
            <AlertCircle className="w-5 h-5 text-error flex-shrink-0 mt-0.5" />
            <div>
              <p className="text-sm font-medium text-error">Query Error</p>
              <p className="text-sm text-text-secondary mt-0.5">
                {response.error}
              </p>
            </div>
          </div>
        )}

        {/* Tabs: SQL | Explanation */}
        <div className="border-b border-border flex items-center justify-between px-5">
          <div className="flex items-center gap-0">
            <button
              onClick={() => setActiveTab("sql")}
              className={cn(
                "px-4 py-3 text-sm font-medium border-b-2 transition-colors",
                activeTab === "sql"
                  ? "border-accent text-accent"
                  : "border-transparent text-text-muted hover:text-text-secondary"
              )}
            >
              SQL
            </button>
            <button
              onClick={() => setActiveTab("explanation")}
              className={cn(
                "px-4 py-3 text-sm font-medium border-b-2 transition-colors",
                activeTab === "explanation"
                  ? "border-accent text-accent"
                  : "border-transparent text-text-muted hover:text-text-secondary"
              )}
            >
              Explanation
            </button>
          </div>
          <div className="flex items-center gap-2">
            <button
              onClick={() => {
                setEditingSQL(!editingSQL);
                if (!editingSQL) setSqlDraft(response.generated_sql.sql);
              }}
              className="p-1.5 rounded-button text-text-muted hover:text-text-primary hover:bg-surface-hover"
              title="Edit SQL"
            >
              <Pencil className="w-3.5 h-3.5" />
            </button>
            <button
              onClick={handleCopySQL}
              className="p-1.5 rounded-button text-text-muted hover:text-text-primary hover:bg-surface-hover"
              title="Copy SQL"
            >
              {copiedSQL ? (
                <Check className="w-3.5 h-3.5 text-success" />
              ) : (
                <Copy className="w-3.5 h-3.5" />
              )}
            </button>
          </div>
        </div>

        {/* Tab content */}
        <div className="px-5 py-4">
          {activeTab === "sql" ? (
            editingSQL ? (
              <textarea
                value={sqlDraft}
                onChange={(e) => setSqlDraft(e.target.value)}
                className="w-full font-mono text-sm bg-background border border-border rounded-button p-3 focus:outline-none focus:border-accent focus:ring-1 focus:ring-accent/30 resize-y min-h-[100px]"
                spellCheck={false}
              />
            ) : (
              <div className="rounded-button overflow-hidden border border-border">
                <SyntaxHighlighter
                  language="sql"
                  style={githubGist}
                  customStyle={{
                    margin: 0,
                    padding: "16px",
                    fontSize: "13px",
                    lineHeight: "1.6",
                    background: "#FAFAF8",
                  }}
                  wrapLongLines
                >
                  {response.generated_sql.sql}
                </SyntaxHighlighter>
              </div>
            )
          ) : (
            <div className="text-sm text-text-secondary leading-relaxed whitespace-pre-wrap">
              {response.generated_sql.explanation}
            </div>
          )}
        </div>

        {/* Metadata: tables used, confidence */}
        <div className="px-5 pb-3 flex items-center gap-3 flex-wrap">
          {response.generated_sql.tables_used.map((t) => (
            <span
              key={t}
              className="px-2 py-0.5 rounded-full bg-teal-light text-teal text-[11px] font-mono"
            >
              {t}
            </span>
          ))}
          {response.generated_sql.confidence > 0 && (
            <span
              className={cn(
                "px-2 py-0.5 rounded-full text-[11px] font-medium",
                response.generated_sql.confidence >= 0.8
                  ? "bg-green-50 text-success"
                  : response.generated_sql.confidence >= 0.5
                    ? "bg-yellow-50 text-warning"
                    : "bg-red-50 text-error"
              )}
            >
              {Math.round(response.generated_sql.confidence * 100)}% confidence
            </span>
          )}
        </div>

        {/* Results table */}
        {response.result && (
          <ResultsTable result={response.result} />
        )}

        {/* Timing info */}
        <div className="px-5 py-3 border-t border-border bg-background flex items-center gap-4 text-xs text-text-muted">
          <div className="flex items-center gap-1">
            <Clock className="w-3 h-3" />
            <span>{formatMs(response.total_time_ms)}</span>
          </div>
          {response.result && (
            <div className="flex items-center gap-1">
              <Rows3 className="w-3 h-3" />
              <span>
                {formatNumber(response.result.row_count)} row
                {response.result.row_count !== 1 ? "s" : ""}
              </span>
              {response.result.truncated && (
                <span className="text-warning">(truncated)</span>
              )}
            </div>
          )}
          {response.result?.execution_time_ms != null && (
            <span>Exec: {formatMs(response.result.execution_time_ms)}</span>
          )}
          <span className="font-mono">{response.generated_sql.dialect}</span>
        </div>
      </div>
    </div>
  );
}

// ── Results Table ───────────────────────────────────────────────────────────

function ResultsTable({ result }: { result: QueryResult }) {
  const [sortCol, setSortCol] = useState<number | null>(null);
  const [sortDir, setSortDir] = useState<"asc" | "desc">("asc");

  const handleSort = (colIdx: number) => {
    if (sortCol === colIdx) {
      setSortDir((d) => (d === "asc" ? "desc" : "asc"));
    } else {
      setSortCol(colIdx);
      setSortDir("asc");
    }
  };

  const sortedRows = useMemo(() => {
    if (sortCol === null) return result.rows;
    const sorted = [...result.rows].sort((a, b) => {
      const aVal = a[sortCol];
      const bVal = b[sortCol];
      if (aVal === null && bVal === null) return 0;
      if (aVal === null) return 1;
      if (bVal === null) return -1;
      if (typeof aVal === "number" && typeof bVal === "number") {
        return sortDir === "asc" ? aVal - bVal : bVal - aVal;
      }
      const aStr = String(aVal);
      const bStr = String(bVal);
      return sortDir === "asc"
        ? aStr.localeCompare(bStr)
        : bStr.localeCompare(aStr);
    });
    return sorted;
  }, [result.rows, sortCol, sortDir]);

  const formatCell = (value: unknown): string => {
    if (value === null || value === undefined) return "NULL";
    if (typeof value === "number") return formatNumber(value);
    return String(value);
  };

  return (
    <div className="border-t border-border">
      <div className="overflow-x-auto max-h-[400px] overflow-y-auto">
        <table className="w-full text-sm">
          <thead className="sticky top-0 z-[1]">
            <tr className="bg-background border-b border-border">
              {result.columns.map((col, colIdx) => (
                <th
                  key={colIdx}
                  className="text-left px-4 py-2.5 text-xs font-semibold text-text-muted uppercase tracking-wider cursor-pointer hover:text-text-primary select-none whitespace-nowrap"
                  onClick={() => handleSort(colIdx)}
                >
                  <div className="flex items-center gap-1">
                    {col}
                    {sortCol === colIdx ? (
                      sortDir === "asc" ? (
                        <ChevronUp className="w-3 h-3" />
                      ) : (
                        <ChevronDown className="w-3 h-3" />
                      )
                    ) : (
                      <ArrowUpDown className="w-3 h-3 opacity-30" />
                    )}
                  </div>
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-border">
            {sortedRows.map((row, rowIdx) => (
              <tr
                key={rowIdx}
                className="hover:bg-surface-hover transition-colors"
              >
                {row.map((cell, cellIdx) => (
                  <td
                    key={cellIdx}
                    className={cn(
                      "px-4 py-2 whitespace-nowrap",
                      cell === null || cell === undefined
                        ? "text-text-muted italic font-mono text-xs"
                        : typeof cell === "number"
                          ? "font-mono text-text-primary tabular-nums text-right"
                          : "text-text-primary"
                    )}
                  >
                    {formatCell(cell)}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
