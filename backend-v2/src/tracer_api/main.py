from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import List, Optional

from fastapi import FastAPI, HTTPException, Query
from elasticsearch import AuthorizationException, NotFoundError

from .asn_directory import (
    ASN_LABEL_CACHE_TTL_SECONDS,
    ASN_LABEL_FAILURE_TTL_SECONDS,
    RIPESTAT_FALLBACK_LIMIT,
    lookup_asn_labels,
)
from .config import Settings
from .corridor_compare import DEFAULT_MIN_SHARE, MIN_SHARE_RANGE, build_corridor_comparison
from .corridor_summary import build_corridor_summary
from .corridors import query_corridors
from .elastic import build_client
from .endpoints import query_endpoint_profiles
from .frontend_static import mount_frontend_from_env
from .health_snapshot import load_health_snapshot
from .routes import query_route_summaries, rank_route_summaries
from .site_resolution import resolution_summary, resolve_site
from .sites import DIRECTORY_DEFAULT_START, DIRECTORY_MAX_LIMIT, SITE_ID_PRECEDENCE, query_sites
from .topology import build_nodes, query_asn_edges, query_observation_edges, query_rollup_edges, select_edges
from .trace_detail import DuplicateTraceIdError, fetch_raw_trace, normalize_raw_trace
from .traces import query_trace_summaries
from .window import observation_retention, retention_status, retention_value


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


def _retention() -> dict:
    """Effective observation-stream retention, read from the data stream (cached)."""
    return observation_retention(es_client(), settings().es_index_edges)


def _retention_value() -> Optional[str]:
    return retention_value(_retention()["retention_hours"])


def _observation_source() -> dict:
    return {
        "name": "edge_observations",
        "retention": _retention_value(),
        "historical_completeness": "bounded_by_retention",
    }


def _one_selector_per_side(**selectors: Optional[str]) -> None:
    """A side is selected by at most one of endpoint IP, site or netsite."""
    given = [name for name, value in selectors.items() if value]
    if len(given) > 1:
        raise HTTPException(
            status_code=400,
            detail=f"{' and '.join(given)} are mutually exclusive; choose one selector per side",
        )


def _corridor_side(site: Optional[str], netsite: Optional[str], side: str) -> None:
    """Corridor endpoints need exactly one of site or netsite per side."""
    prefix = "src" if side == "source" else "dest"
    if site and netsite:
        raise HTTPException(
            status_code=400,
            detail=f"{prefix}_site and {prefix}_netsite are mutually exclusive; choose one {side} selector",
        )
    if not (site or netsite):
        raise HTTPException(status_code=422, detail=f"{prefix}_site or {prefix}_netsite is required")


def _site_selection(
    *,
    start: str,
    end: str,
    ipv6: Optional[bool],
    src: Optional[str],
    dest: Optional[str],
    src_site: Optional[str],
    dest_site: Optional[str],
    src_netsite: Optional[str] = None,
    dest_netsite: Optional[str] = None,
):
    """Resolve public site and netsite selectors to internal endpoint IP sets.

    Returns ``(src_ips, dest_ips, resolution)``. Resolved IP sets are internal
    query arguments; the public response echoes the resolution instead.
    """
    _one_selector_per_side(src=src, src_site=src_site, src_netsite=src_netsite)
    _one_selector_per_side(dest=dest, dest_site=dest_site, dest_netsite=dest_netsite)

    resolution = {"source": None, "destination": None}
    src_ips = dest_ips = None
    if not (src_site or dest_site or src_netsite or dest_netsite):
        return src_ips, dest_ips, None

    es = es_client()
    index = settings().es_index_edges
    try:
        if src_site or src_netsite:
            resolved = resolve_site(
                es, index=index, start=start, end=end, site_id=src_site, netsite=src_netsite,
                direction="source", ipv6=ipv6,
            )
            src_ips = resolved["ips"]
            resolution["source"] = resolution_summary(resolved)
        if dest_site or dest_netsite:
            resolved = resolve_site(
                es, index=index, start=start, end=end, site_id=dest_site, netsite=dest_netsite,
                direction="destination", ipv6=ipv6,
            )
            dest_ips = resolved["ips"]
            resolution["destination"] = resolution_summary(resolved)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except NotFoundError as exc:
        raise HTTPException(
            status_code=503,
            detail="Required edge-observation index is not available for site resolution",
        ) from exc
    resolution["retention"] = retention_status(start, end, retention=_retention())
    return src_ips, dest_ips, resolution


