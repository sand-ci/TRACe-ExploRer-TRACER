from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from elasticsearch import Elasticsearch


SOURCE_FIELDS = [
    "@timestamp",
    "timestamp",
    "created_at",
    "ingest_timestamp",
    "src",
    "dest",
    "src_host",
    "dest_host",
    "src_site",
    "dest_site",
    "src_netsite",
    "dest_netsite",
    "src_rcsite",
    "dest_rcsite",
    "MA",
    "hops",
    "ttls",
    "asns",
    "rtts",
    "route-sha1",
    "destination_reached",
]


def iter_traces(
    es: Elasticsearch,
    *,
    index: str,
    start: str,
    end: str,
    page_size: int = 1000,
    keep_alive: str = "2m",
    ipv6: bool | None = None,
    src: str | None = None,
    dest: str | None = None,
    time_field: str = "@timestamp",
) -> Iterator[dict[str, Any]]:
    filters: list[dict[str, Any]] = [
        {"range": {time_field: {"gte": start, "lt": end}}},
    ]
    if ipv6 is not None:
        filters.append({"term": {"ipv6": ipv6}})
    if src:
        filters.append({"term": {"src": src}})
    if dest:
        filters.append({"term": {"dest": dest}})

    pit_id: str | None = None
    search_after: list[Any] | None = None
    try:
        pit = es.open_point_in_time(index=index, keep_alive=keep_alive)
        pit_id = pit["id"]

        while True:
            body: dict[str, Any] = {
                "size": page_size,
                "pit": {"id": pit_id, "keep_alive": keep_alive},
                "query": {"bool": {"filter": filters}},
                "_source": SOURCE_FIELDS,
                "sort": [
                    {time_field: {"order": "asc", "format": "strict_date_optional_time_nanos"}},
                    {"_shard_doc": "asc"},
                ],
                "track_total_hits": False,
            }
            if search_after is not None:
                body["search_after"] = search_after

            response = es.search(body=body)
            pit_id = response.get("pit_id", pit_id)
            hits = response["hits"]["hits"]
            if not hits:
                break

            for hit in hits:
                source = hit.get("_source") or {}
                source["_id"] = hit.get("_id")
                yield source

            search_after = hits[-1]["sort"]
    finally:
        if pit_id:
            es.close_point_in_time(id=pit_id)
