"use client";

import { useState, useCallback } from "react";
import Link from "next/link";
import { useDropzone } from "react-dropzone";
import { Upload, FileText, ArrowLeft, Check, AlertTriangle, X } from "lucide-react";
import { uploadMetadata, type UploadResponse, ApiError } from "@/lib/api";

interface FileEntry {
  file: File;
  format: string;
}

function detectFormat(fileName: string): string {
  const ext = fileName.split(".").pop()?.toLowerCase() ?? "";
  const formatMap: Record<string, string> = {
    yaml: "YAML",
    yml: "YAML",
    json: "JSON",
    md: "Markdown",
    toon: "TOON",
    zip: "ZIP Archive",
  };
  return formatMap[ext] || "Unknown";
}

function formatFileSize(bytes: number): string {
  if (bytes === 0) return "0 B";
  const units = ["B", "KB", "MB", "GB"];
  const i = Math.floor(Math.log(bytes) / Math.log(1024));
  const size = bytes / Math.pow(1024, i);
  return `${size.toFixed(i === 0 ? 0 : 1)} ${units[i]}`;
}

const ACCEPTED_EXTENSIONS: Record<string, string[]> = {
  "application/x-yaml": [".yaml", ".yml"],
  "application/json": [".json"],
  "text/markdown": [".md"],
  "application/octet-stream": [".toon"],
  "application/zip": [".zip"],
};

type UploadStage = "idle" | "uploading" | "success" | "error";