@app.get("/api/v2/status")
def status():
    """Elasticsearch reachability and the presence of the three indices.

    Cluster name and version are optional: ``GET /`` needs the cluster ``monitor``
    privilege, which the least-privilege ``tracer-api`` role deliberately lacks.
    Without it they are null and ``cluster_info`` says why. The index checks need
    only ``view_index_metadata``, which the role grants.
    """
    es = es_client()
    cfg = settings()

    elasticsearch = {"cluster_name": None, "version": None, "cluster_info": "ok"}
    try:
        info = es.info()
        elasticsearch["cluster_name"] = info.get("cluster_name")
        elasticsearch["version"] = (info.get("version") or {}).get("number")
    except AuthorizationException:
        elasticsearch["cluster_info"] = "not_permitted"

    def index_state(index: str) -> dict:
        state = {"name": index, "exists": False}
        try:
            state["exists"] = bool(es.indices.exists(index=index))
        except AuthorizationException:
            state["error"] = "not_permitted"
        except Exception as exc:  # reported, never raised: the health check reads "exists"
            state["error"] = type(exc).__name__
        return state

    return {
        "status": "ok",
        "elasticsearch": elasticsearch,
        "indices": {
            "raw": index_state(cfg.es_index_raw),
            "edges": index_state(cfg.es_index_edges),
            "rollup": index_state(cfg.es_index_rollup),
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
    start: str = Query(
        DIRECTORY_DEFAULT_START,
        description="Directory window start. Defaults to the recent interactive directory window; "
        "selected sites are resolved separately against the investigation window.",
    ),
    end: str = Query("now"),
    ipv6: Optional[bool] = Query(None),
    q: Optional[str] = Query(None, min_length=1, max_length=200),
    limit: int = Query(50, ge=1, le=DIRECTORY_MAX_LIMIT),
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
            "retention": _retention_value(),
            "historical_completeness": "bounded_by_retention",
            "site_enrichment": "bundled CRIC perfSONAR host/resource-centre snapshot plus reviewed overrides",
        },
        "filters": {
            "ipv6": ipv6,
            "q": q,
            "limit": limit,
        },
        "semantics": {
            "site_id_precedence": SITE_ID_PRECEDENCE,
            "identity_provenance_exposed": True,
            "directory_role": "recent site picker; sites are resolved against the investigation window when selected",
            "trace_count": "traceroutes observed (one first-relationship observation per trace)",
        },
        "summary": {
            "returned_sites": len(result["sites"]),
            "matched_sites": result["diagnostics"]["matched_sites"],
        },
        "diagnostics": result["diagnostics"],
        "cache": result["cache"],
        "cric_source": result["cric_source"],
        "override_source": result["override_source"],
        "retention": retention_status(start, end, retention=_retention()),
        "sites": result["sites"],
    }


