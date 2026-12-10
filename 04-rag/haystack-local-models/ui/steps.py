"""Step-by-step ingestion: run converter, embedder and writer one click at a time.

The normal ingest runs the three components back to back inside one Pipeline.run. Here a
session keeps the Documents each step hands on, so the browser can stop between steps and
show, for each one, a block diagram of what flows in and out (types and counts) and one
concrete example: the same chunk, followed from the PDF to its Db2 row.

No component is re-implemented. Each step builds the real pipeline with build_pipeline()
from ingest.py, takes the one component it needs out of it (remove_component returns the
very instance ingest.py configured), and runs it in a one-component Pipeline. That keeps
Haystack's own warm-up and tracing — the step timeline gets its timing the same way the
run-all mode does — and the "Show code" snippet is still the code that ran.

The Db2 store connects lazily, on first use, so the converter and embedder steps never
touch Db2. The table is dropped and recreated only when the writer step runs.

Sessions live in memory: a single-user local demo, like the rest of this UI. A restart of
the server forgets them, and the browser simply starts a new one.
"""

import uuid
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path

from haystack import Document, Pipeline

from haystack_db2_rag import settings
from haystack_db2_rag.ingest import build_pipeline
from haystack_db2_rag.store import open_store

import sample_sql

ORDER = ["converter", "embedder", "writer"]
MAX_SESSIONS = 8
EXCERPT_CHARS = 600


@dataclass
class Session:
    pdf: Path
    outputs: dict = field(default_factory=dict)   # step name -> that step's Documents
    example: int = 0                              # the chunk followed through every step
    pages: int = 0
    busy: bool = False

    @property
    def next_step(self) -> str | None:
        return next((name for name in ORDER if name not in self.outputs), None)


SESSIONS: "OrderedDict[str, Session]" = OrderedDict()


class StepError(Exception):
    """A request the session cannot serve (unknown session, out-of-order step)."""


def new_session(pdf: Path) -> dict:
    """Start a session for one PDF. Nothing runs yet."""
    session_id = uuid.uuid4().hex
    SESSIONS[session_id] = Session(pdf=pdf)
    while len(SESSIONS) > MAX_SESSIONS:
        SESSIONS.popitem(last=False)
    return {"session_id": session_id, "filename": pdf.name, "next": ORDER[0]}


def claim(session_id: str, name: str) -> Session:
    """Check that `name` is the step this session runs next, and mark it running."""
    session = SESSIONS.get(session_id)
    if session is None:
        raise StepError("This step-by-step session has expired. Start again.")
    if session.busy:
        raise StepError("A step is already running.")
    if name != session.next_step:
        raise StepError(f"Run the steps in order: next is {session.next_step or 'nothing — all done'}.")
    session.busy = True
    return session


def run_step(session: Session, name: str) -> dict:
    """Run one component on the previous step's output. Called on a job thread."""
    try:
        previous = None if name == "converter" else session.outputs[ORDER[ORDER.index(name) - 1]]
        inputs = {"sources": [str(session.pdf)]} if previous is None else {"documents": previous}

        # recreate_table matches ingest_pdf(). The store only connects when the writer uses
        # it, so for the first two steps this opens and closes nothing.
        with open_store(recreate_table=True) as store:
            component = build_pipeline(store).remove_component(name)
            solo = Pipeline()
            solo.add_component(name, component)
            output = solo.run({name: inputs})[name]

        if name == "converter":
            documents = output["documents"]
            session.outputs[name] = documents
            session.example = pick_example(documents)
            stats = converter_stats(documents)
            session.pages = stats["pages"]
            result = converter_view(session, documents, stats)
        elif name == "embedder":
            documents = output["documents"]
            session.outputs[name] = documents
            result = embedder_view(session, previous, documents)
        else:
            session.outputs[name] = []
            result = writer_view(session, previous, output)

        return {"step": name, "next": session.next_step, **result}
    finally:
        session.busy = False


# ------------------------------------------------------------------ examples
# Each step returns {"diagram": {in, op, out}, "example": {"input", "output"}}. The diagram
# boxes say what flows (type and count); the example is one real chunk.