export default function UploadPage() {
  const [files, setFiles] = useState<FileEntry[]>([]);
  const [stage, setStage] = useState<UploadStage>("idle");
  const [progress, setProgress] = useState(0);
  const [result, setResult] = useState<UploadResponse | null>(null);
  const [error, setError] = useState<string>("");

  const onDrop = useCallback(
    (acceptedFiles: File[]) => {
      const newEntries: FileEntry[] = acceptedFiles.map((file) => ({
        file,
        format: detectFormat(file.name),
      }));
      setFiles((prev) => {
        const existingNames = new Set(prev.map((e) => e.file.name));
        const unique = newEntries.filter((e) => !existingNames.has(e.file.name));
        return [...prev, ...unique];
      });
      setStage("idle");
      setError("");
      setResult(null);
    },
    []
  );

  const removeFile = (fileName: string) => {
    setFiles((prev) => prev.filter((e) => e.file.name !== fileName));
  };

  const { getRootProps, getInputProps, isDragActive } = useDropzone({
    onDrop,
    accept: ACCEPTED_EXTENSIONS,
    multiple: true,
  });

  const handleUpload = async () => {
    if (files.length === 0) return;

    setStage("uploading");
    setError("");
    setResult(null);
    setProgress(0);

    // Simulate progress increments while the API call is in-flight
    const progressInterval = setInterval(() => {
      setProgress((prev) => {
        if (prev >= 90) {
          clearInterval(progressInterval);
          return 90;
        }
        return prev + Math.random() * 15;
      });
    }, 300);

    try {
      const rawFiles = files.map((e) => e.file);
      const response = await uploadMetadata(rawFiles);
      clearInterval(progressInterval);
      setProgress(100);
      setResult(response);
      setStage("success");
    } catch (err) {
      clearInterval(progressInterval);
      setProgress(0);
      if (err instanceof ApiError) {
        setError(err.detail);
      } else if (err instanceof Error) {
        setError(err.message);
      } else {
        setError("An unexpected error occurred during upload.");
      }
      setStage("error");
    }
  };

  return (
    <div className="min-h-screen bg-background flex flex-col">
      {/* Header */}
      <header className="w-full border-b border-border bg-surface/60 backdrop-blur-sm">
        <div className="max-w-3xl mx-auto px-6 h-16 flex items-center justify-between">
          <div className="flex items-center gap-3">
            <Link
              href="/"
              className="p-2 -ml-2 rounded-button text-text-secondary hover:text-text-primary hover:bg-surface-hover"
              aria-label="Back to home"
            >
              <ArrowLeft className="w-5 h-5" />
            </Link>
            <h1 className="text-lg font-semibold text-text-primary">
              Upload Metadata
            </h1>
          </div>
          <Link
            href="/"
            className="flex items-center gap-2 text-text-secondary hover:text-text-primary text-sm"
          >
            <div className="w-6 h-6 rounded-[4px] bg-accent flex items-center justify-center">
              <span className="text-white font-bold text-[10px]">FQ</span>
            </div>
            <span className="font-medium">FileQL</span>
          </Link>
        </div>
      </header>

      {/* Main Content */}
      <main className="flex-1 max-w-3xl mx-auto w-full px-6 py-10">
        {/* Drop Zone */}
        <div
          {...getRootProps()}
          className={`
            border-2 border-dashed rounded-card p-10 text-center cursor-pointer
            transition-colors duration-200
            ${
              isDragActive
                ? "border-accent bg-accent-light"
                : "border-border bg-surface hover:border-text-muted hover:bg-surface-hover"
            }
          `}
        >
          <input {...getInputProps()} />
          <div className="flex flex-col items-center gap-3">
            <div
              className={`w-14 h-14 rounded-full flex items-center justify-center ${
                isDragActive ? "bg-accent/10" : "bg-background"
              }`}
            >
              <Upload
                className={`w-7 h-7 ${
                  isDragActive ? "text-accent" : "text-text-muted"
                }`}
              />
            </div>
            {isDragActive ? (
              <p className="text-accent font-medium">Drop your files here</p>
            ) : (
              <>
                <p className="text-text-primary font-medium">
                  Drag & drop metadata files here
                </p>
                <p className="text-text-muted text-sm">
                  or click to browse your computer
                </p>
              </>
            )}
            <div className="flex items-center gap-2 mt-1 flex-wrap justify-center">
              {[".yaml", ".yml", ".json", ".md", ".toon", ".zip"].map((ext) => (
                <span
                  key={ext}
                  className="px-2 py-0.5 rounded-full bg-background border border-border text-[11px] font-mono text-text-secondary"
                >
                  {ext}
                </span>
              ))}
            </div>
          </div>
        </div>

        {/* File List */}
        {files.length > 0 && (
          <div className="mt-6 border border-border rounded-card bg-surface overflow-hidden">
            <div className="px-5 py-3 border-b border-border flex items-center justify-between">
              <span className="text-sm font-medium text-text-primary">
                {files.length} file{files.length !== 1 ? "s" : ""} selected
              </span>
              <button
                onClick={() => {
                  setFiles([]);
                  setStage("idle");
                  setError("");
                  setResult(null);
                }}
                className="text-xs text-text-muted hover:text-text-primary"
              >
                Clear all
              </button>
            </div>
            <ul className="divide-y divide-border">
              {files.map((entry) => (
                <li
                  key={entry.file.name}
                  className="px-5 py-3 flex items-center gap-3 hover:bg-surface-hover"
                >
                  <FileText className="w-4 h-4 text-text-muted flex-shrink-0" />
                  <div className="flex-1 min-w-0">
                    <p className="text-sm text-text-primary truncate font-medium">
                      {entry.file.name}
                    </p>
                    <p className="text-xs text-text-muted">
                      {formatFileSize(entry.file.size)} &middot; {entry.format}
                    </p>
                  </div>
                  <button
                    onClick={(e) => {
                      e.stopPropagation();
                      removeFile(entry.file.name);
                    }}
                    className="p-1 rounded-button text-text-muted hover:text-error hover:bg-red-50"
                    aria-label={`Remove ${entry.file.name}`}
                    disabled={stage === "uploading"}
                  >
                    <X className="w-4 h-4" />
                  </button>
                </li>
              ))}
            </ul>
          </div>
        )}

        {/* Upload Progress */}
        {stage === "uploading" && (
          <div className="mt-6 border border-border rounded-card bg-surface p-5">
            <div className="flex items-center justify-between mb-2">
              <span className="text-sm font-medium text-text-primary">
                Uploading & parsing...
              </span>
              <span className="text-sm font-mono text-text-secondary">
                {Math.round(progress)}%
              </span>
            </div>
            <div className="w-full h-2 bg-background rounded-full overflow-hidden">
              <div
                className="h-full bg-accent rounded-full transition-all duration-300 ease-out"
                style={{ width: `${progress}%` }}
              />
            </div>
          </div>
        )}

        {/* Error Display */}
        {stage === "error" && error && (
          <div className="mt-6 border border-error/30 rounded-card bg-red-50 p-5">
            <div className="flex items-start gap-3">
              <AlertTriangle className="w-5 h-5 text-error flex-shrink-0 mt-0.5" />
              <div className="flex-1">
                <p className="text-sm font-medium text-error">Upload failed</p>
                <p className="text-sm text-text-secondary mt-1">{error}</p>
              </div>
              <button
                onClick={() => {
                  setStage("idle");
                  setError("");
                }}
                className="p-1 rounded-button text-text-muted hover:text-text-primary"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
          </div>
        )}

        {/* Success / Validation Results */}
        {stage === "success" && result && (
          <div className="mt-6 border border-success/30 rounded-card bg-green-50 p-5 space-y-4">
            <div className="flex items-start gap-3">
              <Check className="w-5 h-5 text-success flex-shrink-0 mt-0.5" />
              <div>
                <p className="text-sm font-medium text-success">
                  Metadata parsed successfully
                </p>
                <p className="text-sm text-text-secondary mt-0.5">
                  {result.database_name} &middot; {result.dialect} &middot;{" "}
                  {result.format_source}
                </p>
              </div>
            </div>

            {/* Stats Grid */}
            <div className="grid grid-cols-3 gap-3">
              <div className="bg-white rounded-button border border-border p-3 text-center">
                <p className="text-2xl font-semibold text-text-primary">
                  {result.table_count}
                </p>
                <p className="text-xs text-text-muted mt-0.5">Tables</p>
              </div>
              <div className="bg-white rounded-button border border-border p-3 text-center">
                <p className="text-2xl font-semibold text-text-primary">
                  {result.column_count}
                </p>
                <p className="text-xs text-text-muted mt-0.5">Columns</p>
              </div>
              <div className="bg-white rounded-button border border-border p-3 text-center">
                <p className="text-2xl font-semibold text-text-primary">
                  {result.relationship_count}
                </p>
                <p className="text-xs text-text-muted mt-0.5">Relationships</p>
              </div>
            </div>

            {/* Warnings */}
            {result.warnings.length > 0 && (
              <div className="bg-warning/5 border border-warning/20 rounded-button p-3">
                <div className="flex items-center gap-2 mb-1.5">
                  <AlertTriangle className="w-4 h-4 text-warning" />
                  <span className="text-xs font-medium text-warning">
                    {result.warnings.length} warning
                    {result.warnings.length !== 1 ? "s" : ""}
                  </span>
                </div>
                <ul className="space-y-1">
                  {result.warnings.map((warning, idx) => (
                    <li
                      key={idx}
                      className="text-xs text-text-secondary pl-6"
                    >
                      {warning}
                    </li>
                  ))}
                </ul>
              </div>
            )}

            {/* Proceed Button */}
            <Link
              href={`/review?id=${result.metadata_id}`}
              className="inline-flex items-center justify-center w-full px-5 py-3 bg-accent text-white text-sm font-medium rounded-button hover:bg-accent-hover shadow-soft gap-2"
            >
              <Check className="w-4 h-4" />
              Proceed to Review
            </Link>
          </div>
        )}

        {/* Upload Button (shown when files are selected and not yet uploaded/uploading) */}
        {files.length > 0 && (stage === "idle" || stage === "error") && (
          <div className="mt-6">
            <button
              onClick={handleUpload}
              className="inline-flex items-center justify-center w-full px-5 py-3 bg-accent text-white text-sm font-medium rounded-button hover:bg-accent-hover shadow-soft gap-2"
            >
              <Upload className="w-4 h-4" />
              Upload & Parse
            </button>
          </div>
        )}

        {/* Help Text */}
        {files.length === 0 && stage === "idle" && (
          <div className="mt-8 text-center">
            <p className="text-sm text-text-muted">
              Upload your database schema metadata to get started. Supported
              formats include YAML, JSON, Markdown, and TOON.
            </p>
            <p className="text-xs text-text-muted mt-2">
              You can also upload a ZIP archive containing multiple metadata
              files.
            </p>
          </div>
        )}
      </main>
    </div>
  );
}
