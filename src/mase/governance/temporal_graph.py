"""Additive bitemporal graph-lite queries over the existing ``fact_edges`` table."""
from __future__ import annotations

import json
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from mase_tools.memory.db_core import get_connection

_GRAPH_COLUMNS = {
    "valid_from": "TEXT",
    "valid_to": "TEXT",
    "system_from": "TEXT",
    "system_to": "TEXT",
    "metadata_json": "TEXT",
}


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_timestamp(value: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"invalid ISO timestamp: {value!r}") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"timestamp must include a timezone: {value!r}")
    return parsed.astimezone(timezone.utc)


def _timestamp(value: str | None, *, default: str | None = None) -> str:
    raw = str(value or default or "").strip()
    if not raw:
        raise ValueError("timestamp must be non-empty")
    parsed = _parse_timestamp(raw)
    timespec = "microseconds" if parsed.microsecond else "seconds"
    return parsed.isoformat(timespec=timespec).replace("+00:00", "Z")


def _ensure_schema(conn: Any) -> None:
    columns = {str(row[1]) for row in conn.execute("PRAGMA table_info(fact_edges)").fetchall()}
    for name, sql_type in _GRAPH_COLUMNS.items():
        if name not in columns:
            conn.execute(f"ALTER TABLE fact_edges ADD COLUMN {name} {sql_type}")
    conn.execute(
        "UPDATE fact_edges SET system_from = created_at WHERE system_from IS NULL"
    )
    conn.execute(
        "UPDATE fact_edges SET valid_from = created_at WHERE valid_from IS NULL"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_fact_edges_bitemporal "
        "ON fact_edges(edge_type, valid_from, valid_to, system_from, system_to)"
    )


def record_fact_relation(
    from_fact_id: str,
    to_fact_id: str,
    edge_type: str,
    *,
    valid_from: str | None = None,
    valid_to: str | None = None,
    system_from: str | None = None,
    metadata: dict[str, Any] | None = None,
    db_path: str | Path | None = None,
) -> bool:
    """Record a relation once; closed audit edges cannot be silently reopened."""
    source = str(from_fact_id or "").strip()
    target = str(to_fact_id or "").strip()
    relation = str(edge_type or "").strip()
    if not source or not target or not relation:
        raise ValueError("from_fact_id, to_fact_id and edge_type are required")
    system_start = _timestamp(system_from, default=_now())
    valid_start = _timestamp(valid_from, default=system_start)
    valid_end = _timestamp(valid_to) if valid_to else None
    if valid_end is not None and _parse_timestamp(valid_end) <= _parse_timestamp(valid_start):
        raise ValueError("valid_to must be later than valid_from")
    metadata_json = json.dumps(metadata or {}, ensure_ascii=False, sort_keys=True)
    with closing(get_connection(db_path)) as conn, conn:
        _ensure_schema(conn)
        existing = conn.execute(
            "SELECT system_to FROM fact_edges WHERE from_fact_id = ? AND to_fact_id = ? AND edge_type = ?",
            (source, target, relation),
        ).fetchone()
        if existing is not None:
            if existing["system_to"] is not None:
                raise ValueError("closed fact relation cannot be reopened")
            return False
        conn.execute(
            """
            INSERT INTO fact_edges (
                from_fact_id, to_fact_id, edge_type, created_at,
                valid_from, valid_to, system_from, system_to, metadata_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, NULL, ?)
            """,
            (
                source,
                target,
                relation,
                system_start,
                valid_start,
                valid_end,
                system_start,
                metadata_json,
            ),
        )
    return True


def close_fact_relation(
    from_fact_id: str,
    to_fact_id: str,
    edge_type: str,
    *,
    valid_to: str,
    system_to: str | None = None,
    db_path: str | Path | None = None,
) -> bool:
    """Close both the real-world validity interval and the recorded system interval."""
    valid_end = _timestamp(valid_to)
    system_end = _timestamp(system_to, default=_now())
    with closing(get_connection(db_path)) as conn, conn:
        _ensure_schema(conn)
        existing = conn.execute(
            "SELECT valid_from, system_from, created_at FROM fact_edges "
            "WHERE from_fact_id = ? AND to_fact_id = ? AND edge_type = ? AND system_to IS NULL",
            (from_fact_id, to_fact_id, edge_type),
        ).fetchone()
        if existing is None:
            return False
        valid_start = _timestamp(existing["valid_from"] or existing["created_at"])
        system_start = _timestamp(existing["system_from"] or existing["created_at"])
        if _parse_timestamp(valid_end) <= _parse_timestamp(valid_start):
            raise ValueError("valid_to must be later than valid_from")
        if _parse_timestamp(system_end) <= _parse_timestamp(system_start):
            raise ValueError("system_to must be later than system_from")
        cursor = conn.execute(
            """
            UPDATE fact_edges
            SET valid_to = ?, system_to = ?
            WHERE from_fact_id = ? AND to_fact_id = ? AND edge_type = ?
              AND system_to IS NULL
            """,
            (valid_end, system_end, from_fact_id, to_fact_id, edge_type),
        )
        return cursor.rowcount > 0


