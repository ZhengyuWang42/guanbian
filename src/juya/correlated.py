"""Explicit two-report case, conservative reported status, no network or inferred merge."""

import argparse
import json
from pathlib import Path
from typing import Any

from juya.archive import now, read_db, sha256
from juya.evolution import identity, import_events, validate_evidence
from juya.parsing import encode
from juya.paths import data_root
from juya.review import RULE_VERSION

NEWS = ("ad7866c3b30c5081a2e8dccd39be6312", "f357132ad12e576fb6bd2e1f338d27b4")
KEY = "m1b-deepseek-pro-offer-report"
REASON = (
    "Editorial comparison: same V4-Pro temporary 2.5-discount offer ending May5 23:59; "
    "April27 permanent cache-price reduction is a separate action and is excluded."
)


def build(root: Path, observed: str) -> dict[str, Any]:
    c = read_db(root)
    seed: dict[str, Any] = {
        "format": "juya-events-v1",
        "entities": [],
        "documents": [],
        "candidates": [],
        "evidence": [],
        "events": [],
        "assessments": [],
        "reviews": [],
    }
    actor = "Codex/source-content-review (not user approval)"
    try:
        if c.execute("PRAGMA user_version").fetchone()[0] != 5:
            raise ValueError("Existing schema v5 required; no automatic migration")
        for rev, nid in enumerate(NEWS, 1):
            rows = c.execute("SELECT * FROM news_revisions WHERE item_id=?", (nid,)).fetchall()
            if len(rows) != 1:
                raise ValueError("News revision ambiguous or absent")
            row = rows[0]
            n = json.loads(row["data_json"])
            text = n["span"]["raw"]
            if not all(word in text for word in ("V4-Pro", "2.5", "5 月 5 日", "23:59")):
                raise ValueError("Explicit offer object, discount or deadline missing; manual re-review")
            if rev == 2 and not all(word in text for word in ("缓存", "十分之一", "叠加")):
                raise ValueError("Separate cache-price action must remain identifiable")
            urls = {link["url"] for link in n["links"] if link["role"] != "asset"}
            url = "https://api-docs.deepseek.com/zh-cn/quick_start/pricing" + ("/" if rev == 1 else "")
            if url not in urls or n["issue_date"] != ("2026-04-26" if rev == 1 else "2026-04-27"):
                raise ValueError("Original source/date mismatch")
            cid = identity("candidate", f"{nid}:{row['result_id']}:deepseek:{RULE_VERSION}")
            seed["candidates"].append(
                {
                    "news_id": nid,
                    "parse_id": row["result_id"],
                    "organization_key": "deepseek",
                    "rule_version": RULE_VERSION,
                }
            )
            ev = {
                "id": identity("evidence", "discount:" + nid),
                "news_id": nid,
                "parse_id": row["result_id"],
                "start_byte": n["span"]["start_byte"],
                "end_byte": n["span"]["end_byte"],
                "excerpt_hash": n["span"]["sha256"],
                "source_url": url,
                "qualification": "juya_report",
                "reviewer": actor,
                "reason": REASON,
                "supports": KEY,
            }
            validate_evidence(root, c, ev)
            seed["evidence"].append(ev)
            a = {
                "key": KEY,
                "subject": "deepseek-v4-pro",
                "predicate": "api_changed",
                "value": "Reported V4-Pro temporary API billing promotion: 2.5-discount until May5 23:59",
                "scope": "Historical report only; excludes separate cache-price change; not current pricing",
                "status": "reported",
                "valid_from": {"precision": "unknown", "basis": "No official historical price version"},
                "known_from": {
                    "precision": "upper_bound",
                    "value": observed,
                    "basis": "Two local Juya reports observed, not first public timestamp",
                },
                "reason": REASON,
                "evidence_ids": [e["id"] for e in seed["evidence"]],
            }
            event = {
                "key": KEY,
                "revision": rev,
                "type": "api_changed",
                "title": "DeepSeek V4-Pro 临时 API 优惠报道",
                "identity_basis": REASON,
                "reviewer": actor,
                "reason": REASON,
                "subjects": [
                    {"entity": "deepseek-v4-pro", "role": "subject"},
                    {"entity": "deepseek", "role": "publisher"},
                ],
                "assertions": [a],
            }
            seed["events"].append(event)
            aid = f"discount-source-{rev}"
            seed["assessments"].append(
                {
                    "id": aid,
                    "candidate_id": cid,
                    "original_url": url,
                    "final_url": url,
                    "publisher": "DeepSeek cited by Juya, not independently verified",
                    "observed_at": observed,
                    "http_status": None,
                    "document_id": None,
                    "outcome": "not_fetched_historical",
                    "limitations": "No HTTP request; current pricing is not historical proof",
                    "juya_issue_date": n["issue_date"],
                    "declared_publication_date": None,
                    "historical_version": None,
                    "independent_timestamp": None,
                }
            )
            seed["reviews"].append(
                {
                    "id": f"discount-review-{rev}",
                    "candidate_id": cid,
                    "previous_id": None,
                    "decision": "accepted",
                    "actor_kind": "agent_review",
                    "actor": actor,
                    "policy_version": "scoped-official-v1",
                    "reason": REASON,
                    "event_key": KEY,
                    "event_payload_hash": sha256(encode(event).encode()),
                    "assessment_ids": [aid],
                    "risk": "low",
                    "identity_comparison": REASON,
                    "acceptance_scope": "Accepted as reported record only; not verified",
                }
            )
        return seed
    finally:
        c.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Read-only preview; freeze then atomic explicit execution")
    parser.add_argument("--data-dir", type=Path)
    parser.add_argument("--seed", type=Path, default=Path("seeds/m1-b-correlated.json"))
    parser.add_argument("--prepare", action="store_true", help="Save validated seed only, no database writes")
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    args.data_dir = data_root(args.data_dir)
    if args.prepare and args.execute:
        raise ValueError("Prepare and execute are separate steps")
    if args.seed.exists():
        seed = json.loads(args.seed.read_text(encoding="utf-8"))
        observed = seed["events"][0]["assertions"][0]["known_from"]["value"]
        if encode(seed) != encode(build(args.data_dir, observed)):
            raise ValueError("Frozen seed/input mismatch; do not overwrite")
    else:
        if args.execute:
            raise ValueError("Prepare and review a frozen seed before execution")
        seed = build(args.data_dir, now())
    if args.prepare and not args.seed.exists():
        with args.seed.open("x", encoding="utf-8") as f:
            json.dump(seed, f, ensure_ascii=False, indent=2)
    result = (
        import_events(args.data_dir, seed, execute=True)
        if args.execute
        else {
            "execute": False,
            "events": 1,
            "revisions": 2,
            "evidence": 2,
            "status": "reported",
            "input_validated": True,
            "seed_saved": args.seed.exists(),
        }
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
