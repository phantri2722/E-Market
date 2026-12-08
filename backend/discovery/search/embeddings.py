import hashlib
import logging
import os
from collections import OrderedDict
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from threading import Lock
from time import monotonic
from typing import Protocol

import numpy as np
from numpy.typing import NDArray

MODEL_ID = "sentence-transformers/all-MiniLM-L6-v2"
MODEL_REVISION = "1110a243fdf4706b3f48f1d95db1a4f5529b4d41"
MODEL_VERSION = f"{MODEL_ID}@{MODEL_REVISION}:mean256-v1"
DIMENSIONS = 384
MAX_TOKENS = 256
QUERY_TIMEOUT = 0.25
# Repeated queries (popular searches, preview keystrokes) reuse their vector instead of queueing for the
# single inference thread. Set EMARKET_QUERY_CACHE_SIZE=0 to disable, e.g. for a baseline load test.
QUERY_CACHE_SIZE = 2048

VectorBatch = NDArray[np.float32]
logger = logging.getLogger(__name__)


class TextEncoder(Protocol):
    def encode(self, texts: list[str]) -> VectorBatch: ...


def embedding_text(title: str, category_name: str, brand: str | None, description: str) -> str | None:
    title, category_name, description = (" ".join(value.split()) for value in (title, category_name, description))
    if not (title and category_name and description):
        return None
    brand = " ".join(brand.split()) if brand else ""
    return "\n".join(value for value in (title, category_name, brand, description) if value)


def input_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def normalize_vectors(vectors: VectorBatch) -> VectorBatch:
    vectors = np.asarray(vectors, dtype=np.float32)
    if vectors.ndim != 2 or vectors.shape[1] != DIMENSIONS:
        raise ValueError("Unexpected MiniLM vector shape")
    norms = np.linalg.norm(vectors, axis=1, keepdims=True)
    if not np.isfinite(norms).all() or np.any(norms == 0):
        raise ValueError("MiniLM returned an invalid vector")
    return vectors / norms


class MiniLMEncoder:
    def __init__(self, *, download: bool = False) -> None:
        from huggingface_hub import hf_hub_download
        from onnxruntime import InferenceSession, SessionOptions
        from tokenizers import Tokenizer

        cache = os.environ.get(
            "EMARKET_MODEL_CACHE", str(Path(__file__).resolve().parents[3] / ".cache" / "minilm")
        )
        options = dict(repo_id=MODEL_ID, revision=MODEL_REVISION, cache_dir=cache,
                       local_files_only=not download, token=False)
        self._tokenizer = Tokenizer.from_file(hf_hub_download(filename="tokenizer.json", **options))
        self._tokenizer.enable_truncation(max_length=MAX_TOKENS)
        self._tokenizer.enable_padding(pad_id=0, pad_token="[PAD]")

        session_options = SessionOptions()
        session_options.intra_op_num_threads = min(4, os.cpu_count() or 1)
        session_options.inter_op_num_threads = 1
        self._model = InferenceSession(
            hf_hub_download(filename="onnx/model.onnx", **options),
            sess_options=session_options,
            providers=["CPUExecutionProvider"],
        )
        self._inputs = {input_.name for input_ in self._model.get_inputs()}

    def encode(self, texts: list[str]) -> VectorBatch:
        tokens = self._tokenizer.encode_batch(texts)
        mask = np.asarray([token.attention_mask for token in tokens], dtype=np.int64)
        inputs = {
            "input_ids": np.asarray([token.ids for token in tokens], dtype=np.int64),
            "attention_mask": mask,
            "token_type_ids": np.asarray([token.type_ids for token in tokens], dtype=np.int64),
        }
        (hidden,) = self._model.run(["last_hidden_state"], {
            name: value for name, value in inputs.items() if name in self._inputs
        })
        weights = mask[..., None].astype(np.float32)
        pooled = (hidden * weights).sum(axis=1) / weights.sum(axis=1)
        return normalize_vectors(pooled)


class BoundedQueryEncoder:
    def __init__(
        self,
        load: Callable[[], TextEncoder] = MiniLMEncoder,
        *,
        timeout: float = QUERY_TIMEOUT,
        cache_size: int | None = None,
    ) -> None:
        self._load = load
        self._cache_size = (int(os.environ.get("EMARKET_QUERY_CACHE_SIZE", QUERY_CACHE_SIZE))
                            if cache_size is None else cache_size)
        self._cache: OrderedDict[str, VectorBatch] = OrderedDict()
        self._queries = 0
        self._cache_hits = 0
        self._timeout = timeout
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="minilm-query")
        self._loading: Future[TextEncoder] | None = None
        self._pending: Future[VectorBatch] | None = None
        self._retry_after = 0.0
        self._next_report = 0.0
        self._fallbacks = 0
        self._lock = Lock()

    def _load_if_needed(self) -> Future[TextEncoder] | None:
        if self._loading is None and monotonic() >= self._retry_after:
            self._loading = self._executor.submit(self._load)
        return self._loading

    def warm(self) -> Future[TextEncoder] | None:
        with self._lock:
            return self._load_if_needed()

    def _encode(self, encoder: TextEncoder, query: str) -> VectorBatch:
        vector = normalize_vectors(encoder.encode([query]))[0]
        vector.setflags(write=False)
        if self._cache_size > 0:
            # Runs on the inference thread, so a result that arrives after its caller timed out still
            # serves the next identical query.
            with self._lock:
                self._cache[query] = vector
                self._cache.move_to_end(query)
                while len(self._cache) > self._cache_size:
                    self._cache.popitem(last=False)
        return vector

    def stats(self) -> dict[str, int]:
        with self._lock:
            return {"queries": self._queries, "cache_hits": self._cache_hits,
                    "semantic_fallbacks": self._fallbacks, "cache_entries": len(self._cache),
                    "cache_size": self._cache_size}

    def _record_failure(self, exc: Exception) -> None:
        self._retry_after = monotonic() + 5
        logger.warning("Query embedding unavailable (%s). Using keyword ranking.", type(exc).__name__)

    def embed(self, query: str, *, timeout: float | None = None) -> VectorBatch | None:
        with self._lock:
            self._queries += 1
            cached = self._cache.get(query)
            if cached is not None:
                self._cache.move_to_end(query)
                self._cache_hits += 1
                return cached
        vector = self._embed(query, self._timeout if timeout is None else timeout)
        with self._lock:
            if vector is None:
                self._fallbacks += 1
            if monotonic() >= self._next_report:
                model = self._loading
                ready = bool(model and model.done() and not model.cancelled() and model.exception() is None)
                logger.info("search_query_encoder ready=%s semantic_fallbacks_total=%d", ready, self._fallbacks)
                self._next_report = monotonic() + 15
        return vector

    def _embed(self, query: str, timeout: float) -> VectorBatch | None:
        with self._lock:
            if self._pending is not None and not self._pending.done():
                return None
            if monotonic() < self._retry_after:
                return None
            model = self._load_if_needed()
            if model is None or not model.done():
                return None
            try:
                encoder = model.result()
            except Exception as exc:
                self._loading = None
                self._record_failure(exc)
                return None
            task = self._executor.submit(self._encode, encoder, query)
            self._pending = task
        try:
            return task.result(timeout=timeout)
        except TimeoutError:
            # The inference thread still owns the slot until it finishes.
            return None
        except Exception as exc:
            with self._lock:
                self._record_failure(exc)
            return None

    def close(self) -> None:
        self._executor.shutdown(wait=False, cancel_futures=True)
