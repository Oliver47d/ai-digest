"""Standard PostgreSQL storage adapter for the public source projection.

No internal platform endpoints or keys. No database creation, table creation or
file fallback at import/startup. Apply schema.sql explicitly before using it.
Each write batch is one database transaction; error text never includes the DSN.
"""

from __future__ import annotations

import os
import re
from uuid import uuid4

import psycopg
from psycopg import sql
from psycopg.types.json import Jsonb

TABLES = {"intel_candidates", "intel_frozen", "intel_runs", "intel_sources"}
UNIQUE = {
    "intel_candidates": ("tenant", "candidate_key"),
    "intel_frozen": ("tenant", "entry_key"),
    "intel_runs": ("tenant", "run_id"),
    "intel_sources": ("tenant", "source_id"),
}
SYSTEM_FIELDS = {"_id", "create_time", "update_time"}


class CloudDBError(Exception):
    def __init__(self, message="storage_unavailable", *, status_code=503):
        self.status_code = status_code
        super().__init__(message)


def _table(name):
    if name not in TABLES:
        raise CloudDBError("invalid_table", status_code=422)
    return sql.Identifier(name)


def _field(name):
    if not isinstance(name, str) or not re.fullmatch(r"[a-z_][a-z0-9_]{0,63}", name):
        raise CloudDBError("invalid_field", status_code=422)
    if name in SYSTEM_FIELDS:
        return sql.Identifier(name)
    return sql.SQL("record ->> {} ").format(sql.Literal(name))


def _scalar(value):
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (str, int, float)):
        return str(value)
    raise CloudDBError("invalid_filter_value", status_code=422)


def _condition(value):
    if "conditions" in value:
        logic = value.get("logic")
        children = value["conditions"]
        if logic not in {"and", "or"} or not isinstance(children, list) or not children:
            raise CloudDBError("invalid_filter", status_code=422)
        parts, params = [], []
        for child in children:
            part, arguments = _condition(child)
            parts.append(part)
            params.extend(arguments)
        return sql.SQL("({})").format(sql.SQL(f" {logic.upper()} ").join(parts)), params
    field = _field(value.get("field"))
    operator = value.get("operator")
    argument = value.get("value")
    if operator == "is_null":
        if type(argument) is not bool:
            raise CloudDBError("invalid_null_filter", status_code=422)
        return sql.SQL("{} IS {}NULL").format(
            field, sql.SQL("" if argument else "NOT ")
        ), []
    if operator == "in":
        if not isinstance(argument, list):
            raise CloudDBError("invalid_in_filter", status_code=422)
        return sql.SQL("{} = ANY(%s)").format(field), [[_scalar(v) for v in argument]]
    operators = {"eq": "=", "gte": ">=", "like": "ILIKE"}
    if operator not in operators:
        raise CloudDBError("unsupported_filter", status_code=422)
    return sql.SQL("{} {} %s").format(field, sql.SQL(operators[operator])), [
        _scalar(argument)
    ]


def _where(body):
    filters = list(body.get("filters", []))
    if body.get("filter"):
        filters.append(body["filter"])
    if not filters:
        return sql.SQL("TRUE"), []
    return _condition({"logic": "and", "conditions": filters})


def _record(row):
    record, record_id, created, updated = row
    return {
        **record,
        "_id": record_id,
        "create_time": created.isoformat(),
        "update_time": updated.isoformat(),
    }


def _bounded(value, maximum=100):
    if type(value) is not int or not 1 <= value <= maximum:
        raise CloudDBError("invalid_limit", status_code=422)
    return value


