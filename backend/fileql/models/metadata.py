"""Canonical metadata models -- the core contract of FileQL.

Three-layer structure:
  Layer 1: Navigator (DatabaseMetadata) -- database-level overview
  Layer 2: Table Detail (TableDetail) -- per-table schema
  Layer 3: Value Profile (ValueProfile) -- per-column statistics
"""

from enum import Enum
from typing import Any, Optional

from pydantic import BaseModel, Field


# ─── Enums ────────────────────────────────────────────────────────────────────


class Dialect(str, Enum):
    POSTGRES = "postgres"
    MYSQL = "mysql"
    SQLSERVER = "sqlserver"
    SNOWFLAKE = "snowflake"


class SemanticType(str, Enum):
    """Auto-detected semantic types for columns."""

    EMAIL = "email"
    PHONE = "phone"
    URL = "url"
    UUID = "uuid"
    US_STATE = "us_state"
    COUNTRY_CODE = "country_code"
    CURRENCY_CODE = "currency_code"
    DATE_ISO = "date_iso"
    TIMESTAMP = "timestamp"
    BOOLEAN_FLAG = "boolean_flag"
    ENUM = "enum"
    FREETEXT = "freetext"
    NUMERIC_ID = "numeric_id"
    PERCENTAGE = "percentage"
    CURRENCY_AMOUNT = "currency_amount"
    UNKNOWN = "unknown"


class DistributionType(str, Enum):
    UNIFORM = "uniform"
    SKEWED = "skewed"
    CATEGORICAL = "categorical"
    CONTINUOUS = "continuous"
    UNKNOWN = "unknown"


# ─── Layer 3: Value Profile ──────────────────────────────────────────────────


class ValueProfile(BaseModel):
    """Column-level value statistics -- the key to accurate filter generation."""

    distinct_count: int | None = None
    null_percentage: float | None = None
    min_value: str | None = None
    max_value: str | None = None
    top_values: list[dict[str, Any]] = Field(
        default_factory=list,
        description="List of {value: str, frequency: int} dicts",
    )
    sample_values: list[str] = Field(default_factory=list)
    semantic_type: SemanticType = SemanticType.UNKNOWN
    pattern: str | None = Field(
        None, description="Regex pattern for column values, e.g. '[A-Z]{2}'"
    )
    distribution_type: DistributionType = DistributionType.UNKNOWN
    avg_length: float | None = None


# ─── Layer 2: Table Detail ───────────────────────────────────────────────────


class ForeignKey(BaseModel):
    """A foreign key relationship between columns."""

    from_column: str
    to_table: str
    to_column: str
    is_suggested: bool = Field(
        False, description="True if auto-discovered, not declared in DB"
    )


class JsonPathInfo(BaseModel):
    """Flattened JSON path from a semi-structured column."""

    path: str  # e.g. "address.city"
    leaf_type: str = "string"  # string, number, boolean, array, object
    sample_values: list[str] = Field(default_factory=list)
    distinct_count: int | None = None


class ColumnDetail(BaseModel):
    """Full column specification including optional value profile."""

    name: str
    data_type: str
    nullable: bool = True
    default_value: str | None = None
    description: str = ""
    is_primary_key: bool = False
    semantic_type: SemanticType = SemanticType.UNKNOWN
    value_profile: ValueProfile | None = None
    json_paths: list[JsonPathInfo] = Field(default_factory=list)


class IndexInfo(BaseModel):
    """Index metadata to help LLM generate performant queries."""

    name: str
    columns: list[str]
    is_unique: bool = False


class TableDetail(BaseModel):
    """Complete table specification -- Layer 2 of the canonical model."""

    name: str
    schema_name: str = "public"
    description: str = ""
    domain: str = ""
    columns: list[ColumnDetail] = Field(default_factory=list)
    primary_key: list[str] = Field(default_factory=list)
    foreign_keys: list[ForeignKey] = Field(default_factory=list)
    indexes: list[IndexInfo] = Field(default_factory=list)
    row_count: int | None = None
    common_query_patterns: list[str] = Field(
        default_factory=list,
        description="Example NL queries this table is useful for",
    )

    @property
    def column_names(self) -> list[str]:
        return [c.name for c in self.columns]


# ─── Layer 1: Navigator ─────────────────────────────────────────────────────


class TableSummary(BaseModel):
    """Lightweight table entry for the navigator."""

    name: str
    schema_name: str = "public"
    description: str = ""
    domain: str = ""
    column_count: int = 0


class GlossaryEntry(BaseModel):
    """Maps a business term to a specific column."""

    term: str
    table: str
    column: str
    description: str = ""


class CrossDomainJoin(BaseModel):
    """Hint for joining tables across domain partitions."""

    from_domain: str
    from_table: str
    from_column: str
    to_domain: str
    to_table: str
    to_column: str


class DatabaseMetadata(BaseModel):
    """Top-level metadata container -- Layer 1 navigator + embedded layers 2-3.

    This is the canonical internal model that all input formats parse into.
    """

    # Navigator (Layer 1)
    database_name: str = ""
    dialect: Dialect = Dialect.POSTGRES
    description: str = ""
    domains: list[str] = Field(default_factory=list)
    tables_summary: list[TableSummary] = Field(default_factory=list)
    glossary: list[GlossaryEntry] = Field(default_factory=list)
    cross_domain_joins: list[CrossDomainJoin] = Field(default_factory=list)

    # Full table details (Layer 2 + 3 embedded)
    tables: list[TableDetail] = Field(default_factory=list)

    # Metadata about the metadata
    format_source: str = ""  # Original format: yaml, json, md, toon
    generated_by: str = ""  # "profiler" or "manual"
    profiling_level: str = ""  # none, basic, full

    @property
    def table_count(self) -> int:
        return len(self.tables)

    @property
    def column_count(self) -> int:
        return sum(len(t.columns) for t in self.tables)

    @property
    def relationship_count(self) -> int:
        return sum(len(t.foreign_keys) for t in self.tables)

    def get_table(self, name: str) -> TableDetail | None:
        """Find a table by name (case-insensitive)."""
        name_lower = name.lower()
        for t in self.tables:
            if t.name.lower() == name_lower:
                return t
        return None

    def get_tables_in_domain(self, domain: str) -> list[TableDetail]:
        """Get all tables in a specific domain."""
        return [t for t in self.tables if t.domain == domain]
