from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import List, Optional

from fastapi import FastAPI, HTTPException, Query
from elasticsearch import NotFoundError

from .asn_directory import ASN_LABEL_CACHE_TTL_SECONDS, lookup_asn_holders
from .config import Settings
from .corridors import query_corridors
from .elastic import build_client
from .endpoints import query_endpoint_profiles
from .frontend_static import mount_frontend_from_env
from .health_snapshot import load_health_snapshot
from .routes import query_route_summaries
from .sites import query_sites
from .topology import build_nodes, query_asn_edges, query_observation_edges, query_rollup_edges, select_edges
from .trace_detail import DuplicateTraceIdError, fetch_raw_trace, normalize_raw_trace
from .traces import query_trace_summaries


app = FastAPI(
    title="TRACER API v2",
    version="0.1.0",
    description="Topology-oriented API for TRACER.",
)


@lru_cache(maxsize=1)
def settings() -> Settings:
    return Settings.from_env()


@lru_cache(maxsize=1)
def es_client():
    return build_client(settings())


@app.get("/api/v2/status")
def status():
    es = es_client()
    info = es.info()
    cfg = settings()

    def exists(index: str) -> bool:
        try:
            return bool(es.indices.exists(index=index))
        except Exception:
            return False

    return {
        "status": "ok",
        "elasticsearch": {
            "cluster_name": info.get("cluster_name"),
            "version": (info.get("version") or {}).get("number"),
        },
        "indices": {
            "raw": {"name": cfg.es_index_raw, "exists": exists(cfg.es_index_raw)},
            "edges": {"name": cfg.es_index_edges, "exists": exists(cfg.es_index_edges)},
            "rollup": {"name": cfg.es_index_rollup, "exists": exists(cfg.es_index_rollup)},
        },
    }


@app.get("/api/v2/health")
def health():
    cfg = settings()
    return load_health_snapshot(
        Path(cfg.health_snapshot_path),
        max_age_seconds=cfg.health_snapshot_max_age_seconds,
    )