@app.get("/api/v2/corridors")
def corridors(
    start: str = Query(..., description="Elasticsearch date math or ISO timestamp"),
    end: str = Query("now"),
    src_site: Optional[str] = Query(None, description="Exact normalized source site_id"),
    dest_site: Optional[str] = Query(None, description="Exact normalized destination site_id"),
    src_netsite: Optional[str] = Query(
        None, max_length=253, description="Raw source netsite (case-insensitive); alternative to src_site"
    ),
    dest_netsite: Optional[str] = Query(
        None, max_length=253, description="Raw destination netsite (case-insensitive); alternative to dest_site"
    ),
    ipv6: Optional[bool] = Query(None),
    limit: int = Query(50, ge=1, le=100),
):
    _one_selector_per_side(src_site=src_site, src_netsite=src_netsite)
    _one_selector_per_side(dest_site=dest_site, dest_netsite=dest_netsite)
    try:
        result = query_corridors(
            es_client(),
            index=settings().es_index_edges,
            start=start,
            end=end,
            src_site=src_site,
            dest_site=dest_site,
            src_netsite=src_netsite,
            dest_netsite=dest_netsite,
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
            "retention": _retention_value(),
            "historical_completeness": "bounded_by_retention",
            "site_enrichment": "bundled CRIC perfSONAR host/resource-centre snapshot",
        },
        "filters": {
            "src_site": src_site,
            "dest_site": dest_site,
            "src_netsite": src_netsite,
            "dest_netsite": dest_netsite,
            "ipv6": ipv6,
            "limit": limit,
        },
        "semantics": {
            "corridor": "ordered normalized source site_id -> destination site_id",
            "site_filters": "normalized site_id values; resolved to endpoint IP sets for the requested window",
            "identity": "merged-by-IP endpoint identity, identical to /api/v2/sites",
            "trace_count": "traceroutes observed (one first-relationship observation per trace)",
            "host_pair_count": "distinct source IP / destination IP / address-family pairs",
        },
        "summary": {
            "returned_corridors": len(result["corridors"]),
        },
        "site_resolution": result["site_resolution"],
        "retention": retention_status(start, end, retention=_retention()),
        "diagnostics": result["diagnostics"],
        "corridors": result["corridors"],
    }


