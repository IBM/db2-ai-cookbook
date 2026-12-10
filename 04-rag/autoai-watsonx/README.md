# RAG whose pattern was chosen by AutoAI

> **Last checked 2026-07-29** — *partially* verified: runs as far as submitting the AutoAI experiment, which then fails server-side with `BXNIM0415E` (see [Troubleshooting](#troubleshooting)).  
> Checked on: Db2 12.1.5.0 · RHEL 10 · Python 3.12.

[← RAG](../README.md) · [← Db2 AI Cookbook](../../README.md)

> Instead of picking the chunk size, the embedding model and the retrieval depth yourself, let
> **watsonx.ai AutoAI RAG** search that space, benchmark the candidates against your own
> questions, and hand you the winner. Then materialise the winning pattern into a Db2 `VECTOR`
> column and query it with plain SQL.

![Db2](https://img.shields.io/badge/store-Db2%2012.1.2%2B%20VECTOR-054ada)
![watsonx.ai](https://img.shields.io/badge/AutoAI%20RAG-watsonx.ai-0f62fe)

Three other recipes in this module are hand-built pipelines — you choose every parameter. This
one automates the choosing and, unlike them, comes with an **evaluation harness**: a question set,
a benchmark file, and answer-correctness scoring, so "which pattern is better" is measured rather
than assumed.

It uses two sets of documents. AutoAI picks the pattern using a page of the watsonx.ai SDK
documentation and questions about it. The pattern is then applied to published Db2 machine-learning
articles, which is what the final questions are about.

> **Verification status.** Everything up to and including experiment *submission* is verified on
> Db2 12.1.5 with watsonx.ai: credentials, data-asset upload, the optimizer run being created and
> polled. The experiment itself then failed server-side with `BXNIM0415E` (see
> [Troubleshooting](#troubleshooting)) — an environment/permissions matter, not a code defect. The
> Db2 half of the recipe has therefore not been executed end to end.

## Quick start

```bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env        # then fill in the Db2 and watsonx.ai values
jupyter lab autoai-rag.ipynb
```

> **This is the only recipe in the cookbook that cannot run from one box.** AutoAI RAG reads its
> training and evaluation data from your watsonx.ai project, so you need a project and a runtime.
> The notebook uploads the files as *data assets*; no separate Cloud Object Storage setup is needed.

The notebook downloads [`db2.ipynb`](https://github.com/IBM/db2-jupyter) on first run — that is
what provides the `%sql` magic.

## Expected output

The notebook runs in two halves.

**1 — AutoAI searches for a pattern.** It uploads the SDK page and the benchmark questions to
your watsonx.ai project, runs the experiment, then prints the best pattern it found — the chunking settings, the embedding
model, the retrieval depth and the answer-correctness score it achieved.

**2 — You rebuild that pattern against Db2.** The winning configuration is applied by hand: chunk
the articles, embed them with the chosen model, and write them into a table you own:

```sql
CREATE TABLE DB2ML_BLOGS(
  chunk     VARCHAR(1024),
  embedding VECTOR(1024, FLOAT32)
)
```

Questions are then answered with a single SQL retrieval feeding a watsonx.ai model:

```sql
SELECT CHUNK,
       VECTOR_DISTANCE(VECTOR('…query vector…', 1024, FLOAT32), EMBEDDING, EUCLIDEAN) AS DISTANCE
FROM DB2ML_BLOGS
ORDER BY DISTANCE ASC
FETCH FIRST 5 ROWS ONLY
```

> **The saved outputs of the five question cells have been cleared and need regenerating.** They
> were produced before the ordering fix described below, so they no longer match the code. Run the
> notebook with your own credentials to repopulate them.

## Concepts

### What AutoAI RAG actually automates

A RAG pipeline has a dozen knobs — chunk size, overlap, embedding model, number of chunks
retrieved, the prompt. Tuning them by hand means guessing, and most tutorials simply pick values
and move on. AutoAI RAG treats it as a search problem: it generates candidate patterns, scores
each against a benchmark you supply, and ranks them.

What you get back is a *configuration*, not a service. That is why the second half of the notebook
exists — the pattern is re-implemented against Db2, so the vectors live in your database and
retrieval is ordinary SQL.

### Lower distance means closer

`VECTOR_DISTANCE` returns a **distance**: 0 is identical, larger is further apart. Retrieval must
therefore sort **ascending**.

This is worth stating plainly because the original notebook did the opposite — it aliased the
distance as `SIMILARITY` and sorted `DESC`, which returns the *least* related chunks. The five
question cells also built the prompt from the result's column names instead of its text, so the model
never saw an article at all; several of the saved answers had degenerated into multiple-choice
quizzes. The queries here sort `ASC` and the alias is `DISTANCE`, and the prompt uses the `CHUNK` text.

### 1024 dimensions

The embedding model AutoAI selected produces 1024-dimension vectors, so the column is
`VECTOR(1024, FLOAT32)`. Change the model and that number changes with it.

---

## Appendix

### Credentials

`.env` holds the Db2 connection details plus `WATSONX_APIKEY` and `WATSONX_PROJECT`; it is
gitignored, and `.env.example` shows the shape. The `%sql` magic always connects over TCP/IP, so it
needs the lowercase Db2 keys even on the Db2 server itself, and it caches them, password included,
in `.pickle` files that the root `.gitignore` covers.

### Troubleshooting

| Symptom | Cause | Fix |
| --- | --- | --- |
| `ModelInference.txt` shrinks to ~75 bytes containing "Redirecting to v1.6.0/…" | The training corpus is scraped live from `ibm.github.io/watsonx-ai-python-sdk/fm_model_inference.html`, which now serves a **client-side redirect**. `WebBaseLoader` captures the redirect stub, not the documentation, and overwrites the file — so AutoAI would train on 75 bytes of nothing | Skip the scrape cell and keep the committed `ModelInference.txt`, or point the loader at the versioned URL it redirects to (`…/v1.6.0/fm_model_inference.html`) |
| The AutoAI experiment reaches `failed` with `BXNIM0415E … Provided API key could…` | The **training job**, running server-side, cannot authenticate back to a service. Your key can be perfectly valid for SDK calls and still fail here | Check that the project has a **watsonx.ai Runtime instance associated** and that the API key carries the permissions the training job needs. Verified: SDK-level calls (`data_assets.list()`, `AutoAI.runs()`, embeddings, generation) all succeed while the job still fails |
| `ModuleNotFoundError: tqdm` on the first import cell | `ibm_watsonx_ai.experiment` imports `tqdm` without declaring it | Already pinned in `requirements.txt` — do not remove it |
| `ModuleNotFoundError: pysqlite3` | Loaded dynamically via `__import__('pysqlite3')`, so it is invisible to dependency scanners | `pysqlite3-binary` is pinned in `requirements.txt` |
| `ModuleNotFoundError: matplotlib` midway through | pandas imports matplotlib lazily when `.plot()` is called | `matplotlib` is pinned in `requirements.txt` |
| `Model '<id>' is not supported for this environment` | watsonx retires and versions model IDs on a published lifecycle | List what your project can actually use with `client.foundation_models.get_model_specs()`; this recipe targets `meta-llama/llama-3-3-70b-instruct` and `intfloat/multilingual-e5-large` |
| `%sql` is not defined | `db2.ipynb` did not download | Fetch it from [IBM/db2-jupyter](https://github.com/IBM/db2-jupyter) into this folder |
| Answers look like quiz questions, or ignore the corpus | Retrieval returned irrelevant chunks — check the `ORDER BY` is `ASC` | Distances sort ascending; closest first. Also check the prompt is built from `top_chunks["CHUNK"]` |
| `SQL0601N  DB2ML_BLOGS already exists` | A previous run created it | Drop it before re-running the create cell |
| Vector dimension mismatch on insert | The column and the embedding model disagree | Both must be 1024 for the model used here |

### Files

```
autoai-rag.ipynb                          the recipe
questions.csv                             the five demo questions, with embeddings
benchmarking_data_ModelInference.json     the benchmark definition
ModelInference.txt                        the SDK page AutoAI trains on
output.csv                                article chunks with embeddings, for IMPORT
export/                                   db2ml_blogs_ddl.sql · mlblogs_data.csv
requirements.txt                          pinned
.env.example                              Db2 + watsonx.ai credentials template
```
