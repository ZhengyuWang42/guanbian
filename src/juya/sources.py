"""Small, explicit source registry. No discovery or historical backfill yet."""

from dataclasses import dataclass
from datetime import date

LEGACY_COMMIT = "a91cbef50bd05e1c9032ca2c2bd76010eeaae008"


@dataclass(frozen=True)
class Source:
    id: str
    name: str
    kind: str
    homepage: str
    quality: str
    verification: str
    license: str
    license_url: str


SOURCES = {
    "official": Source(
        "official",
        "橘鸦 Juya 官网",
        "official",
        "https://daily.juya.uk/",
        "ORIGINAL",
        "official_origin_not_claim_verification",
        "No blanket redistribution permission; local archive only",
        "https://daily.juya.uk/robots.txt",
    ),
    "legacy-github": Source(
        "legacy-github",
        "Baldman-JYH / juya-ai-daily",
        "historical_fork",
        "https://github.com/Baldman-JYH/juya-ai-daily",
        "UNVERIFIED",
        "fork_provenance_known_fulltext_equivalence_unverified",
        "Content CC BY-NC 4.0; third-party material excluded; code MIT",
        "https://github.com/Baldman-JYH/juya-ai-daily/blob/" + LEGACY_COMMIT + "/LICENSE-CONTENT",
    ),
}


@dataclass(frozen=True)
class Target:
    source: Source
    issue_date: str
    url: str
    upstream_commit: str | None = None
    expected_blob: str | None = None


def resolve(source_id: str, issue_date: str) -> Target:
    if date.fromisoformat(issue_date).isoformat() != issue_date:
        raise ValueError("Date must be YYYY-MM-DD")
    source = SOURCES[source_id]
    # Explicit sample-only boundary: no guessing numbered BACKUP paths.
    expected = "2026-06-18" if source_id == "official" else "2026-02-18"
    if issue_date != expected:
        raise ValueError(f"M0-A supports only {source_id} {expected}; no full backfill")
    if source_id == "official":
        return Target(source, issue_date, f"https://daily.juya.uk/markdown/{issue_date}.md")
    return Target(
        source,
        issue_date,
        "https://raw.githubusercontent.com/Baldman-JYH/juya-ai-daily/"
        + LEGACY_COMMIT
        + "/BACKUP/1_2026-02-18.md",
        LEGACY_COMMIT,
    )
