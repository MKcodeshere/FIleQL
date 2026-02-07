"use client";

import { useState, useEffect } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import {
    Database, Trash2, ChevronDown, ChevronUp,
    ArrowLeft, MessageSquare, Plus, Loader2, AlertTriangle
} from "lucide-react";
import {
    getMetadataGrouped,
    deleteMetadata,
    deleteMetadataByDialect,
    GroupedMetadataSet
} from "@/lib/api";

const dialectLabels: Record<string, string> = {
    postgres: "PostgreSQL",
    snowflake: "Snowflake",
    mysql: "MySQL",
    sqlserver: "SQL Server",
};

const dialectColors: Record<string, string> = {
    postgres: "bg-blue-500/10 text-blue-400 border-blue-500/30",
    snowflake: "bg-cyan-500/10 text-cyan-400 border-cyan-500/30",
    mysql: "bg-orange-500/10 text-orange-400 border-orange-500/30",
    sqlserver: "bg-purple-500/10 text-purple-400 border-purple-500/30",
};

export default function ManagePage() {
    const router = useRouter();
    const [grouped, setGrouped] = useState<Record<string, GroupedMetadataSet[]>>({});
    const [loading, setLoading] = useState(true);
    const [expanded, setExpanded] = useState<Record<string, boolean>>({});
    const [selected, setSelected] = useState<Set<string>>(new Set());
    const [deleting, setDeleting] = useState(false);
    const [error, setError] = useState<string | null>(null);

    useEffect(() => {
        loadData();
    }, []);

    const loadData = async () => {
        setLoading(true);
        try {
            const data = await getMetadataGrouped();
            setGrouped(data.grouped);
            // Expand all dialects by default
            const exp: Record<string, boolean> = {};
            Object.keys(data.grouped).forEach(d => exp[d] = true);
            setExpanded(exp);
        } catch (e: any) {
            setError(e.message || "Failed to load metadata");
        } finally {
            setLoading(false);
        }
    };

    const toggleExpand = (dialect: string) => {
        setExpanded(prev => ({ ...prev, [dialect]: !prev[dialect] }));
    };

    const toggleSelect = (id: string) => {
        setSelected(prev => {
            const next = new Set(prev);
            if (next.has(id)) next.delete(id);
            else next.add(id);
            return next;
        });
    };

    const selectAllDialect = (dialect: string) => {
        const ids = grouped[dialect]?.map(s => s.id) || [];
        setSelected(prev => {
            const next = new Set(prev);
            const allSelected = ids.every(id => next.has(id));
            if (allSelected) {
                ids.forEach(id => next.delete(id));
            } else {
                ids.forEach(id => next.add(id));
            }
            return next;
        });
    };

    const handleDeleteSelected = async () => {
        if (selected.size === 0) return;
        if (!confirm(`Delete ${selected.size} metadata set(s)?`)) return;

        setDeleting(true);
        try {
            for (const id of selected) {
                await deleteMetadata(id);
            }
            setSelected(new Set());
            await loadData();
        } catch (e: any) {
            setError(e.message || "Failed to delete");
        } finally {
            setDeleting(false);
        }
    };

    const handleDeleteDialect = async (dialect: string) => {
        const count = grouped[dialect]?.length || 0;
        if (!confirm(`Delete all ${count} ${dialectLabels[dialect] || dialect} metadata set(s)?`)) return;

        setDeleting(true);
        try {
            await deleteMetadataByDialect(dialect);
            await loadData();
        } catch (e: any) {
            setError(e.message || "Failed to delete");
        } finally {
            setDeleting(false);
        }
    };

    const totalSets = Object.values(grouped).flat().length;

    return (
        <div className="min-h-screen bg-gradient-to-br from-slate-900 via-slate-800 to-slate-900">
            {/* Header */}
            <header className="border-b border-slate-700/50 bg-slate-900/80 backdrop-blur-sm sticky top-0 z-10">
                <div className="max-w-5xl mx-auto px-6 py-4 flex items-center justify-between">
                    <div className="flex items-center gap-4">
                        <Database className="w-6 h-6 text-emerald-400" />
                        <h1 className="text-xl font-semibold text-white">Manage Metadata</h1>
                    </div>
                    <div className="flex items-center gap-3">
                        <Link
                            href="/chat"
                            className="flex items-center gap-2 px-4 py-2 text-sm text-slate-300 hover:text-white transition-colors"
                        >
                            <MessageSquare className="w-4 h-4" />
                            Back to Chat
                        </Link>
                        <Link
                            href="/connect"
                            className="flex items-center gap-2 px-4 py-2 text-sm bg-emerald-600 hover:bg-emerald-500 text-white rounded-lg transition-colors"
                        >
                            <Plus className="w-4 h-4" />
                            Connect Database
                        </Link>
                    </div>
                </div>
            </header>

            {/* Main Content */}
            <main className="max-w-5xl mx-auto px-6 py-8">
                {error && (
                    <div className="mb-6 p-4 bg-red-500/10 border border-red-500/30 rounded-lg flex items-center gap-3 text-red-400">
                        <AlertTriangle className="w-5 h-5" />
                        <span>{error}</span>
                        <button onClick={() => setError(null)} className="ml-auto hover:text-red-300">×</button>
                    </div>
                )}

                {loading ? (
                    <div className="flex items-center justify-center py-20">
                        <Loader2 className="w-8 h-8 animate-spin text-emerald-400" />
                    </div>
                ) : totalSets === 0 ? (
                    <div className="text-center py-20">
                        <Database className="w-16 h-16 text-slate-600 mx-auto mb-4" />
                        <h2 className="text-xl text-slate-400 mb-2">No Metadata Sets</h2>
                        <p className="text-slate-500 mb-6">Connect to a database and generate metadata to get started.</p>
                        <Link
                            href="/connect"
                            className="inline-flex items-center gap-2 px-6 py-3 bg-emerald-600 hover:bg-emerald-500 text-white rounded-lg transition-colors"
                        >
                            <Plus className="w-5 h-5" />
                            Connect Database
                        </Link>
                    </div>
                ) : (
                    <>
                        {/* Actions Bar */}
                        {selected.size > 0 && (
                            <div className="mb-6 p-4 bg-slate-800/50 border border-slate-700 rounded-lg flex items-center justify-between">
                                <span className="text-slate-300">
                                    {selected.size} item(s) selected
                                </span>
                                <button
                                    onClick={handleDeleteSelected}
                                    disabled={deleting}
                                    className="flex items-center gap-2 px-4 py-2 bg-red-600 hover:bg-red-500 text-white rounded-lg transition-colors disabled:opacity-50"
                                >
                                    {deleting ? <Loader2 className="w-4 h-4 animate-spin" /> : <Trash2 className="w-4 h-4" />}
                                    Delete Selected
                                </button>
                            </div>
                        )}

                        {/* Grouped Lists */}
                        <div className="space-y-6">
                            {Object.entries(grouped).map(([dialect, sets]) => (
                                <div key={dialect} className="bg-slate-800/30 border border-slate-700/50 rounded-xl overflow-hidden">
                                    {/* Dialect Header */}
                                    <div
                                        className="flex items-center justify-between p-4 cursor-pointer hover:bg-slate-700/30 transition-colors"
                                        onClick={() => toggleExpand(dialect)}
                                    >
                                        <div className="flex items-center gap-3">
                                            <span className={`px-3 py-1 text-sm font-medium rounded-full border ${dialectColors[dialect] || "bg-slate-500/10 text-slate-400 border-slate-500/30"}`}>
                                                {dialectLabels[dialect] || dialect}
                                            </span>
                                            <span className="text-slate-400 text-sm">{sets.length} database(s)</span>
                                        </div>
                                        <div className="flex items-center gap-3">
                                            <button
                                                onClick={(e) => { e.stopPropagation(); handleDeleteDialect(dialect); }}
                                                disabled={deleting}
                                                className="px-3 py-1 text-xs text-red-400 hover:text-red-300 hover:bg-red-500/10 rounded transition-colors"
                                            >
                                                Delete All
                                            </button>
                                            {expanded[dialect] ? <ChevronUp className="w-5 h-5 text-slate-400" /> : <ChevronDown className="w-5 h-5 text-slate-400" />}
                                        </div>
                                    </div>

                                    {/* Database List */}
                                    {expanded[dialect] && (
                                        <div className="border-t border-slate-700/50">
                                            {sets.map((set) => (
                                                <div
                                                    key={set.id}
                                                    className={`flex items-center justify-between p-4 hover:bg-slate-700/20 transition-colors ${selected.has(set.id) ? "bg-emerald-500/5" : ""
                                                        }`}
                                                >
                                                    <div className="flex items-center gap-4">
                                                        <input
                                                            type="checkbox"
                                                            checked={selected.has(set.id)}
                                                            onChange={() => toggleSelect(set.id)}
                                                            className="w-4 h-4 rounded border-slate-600 bg-slate-700 text-emerald-500 focus:ring-emerald-500 focus:ring-offset-slate-800"
                                                        />
                                                        <div>
                                                            <p className="text-white font-medium">{set.database_name}</p>
                                                            <p className="text-xs text-slate-400">
                                                                {set.table_count} tables • {set.approved ? "✓ Approved" : "Pending"}
                                                            </p>
                                                        </div>
                                                    </div>
                                                    <div className="flex items-center gap-3">
                                                        <span className="text-xs text-slate-500">
                                                            {new Date(set.created_at).toLocaleDateString()}
                                                        </span>
                                                        <button
                                                            onClick={() => { toggleSelect(set.id); }}
                                                            className="p-2 text-slate-400 hover:text-red-400 hover:bg-red-500/10 rounded transition-colors"
                                                        >
                                                            <Trash2 className="w-4 h-4" />
                                                        </button>
                                                    </div>
                                                </div>
                                            ))}
                                            {/* Select All */}
                                            <div className="p-3 border-t border-slate-700/30 flex justify-end">
                                                <button
                                                    onClick={() => selectAllDialect(dialect)}
                                                    className="text-xs text-slate-400 hover:text-white transition-colors"
                                                >
                                                    {grouped[dialect]?.every(s => selected.has(s.id)) ? "Deselect All" : "Select All"}
                                                </button>
                                            </div>
                                        </div>
                                    )}
                                </div>
                            ))}
                        </div>
                    </>
                )}
            </main>
        </div>
    );
}
