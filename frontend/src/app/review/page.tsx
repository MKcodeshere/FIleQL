"use client";

import { useState, useEffect, useMemo, useCallback } from "react";
import Link from "next/link";
import {
  ChevronRight,
  Download,
  MessageSquare,
  Search,
  Table2,
  Columns3,
  GitFork,
  BarChart3,
  Pencil,
  Check,
  X,
  AlertTriangle,
  Key,
  Loader2,
  Database,
  ArrowRight,
  ShieldCheck,
} from "lucide-react";
import {
  listTables,
  getTableDetail,
  getMetadataStats,
  updateTableDescription,
  updateColumnDescription,
  exportMetadata,
  approveMetadata,
  getApprovalStatus,
  type TableListItem,
  type TableDetail,
  type MetadataStats,
  ApiError,
} from "@/lib/api";
import { useSession } from "@/stores/session";
import { cn, formatNumber } from "@/lib/utils";

export default function ReviewPage() {
  const [metadataId, setMetadataId] = useState("");
  const setActiveMetadata = useSession((s) => s.setActiveMetadata);
  const setMetadataApproved = useSession((s) => s.setMetadataApproved);

  const [stats, setStats] = useState<MetadataStats | null>(null);
  const [tables, setTables] = useState<TableListItem[]>([]);
  const [selectedTableName, setSelectedTableName] = useState<string>("");
  const [tableDetail, setTableDetail] = useState<TableDetail | null>(null);
  const [searchQuery, setSearchQuery] = useState("");
  const [loading, setLoading] = useState(true);
  const [detailLoading, setDetailLoading] = useState(false);
  const [error, setError] = useState("");
  const [exportLoading, setExportLoading] = useState(false);

  // Approval state
  const [approved, setApproved] = useState(false);
  const [approving, setApproving] = useState(false);
  const [approveError, setApproveError] = useState("");

  // Inline description editing (table)
  const [editingDescription, setEditingDescription] = useState(false);
  const [descriptionDraft, setDescriptionDraft] = useState("");
  const [savingDescription, setSavingDescription] = useState(false);

  // Inline column description editing
  const [editingColumnName, setEditingColumnName] = useState<string | null>(null);
  const [columnDescDraft, setColumnDescDraft] = useState("");
  const [savingColumnDesc, setSavingColumnDesc] = useState(false);

  // Load metadata ID from URL param, or fall back to session store
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const urlId = params.get("id") ?? "";

    if (urlId) {
      setMetadataId(urlId);
      return;
    }

    // No URL param — check session store (may need short delay for Zustand hydration)
    const tryStore = () => {
      const storeId = useSession.getState().activeMetadataId || "";
      if (storeId) {
        setMetadataId(storeId);
      } else {
        setLoading(false);
        setError("No metadata ID found. Go back and generate metadata first.");
      }
    };

    // Try immediately first (works when navigating within the app)
    const immediateId = useSession.getState().activeMetadataId;
    if (immediateId) {
      setMetadataId(immediateId);
    } else {
      // Wait briefly for Zustand persist rehydration from localStorage
      const timer = setTimeout(tryStore, 100);
      return () => clearTimeout(timer);
    }
  }, []);

  // Load stats, tables, and approval status on mount
  useEffect(() => {
    if (!metadataId) return;
    setActiveMetadata(metadataId);

    let cancelled = false;

    async function load() {
      setLoading(true);
      setError("");
      try {
        // Fetch stats & tables (required), approval status (optional/graceful)
        const [statsData, tablesData] = await Promise.all([
          getMetadataStats(metadataId),
          listTables(metadataId),
        ]);

        if (cancelled) return;

        setStats(statsData);
        setTables(tablesData);

        if (tablesData.length > 0) {
          setSelectedTableName(tablesData[0].name);
        }

        // Approval status — fetch separately so failure doesn't block the page
        try {
          const approvalData = await getApprovalStatus(metadataId);
          if (!cancelled) {
            setApproved(approvalData.approved);
            if (approvalData.approved) {
              setMetadataApproved(true);
            }
          }
        } catch {
          // Approval status unavailable — default to not approved
          if (!cancelled) setApproved(false);
        }
      } catch (err: unknown) {
        if (cancelled) return;
        if (err instanceof ApiError) {
          setError(err.detail);
        } else if (err instanceof Error) {
          setError(err.message);
        } else {
          setError(String(err) || "Failed to load metadata.");
        }
      } finally {
        if (!cancelled) setLoading(false);
      }
    }

    load();

    return () => { cancelled = true; };
  }, [metadataId, setActiveMetadata, setMetadataApproved]);

  // Load table detail when selection changes
  useEffect(() => {
    if (!metadataId || !selectedTableName) return;

    async function loadDetail() {
      setDetailLoading(true);
      try {
        const detail = await getTableDetail(metadataId, selectedTableName);
        setTableDetail(detail);
        setEditingDescription(false);
        setDescriptionDraft(detail.description);
        setEditingColumnName(null);
      } catch (err) {
        setTableDetail(null);
      } finally {
        setDetailLoading(false);
      }
    }

    loadDetail();
  }, [metadataId, selectedTableName]);

  // Filter tables by search
  const filteredTables = useMemo(() => {
    if (!searchQuery.trim()) return tables;
    const q = searchQuery.toLowerCase();
    return tables.filter(
      (t) =>
        t.name.toLowerCase().includes(q) ||
        t.description.toLowerCase().includes(q)
    );
  }, [tables, searchQuery]);

  // Export handler
  const handleExport = useCallback(async () => {
    if (!metadataId || exportLoading) return;
    setExportLoading(true);
    try {
      const data = await exportMetadata(metadataId, "yaml");
      const blob = new Blob([data.content], { type: "text/yaml" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `metadata-${metadataId}.${data.format}`;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      URL.revokeObjectURL(url);
    } catch {
      // silently fail for now
    } finally {
      setExportLoading(false);
    }
  }, [metadataId, exportLoading]);

  // Approve handler
  const handleApprove = useCallback(async () => {
    if (!metadataId || approving) return;
    setApproving(true);
    setApproveError("");
    try {
      await approveMetadata(metadataId);
      setApproved(true);
      setMetadataApproved(true);
    } catch (err) {
      if (err instanceof ApiError) {
        setApproveError(err.detail);
      } else if (err instanceof Error) {
        setApproveError(err.message);
      } else {
        setApproveError("Failed to approve metadata");
      }
    } finally {
      setApproving(false);
    }
  }, [metadataId, approving, setMetadataApproved]);

  // Save table description
  const handleSaveDescription = useCallback(async () => {
    if (!metadataId || !tableDetail) return;
    setSavingDescription(true);
    try {
      await updateTableDescription(
        metadataId,
        tableDetail.name,
        descriptionDraft
      );
      setTableDetail({ ...tableDetail, description: descriptionDraft });
      setTables((prev) =>
        prev.map((t) =>
          t.name === tableDetail.name
            ? { ...t, description: descriptionDraft }
            : t
        )
      );
      setEditingDescription(false);
    } catch {
      // keep editing open on error
    } finally {
      setSavingDescription(false);
    }
  }, [metadataId, tableDetail, descriptionDraft]);

  // Save column description
  const handleSaveColumnDescription = useCallback(async () => {
    if (!metadataId || !tableDetail || !editingColumnName) return;
    setSavingColumnDesc(true);
    try {
      await updateColumnDescription(
        metadataId,
        tableDetail.name,
        editingColumnName,
        columnDescDraft
      );
      setTableDetail({
        ...tableDetail,
        columns: tableDetail.columns.map((c) =>
          c.name === editingColumnName
            ? { ...c, description: columnDescDraft }
            : c
        ),
      });
      setEditingColumnName(null);
    } catch {
      // keep editing open on error
    } finally {
      setSavingColumnDesc(false);
    }
  }, [metadataId, tableDetail, editingColumnName, columnDescDraft]);

  // Low-coverage warnings
  const warnings = useMemo(() => {
    const w: string[] = [];
    if (stats && stats.description_coverage_pct < 50) {
      w.push(
        `Only ${stats.description_coverage_pct.toFixed(0)}% of columns have descriptions. Consider enriching metadata for better SQL generation.`
      );
    }
    if (stats && stats.profile_coverage_pct < 30) {
      w.push(
        `Only ${stats.profile_coverage_pct.toFixed(0)}% of columns have value profiles. Adding value profiles improves query accuracy.`
      );
    }
    if (stats && stats.foreign_key_count === 0 && stats.table_count > 1) {
      w.push(
        "No foreign keys defined. The LLM may struggle with JOIN queries without explicit relationships."
      );
    }
    return w;
  }, [stats]);

  // ── Loading state ──
  if (loading) {
    return (
      <div className="min-h-screen bg-background flex flex-col">
        <Header
          onExport={handleExport}
          exportLoading={exportLoading}
          metadataId={metadataId}
          approved={false}
          onApprove={handleApprove}
          approving={false}
        />
        <main className="flex-1 flex items-center justify-center">
          <div className="flex flex-col items-center gap-3">
            <Loader2 className="w-8 h-8 text-accent animate-spin" />
            <p className="text-sm text-text-secondary">Loading metadata...</p>
          </div>
        </main>
      </div>
    );
  }

  // ── Error state ──
  if (error) {
    return (
      <div className="min-h-screen bg-background flex flex-col">
        <Header
          onExport={handleExport}
          exportLoading={exportLoading}
          metadataId={metadataId}
          approved={false}
          onApprove={handleApprove}
          approving={false}
        />
        <main className="flex-1 flex items-center justify-center">
          <div className="bg-surface border border-error/30 rounded-card p-8 max-w-md text-center">
            <AlertTriangle className="w-10 h-10 text-error mx-auto mb-3" />
            <p className="text-sm font-medium text-text-primary mb-1">
              Failed to load metadata
            </p>
            <p className="text-sm text-text-secondary">{error}</p>
            <Link
              href="/upload"
              className="inline-flex items-center gap-2 mt-4 px-4 py-2 bg-accent text-white text-sm rounded-button hover:bg-accent-hover"
            >
              Upload New Metadata
            </Link>
          </div>
        </main>
      </div>
    );
  }

  // ── Empty state ──
  if (!stats || tables.length === 0) {
    return (
      <div className="min-h-screen bg-background flex flex-col">
        <Header
          onExport={handleExport}
          exportLoading={exportLoading}
          metadataId={metadataId}
          approved={false}
          onApprove={handleApprove}
          approving={false}
        />
        <main className="flex-1 flex items-center justify-center">
          <div className="text-center max-w-md">
            <Database className="w-12 h-12 text-text-muted mx-auto mb-3" />
            <p className="text-lg font-medium text-text-primary mb-1">
              No tables found
            </p>
            <p className="text-sm text-text-secondary">
              This metadata set appears to be empty. Try uploading metadata files
              with table definitions.
            </p>
            <Link
              href="/upload"
              className="inline-flex items-center gap-2 mt-4 px-4 py-2 bg-accent text-white text-sm rounded-button hover:bg-accent-hover"
            >
              Upload Metadata
            </Link>
          </div>
        </main>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-background flex flex-col">
      <Header
        onExport={handleExport}
        exportLoading={exportLoading}
        metadataId={metadataId}
        approved={approved}
        onApprove={handleApprove}
        approving={approving}
      />

      <main className="flex-1 max-w-[1400px] mx-auto w-full px-6 py-6">
        {/* ── Approval Banner ── */}
        {approved ? (
          <div className="mb-6 bg-green-50 border border-success/30 rounded-card p-4 flex items-center justify-between">
            <div className="flex items-center gap-3">
              <ShieldCheck className="w-6 h-6 text-success" />
              <div>
                <p className="text-sm font-semibold text-success">Metadata Approved</p>
                <p className="text-xs text-text-secondary">
                  This metadata has been reviewed and approved. Final YAML has been stored. You can proceed to chat.
                </p>
              </div>
            </div>
            <Link
              href={`/chat?metadata_id=${metadataId}`}
              className="inline-flex items-center gap-2 px-4 py-2 text-sm font-medium text-white bg-accent rounded-button hover:bg-accent-hover shadow-soft"
            >
              <MessageSquare className="w-4 h-4" />
              Proceed to Chat
            </Link>
          </div>
        ) : (
          <div className="mb-6 bg-amber-50 border border-warning/30 rounded-card p-4 flex items-center justify-between">
            <div className="flex items-center gap-3">
              <AlertTriangle className="w-5 h-5 text-warning" />
              <div>
                <p className="text-sm font-semibold text-warning">Pending Approval</p>
                <p className="text-xs text-text-secondary">
                  Review table and column descriptions below. Edit anything that needs changes, then approve to finalize.
                </p>
              </div>
            </div>
            <button
              onClick={handleApprove}
              disabled={approving}
              className="inline-flex items-center gap-2 px-5 py-2.5 text-sm font-medium text-white bg-success rounded-button hover:bg-success/90 shadow-soft disabled:opacity-50"
            >
              {approving ? (
                <Loader2 className="w-4 h-4 animate-spin" />
              ) : (
                <ShieldCheck className="w-4 h-4" />
              )}
              Approve Metadata
            </button>
          </div>
        )}

        {approveError && (
          <div className="mb-6 bg-red-50 border border-error/30 rounded-card p-3">
            <p className="text-sm text-error">{approveError}</p>
          </div>
        )}

        {/* ── Stats Bar ── */}
        <div className="grid grid-cols-2 md:grid-cols-4 gap-4 mb-6">
          <StatCard
            icon={<Table2 className="w-5 h-5 text-teal" />}
            label="Tables"
            value={formatNumber(stats.table_count)}
          />
          <StatCard
            icon={<Columns3 className="w-5 h-5 text-accent" />}
            label="Columns"
            value={formatNumber(stats.column_count)}
          />
          <StatCard
            icon={<GitFork className="w-5 h-5 text-teal" />}
            label="Relationships"
            value={formatNumber(
              stats.foreign_key_count + stats.suggested_relationship_count
            )}
          />
          <StatCard
            icon={<BarChart3 className="w-5 h-5 text-accent" />}
            label="Description Coverage"
            value={`${stats.description_coverage_pct.toFixed(0)}%`}
          />
        </div>

        {/* ── Two-panel layout ── */}
        <div className="flex flex-col lg:flex-row gap-6">
          {/* LEFT: Schema Browser */}
          <div className="w-full lg:w-80 lg:flex-shrink-0">
            <div className="bg-surface border border-border rounded-card shadow-soft overflow-hidden sticky top-6">
              <div className="p-4 border-b border-border">
                <div className="relative">
                  <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-text-muted" />
                  <input
                    type="text"
                    placeholder="Search tables..."
                    value={searchQuery}
                    onChange={(e) => setSearchQuery(e.target.value)}
                    className="w-full pl-9 pr-3 py-2 text-sm bg-background border border-border rounded-button focus:outline-none focus:border-accent focus:ring-1 focus:ring-accent/30 placeholder:text-text-muted"
                  />
                </div>
              </div>
              <div className="max-h-[calc(100vh-320px)] overflow-y-auto">
                {filteredTables.length === 0 ? (
                  <div className="p-6 text-center">
                    <p className="text-sm text-text-muted">No tables match your search.</p>
                  </div>
                ) : (
                  <ul className="divide-y divide-border">
                    {filteredTables.map((table) => (
                      <li key={table.name}>
                        <button
                          onClick={() => setSelectedTableName(table.name)}
                          className={cn(
                            "w-full text-left px-4 py-3 flex items-center gap-3 transition-colors",
                            selectedTableName === table.name
                              ? "bg-accent-light border-l-2 border-l-accent"
                              : "hover:bg-surface-hover"
                          )}
                        >
                          <Table2
                            className={cn(
                              "w-4 h-4 flex-shrink-0",
                              selectedTableName === table.name
                                ? "text-accent"
                                : "text-text-muted"
                            )}
                          />
                          <div className="flex-1 min-w-0">
                            <p
                              className={cn(
                                "text-sm font-medium truncate",
                                selectedTableName === table.name
                                  ? "text-accent"
                                  : "text-text-primary"
                              )}
                            >
                              {table.name}
                            </p>
                            <p className="text-xs text-text-muted">
                              {table.column_count} column
                              {table.column_count !== 1 ? "s" : ""}
                              {table.description ? (
                                <> &middot; <span className="text-success">has desc</span></>
                              ) : null}
                            </p>
                          </div>
                        </button>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
              <div className="px-4 py-2.5 border-t border-border bg-background">
                <p className="text-xs text-text-muted">
                  {filteredTables.length} of {tables.length} tables
                </p>
              </div>
            </div>
          </div>

          {/* RIGHT: Table Detail */}
          <div className="flex-1 min-w-0">
            {detailLoading ? (
              <div className="bg-surface border border-border rounded-card shadow-soft p-12 flex items-center justify-center">
                <Loader2 className="w-6 h-6 text-accent animate-spin" />
              </div>
            ) : tableDetail ? (
              <div className="space-y-6">
                {/* Table Header */}
                <div className="bg-surface border border-border rounded-card shadow-soft p-6">
                  <div className="flex items-start justify-between gap-4">
                    <div className="flex-1 min-w-0">
                      <div className="flex items-center gap-2 mb-1">
                        {tableDetail.schema_name && (
                          <span className="text-xs text-text-muted font-mono">
                            {tableDetail.schema_name}.
                          </span>
                        )}
                        <h2 className="text-xl font-semibold text-text-primary truncate">
                          {tableDetail.name}
                        </h2>
                      </div>
                      {tableDetail.domain && (
                        <span className="inline-block px-2 py-0.5 rounded-full bg-teal-light text-teal text-xs font-medium mt-1">
                          {tableDetail.domain}
                        </span>
                      )}
                      {tableDetail.row_count !== null && (
                        <span className="inline-block px-2 py-0.5 rounded-full bg-background border border-border text-text-secondary text-xs font-medium mt-1 ml-2">
                          ~{formatNumber(tableDetail.row_count)} rows
                        </span>
                      )}
                    </div>
                    {tableDetail.primary_key.length > 0 && (
                      <div className="flex items-center gap-1.5 px-2.5 py-1 rounded-button bg-background border border-border">
                        <Key className="w-3.5 h-3.5 text-teal" />
                        <span className="text-xs font-mono text-text-secondary">
                          {tableDetail.primary_key.join(", ")}
                        </span>
                      </div>
                    )}
                  </div>

                  {/* Table Description (editable inline) */}
                  <div className="mt-4">
                    <p className="text-xs font-semibold text-text-muted uppercase tracking-wider mb-1.5">
                      Table Description
                    </p>
                    {editingDescription ? (
                      <div className="flex items-start gap-2">
                        <textarea
                          value={descriptionDraft}
                          onChange={(e) => setDescriptionDraft(e.target.value)}
                          rows={2}
                          className="flex-1 text-sm bg-background border border-border rounded-button px-3 py-2 focus:outline-none focus:border-accent focus:ring-1 focus:ring-accent/30 resize-none"
                          placeholder="Describe this table..."
                        />
                        <button
                          onClick={handleSaveDescription}
                          disabled={savingDescription}
                          className="p-2 rounded-button bg-accent text-white hover:bg-accent-hover disabled:opacity-50"
                        >
                          {savingDescription ? (
                            <Loader2 className="w-4 h-4 animate-spin" />
                          ) : (
                            <Check className="w-4 h-4" />
                          )}
                        </button>
                        <button
                          onClick={() => {
                            setEditingDescription(false);
                            setDescriptionDraft(tableDetail.description);
                          }}
                          className="p-2 rounded-button text-text-muted hover:text-text-primary hover:bg-surface-hover"
                        >
                          <X className="w-4 h-4" />
                        </button>
                      </div>
                    ) : (
                      <div
                        className="group flex items-start gap-2 cursor-pointer"
                        onClick={() => {
                          setDescriptionDraft(tableDetail.description);
                          setEditingDescription(true);
                        }}
                      >
                        <p
                          className={cn(
                            "text-sm flex-1",
                            tableDetail.description
                              ? "text-text-secondary"
                              : "text-text-muted italic"
                          )}
                        >
                          {tableDetail.description || "No description. Click to add one."}
                        </p>
                        <Pencil className="w-3.5 h-3.5 text-text-muted opacity-0 group-hover:opacity-100 mt-0.5 flex-shrink-0" />
                      </div>
                    )}
                  </div>
                </div>

                {/* Columns Table */}
                <div className="bg-surface border border-border rounded-card shadow-soft overflow-hidden">
                  <div className="px-6 py-4 border-b border-border">
                    <h3 className="text-sm font-semibold text-text-primary">
                      Columns ({tableDetail.columns.length})
                    </h3>
                  </div>
                  <div className="overflow-x-auto">
                    <table className="w-full text-sm">
                      <thead>
                        <tr className="border-b border-border bg-background">
                          <th className="text-left px-6 py-3 text-xs font-semibold text-text-muted uppercase tracking-wider">
                            Name
                          </th>
                          <th className="text-left px-4 py-3 text-xs font-semibold text-text-muted uppercase tracking-wider">
                            Type
                          </th>
                          <th className="text-center px-4 py-3 text-xs font-semibold text-text-muted uppercase tracking-wider">
                            Nullable
                          </th>
                          <th className="text-left px-4 py-3 text-xs font-semibold text-text-muted uppercase tracking-wider min-w-[200px]">
                            Description
                          </th>
                          <th className="text-left px-4 py-3 text-xs font-semibold text-text-muted uppercase tracking-wider">
                            Values
                          </th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-border">
                        {tableDetail.columns.map((col) => (
                          <tr
                            key={col.name}
                            className="hover:bg-surface-hover transition-colors"
                          >
                            <td className="px-6 py-3">
                              <div className="flex items-center gap-2">
                                {col.is_primary_key && (
                                  <Key className="w-3 h-3 text-teal flex-shrink-0" />
                                )}
                                <span className="font-mono font-medium text-text-primary">
                                  {col.name}
                                </span>
                                {col.semantic_type && (
                                  <span className="px-1.5 py-0.5 rounded text-[10px] bg-accent-light text-accent font-medium">
                                    {col.semantic_type}
                                  </span>
                                )}
                              </div>
                            </td>
                            <td className="px-4 py-3">
                              <span className="font-mono text-xs text-teal bg-teal-light px-1.5 py-0.5 rounded">
                                {col.data_type}
                              </span>
                            </td>
                            <td className="px-4 py-3 text-center">
                              {col.nullable ? (
                                <span className="text-text-muted text-xs">yes</span>
                              ) : (
                                <span className="text-accent text-xs font-medium">
                                  NOT NULL
                                </span>
                              )}
                            </td>
                            <td className="px-4 py-3 max-w-[250px]">
                              {editingColumnName === col.name ? (
                                <div className="flex items-center gap-1">
                                  <input
                                    type="text"
                                    value={columnDescDraft}
                                    onChange={(e) => setColumnDescDraft(e.target.value)}
                                    className="flex-1 text-xs bg-background border border-border rounded px-2 py-1 focus:outline-none focus:border-accent"
                                    autoFocus
                                    onKeyDown={(e) => {
                                      if (e.key === "Enter") handleSaveColumnDescription();
                                      if (e.key === "Escape") setEditingColumnName(null);
                                    }}
                                  />
                                  <button
                                    onClick={handleSaveColumnDescription}
                                    disabled={savingColumnDesc}
                                    className="p-1 rounded text-accent hover:bg-accent-light"
                                  >
                                    {savingColumnDesc ? (
                                      <Loader2 className="w-3 h-3 animate-spin" />
                                    ) : (
                                      <Check className="w-3 h-3" />
                                    )}
                                  </button>
                                  <button
                                    onClick={() => setEditingColumnName(null)}
                                    className="p-1 rounded text-text-muted hover:text-text-primary"
                                  >
                                    <X className="w-3 h-3" />
                                  </button>
                                </div>
                              ) : (
                                <div
                                  className="group flex items-start gap-1 cursor-pointer"
                                  onClick={() => {
                                    setEditingColumnName(col.name);
                                    setColumnDescDraft(col.description || "");
                                  }}
                                >
                                  <p
                                    className={cn(
                                      "text-xs truncate flex-1",
                                      col.description
                                        ? "text-text-secondary"
                                        : "text-text-muted italic"
                                    )}
                                    title={col.description || "Click to add description"}
                                  >
                                    {col.description || "No description"}
                                  </p>
                                  <Pencil className="w-3 h-3 text-text-muted opacity-0 group-hover:opacity-100 mt-0.5 flex-shrink-0" />
                                </div>
                              )}
                            </td>
                            <td className="px-4 py-3">
                              {col.value_profile &&
                                col.value_profile.top_values.length > 0 ? (
                                <div className="flex flex-wrap gap-1">
                                  {col.value_profile.top_values
                                    .slice(0, 3)
                                    .map((tv, idx) => (
                                      <span
                                        key={idx}
                                        className="inline-flex items-center px-1.5 py-0.5 rounded bg-background border border-border text-[11px] font-mono text-text-secondary max-w-[100px] truncate"
                                        title={`${tv.value} (${tv.frequency})`}
                                      >
                                        {tv.value}
                                      </span>
                                    ))}
                                  {col.value_profile.top_values.length > 3 && (
                                    <span className="text-[11px] text-text-muted">
                                      +{col.value_profile.top_values.length - 3}
                                    </span>
                                  )}
                                </div>
                              ) : col.value_profile &&
                                col.value_profile.sample_values.length > 0 ? (
                                <div className="flex flex-wrap gap-1">
                                  {col.value_profile.sample_values
                                    .slice(0, 3)
                                    .map((sv, idx) => (
                                      <span
                                        key={idx}
                                        className="inline-flex items-center px-1.5 py-0.5 rounded bg-blue-50 border border-blue-200 text-[11px] font-mono text-blue-700 max-w-[100px] truncate"
                                        title={sv}
                                      >
                                        {sv}
                                      </span>
                                    ))}
                                  {col.value_profile.sample_values.length > 3 && (
                                    <span className="text-[11px] text-text-muted">
                                      +{col.value_profile.sample_values.length - 3}
                                    </span>
                                  )}
                                </div>
                              ) : (
                                <span className="text-xs text-text-muted">-</span>
                              )}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>

                {/* Foreign Keys */}
                {tableDetail.foreign_keys.length > 0 && (
                  <div className="bg-surface border border-border rounded-card shadow-soft overflow-hidden">
                    <div className="px-6 py-4 border-b border-border">
                      <h3 className="text-sm font-semibold text-text-primary">
                        Foreign Keys ({tableDetail.foreign_keys.length})
                      </h3>
                    </div>
                    <ul className="divide-y divide-border">
                      {tableDetail.foreign_keys.map((fk, idx) => (
                        <li
                          key={idx}
                          className="px-6 py-3 flex items-center gap-3 text-sm hover:bg-surface-hover"
                        >
                          <span className="font-mono text-text-primary">
                            {fk.from_column}
                          </span>
                          <ArrowRight className="w-4 h-4 text-text-muted flex-shrink-0" />
                          <span className="font-mono text-teal">
                            {fk.to_table}
                          </span>
                          <span className="text-text-muted">.</span>
                          <span className="font-mono text-teal">
                            {fk.to_column}
                          </span>
                          {fk.is_suggested && (
                            <span className="ml-auto px-2 py-0.5 rounded-full bg-warning/10 text-warning text-[10px] font-medium">
                              Suggested
                            </span>
                          )}
                        </li>
                      ))}
                    </ul>
                  </div>
                )}
              </div>
            ) : (
              <div className="bg-surface border border-border rounded-card shadow-soft p-12 text-center">
                <Table2 className="w-10 h-10 text-text-muted mx-auto mb-3" />
                <p className="text-sm text-text-muted">
                  Select a table to view its details.
                </p>
              </div>
            )}
          </div>
        </div>

        {/* ── Warnings Section ── */}
        {warnings.length > 0 && (
          <div className="mt-6 bg-warning/5 border border-warning/20 rounded-card p-5">
            <div className="flex items-center gap-2 mb-3">
              <AlertTriangle className="w-5 h-5 text-warning" />
              <h3 className="text-sm font-semibold text-warning">
                Recommendations
              </h3>
            </div>
            <ul className="space-y-2">
              {warnings.map((w, idx) => (
                <li
                  key={idx}
                  className="text-sm text-text-secondary flex items-start gap-2"
                >
                  <span className="w-1.5 h-1.5 rounded-full bg-warning mt-1.5 flex-shrink-0" />
                  {w}
                </li>
              ))}
            </ul>
          </div>
        )}

        {/* ── Bottom Approve Bar (sticky) ── */}
        {!approved && (
          <div className="mt-8 sticky bottom-0 bg-surface border-t border-border -mx-6 px-6 py-4 flex items-center justify-between">
            <p className="text-sm text-text-secondary">
              Review all tables and descriptions above, then approve to finalize.
            </p>
            <button
              onClick={handleApprove}
              disabled={approving}
              className="inline-flex items-center gap-2 px-6 py-2.5 text-sm font-semibold text-white bg-success rounded-button hover:bg-success/90 shadow-soft disabled:opacity-50"
            >
              {approving ? (
                <Loader2 className="w-4 h-4 animate-spin" />
              ) : (
                <ShieldCheck className="w-4 h-4" />
              )}
              Approve Metadata
            </button>
          </div>
        )}
      </main>
    </div>
  );
}

// ── Header component ─────────────────────────────────────────────────────────

function Header({
  onExport,
  exportLoading,
  metadataId,
  approved,
  onApprove,
  approving,
}: {
  onExport: () => void;
  exportLoading: boolean;
  metadataId: string;
  approved: boolean;
  onApprove: () => void;
  approving: boolean;
}) {
  return (
    <header className="w-full border-b border-border bg-surface/60 backdrop-blur-sm sticky top-0 z-10">
      <div className="max-w-[1400px] mx-auto px-6 h-16 flex items-center justify-between">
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
            Review &amp; Approve
          </span>
          {approved && (
            <span className="ml-2 inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-success/10 text-success text-xs font-medium">
              <ShieldCheck className="w-3 h-3" />
              Approved
            </span>
          )}
        </div>
        <div className="flex items-center gap-3">
          <button
            onClick={onExport}
            disabled={exportLoading}
            className="inline-flex items-center gap-2 px-3.5 py-2 text-sm font-medium text-text-secondary border border-border rounded-button hover:bg-surface-hover hover:text-text-primary disabled:opacity-50"
          >
            {exportLoading ? (
              <Loader2 className="w-4 h-4 animate-spin" />
            ) : (
              <Download className="w-4 h-4" />
            )}
            Download
          </button>
          {approved ? (
            <Link
              href={`/chat?metadata_id=${metadataId}`}
              className="inline-flex items-center gap-2 px-4 py-2 text-sm font-medium text-white bg-accent rounded-button hover:bg-accent-hover shadow-soft"
            >
              <MessageSquare className="w-4 h-4" />
              Proceed to Chat
            </Link>
          ) : (
            <button
              onClick={onApprove}
              disabled={approving}
              className="inline-flex items-center gap-2 px-4 py-2 text-sm font-medium text-white bg-success rounded-button hover:bg-success/90 shadow-soft disabled:opacity-50"
            >
              {approving ? (
                <Loader2 className="w-4 h-4 animate-spin" />
              ) : (
                <ShieldCheck className="w-4 h-4" />
              )}
              Approve
            </button>
          )}
        </div>
      </div>
    </header>
  );
}

// ── Stat Card component ──────────────────────────────────────────────────────

function StatCard({
  icon,
  label,
  value,
}: {
  icon: React.ReactNode;
  label: string;
  value: string;
}) {
  return (
    <div className="bg-surface border border-border rounded-card shadow-soft p-4 flex items-center gap-4">
      <div className="w-10 h-10 rounded-button bg-background flex items-center justify-center flex-shrink-0">
        {icon}
      </div>
      <div>
        <p className="text-xl font-semibold text-text-primary">{value}</p>
        <p className="text-xs text-text-muted">{label}</p>
      </div>
    </div>
  );
}
