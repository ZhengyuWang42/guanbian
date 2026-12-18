"""Single-user, read-only local API. Explicit serializers exclude archived full text."""

import argparse
import json
import logging
import sqlite3
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import date, datetime
from pathlib import Path
from time import perf_counter
from typing import Annotated, Any, Literal

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator, model_validator
from starlette.middleware.trustedhost import TrustedHostMiddleware

from juya.atlas_delivery import AtlasDelivery
from juya.evolution import EVENT_TYPES
from juya.mvp import decisions_at, resolve_identity, validate_decision
from juya.paths import data_root, require_archive
from juya.publication import Publication, load_publication
from juya.query import Context, catalog_event, connection, dataset_revision, evidence_view, project
from juya.relations import relations_at
from juya.source_index import CurrentSourceIndex, SourceFilters, source_detail, source_page
from juya.temporal import SHANGHAI


class Filters(BaseModel):
    limit: int = Field(default=25, ge=1, le=100)
    offset: int = Field(default=0, ge=0)
    entity_id: str | None = None
    status: (
        Literal[
            "candidate",
            "pending",
            "needs_evidence",
            "reviewed",
            "accepted",
            "rejected",
            "reported",
            "verified",
            "disputed",
            "retracted",
        ]
        | None
    ) = None
    kind: Literal["Organization", "ModelFamily", "Model", "Product", "ModelServing"] | None = None
    event_type: str | None = None
    q: str = Field(default="", max_length=200)
    start_date: str | None = None
    end_date: str | None = None
    source_id: Literal["official", "legacy-github"] | None = None
    qualification: Literal["official_statement", "juya_report", "rumor"] | None = None

    @field_validator("event_type")
    @classmethod
    def supported_event_type(cls, value: str | None) -> str | None:
        if value is not None and value not in EVENT_TYPES:
            raise ValueError("Unknown event type")
        return value

    @field_validator("start_date", "end_date")
    @classmethod
    def calendar_date(cls, value: str | None) -> str | None:
        if value is not None and (len(value) != 10 or date.fromisoformat(value).isoformat() != value):
            raise ValueError("Expected YYYY-MM-DD")
        return value

    @model_validator(mode="after")
    def date_order(self) -> "Filters":
        if self.start_date and self.end_date and self.start_date > self.end_date:
            raise ValueError("Date range reversed")
        return self


def time_context(
    valid_at: str | None = None,
    knowledge_mode: Literal["as_known", "retrospective"] = "as_known",
    recorded_at: str | None = None,
) -> Context:
    try:
        return Context(valid_at or datetime.now(SHANGHAI).date().isoformat(), knowledge_mode, recorded_at)
    except (ValueError, OverflowError) as exc:
        raise HTTPException(422, "Invalid date or timestamp; timestamps require timezone") from exc


