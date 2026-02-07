import Link from "next/link";
import { Database, FileUp, Settings } from "lucide-react";

export default function HomePage() {
  return (
    <div className="min-h-screen bg-background flex flex-col">
      {/* Header */}
      <header className="w-full border-b border-border bg-surface/60 backdrop-blur-sm">
        <div className="max-w-5xl mx-auto px-6 h-16 flex items-center justify-between">
          <div className="flex items-center gap-2.5">
            <div className="w-8 h-8 rounded-button bg-accent flex items-center justify-center">
              <span className="text-white font-bold text-sm">FQ</span>
            </div>
            <div className="flex flex-col">
              <span className="text-xl font-semibold text-text-primary leading-none tracking-tight">
                FileQL
              </span>
              <span className="text-[10px] font-medium text-text-muted leading-tight mt-0.5">
                File based Text-to-SQL
              </span>
            </div>
          </div>
          <Link
            href="/settings"
            className="p-2 rounded-button text-text-secondary hover:text-text-primary hover:bg-surface-hover"
            aria-label="Settings"
          >
            <Settings className="w-5 h-5" />
          </Link>
        </div>
      </header>

      {/* Main Content */}
      <main className="flex-1 flex flex-col items-center justify-center px-6 py-16">
        {/* Hero */}
        <div className="text-center mb-12 max-w-xl">
          <h1 className="text-4xl font-bold text-text-primary tracking-tight mb-3">
            Ask your database anything
          </h1>
          <p className="text-lg text-text-secondary leading-relaxed">
            Connect your database, Generate Rich Semantic File and Chat with
            your Data.
          </p>
        </div>

        {/* Path Cards */}
        <div className="grid grid-cols-1 md:grid-cols-2 gap-6 max-w-3xl w-full mb-16">
          {/* Path A: Connect Database */}
          <div className="bg-surface border border-border rounded-card shadow-soft p-8 flex flex-col items-start hover:shadow-medium transition-shadow">
            <div className="w-12 h-12 rounded-card bg-teal-light flex items-center justify-center mb-5">
              <Database className="w-6 h-6 text-teal" />
            </div>
            <h2 className="text-xl font-semibold text-text-primary mb-2">
              Connect Database
            </h2>
            <p className="text-text-secondary text-sm leading-relaxed mb-6 flex-1">
              Connect directly to your database and let FileQL introspect the
              schema automatically. Supports PostgreSQL, MySQL, SQL Server, and
              Snowflake.
            </p>
            <Link
              href="/connect"
              className="inline-flex items-center justify-center px-5 py-2.5 bg-teal text-white text-sm font-medium rounded-button hover:bg-teal-hover shadow-soft"
            >
              Get Started
            </Link>
          </div>

          {/* Path B: Upload Metadata */}
          <div className="bg-surface border border-border rounded-card shadow-soft p-8 flex flex-col items-start hover:shadow-medium transition-shadow">
            <div className="w-12 h-12 rounded-card bg-accent-light flex items-center justify-center mb-5">
              <FileUp className="w-6 h-6 text-accent" />
            </div>
            <h2 className="text-xl font-semibold text-text-primary mb-2">
              Upload Metadata
            </h2>
            <p className="text-text-secondary text-sm leading-relaxed mb-6 flex-1">
              Already have schema files? Upload YAML, JSON, Markdown, or TOON
              metadata files and start querying without a live database
              connection.
            </p>
            <Link
              href="/upload"
              className="inline-flex items-center justify-center px-5 py-2.5 bg-accent text-white text-sm font-medium rounded-button hover:bg-accent-hover shadow-soft"
            >
              Upload Files
            </Link>
          </div>
        </div>

        {/* Footer Info */}
        <div className="text-center space-y-2">
          <div className="flex items-center justify-center gap-3 flex-wrap">
            {["YAML", "JSON", "Markdown", "TOON"].map((format) => (
              <span
                key={format}
                className="px-3 py-1 rounded-full bg-surface border border-border text-xs font-medium text-text-secondary"
              >
                {format}
              </span>
            ))}
          </div>
          <p className="text-text-muted text-xs mt-3">
            Supported formats: YAML &middot; JSON &middot; Markdown &middot; TOON
          </p>
          <p className="text-text-muted text-xs">
            Powered by your own LLM
          </p>
        </div>
      </main>
    </div>
  );
}