def _active_at(row: Any, *, valid_at: str, system_at: str) -> bool:
    valid_from = _parse_timestamp(str(row["valid_from"] or row["created_at"]))
    system_from = _parse_timestamp(str(row["system_from"] or row["created_at"]))
    valid_point = _parse_timestamp(valid_at)
    system_point = _parse_timestamp(system_at)
    valid_to = _parse_timestamp(str(row["valid_to"])) if row["valid_to"] is not None else None
    system_to = (
        _parse_timestamp(str(row["system_to"])) if row["system_to"] is not None else None
    )
    return (
        valid_from <= valid_point
        and (valid_to is None or valid_to > valid_point)
        and system_from <= system_point
        and (system_to is None or system_to > system_point)
    )


def query_fact_graph(
    seed_fact_ids: list[str],
    *,
    valid_at: str | None = None,
    system_at: str | None = None,
    max_depth: int = 2,
    edge_types: set[str] | None = None,
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    """Traverse active incoming and outgoing fact relations with two time axes."""
    seeds = [str(item).strip() for item in seed_fact_ids if str(item).strip()]
    if not seeds:
        return {"seeds": [], "nodes": [], "edges": [], "valid_at": valid_at, "system_at": system_at}
    if not 0 <= max_depth <= 8:
        raise ValueError("max_depth must be between 0 and 8")
    valid_point = _timestamp(valid_at, default=_now())
    system_point = _timestamp(system_at, default=_now())
    visited = set(seeds)
    frontier = set(seeds)
    edges: list[dict[str, Any]] = []
    edge_keys: set[tuple[str, str, str]] = set()
    with closing(get_connection(db_path)) as conn, conn:
        _ensure_schema(conn)
        for _depth in range(max_depth):
            if not frontier:
                break
            placeholders = ",".join("?" for _ in frontier)
            rows = conn.execute(
                f"SELECT * FROM fact_edges WHERE from_fact_id IN ({placeholders}) "
                f"OR to_fact_id IN ({placeholders})",  # noqa: S608 - placeholders only
                (*frontier, *frontier),
            ).fetchall()
            next_frontier: set[str] = set()
            for row in rows:
                if edge_types and str(row["edge_type"]) not in edge_types:
                    continue
                if not _active_at(row, valid_at=valid_point, system_at=system_point):
                    continue
                key = (str(row["from_fact_id"]), str(row["to_fact_id"]), str(row["edge_type"]))
                if key not in edge_keys:
                    try:
                        metadata = json.loads(row["metadata_json"] or "{}")
                    except json.JSONDecodeError:
                        metadata = {}
                    edges.append(
                        {
                            "from_fact_id": key[0],
                            "to_fact_id": key[1],
                            "edge_type": key[2],
                            "valid_from": row["valid_from"] or row["created_at"],
                            "valid_to": row["valid_to"],
                            "system_from": row["system_from"] or row["created_at"],
                            "system_to": row["system_to"],
                            "metadata": metadata if isinstance(metadata, dict) else {},
                        }
                    )
                    edge_keys.add(key)
                next_frontier.update((key[0], key[1]))
            next_frontier -= visited
            visited.update(next_frontier)
            frontier = next_frontier
        nodes: list[dict[str, Any]] = []
        if visited:
            placeholders = ",".join("?" for _ in visited)
            rows = conn.execute(
                f"SELECT fact_id, subject, predicate, object, status FROM facts "
                f"WHERE fact_id IN ({placeholders})",  # noqa: S608 - placeholders only
                tuple(visited),
            ).fetchall()
            indexed = {str(row["fact_id"]): dict(row) for row in rows}
            nodes = [indexed.get(fact_id, {"fact_id": fact_id}) for fact_id in sorted(visited)]
    return {
        "seeds": seeds,
        "nodes": nodes,
        "edges": edges,
        "valid_at": valid_point,
        "system_at": system_point,
    }


__all__ = ["close_fact_relation", "query_fact_graph", "record_fact_relation"]