def pick_example(documents: list[Document]) -> int:
    """The chunk to follow: the first ordinary paragraph of body text — past the title
    page, not a table, a typical length. Easy to read, and its row is easy to recognise.
    A numbered section ("1. Introduction") is preferred: front matter such as a journal's
    letter-spaced "a b s t r a c t" heading is accurate but reads like a glitch."""
    def plain(doc: Document) -> bool:
        meta, size = doc.meta, len(doc.content or "")
        return (meta.get("page_number", 0) > 1 and not meta.get("has_table")
                and bool(meta.get("section")) and 400 <= size <= 1400)

    numbered = (i for i, d in enumerate(documents) if plain(d) and d.meta["section"][:1].isdigit())
    anywhere = (i for i, d in enumerate(documents) if plain(d))
    return next(numbered, next(anywhere, 0))


def document_view(documents: list[Document], index: int) -> dict:
    doc = documents[index]
    content = doc.content or ""
    vector = [round(float(x), 4) for x in doc.embedding] if doc.embedding is not None else None
    return {"kind": "document", "index": index, "of": len(documents), "id": doc.id,
            "chars": len(content), "content": content[:EXCERPT_CHARS],
            "truncated": len(content) > EXCERPT_CHARS, "meta": doc.meta,
            "embedding": vector}


def converter_stats(documents: list[Document]) -> dict:
    pages = [d.meta.get("page_end") or d.meta.get("page_number") or 0 for d in documents]
    return {
        "pages": max(pages) if pages else 0,
        "sections": len({d.meta.get("section") for d in documents if d.meta.get("section")}),
        "table_chunks": sum(1 for d in documents if d.meta.get("has_table")),
    }


def size_text(n: int) -> str:
    return f"{n / 1048576:.1f} MB" if n > 1048576 else f"{round(n / 1024)} KB"


def converter_view(session: Session, documents: list[Document], stats: dict) -> dict:
    pdf, count = session.pdf, len(documents)
    return {
        "diagram": {
            "in": {"icon": "pdf", "title": "PDF file",
                   "lines": [pdf.name, f"{stats['pages']} pages · {size_text(pdf.stat().st_size)}"]},
            "op": {"title": "Split into chunks", "lines": ["reads headings, paragraphs, tables",
                                                          "chunks of a few paragraphs each"]},
            "out": {"icon": "docs", "title": f"{count} chunks",
                    "lines": ["text + metadata (page, section…)",
                              f"{stats['sections']} sections · {stats['table_chunks']} chunks with tables",
                              "no vector yet"]},
        },
        "example": {
            "input": {"kind": "file", "name": pdf.name, "pages": stats["pages"],
                      "size": size_text(pdf.stat().st_size)},
            "output": document_view(documents, session.example),
        },
    }


def embedder_view(session: Session, before: list[Document], after: list[Document]) -> dict:
    count, dim = len(after), len(after[0].embedding) if after and after[0].embedding else 0
    return {
        "diagram": {
            "in": {"icon": "docs", "title": f"{count} chunks", "lines": ["text + metadata", "no vector yet"]},
            "op": {"title": "Embedding model", "lines": [f"{settings.EMBED_MODEL}, runs on this machine",
                                                         "nothing is sent off the host"]},
            "out": {"icon": "vectors", "title": f"{count} chunks",
                    "lines": ["text + metadata unchanged", f"+ a vector of {dim} numbers each"]},
        },
        "example": {"input": document_view(before, session.example),
                    "output": document_view(after, session.example)},
    }


def writer_view(session: Session, before: list[Document], output: dict) -> dict:
    written, example = output["documents_written"], before[session.example]
    try:
        row = {"kind": "row", **sample_sql.row(example.id)}
    except Exception as error:  # the write succeeded; only the read-back failed
        row = {"kind": "row", "error": f"{type(error).__name__}: {error}"}
    return {
        "diagram": {
            "in": {"icon": "vectors", "title": f"{len(before)} chunks", "lines": ["text + metadata", "+ vector"]},
            "op": {"title": "Write to Db2", "lines": [f"DROP + CREATE TABLE {settings.DB2_TABLE}",
                                                      "then one INSERT per chunk"]},
            "out": {"icon": "db", "title": f"{written} rows, one per chunk",
                    "lines": ["ID VARCHAR · CONTENT CLOB", "META BLOB (holds BSON)",
                              "EMBEDDING VECTOR(384, FLOAT32)"]},
        },
        "example": {"input": document_view(before, session.example), "output": row},
        "documents_written": written, "table": settings.DB2_TABLE,
    }
