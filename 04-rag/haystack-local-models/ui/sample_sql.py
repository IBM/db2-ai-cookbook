"""A look at the actual Db2 rows the ingestion produced — in SQL, not through Haystack.

Everything else in this UI goes through the Python API. This one panel deliberately does
not: after an ingest it runs a plain SELECT so you can see that the chunks are ordinary
Db2 rows, that META really is queryable BSON, and that EMBEDDING really is a native
VECTOR rather than a blob. The README makes the same point from the `db2` CLI under
"Verify the vectors in Db2"; this is that check, run for you.

The SQL below is what the panel shows and what it runs — there is only one copy.
"""

import ibm_db

from haystack_db2_rag import settings

# The table has four columns: ID, CONTENT, META (a BLOB holding BSON) and EMBEDDING.
# JSON_VALUE reads fields out of META, so the metadata Docling extracted is queryable with
# ordinary SQL; those results are aliased "META.<field>" so nobody mistakes them for
# columns. VECTOR_SERIALIZE renders the native VECTOR as text so it can be looked at.
SAMPLE_SQL = """SELECT SUBSTR(ID, 1, 10)                                       AS ID,
       JSON_VALUE(META, '$.page_number' RETURNING INTEGER)     AS "META.page_number",
       JSON_VALUE(META, '$.has_table' RETURNING VARCHAR(5))    AS "META.has_table",
       JSON_VALUE(META, '$.section'  RETURNING VARCHAR(200))   AS "META.section",
       SUBSTR(CONTENT, 1, 90)                                  AS CONTENT,
       SUBSTR(VECTOR_SERIALIZE(EMBEDDING), 1, 40) || '...'      AS EMBEDDING
FROM {table}
ORDER BY 2, ID
FETCH FIRST {limit} ROWS ONLY"""

COUNT_SQL = "SELECT COUNT(*) FROM {table}"


def _dsn() -> str:
    return (f"DATABASE={settings.DB2_DATABASE};HOSTNAME={settings.DB2_HOSTNAME};"
            f"PORT={settings.DB2_PORT};PROTOCOL=TCPIP;"
            f"UID={settings.DB2_USERNAME};PWD={settings.DB2_PASSWORD};")


def sample(limit: int = 5) -> dict:
    """Run the SELECT and return the rows plus the exact SQL that produced them."""
    limit = max(1, min(int(limit), 20))          # the only value interpolated below
    sql = SAMPLE_SQL.format(table=settings.DB2_TABLE, limit=limit)

    conn = ibm_db.connect(_dsn(), "", "")
    try:
        stmt = ibm_db.exec_immediate(conn, COUNT_SQL.format(table=settings.DB2_TABLE))
        total = ibm_db.fetch_tuple(stmt)[0]

        stmt = ibm_db.exec_immediate(conn, sql)
        columns = [ibm_db.field_name(stmt, i) for i in range(ibm_db.num_fields(stmt))]
        rows = []
        record = ibm_db.fetch_tuple(stmt)
        while record:
            # Chunks contain newlines; collapse them so the row fits one line on screen.
            # Display only — the query above is exactly what ran.
            rows.append([" ".join(str(value).split()) for value in record])
            record = ibm_db.fetch_tuple(stmt)
    finally:
        ibm_db.close(conn)

    return {"sql": sql, "columns": columns, "rows": rows, "total": total,
            "table": settings.DB2_TABLE}


# One row by ID: the step-by-step mode's writer step shows the example chunk as the row it
# became. Same rule as above: this constant is both what runs and what the page shows.
# The first four select-list items are the table's four columns; the rest are read out of
# META with JSON_VALUE (ROW_COLUMNS marks the split for the page).
ROW_SQL = """SELECT ID,
       SUBSTR(CONTENT, 1, 200)                                 AS CONTENT,
       BSON_TO_JSON(META)                                      AS META,
       SUBSTR(VECTOR_SERIALIZE(EMBEDDING), 1, 60) || '...'      AS EMBEDDING,
       JSON_VALUE(META, '$.page_number' RETURNING INTEGER)     AS "META.page_number",
       JSON_VALUE(META, '$.section'  RETURNING VARCHAR(200))   AS "META.section",
       JSON_VALUE(META, '$.has_table' RETURNING VARCHAR(5))    AS "META.has_table"
FROM {table}
WHERE ID = ?"""
ROW_COLUMNS = 4


def row(doc_id: str) -> dict:
    """Read back the single row the writer stored for `doc_id` (bound, not interpolated)."""
    sql = ROW_SQL.format(table=settings.DB2_TABLE)
    conn = ibm_db.connect(_dsn(), "", "")
    try:
        stmt = ibm_db.prepare(conn, sql)
        ibm_db.execute(stmt, (doc_id,))
        columns = [ibm_db.field_name(stmt, i) for i in range(ibm_db.num_fields(stmt))]
        record = ibm_db.fetch_tuple(stmt)
    finally:
        ibm_db.close(conn)
    values = [" ".join(str(v).split()) for v in record] if record else []
    return {"sql": sql, "columns": columns, "values": values, "table": settings.DB2_TABLE,
            "real_columns": ROW_COLUMNS}


LOADED_SQL = """SELECT CREATE_TIME FROM SYSCAT.TABLES
WHERE TABSCHEMA = CURRENT SCHEMA AND TABNAME = ?"""


def loaded_at() -> str | None:
    """When the table was last (re)created — every ingest drops and re-creates it, so this
    is when the current contents were loaded. ISO 8601 with the server's UTC offset."""
    conn = ibm_db.connect(_dsn(), "", "")
    try:
        stmt = ibm_db.prepare(conn, LOADED_SQL)
        ibm_db.execute(stmt, (settings.DB2_TABLE.upper(),))
        record = ibm_db.fetch_tuple(stmt)
    finally:
        ibm_db.close(conn)
    return record[0].astimezone().isoformat(timespec="seconds") if record and record[0] else None
