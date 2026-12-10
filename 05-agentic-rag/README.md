# Agentic RAG

[← Db2 AI Cookbook](../README.md)

> Give the retrieval loop a judgement step. The agent grades what came back, and when the
> documents don't answer the question it rewrites the query and tries again — instead of
> confidently answering from the wrong context.

![Db2](https://img.shields.io/badge/Db2-12.1.2%2B-054ada)
![Python](https://img.shields.io/badge/Python-3.12%2B-blue)
![Status](https://img.shields.io/badge/purpose-learning%20%2F%20reference-success)

Plain [RAG](../04-rag/) is a straight line: embed the question, take the top *k* chunks, answer
from them. It has no way to notice that the top *k* were useless — a vague query, an unlucky
embedding, a corpus that doesn't cover the topic — so it answers anyway, from bad context.

Agentic RAG adds a loop:

```mermaid
flowchart TD
    Q["question"] --> R["retrieve from Db2"]
    R --> G{"agent grades<br/>the documents"}
    G -->|relevant| A["answer from them"]
    G -->|not relevant| W["rewrite the query"]
    W -->|"up to twice"| R
    G -->|"still not relevant"| N["say the documents<br/>don't cover it"]
```

The same language model that writes the answer also judges whether it *should* — which costs an
extra call or two, and buys a system that degrades honestly instead of hallucinating.

> **What runs where:** embeddings are generated **locally** with
> `granite-embedding-30m-english` via `llama-cpp-python`; the agent's language model is **hosted
> watsonx.ai**, so a `WATSONX_APIKEY` is required. Despite the recipe folder name, this is not a
> fully local stack.

## Recipes

| Recipe | Orchestration | Agent behaviour | Form  | Last checked |
|---|---|---|---|---|
| [langgraph-local-models](langgraph-local-models/) | [LangGraph](https://langchain-ai.github.io/langgraph/) over the `langchain-db2` connector | grade retrieved docs · rewrite the query · retry, then say so if the documents do not cover it | a notebook prototype **and** the same pipeline split into two FastAPI services plus a gateway  | ✅ 2026-07-29 |

Embeddings run locally on CPU — `granite-embedding-30m-english` through
[llama.cpp](https://github.com/ggml-org/llama.cpp) — while the agent's reasoning and answers come
from **hosted watsonx.ai** (`ibm/granite-4-h-small`). You need a `WATSONX_APIKEY`; the
embedding half costs nothing.

## Two lessons in one recipe

The recipe is worth reading in order, because it makes the same pipeline twice:

1. **`prototype/agent.ipynb`** — the whole agent loop in one notebook, top to bottom. This is where you learn what the graph actually does.
2. **`ingestion-api/`, `search-api/`, `gateway-api/`** — that same logic pulled apart into an ingestion service and a search service, plus a gateway that runs both in one process.

The second half is the part most RAG tutorials skip: what the notebook has to become before
anything else can call it.

## Prerequisites

**Db2 ≥ 12.1.2** for the `VECTOR` type, plus one GGUF embedding model you download once (~34 MB), Python
3.13+ for the services, and a `uv`-managed virtualenv per service. The recipe README covers all of it.

## Quick start

- **[langgraph-local-models →](langgraph-local-models/README.md)** — start with the prototype notebook, then bring up the gateway.

## Module layout

```
05-agentic-rag/
├── langgraph-local-models/   # LangGraph agent loop: notebook prototype + FastAPI services
└── README.md                 # you are here
```
