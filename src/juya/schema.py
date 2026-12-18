"""M0-A schema v1. Later schema changes must use explicit migrations."""

from sqlalchemy import (
    Column,
    ForeignKey,
    Integer,
    MetaData,
    String,
    Table,
    UniqueConstraint,
)

SCHEMA_VERSION = 1
READABLE_VERSIONS = (1, 2, 3, 4, 5, 6)
metadata = MetaData()
sources = Table(
    "sources",
    metadata,
    Column("id", String, primary_key=True),
    *[
        Column(name, String, nullable=False)
        for name in ("name", "kind", "homepage", "quality", "verification", "license", "license_url")
    ],
)
issues = Table(
    "issues",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("series", String, nullable=False),
    Column("issue_date", String, nullable=False),
    UniqueConstraint("series", "issue_date"),
)
artifacts = Table(
    "artifacts",
    metadata,
    Column("sha256", String, primary_key=True),
    Column("size", Integer, nullable=False),
    Column("created_at", String, nullable=False),
)
versions = Table(
    "versions",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("source_id", ForeignKey("sources.id"), nullable=False),
    Column("issue_id", ForeignKey("issues.id"), nullable=False),
    Column("sha256", ForeignKey("artifacts.sha256"), nullable=False),
    Column("url", String, nullable=False),
    Column("upstream_commit", String),
    Column("git_blob_sha1", String),
    Column("quality", String, nullable=False),
    Column("verification", String, nullable=False),
    Column("recorded_at", String, nullable=False),
    # No fabricated public/effective timestamps. Issue date is a publication label only.
    UniqueConstraint("source_id", "issue_id", "sha256", "url"),
)
fetches = Table(
    "fetches",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("run_id", String, nullable=False),
    Column("attempt", Integer, nullable=False),
    Column("source_id", ForeignKey("sources.id"), nullable=False),
    Column("issue_date", String, nullable=False),
    Column("url", String, nullable=False),
    Column("started_at", String, nullable=False),
    Column("finished_at", String),
    Column("status", String, nullable=False),
    Column("http_status", Integer),
    Column("error", String),
    Column("sha256", ForeignKey("artifacts.sha256")),
    Column("version_id", ForeignKey("versions.id")),
    Column("etag", String),
    Column("last_modified", String),
    UniqueConstraint("run_id", "attempt"),
)