@app.get("/api/v2/corridor/summary")
def corridor_summary(
    src_site: Optional[str] = Query(None, max_length=253, description="Normalized source site_id"),
    dest_site: Optional[str] = Query(None, max_length=253, description="Normalized destination site_id"),
    src_netsite: Optional[str] = Query(
        None, max_length=253, description="Raw source netsite (case-insensitive); alternative to src_site"
    ),
    dest_netsite: Optional[str] = Query(
        None, max_length=253, description="Raw destination netsite (case-insensitive); alternative to dest_site"
    ),
    start: str = Query(..., description="Elasticsearch date math or ISO timestamp (within the observation retention)"),
    end: str = Query("now"),
    ipv6: Optional[bool] = Query(None),
    route_limit: int = Query(10, ge=1, le=25),
    recent_traces: int = Query(5, ge=0, le=20),
    buckets: int = Query(24, ge=1, le=96),
):
    _corridor_side(src_site, src_netsite, "source")
    _corridor_side(dest_site, dest_netsite, "destination")
    try:
        result = build_corridor_summary(
            es_client(),
            index=settings().es_index_edges,
            start=start,
            end=end,
            src_site=src_site,
            dest_site=dest_site,
            src_netsite=src_netsite,
            dest_netsite=dest_netsite,
            ipv6=ipv6,
            route_limit=route_limit,
            recent_traces=recent_traces,
            buckets=buckets,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except NotFoundError as exc:
        raise HTTPException(
            status_code=503,
            detail="Required edge-observation index is not available for corridor summary",
        ) from exc

    return {
        "window": {"start": start, "end": end},
        "source": {**_observation_source(), "site_enrichment": "bundled CRIC snapshot plus reviewed overrides"},
        "filters": {
            "src_site": src_site,
            "dest_site": dest_site,
            "src_netsite": src_netsite,
            "dest_netsite": dest_netsite,
            "ipv6": ipv6,
            "route_limit": route_limit,
            "recent_traces": recent_traces,
            "buckets": buckets,
        },
        "semantics": {
            "corridor": "ordered source site -> destination site, resolved to endpoint IP sets for this window",
            "netsite": "src_netsite/dest_netsite select only the endpoints whose raw netsite matches "
            "(case-insensitive); the parent normalized site is reported in site_resolution",
            "route_variant": "canonical route: (src, dest, ordered (TTL, reply IP))",
            "route_ranking": "distinct-trace count across the whole scanned corridor result",
            "as_path": "consecutive distinct known reply ASNs of the representative trace; unknown ASNs are skipped and counted",
            "relationships": "ttl_delta == 1 observed; > 1 gap (no inferred routers); <= 0 anomalous",
            "incomplete_traces": "no relationship to the destination is added when it did not reply",
            "rtt": "source_rtt_ms is source -> hop traceroute RTT, not link latency",
            "raw_evidence": "trace_id values resolve via /api/v2/traces/{trace_id}",
        },
        **result,
    }


@app.get("/api/v2/corridor/compare")
def corridor_compare(
    src_site: Optional[str] = Query(None, max_length=253, description="Normalized source site_id"),
    dest_site: Optional[str] = Query(None, max_length=253, description="Normalized destination site_id"),
    src_netsite: Optional[str] = Query(
        None, max_length=253, description="Raw source netsite (case-insensitive); alternative to src_site"
    ),
    dest_netsite: Optional[str] = Query(
        None, max_length=253, description="Raw destination netsite (case-insensitive); alternative to dest_site"
    ),
    before_start: str = Query(..., description="ISO-8601 or now-<n>[smhd]"),
    before_end: str = Query(..., description="ISO-8601 or now-<n>[smhd]"),
    after_start: str = Query(..., description="ISO-8601 or now-<n>[smhd]"),
    after_end: str = Query("now", description="ISO-8601 or now-<n>[smhd]"),
    ipv6: Optional[bool] = Query(None),
    min_share: float = Query(
        DEFAULT_MIN_SHARE,
        ge=MIN_SHARE_RANGE[0],
        le=MIN_SHARE_RANGE[1],
        description="Share of a period's traces for an item to count as present",
    ),
    common_host_pairs: bool = Query(True, description="Compare only host pairs measured in both periods"),
):
    _corridor_side(src_site, src_netsite, "source")
    _corridor_side(dest_site, dest_netsite, "destination")
    try:
        result = build_corridor_comparison(
            es_client(),
            index=settings().es_index_edges,
            src_site=src_site,
            dest_site=dest_site,
            src_netsite=src_netsite,
            dest_netsite=dest_netsite,
            before_start=before_start,
            before_end=before_end,
            after_start=after_start,
            after_end=after_end,
            ipv6=ipv6,
            min_share=min_share,
            common_host_pairs=common_host_pairs,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except NotFoundError as exc:
        raise HTTPException(
            status_code=503,
            detail="Required edge-observation index is not available for corridor comparison",
        ) from exc

    return {
        "source": {**_observation_source(), "site_enrichment": "bundled CRIC snapshot plus reviewed overrides"},
        "filters": {
            "src_site": src_site,
            "dest_site": dest_site,
            "src_netsite": src_netsite,
            "dest_netsite": dest_netsite,
            "ipv6": ipv6,
            "before": {"start": before_start, "end": before_end},
            "after": {"start": after_start, "end": after_end},
        },
        "semantics": {
            "share": "fraction of a period's compared traces that traverse the item (distinct source_trace_id)",
            "status": "gained/lost: share >= min_share in one period and < absent_share (min_share / 5) in the "
            "other; shifted: otherwise |share change| >= min_share; shared: otherwise present in a period; "
            "minor: below min_share in both",
            "host_pairs": "by default only host pairs measured in both periods are compared",
            "endpoints": "sites are resolved once over the span of both periods",
            "relationships": "observed TTL-adjacent relationships; gaps are reported separately and never count as links",
            "rtt": "median_source_rtt_ms is source -> hop traceroute RTT, not link latency",
            "raw_evidence": "evidence trace_id values resolve via /api/v2/traces/{trace_id}",
        },
        **result,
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
            "retention": _retention_value(),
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
            "trace_count": "traceroutes observed (one first-relationship observation per trace)",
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
    src: Optional[str] = Query(None, description="Advanced: exact source endpoint IP"),
    dest: Optional[str] = Query(None, description="Advanced: exact destination endpoint IP"),
    src_site: Optional[str] = Query(None, max_length=253, description="Normalized source site_id"),
    dest_site: Optional[str] = Query(None, max_length=253, description="Normalized destination site_id"),
    src_netsite: Optional[str] = Query(
        None, max_length=253, description="Raw source netsite (case-insensitive); alternative to src_site"
    ),
    dest_netsite: Optional[str] = Query(
        None, max_length=253, description="Raw destination netsite (case-insensitive); alternative to dest_site"
    ),
    include_gaps: bool = Query(False),
    composite_page_size: Optional[int] = Query(None, ge=100, le=10000),
):
    src_ips, dest_ips, resolution = _site_selection(
        start=start, end=end, ipv6=ipv6, src=src, dest=dest, src_site=src_site, dest_site=dest_site,
        src_netsite=src_netsite, dest_netsite=dest_netsite,
    )
    es = es_client()
    cfg = settings()
    effective_page_size = composite_page_size or cfg.topology_composite_page_size

    # Rollups intentionally omit per-source/destination identity and gaps.
    use_observations = bool(src or dest or src_site or dest_site or src_netsite or dest_netsite or include_gaps)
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
                src_ips=src_ips,
                dest_ips=dest_ips,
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
            "src_site": src_site,
            "dest_site": dest_site,
            "src_netsite": src_netsite,
            "dest_netsite": dest_netsite,
            "include_gaps": include_gaps,
            "composite_page_size": effective_page_size,
        },
        "site_resolution": resolution,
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
    src: Optional[str] = Query(None, description="Advanced: exact source endpoint IP"),
    dest: Optional[str] = Query(None, description="Advanced: exact destination endpoint IP"),
    src_site: Optional[str] = Query(None, max_length=253, description="Normalized source site_id"),
    dest_site: Optional[str] = Query(None, max_length=253, description="Normalized destination site_id"),
    src_netsite: Optional[str] = Query(
        None, max_length=253, description="Raw source netsite (case-insensitive); alternative to src_site"
    ),
    dest_netsite: Optional[str] = Query(
        None, max_length=253, description="Raw destination netsite (case-insensitive); alternative to dest_site"
    ),
    composite_page_size: Optional[int] = Query(None, ge=100, le=10000),
):
    src_ips, dest_ips, resolution = _site_selection(
        start=start, end=end, ipv6=ipv6, src=src, dest=dest, src_site=src_site, dest_site=dest_site,
        src_netsite=src_netsite, dest_netsite=dest_netsite,
    )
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
            src_ips=src_ips,
            dest_ips=dest_ips,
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
            "src_site": src_site,
            "dest_site": dest_site,
            "src_netsite": src_netsite,
            "dest_netsite": dest_netsite,
            "include_gaps": False,
            "composite_page_size": effective_page_size,
        },
        "site_resolution": resolution,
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
            "retention": _retention_value(),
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

    labels, diagnostics = lookup_asn_labels(unique, es=es_client(), index=settings().es_index_asn)
    return {
        "source": {
            "name": "ps_asns",
            "index": settings().es_index_asn,
            "fallback": "RIPEstat as-overview",
            "fallback_limit_per_request": RIPESTAT_FALLBACK_LIMIT,
            "semantics": "registered ASN holder name",
            "cache_ttl_seconds": ASN_LABEL_CACHE_TTL_SECONDS,
            "failure_cache_ttl_seconds": ASN_LABEL_FAILURE_TTL_SECONDS,
        },
        "diagnostics": diagnostics,
        "labels": [
            {"asn": value, "holder": labels[value].holder, "source": labels[value].source}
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
    src_site: Optional[str] = Query(None, max_length=253, description="Normalized source site_id"),
    dest_site: Optional[str] = Query(None, max_length=253, description="Normalized destination site_id"),
    src_netsite: Optional[str] = Query(
        None, max_length=253, description="Raw source netsite (case-insensitive); alternative to src_site"
    ),
    dest_netsite: Optional[str] = Query(
        None, max_length=253, description="Raw destination netsite (case-insensitive); alternative to dest_site"
    ),
    sort: str = Query(
        "route_id",
        pattern="^(route_id|observations)$",
        description="route_id: cursor-paginated in canonical route-ID order (NOT a ranking). "
        "observations: ranked by distinct-trace count across the bounded result.",
    ),
    limit: int = Query(25, ge=1, le=100),
    cursor: Optional[str] = Query(None),
):
    if sort == "observations" and cursor:
        raise HTTPException(status_code=400, detail="cursor is not supported with sort=observations")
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

    src_ips, dest_ips, resolution = _site_selection(
        start=start, end=end, ipv6=ipv6, src=src, dest=dest, src_site=src_site, dest_site=dest_site,
        src_netsite=src_netsite, dest_netsite=dest_netsite,
    )
    if sort == "observations" and not any(
        value is not None
        for value in (from_ip, from_asn, src, dest, src_site, dest_site, src_netsite, dest_netsite, route_id)
    ):
        raise HTTPException(
            status_code=400,
            detail="sort=observations requires a bounded selector: from_ip/to_ip, from_asn/to_asn, src, dest, "
            "src_site, dest_site, src_netsite, dest_netsite, or route_id",
        )

    ranking = None
    common = dict(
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
        src_ips=src_ips,
        dest_ips=dest_ips,
    )
    try:
        if sort == "observations":
            route_rows, ranking = rank_route_summaries(es_client(), **common)
            next_cursor = None
        else:
            route_rows, next_cursor = query_route_summaries(es_client(), cursor=cursor, **common)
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
            "retention": _retention_value(),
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
            "src_site": src_site,
            "dest_site": dest_site,
            "src_netsite": src_netsite,
            "dest_netsite": dest_netsite,
            "sort": sort,
        },
        "ordering": (
            "ranked by distinct-trace count across the bounded result; see ranking.complete"
            if sort == "observations"
            else "canonical route-ID order for cursor pagination; NOT a ranking by observations"
        ),
        "ranking": ranking,
        "site_resolution": resolution,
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
    src_site: Optional[str] = Query(None, max_length=253, description="Normalized source site_id"),
    dest_site: Optional[str] = Query(None, max_length=253, description="Normalized destination site_id"),
    src_netsite: Optional[str] = Query(
        None, max_length=253, description="Raw source netsite (case-insensitive); alternative to src_site"
    ),
    dest_netsite: Optional[str] = Query(
        None, max_length=253, description="Raw destination netsite (case-insensitive); alternative to dest_site"
    ),
    limit: int = Query(50, ge=1, le=100),
    cursor: Optional[str] = Query(None),
):
    if (from_ip is None) != (to_ip is None):
        raise HTTPException(
            status_code=400,
            detail="from_ip and to_ip must be supplied together",
        )

    if not any([route_id, from_ip, src, dest, src_site, dest_site, src_netsite, dest_netsite]):
        raise HTTPException(
            status_code=400,
            detail="trace listing requires route_id, from_ip/to_ip, src, dest, src_site, dest_site, "
            "src_netsite, or dest_netsite",
        )
    src_ips, dest_ips, resolution = _site_selection(
        start=start, end=end, ipv6=ipv6, src=src, dest=dest, src_site=src_site, dest_site=dest_site,
        src_netsite=src_netsite, dest_netsite=dest_netsite,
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
            src_ips=src_ips,
            dest_ips=dest_ips,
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
            "retention": _retention_value(),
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
            "src_site": src_site,
            "dest_site": dest_site,
            "src_netsite": src_netsite,
            "dest_netsite": dest_netsite,
        },
        "ordering": "source_trace_id order for cursor pagination; NOT chronological",
        "site_resolution": resolution,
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
