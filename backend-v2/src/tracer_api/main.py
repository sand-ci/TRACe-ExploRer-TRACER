from __future__ import annotations

from functools import lru_cache
from typing import Optional

from fastapi import FastAPI, HTTPException, Query
from elasticsearch import NotFoundError

from .config import Settings
from .elastic import build_client
from .topology import build_nodes, query_observation_edges, query_rollup_edges, select_edges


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


@app.get("/api/v2/topology")
def topology(
    start: str = Query(..., description="Elasticsearch date math or ISO timestamp"),
    end: str = Query("now"),
    coverage: int = Query(90, ge=1, le=100),
    ipv6: Optional[bool] = Query(None),
    src: Optional[str] = Query(None),
    dest: Optional[str] = Query(None),
    include_gaps: bool = Query(False),
):
    es = es_client()
    cfg = settings()

    # Rollups intentionally omit per-source/destination identity and gaps.
    use_observations = bool(src or dest or include_gaps)
    source = "edge_observations" if use_observations else "rollup_1m"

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
            )
        else:
            all_edges = query_rollup_edges(
                es,
                index=cfg.es_index_rollup,
                start=start,
                end=end,
                ipv6=ipv6,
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
        },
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