def create_app(
    root: Path = Path("data"),
    frontend: Path | None = None,
    *,
    publication: Publication | None = None,
    reference_atlas: dict[str, Any] | None = None,
    on_demand: bool = False,
) -> FastAPI:
    atlas = publication.atlas if publication else reference_atlas
    delivery = AtlasDelivery(atlas) if on_demand and atlas is not None else None
    index = CurrentSourceIndex(root, atlas)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        try:
            if delivery and not publication:
                try:
                    index.read()
                except (OSError, sqlite3.Error, ValueError):
                    logging.getLogger(__name__).warning(
                        "Source index unavailable; Atlas reading remains available"
                    )
            yield
        finally:
            index.close()

    app = FastAPI(
        title="Juya Evolution Atlas", version="1", docs_url="/api/docs", redoc_url=None, lifespan=lifespan
    )
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "testserver"])

    @app.exception_handler(sqlite3.Error)
    @app.exception_handler(ValueError)
    @app.exception_handler(OSError)
    async def data_error(request: Request, exc: Exception) -> JSONResponse:
        return JSONResponse(
            status_code=503, content={"detail": "Data unavailable or integrity validation failed"}
        )

    @app.exception_handler(LookupError)
    async def missing(request: Request, exc: Exception) -> JSONResponse:
        return JSONResponse(status_code=404, content={"detail": "Resource not found"})

    def require_entity(c: sqlite3.Connection, eid: str) -> None:
        if not c.execute("SELECT 1 FROM entities WHERE id=?", (eid,)).fetchone():
            raise LookupError("Entity not found")

    def page(
        rows: list[dict[str, Any]],
        f: Filters,
        ctx: Context,
        version: str,
        view: str = "historical_projection",
    ) -> dict[str, Any]:
        return {
            "items": rows[f.offset : f.offset + f.limit],
            "total": len(rows),
            "limit": f.limit,
            "offset": f.offset,
            "view": view,
            "query_time_context": ctx.metadata(),
            "dataset_revision": version,
        }

    @app.get("/api/v1/meta")
    @app.get("/api/v1/coverage")
    def meta(ctx: Annotated[Context, Depends(time_context)]) -> dict[str, Any]:
        c = connection(root)
        try:
            counts = {
                t: c.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
                for t in (
                    "issues",
                    "artifacts",
                    "news_items",
                    "entities",
                    "evolution_events",
                    "event_revisions",
                    "assertions",
                    "assertion_revisions",
                    "evidence",
                    "evidence_documents",
                    "event_candidates",
                    "review_decisions",
                    "entity_relations",
                )
            }
            statuses: dict[str, int] = {"verified": 0, "reported": 0, "retracted": 0}
            for r in c.execute(
                "SELECT ar.status FROM assertion_revisions ar "
                "JOIN event_revisions er ON er.id=ar.revision_id "
                "WHERE NOT EXISTS(SELECT 1 FROM assertion_revisions n JOIN event_revisions nr "
                "ON nr.id=n.revision_id WHERE n.assertion_id=ar.assertion_id AND nr.revision>er.revision)"
            ):
                statuses[r[0]] = statuses.get(r[0], 0) + 1
            gaps = [
                r[0]
                for r in c.execute(
                    "WITH RECURSIVE dates(d) AS (SELECT min(issue_date) FROM issues UNION ALL "
                    "SELECT date(d,'+1 day') FROM dates WHERE d<(SELECT max(issue_date) FROM issues)) "
                    "SELECT d FROM dates WHERE d NOT IN (SELECT issue_date FROM catalog_entries) ORDER BY d"
                )
            ]
            return {
                "schema_version": c.execute("PRAGMA user_version").fetchone()[0],
                "counts": counts,
                "coverage_layers": {
                    "discovered_dates": c.execute(
                        "SELECT count(DISTINCT issue_date) FROM catalog_entries"
                    ).fetchone()[0],
                    "archived_issues": counts["issues"],
                    "parsed_issues": c.execute(
                        "SELECT count(DISTINCT issue_id) FROM parsed_issues"
                    ).fetchone()[0],
                    "parse_revision_statuses": dict(
                        c.execute("SELECT status,count(*) FROM parsed_issues GROUP BY status")
                    ),
                    "fetch_observation_statuses": dict(
                        c.execute("SELECT status,count(*) FROM fetches GROUP BY status")
                    ),
                    "meaning": "Archive/parse inventory; neither is fact verification",
                },
                "current_assertion_statuses": statuses,
                "last_successful_sync": c.execute(
                    "SELECT max(finished_at) FROM fetches WHERE status IN ('stored','unchanged')"
                ).fetchone()[0],
                "last_review": c.execute("SELECT max(recorded_at) FROM review_decisions").fetchone()[0],
                "catalog_gaps": gaps,
                "view": "current_inventory_not_historical",
                "dataset_revision": dataset_revision(c),
                "query_time_context": ctx.metadata(),
                "limitations": [
                    "目录空档不证明停刊",
                    "新闻不是确认事实",
                    "历史公开时间证据不足",
                    "只读本地研究系统；不公开第三方全文",
                ],
            }
        finally:
            c.close()

    @app.get("/api/v1/events")
    @app.get("/api/v1/search")
    def events(
        f: Annotated[Filters, Query()], ctx: Annotated[Context, Depends(time_context)]
    ) -> dict[str, Any]:
        c = connection(root)
        try:
            if f.entity_id:
                require_entity(c, f.entity_id)
            rows = project(root, c, ctx)
            if f.kind:
                typed = {r[0] for r in c.execute("SELECT id FROM entities WHERE kind=?", (f.kind,))}
                rows = [e for e in rows if typed.intersection(e["entity_ids"])]
            if f.start_date or f.end_date:
                rows = [
                    e
                    for e in rows
                    if any(
                        (not f.start_date or a["valid_from"].get("value", "")[:10] >= f.start_date)
                        and (not f.end_date or a["valid_from"].get("value", "")[:10] <= f.end_date)
                        for a in e["assertions"]
                    )
                ]
            if f.source_id or f.qualification:
                eligible_evidence = set()
                for r in c.execute(
                    "SELECT e.id,e.data_json,v.source_id FROM evidence e JOIN versions v ON v.id=e.version_id"
                ):
                    if (not f.source_id or r["source_id"] == f.source_id) and (
                        not f.qualification or json.loads(r["data_json"])["qualification"] == f.qualification
                    ):
                        eligible_evidence.add(r["id"])
                rows = [
                    e
                    for e in rows
                    if any(eligible_evidence.intersection(a["evidence_ids"]) for a in e["assertions"])
                ]
            rows = [
                e
                for e in rows
                if (not f.entity_id or f.entity_id in e["entity_ids"])
                and (not f.status or f.status in e["statuses"])
                and (not f.event_type or f.event_type == e["type"])
                and (
                    not f.q
                    or f.q.casefold()
                    in json.dumps(
                        {"title": e["title"], "assertions": e["assertions"]}, ensure_ascii=False
                    ).casefold()
                )
            ]
            return page(rows, f, ctx, dataset_revision(c))
        finally:
            c.close()

    @app.get("/api/v1/state")
    def state(entity_id: str, ctx: Annotated[Context, Depends(time_context)]) -> dict[str, Any]:
        result = events(Filters(entity_id=entity_id, status="verified", limit=100), ctx)
        for e in result["items"]:
            e["assertions"] = [
                a for a in e["assertions"] if a["status"] == "verified" and a["subject_id"] == entity_id
            ]
            e["statuses"] = ["verified"]
        result["items"] = [e for e in result["items"] if e["assertions"]]
        result["total"] = len(result["items"])
        return result

    @app.get("/api/v1/event-catalog")
    def event_catalog(
        f: Annotated[Filters, Query()], ctx: Annotated[Context, Depends(time_context)]
    ) -> dict[str, Any]:
        c = connection(root)
        try:
            if f.entity_id:
                require_entity(c, f.entity_id)
            rows = []
            for r in c.execute(
                "SELECT e.* FROM event_revisions e WHERE NOT EXISTS "
                "(SELECT 1 FROM event_revisions n WHERE n.event_id=e.event_id AND n.revision>e.revision) "
                "ORDER BY e.event_id"
            ):
                d = catalog_event(c, r)
                if (
                    (not f.entity_id or f.entity_id in d["entity_ids"])
                    and (not f.status or f.status in d["statuses"])
                    and (not f.event_type or f.event_type == d["type"])
                    and (not f.q or f.q.casefold() in d["title"].casefold())
                ):
                    rows.append(d)
            return page(rows, f, ctx, dataset_revision(c), "current_event_catalog_not_historical")
        finally:
            c.close()

    @app.get("/api/v1/events/{event_id}")
    def event(event_id: str, ctx: Annotated[Context, Depends(time_context)]) -> dict[str, Any]:
        c = connection(root)
        try:
            if not c.execute("SELECT 1 FROM evolution_events WHERE id=?", (event_id,)).fetchone():
                raise LookupError("Missing event")
            projected = [e for e in project(root, c, ctx) if e["id"] == event_id]
            history = []
            evidence_ids: set[str] = set()
            # Deliberately separate current audit trail from time-filtered projection.
            for r in c.execute(
                "SELECT * FROM event_revisions WHERE event_id=? ORDER BY revision", (event_id,)
            ):
                d = json.loads(r["data_json"])
                history.append({"id": r["id"], "recorded_at": r["recorded_at"], **d})
                evidence_ids.update(eid for a in d["assertions"] for eid in a["evidence_ids"])
            return {
                "id": event_id,
                "projection": projected,
                "audit_history": history,
                "audit_view": "current_audit_all_revisions_not_historical",
                "evidence": [evidence_view(root, c, eid) for eid in sorted(evidence_ids)],
                "query_time_context": ctx.metadata(),
                "dataset_revision": dataset_revision(c),
            }
        finally:
            c.close()

    @app.get("/api/v1/entities")
    def entities(
        f: Annotated[Filters, Query()], ctx: Annotated[Context, Depends(time_context)]
    ) -> dict[str, Any]:
        c = connection(root)
        try:
            rows = [
                {"id": r["id"], **json.loads(r["data_json"])}
                for r in c.execute("SELECT * FROM entities ORDER BY kind,id")
            ]
            rows = [
                r
                for r in rows
                if (not f.kind or r["kind"] == f.kind) and (not f.q or f.q.casefold() in r["name"].casefold())
            ]
            return page(rows, f, ctx, dataset_revision(c), "current_identity_inventory_not_historical")
        finally:
            c.close()

    @app.get("/api/v1/relations")
    def relations(entity_id: str, ctx: Annotated[Context, Depends(time_context)]) -> dict[str, Any]:
        c = connection(root)
        try:
            require_entity(c, entity_id)
            result = relations_at(
                root,
                entity_id,
                ctx.valid_at,
                mode=ctx.knowledge_mode,
                known_at=ctx.knowledge,
                recorded_at=ctx.recorded_at or ctx.observed_now,
                _connection=c,
            )
            return {**result, "dataset_revision": dataset_revision(c), "query_time_context": ctx.metadata()}
        finally:
            c.close()

    @app.get("/api/v1/evidence/{evidence_id}")
    def evidence(evidence_id: str) -> dict[str, Any]:
        c = connection(root)
        try:
            return evidence_view(root, c, evidence_id)
        finally:
            c.close()

    @app.get("/api/v1/servings")
    @app.get("/api/v1/identity-decisions")
    @app.get("/api/v1/conflicts")
    def supplemental(
        request: Request, f: Annotated[Filters, Query()], ctx: Annotated[Context, Depends(time_context)]
    ) -> dict[str, Any]:
        kind = {"servings": "serving", "identity-decisions": "identity", "conflicts": "conflict"}[
            request.url.path.rsplit("/", 1)[-1]
        ]
        c = connection(root)
        try:
            rows = decisions_at(c, kind, ctx)
            for row in rows:
                validate_decision(root, c, row)
            if f.entity_id:
                require_entity(c, f.entity_id)
                rows = [
                    r
                    for r in rows
                    if f.entity_id in [r.get("model_id"), r.get("provider_id"), *r.get("entity_ids", [])]
                ]
            if f.status:
                rows = [r for r in rows if r["status"] == f.status]
            return page(rows, f, ctx, dataset_revision(c))
        finally:
            c.close()

    @app.get("/api/v1/resolve-identity")
    def resolve(name: str, ctx: Annotated[Context, Depends(time_context)]) -> dict[str, Any]:
        c = connection(root)
        try:
            for d in decisions_at(c, "identity", ctx):
                validate_decision(root, c, d)
            result = resolve_identity(c, name, ctx)
            for d in result["decisions"]:
                validate_decision(root, c, d)
            return {**result, "query_time_context": ctx.metadata()}
        finally:
            c.close()

    @app.get("/api/v1/evidence")
    def evidence_list(
        f: Annotated[Filters, Query()], ctx: Annotated[Context, Depends(time_context)]
    ) -> dict[str, Any]:
        c = connection(root)
        try:
            ids = [r[0] for r in c.execute("SELECT id FROM evidence ORDER BY id")]
            return {
                "items": [evidence_view(root, c, eid) for eid in ids[f.offset : f.offset + f.limit]],
                "total": len(ids),
                "limit": f.limit,
                "offset": f.offset,
                "view": "current_evidence_audit_not_historical",
            }
        finally:
            c.close()

    @app.get("/api/v1/organization-coverage")
    def organization_coverage(ctx: Annotated[Context, Depends(time_context)]) -> dict[str, Any]:
        from juya.review import ORGANIZATIONS

        c = connection(root)
        try:
            rows = []
            for key in ORGANIZATIONS:
                ent = c.execute(
                    "SELECT id,data_json FROM entities WHERE seed_key=? AND kind='Organization'", (key,)
                ).fetchone()
                statuses: dict[str, set[str]] = {"verified": set(), "reported": set()}
                if ent:
                    for r in c.execute(
                        "SELECT e.* FROM event_revisions e JOIN event_subjects s ON s.revision_id=e.id "
                        "WHERE s.entity_id=? AND NOT EXISTS(SELECT 1 FROM event_revisions n "
                        "WHERE n.event_id=e.event_id AND n.revision>e.revision)",
                        (ent[0],),
                    ):
                        for a in json.loads(r["data_json"])["assertions"]:
                            if a["status"] in statuses:
                                statuses[a["status"]].add(r["event_id"])
                needs = c.execute(
                    "SELECT count(*) FROM event_candidates ec "
                    "JOIN review_decisions d ON d.candidate_id=ec.id "
                    "WHERE ec.organization_key=? AND d.decision='needs_evidence' AND NOT EXISTS "
                    "(SELECT 1 FROM review_decisions n WHERE n.candidate_id=d.candidate_id "
                    "AND n.sequence>d.sequence)",
                    (key,),
                ).fetchone()[0]
                rows.append(
                    {
                        "organization": key,
                        "entity_id": ent[0] if ent else None,
                        "verified": len(statuses["verified"]),
                        "reported": len(statuses["reported"]),
                        "needs_evidence": needs,
                        "verified_event_ids": sorted(statuses["verified"]),
                        "coverage": "有核验事件" if statuses["verified"] else "事实核验不足",
                    }
                )
            return {"items": rows, "view": "current_coverage_not_strength_ranking"}
        finally:
            c.close()

    @app.get("/api/v1/candidates/{candidate_id}")
    def candidate_detail(candidate_id: str) -> dict[str, Any]:
        c = connection(root)
        try:
            row = c.execute("SELECT * FROM event_candidates WHERE id=?", (candidate_id,)).fetchone()
            if not row:
                raise LookupError("Candidate missing")
            d = json.loads(row["data_json"])
            history = [
                dict(r)
                for r in c.execute(
                    "SELECT id,sequence,previous_id,decision,actor_kind,actor,reason,recorded_at "
                    "FROM review_decisions WHERE candidate_id=? ORDER BY sequence",
                    (candidate_id,),
                )
            ]
            sources = []
            for r in c.execute(
                "SELECT * FROM source_assessments WHERE candidate_id=? ORDER BY recorded_at,id",
                (candidate_id,),
            ):
                a = json.loads(r["data_json"])
                sources.append(
                    {
                        k: a.get(k)
                        for k in (
                            "id",
                            "publisher",
                            "http_status",
                            "observed_at",
                            "outcome",
                            "limitations",
                            "document_id",
                        )
                    }
                )
            links = [
                dict(r)
                for r in c.execute(
                    "SELECT e.event_id,l.revision_id,l.review_id FROM candidate_event_links l "
                    "JOIN event_revisions e ON e.id=l.revision_id WHERE l.candidate_id=? ORDER BY e.revision",
                    (candidate_id,),
                )
            ]
            evidence_ids = [
                r[0]
                for r in c.execute("SELECT id FROM evidence WHERE news_id=? ORDER BY id", (row["news_id"],))
            ]
            return {
                "id": candidate_id,
                "news_id": row["news_id"],
                "title": d.get("proposed_change"),
                "mentions": d.get("mentions"),
                "history": history,
                "sources": sources,
                "event_links": links,
                "evidence_ids": evidence_ids,
                "view": "current_audit_not_historical",
            }
        finally:
            c.close()

    @app.get("/api/v1/sources")
    def sources(f: Annotated[SourceFilters, Query()], response: Response, request: Request) -> dict[str, Any]:
        verify_atlas_request(request)
        if publication:
            return {**source_page(publication.index, f), "publication": publication.metadata}
        started = perf_counter()
        current = index.read()
        query_started = perf_counter()
        result = source_page(current, f)
        response.headers["Server-Timing"] = (
            f"index;dur={(query_started - started) * 1000:.2f}, "
            f"query;dur={(perf_counter() - query_started) * 1000:.2f}"
        )
        return result

    @app.get("/api/v1/sources/{source_id}")
    def source(source_id: str, request: Request) -> dict[str, Any]:
        verify_atlas_request(request)
        if publication:
            return {**source_detail(publication.index, source_id), "publication": publication.metadata}
        return source_detail(index.read(), source_id)

    def verify_atlas_request(request: Request) -> None:
        version = request.headers.get("X-Juya-Atlas-Version")
        if version and (delivery is None or version != delivery.version):
            raise HTTPException(409, "Atlas edition changed; reload the page")

    if delivery is not None:
        current_delivery = delivery

        @app.get("/api/v1/atlas/manifest")
        def atlas_manifest() -> JSONResponse:
            return JSONResponse(current_delivery.manifest, headers={"Cache-Control": "no-store"})

        @app.get("/api/v1/atlas/{version}/{fragment}")
        @app.get("/api/v1/atlas/{version}/{fragment}/{identifier}")
        def atlas_data(version: str, fragment: str, request: Request, identifier: str = "") -> Response:
            if version != current_delivery.version:
                raise HTTPException(409, "Atlas edition changed; reload the page")
            headers = {"Cache-Control": "private, max-age=31536000, immutable", "Vary": "Accept-Encoding"}
            accepts_gzip = "gzip" in {
                value.strip() for value in request.headers.get("Accept-Encoding", "").split(",")
            }
            if accepts_gzip:
                headers["Content-Encoding"] = "gzip"
                data = current_delivery.compressed(fragment, identifier)
            else:
                data = current_delivery.cached(fragment, identifier)
            return Response(
                data,
                media_type="application/json",
                headers=headers,
            )

    if publication:

        @app.get("/api/v1/publication")
        def active_publication() -> dict[str, Any]:
            return publication.metadata

    @app.get("/api/v1/{resource}")
    def inventory(
        resource: Literal["issues", "news-items", "candidates", "review-history"],
        f: Annotated[Filters, Query()],
        ctx: Annotated[Context, Depends(time_context)],
    ) -> dict[str, Any]:
        c = connection(root)
        try:
            rows: list[dict[str, Any]] = []
            if resource == "issues":
                rows = [
                    dict(r)
                    for r in c.execute("SELECT id,series,issue_date FROM issues ORDER BY issue_date,id")
                ]
            elif resource == "news-items":
                for r in c.execute(
                    "SELECT n.*,p.parser_version,v.source_id FROM news_revisions n "
                    "JOIN parsed_issues p ON p.id=n.result_id JOIN versions v ON v.id=p.version_id "
                    "ORDER BY n.item_id,n.result_id"
                ):
                    d = json.loads(r["data_json"])
                    rows.append(
                        {
                            k: d.get(k)
                            for k in (
                                "id",
                                "title",
                                "issue_date",
                                "category",
                                "quality",
                                "warnings",
                                "version_id",
                                "raw_section",
                            )
                        }
                    )
                    rows[-1].update(
                        source_id=r["source_id"], parser_version=r["parser_version"], parse_id=r["result_id"]
                    )
            elif resource == "review-history":
                rows = [
                    dict(r)
                    for r in c.execute(
                        "SELECT id,candidate_id,sequence,previous_id,decision,"
                        "actor_kind,actor,reason,recorded_at "
                        "FROM review_decisions ORDER BY recorded_at,id"
                    )
                ]
            else:
                for r in c.execute("SELECT * FROM event_candidates ORDER BY id"):
                    d = json.loads(r["data_json"])
                    latest = c.execute(
                        "SELECT decision,reason FROM review_decisions WHERE candidate_id=? "
                        "ORDER BY sequence DESC LIMIT 1",
                        (r["id"],),
                    ).fetchone()
                    rows.append(
                        {
                            "id": r["id"],
                            "news_id": r["news_id"],
                            "organization_key": r["organization_key"],
                            "title": d.get("proposed_change"),
                            "mentions": d.get("mentions"),
                            "status": latest[0] if latest else "pending",
                            "reason": latest[1] if latest else "Unreviewed",
                        }
                    )
            rows = [
                r
                for r in rows
                if (not f.status or r.get("status", r.get("decision")) == f.status)
                and (not f.q or f.q.casefold() in json.dumps(r, ensure_ascii=False).casefold())
            ]
            return page(rows, f, ctx, dataset_revision(c), "current_archive_or_review_not_historical")
        finally:
            c.close()

    if frontend and frontend.is_dir():
        if (publication or reference_atlas) and not on_demand:
            template = (frontend / "index.html").read_text(encoding="utf-8")
            if "</body>" not in template:
                raise ValueError("Built frontend is missing its publication embedding point")
            payload = {"atlas": publication.atlas, **publication.metadata} if publication else reference_atlas
            element = "juya-atlas-publication" if publication else "juya-atlas-reference"
            data = json.dumps(payload, ensure_ascii=False)
            embedded = data.replace("<", "\\u003c")
            page_html = template.replace(
                "</body>",
                f'<script id="{element}" type="application/json">{embedded}</script></body>',
                1,
            )

            @app.get("/", response_class=HTMLResponse)
            def published_home() -> HTMLResponse:
                return HTMLResponse(page_html, headers={"Cache-Control": "no-store"})

        app.mount("/", StaticFiles(directory=frontend, html=True), name="frontend")
    return app


def main() -> None:
    import uvicorn

    parser = argparse.ArgumentParser(description="Read-only loopback research server")
    parser.add_argument("--data-dir", type=Path)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--publication", metavar="current|RELEASE_ID")
    args = parser.parse_args()
    try:
        root = data_root(args.data_dir)
        require_archive(root)
    except ValueError as exc:
        parser.error(str(exc))
    release = (
        load_publication(root, None if args.publication == "current" else args.publication)
        if args.publication
        else None
    )
    uvicorn.run(
        create_app(root, Path("frontend/dist"), publication=release),
        host="127.0.0.1",
        port=args.port,
    )


if __name__ == "__main__":
    main()