class Client:
    """Typed compatibility surface for the unchanged editorial business service."""

    def _connect(self):
        dsn = os.environ.get("DATABASE_URL", "")
        if not dsn:
            raise CloudDBError("storage_not_configured")
        try:
            return psycopg.connect(dsn, connect_timeout=10)
        except psycopg.Error:
            raise CloudDBError() from None

    def _call(self, operation):
        try:
            with self._connect() as connection:
                return operation(connection)
        except psycopg.errors.UniqueViolation:
            raise CloudDBError("unique_conflict", status_code=409) from None
        except psycopg.Error:
            raise CloudDBError() from None

    def capabilities(self):
        def inspect(connection):
            connection.execute("SELECT 1")
            return {"backend": "postgresql", "api_version": "portable-v1", "limits": {}}

        return self._call(inspect)

    def query(self, table, body):
        table_name = _table(table)
        where, params = _where(body)
        limit = _bounded(body.get("limit", 20))
        offset = body.get("offset", 0)
        if type(offset) is not int or offset < 0:
            raise CloudDBError("invalid_offset", status_code=422)
        sorts = []
        for value in body.get("sort", []):
            direction = value.get("direction", "asc")
            if direction not in {"asc", "desc"}:
                raise CloudDBError("invalid_sort", status_code=422)
            sorts.append(
                sql.SQL("{} {}").format(
                    _field(value["field"]), sql.SQL(direction.upper())
                )
            )
        order = (
            sql.SQL(" ORDER BY ") + sql.SQL(", ").join(sorts) if sorts else sql.SQL("")
        )

        def query(connection):
            connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            total = connection.execute(
                sql.SQL("SELECT count(*) FROM {} WHERE {}").format(table_name, where),
                params,
            ).fetchone()[0]
            rows = connection.execute(
                sql.SQL(
                    "SELECT record, _id, create_time, update_time FROM {} WHERE {}{} LIMIT %s OFFSET %s"
                ).format(table_name, where, order),
                [*params, limit, offset],
            ).fetchall()
            records = [_record(row) for row in rows]
            if "fields" in body:
                records = [
                    {key: record[key] for key in body["fields"] if key in record}
                    for record in records
                ]
            return {
                "records": records,
                "total": total,
                "has_more": offset + len(records) < total,
            }

        return self._call(query)

    def insert_record(self, table, body):
        return self.insert_records(table, {"records": [body]})["records"][0]

    def insert_records(self, table, body):
        table_name = _table(table)
        values = body.get("records")
        if not isinstance(values, list) or not 1 <= len(values) <= 100:
            raise CloudDBError("invalid_batch", status_code=422)

        def insert(connection):
            records = []
            for record in values:
                if not isinstance(record, dict) or SYSTEM_FIELDS.intersection(record):
                    raise CloudDBError("system_field_write_refused", status_code=422)
                row = connection.execute(
                    sql.SQL(
                        "INSERT INTO {} (_id, record) VALUES (%s,%s) RETURNING record,_id,create_time,update_time"
                    ).format(table_name),
                    [str(uuid4()), Jsonb(record)],
                ).fetchone()
                records.append(_record(row))
            return {"records": records, "inserted_count": len(records)}

        return self._call(insert)

    def update_records(self, table, body):
        table_name = _table(table)
        if not body.get("filter"):
            raise CloudDBError("explicit_update_filter_required", status_code=422)
        data = body.get("data")
        if not isinstance(data, dict) or SYSTEM_FIELDS.intersection(data):
            raise CloudDBError("invalid_update", status_code=422)
        where, params = _where(body)
        limit = _bounded(body.get("limit", 1))

        def update(connection):
            rows = connection.execute(
                sql.SQL(
                    "WITH picked AS (SELECT _id AS picked_id FROM {} WHERE {} ORDER BY _id LIMIT %s FOR UPDATE) UPDATE {} target SET record=target.record || %s, update_time=now() FROM picked WHERE target._id=picked.picked_id AND {} RETURNING target._id"
                ).format(table_name, where, table_name, where),
                [*params, limit, Jsonb(data), *params],
            ).fetchall()
            return {"updated_count": len(rows)}

        return self._call(update)

    def upsert_records(self, table, body):
        table_name = _table(table)
        conflict = tuple(body.get("conflict_fields", []))
        if conflict != UNIQUE[table]:
            raise CloudDBError("unsupported_unique_key", status_code=422)
        values = body.get("records", [])
        if not 1 <= len(values) <= 100:
            raise CloudDBError("invalid_batch", status_code=422)
        conflict_sql = sql.SQL(", ").join(
            sql.SQL("({})").format(_field(key)) for key in conflict
        )

        def upsert(connection):
            records = []
            for record in values:
                if not isinstance(record, dict) or SYSTEM_FIELDS.intersection(record):
                    raise CloudDBError("invalid_upsert", status_code=422)
                data = {key: record[key] for key in body.get("update_fields", [])}
                row = connection.execute(
                    sql.SQL(
                        "INSERT INTO {} (_id,record) VALUES (%s,%s) ON CONFLICT ({}) DO UPDATE SET record={}.record || %s,update_time=now() RETURNING record,_id,create_time,update_time"
                    ).format(table_name, conflict_sql, table_name),
                    [str(uuid4()), Jsonb(record), Jsonb(data)],
                ).fetchone()
                records.append(_record(row))
            return {"records": records, "upserted_count": len(records)}

        return self._call(upsert)