@app.get("/api/v2/sites")
def sites(
    start: str = Query(..., description="Elasticsearch date math or ISO timestamp"),
    end: str = Query("now"),
    ipv6: Optional[bool] = Query(None),
    q: Optional[str] = Query(None, min_length=1, max_length=200),
    limit: int = Query(50, ge=1, le=100),
):
    try:
        result = query_sites(
            es_client(),
            index=settings().es_index_edges,
            start=start,
            end=end,
            ipv6=ipv6,
            q=q,
            limit=limit,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except NotFoundError as exc:
        raise HTTPException(
            status_code=503,
            detail="Required edge-observation index is not available for site discovery",
        ) from exc

    return {
        "window": {"start": start, "end": end},
        "source": {
            "name": "edge_observations",
            "retention": "48h",
            "historical_completeness": "bounded_by_retention",
            "site_enrichment": "bundled CRIC perfSONAR host/resource-centre snapshot",
        },
        "filters": {
            "ipv6": ipv6,
            "q": q,
            "limit": limit,
        },
        "semantics": {
            "site_id_precedence": [
                "cric_host",
                "raw_rcsite",
                "raw_netsite",
                "raw_site",
                "host",
                "ip",
            ],
            "identity_provenance_exposed": True,
        },
        "summary": {
            "returned_sites": len(result["sites"]),
        },
        "diagnostics": result["diagnostics"],
        "cric_source": result["cric_source"],
        "sites": result["sites"],
    }


@app.get("/api/v2/corridors")
def corridors(
    start: str = Query(..., description="Elasticsearch date math or ISO timestamp"),
    end: str = Query("now"),
    src_site: Optional[str] = Query(None, description="Exact normalized source site_id"),
    dest_site: Optional[str] = Query(None, description="Exact normalized destination site_id"),
    ipv6: Optional[bool] = Query(None),
    limit: int = Query(50, ge=1, le=100),
):
    try:
        result = query_corridors(
            es_client(),
            index=settings().es_index_edges,
            start=start,
            end=end,
            src_site=src_site,
            dest_site=dest_site,
            ipv6=ipv6,
            limit=limit,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except NotFoundError as exc:
        raise HTTPException(
            status_code=503,
            detail="Required edge-observation index is not available for corridor discovery",
        ) from exc

    return {
        "window": {"start": start, "end": end},
        "source": {
            "name": "edge_observations",
            "retention": "48h",
            "historical_completeness": "bounded_by_retention",
            "site_enrichment": "bundled CRIC perfSONAR host/resource-centre snapshot",
        },
        "filters": {
            "src_site": src_site,
            "dest_site": dest_site,
            "ipv6": ipv6,
            "limit": limit,
        },
        "semantics": {
            "corridor": "ordered normalized source site_id -> destination site_id",
            "site_filters": "exact normalized site_id values returned by /api/v2/sites",
            "trace_count": "sum of approximate distinct source_trace_id cardinality across endpoint-profile buckets",
            "host_pair_count": "distinct source/destination host-or-IP pairs in scanned endpoint profiles",
        },
        "summary": {
            "returned_corridors": len(result["corridors"]),
        },
        "diagnostics": result["diagnostics"],
        "corridors": result["corridors"],
    }


@app.get("/api/v2/endpoints")
def endpoints(
    start: str = Query(..., description="Elasticsearch date math or ISO timestamp"),
    end: str = Query("now"),
    direction: str = Query(..., pattern="^(source|destination)$"),
    ipv6: Optional[bool] = Query(None),
    q: Optional[str] = Query(None, min_length=1, max_length=200),
    limit: int = Query(50, ge=1, le=100),
):
    try:
        profiles = query_endpoint_profiles(
            es_client(),
            index=settings().es_index_edges,
            start=start,
            end=end,
            direction=direction,
            ipv6=ipv6,
            q=q,
            limit=limit,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except NotFoundError as exc:
        raise HTTPException(
            status_code=503,
            detail="Required edge-observation index is not available for endpoint discovery",
        ) from exc

    return {
        "window": {"start": start, "end": end},
        "source": {
            "name": "edge_observations",
            "retention": "48h",
            "historical_completeness": "bounded_by_retention",
        },
        "filters": {
            "direction": direction,
            "ipv6": ipv6,
            "q": q,
            "limit": limit,
        },
        "semantics": {
            "canonical_site_id": None,
            "site_fields_preserved_separately": True,
            "trace_count": "approximate distinct source_trace_id cardinality",
        },
        "summary": {
            "returned_profiles": len(profiles),
        },
        "profiles": profiles,
    }


@app.get("/api/v2/topology")
def topology(
    start: str = Query(..., description="Elasticsearch date math or ISO timestamp"),
    end: str = Query("now"),
    coverage: int = Query(90, ge=1, le=100),
    ipv6: Optional[bool] = Query(None),
    src: Optional[str] = Query(None),
    dest: Optional[str] = Query(None),
    include_gaps: bool = Query(False),
    composite_page_size: Optional[int] = Query(None, ge=100, le=10000),
):
    es = es_client()
    cfg = settings()
    effective_page_size = composite_page_size or cfg.topology_composite_page_size

    # Rollups intentionally omit per-source/destination identity and gaps.
    use_observations = bool(src or dest or include_gaps)
    source = "edge_observations" if use_observations else "rollup_1m"

    diagnostics = {}
    try:
        if use_observations:
            all_edges = query_observation_edges(
                es,
                index=cfg.es_index_edges,
                start=start,
                end=end,
                ipv6=ipv6,
                src=src,
                dest=dest,
                include_gaps=include_gaps,
                page_size=effective_page_size,
                diagnostics=diagnostics,
            )
        else:
            all_edges = query_rollup_edges(
                es,
                index=cfg.es_index_rollup,
                start=start,
                end=end,
                ipv6=ipv6,
                page_size=effective_page_size,
                diagnostics=diagnostics,
            )
    except NotFoundError as exc:
        raise HTTPException(
            status_code=503,
            detail=f"Required topology index is not available for source {source}",
        ) from exc

    selected, actual = select_edges(all_edges, coverage)
    nodes = build_nodes(selected)
    total_observations = sum(int(edge["observations"]) for edge in all_edges)
    returned_observations = sum(int(edge["observations"]) for edge in selected)

    return {
        "window": {"start": start, "end": end},
        "resolution": source,
        "coverage_requested": coverage,
        "coverage_actual": actual,
        "filters": {
            "ipv6": ipv6,
            "src": src,
            "dest": dest,
            "include_gaps": include_gaps,
            "composite_page_size": effective_page_size,
        },
        "diagnostics": diagnostics,
        "summary": {
            "total_observations": total_observations,
            "returned_observations": returned_observations,
            "total_edges": len(all_edges),
            "returned_edges": len(selected),
            "returned_nodes": len(nodes),
        },
        "nodes": nodes,
        "edges": selected,
    }



@app.get("/api/v2/topology/asn")
def topology_asn(
    start: str = Query(..., description="Elasticsearch date math or ISO timestamp"),
    end: str = Query("now"),
    coverage: int = Query(90, ge=1, le=100),
    ipv6: Optional[bool] = Query(None),
    src: Optional[str] = Query(None),
    dest: Optional[str] = Query(None),
    composite_page_size: Optional[int] = Query(None, ge=100, le=10000),
):
    cfg = settings()
    effective_page_size = composite_page_size or cfg.asn_composite_page_size
    diagnostics = {}
    try:
        all_edges = query_asn_edges(
            es_client(),
            index=cfg.es_index_edges,
            start=start,
            end=end,
            ipv6=ipv6,
            src=src,
            dest=dest,
            page_size=effective_page_size,
            diagnostics=diagnostics,
        )
    except NotFoundError as exc:
        raise HTTPException(
            status_code=503,
            detail="Required edge-observation index is not available for ASN topology",
        ) from exc

    selected, actual = select_edges(all_edges, coverage)
    nodes = build_nodes(selected)
    total_observations = sum(int(edge["observations"]) for edge in all_edges)
    returned_observations = sum(int(edge["observations"]) for edge in selected)

    return {
        "window": {"start": start, "end": end},
        "resolution": "asn_observations",
        "coverage_requested": coverage,
        "coverage_actual": actual,
        "filters": {
            "ipv6": ipv6,
            "src": src,
            "dest": dest,
            "include_gaps": False,
            "composite_page_size": effective_page_size,
        },
        "diagnostics": diagnostics,
        "summary": {
            "total_observations": total_observations,
            "returned_observations": returned_observations,
            "total_edges": len(all_edges),
            "returned_edges": len(selected),
            "returned_nodes": len(nodes),
        },
        "nodes": nodes,
        "edges": selected,
        "source": {
            "name": "edge_observations",
            "retention": "48h",
            "historical_completeness": "bounded_by_retention",
            "semantics": "observed inter-AS transitions with both endpoint ASNs known",
        },
    }




@app.get("/api/v2/asn/labels")
def asn_labels(
    asn: List[int] = Query(..., description="ASN numbers to resolve to registered holder names"),
):
    unique = list(dict.fromkeys(asn))
    if not unique:
        raise HTTPException(status_code=400, detail="At least one ASN is required")
    if len(unique) > 100:
        raise HTTPException(status_code=400, detail="At most 100 ASNs can be resolved per request")
    if any(value < 1 or value > 4294967295 for value in unique):
        raise HTTPException(status_code=400, detail="ASN values must be between 1 and 4294967295")

    holders = lookup_asn_holders(unique)
    return {
        "source": {
            "name": "RIPEstat",
            "endpoint": "as-overview",
            "semantics": "registered ASN holder name",
            "cache_ttl_seconds": ASN_LABEL_CACHE_TTL_SECONDS,
        },
        "labels": [
            {"asn": value, "holder": holders.get(value)}
            for value in unique
        ],
    }

@app.get("/api/v2/routes")
def routes(
    start: str = Query(..., description="Elasticsearch date math or ISO timestamp"),
    end: str = Query("now"),
    from_ip: Optional[str] = Query(None),
    to_ip: Optional[str] = Query(None),
    adjacency: Optional[str] = Query(None, pattern="^(observed|gap|anomalous)$"),
    src: Optional[str] = Query(None),
    dest: Optional[str] = Query(None),
    ipv6: Optional[bool] = Query(None),
    route_id: Optional[str] = Query(None),
    from_asn: Optional[int] = Query(None, ge=1),
    to_asn: Optional[int] = Query(None, ge=1),
    limit: int = Query(25, ge=1, le=100),
    cursor: Optional[str] = Query(None),
):
    if (from_ip is None) != (to_ip is None):
        raise HTTPException(
            status_code=400,
            detail="from_ip and to_ip must be supplied together",
        )
    if (from_asn is None) != (to_asn is None):
        raise HTTPException(
            status_code=400,
            detail="from_asn and to_asn must be supplied together",
        )
    if from_ip is not None and from_asn is not None:
        raise HTTPException(
            status_code=400,
            detail="router relationship and ASN relationship filters are mutually exclusive",
        )

    effective_adjacency = adjacency
    if (from_ip is not None or from_asn is not None) and effective_adjacency is None:
        effective_adjacency = "observed"

    try:
        route_rows, next_cursor = query_route_summaries(
            es_client(),
            index=settings().es_index_edges,
            start=start,
            end=end,
            from_ip=from_ip,
            to_ip=to_ip,
            adjacency=effective_adjacency,
            src=src,
            dest=dest,
            ipv6=ipv6,
            route_id=route_id,
            from_asn=from_asn,
            to_asn=to_asn,
            limit=limit,
            cursor=cursor,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except NotFoundError as exc:
        raise HTTPException(
            status_code=503,
            detail="Required edge-observation index is not available for route drill-down",
        ) from exc

    return {
        "window": {"start": start, "end": end},
        "source": {
            "name": "edge_observations",
            "retention": "48h",
            "historical_completeness": "bounded_by_retention",
        },
        "filters": {
            "from_ip": from_ip,
            "to_ip": to_ip,
            "adjacency": effective_adjacency,
            "src": src,
            "dest": dest,
            "ipv6": ipv6,
            "route_id": route_id,
            "from_asn": from_asn,
            "to_asn": to_asn,
        },
        "summary": {
            "returned_routes": len(route_rows),
        },
        "routes": route_rows,
        "next_cursor": next_cursor,
    }



@app.get("/api/v2/traces")
def traces(
    start: str = Query(..., description="Elasticsearch date math or ISO timestamp"),
    end: str = Query("now"),
    route_id: Optional[str] = Query(None),
    from_ip: Optional[str] = Query(None),
    to_ip: Optional[str] = Query(None),
    adjacency: Optional[str] = Query(None, pattern="^(observed|gap|anomalous)$"),
    src: Optional[str] = Query(None),
    dest: Optional[str] = Query(None),
    ipv6: Optional[bool] = Query(None),
    limit: int = Query(50, ge=1, le=100),
    cursor: Optional[str] = Query(None),
):
    if (from_ip is None) != (to_ip is None):
        raise HTTPException(
            status_code=400,
            detail="from_ip and to_ip must be supplied together",
        )

    if not any([route_id, from_ip, src, dest]):
        raise HTTPException(
            status_code=400,
            detail="trace listing requires route_id, from_ip/to_ip, src, or dest",
        )

    effective_adjacency = adjacency
    if from_ip is not None and effective_adjacency is None:
        effective_adjacency = "observed"

    try:
        trace_rows, next_cursor = query_trace_summaries(
            es_client(),
            index=settings().es_index_edges,
            start=start,
            end=end,
            route_id=route_id,
            from_ip=from_ip,
            to_ip=to_ip,
            adjacency=effective_adjacency,
            src=src,
            dest=dest,
            ipv6=ipv6,
            limit=limit,
            cursor=cursor,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except NotFoundError as exc:
        raise HTTPException(
            status_code=503,
            detail="Required edge-observation index is not available for trace listing",
        ) from exc

    return {
        "window": {"start": start, "end": end},
        "source": {
            "name": "edge_observations",
            "retention": "48h",
            "historical_completeness": "bounded_by_retention",
        },
        "filters": {
            "route_id": route_id,
            "from_ip": from_ip,
            "to_ip": to_ip,
            "adjacency": effective_adjacency,
            "src": src,
            "dest": dest,
            "ipv6": ipv6,
        },
        "summary": {
            "returned_traces": len(trace_rows),
        },
        "traces": trace_rows,
        "next_cursor": next_cursor,
    }



@app.get("/api/v2/traces/{trace_id}")
def trace_detail(trace_id: str):
    cfg = settings()

    try:
        raw = fetch_raw_trace(
            es_client(),
            index=cfg.es_index_raw,
            trace_id=trace_id,
        )
    except DuplicateTraceIdError as exc:
        raise HTTPException(
            status_code=409,
            detail=str(exc),
        ) from exc
    except NotFoundError as exc:
        raise HTTPException(
            status_code=503,
            detail="Required raw traceroute index is not available",
        ) from exc

    if raw is None:
        raise HTTPException(
            status_code=404,
            detail=f"Trace {trace_id!r} was not found in the raw traceroute source",
        )

    try:
        return normalize_raw_trace(
            raw,
            index_pattern=cfg.es_index_raw,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=500,
            detail=f"Raw trace {trace_id!r} could not be normalized: {exc}",
        ) from exc



# Mount the built React frontend last so all /api/v2 routes above retain priority.
mount_frontend_from_env(app)
