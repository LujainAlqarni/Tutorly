"""Subject-specific RAG pipeline: FAISS dense retrieval + BM25 + RRF + reranking."""

import hashlib
import os
import sys

# macOS FAISS and PyTorch wheels can load separate OpenMP runtimes. Their
# concurrent worker pools crashed during real embedding acceptance tests.
# Set the default before importing either library; retain an explicit user override.
if sys.platform == "darwin":
    os.environ.setdefault("OMP_NUM_THREADS", "1")
import json
import pickle
import re
import shutil
from pathlib import Path

import faiss
from rank_bm25 import BM25Okapi
from sentence_transformers import CrossEncoder

from llama_index.core import (
    Document,
    Settings,
    StorageContext,
    VectorStoreIndex,
    load_index_from_storage,
)
from llama_index.core.node_parser import SentenceSplitter
from llama_index.core.schema import TextNode
from llama_index.embeddings.huggingface import HuggingFaceEmbedding
from llama_index.vector_stores.faiss import FaissVectorStore

from rag.config import (
    BASE_DIR,
    SOURCES_DIR,
    SHARED_SOURCES_DIR,
    STORES_DIR,
    SUBJECTS,
    EMBEDDING_MODEL,
    CHUNK_SIZE,
    CHUNK_OVERLAP,
    TOP_K,
    DENSE_CANDIDATES,
    BM25_CANDIDATES,
    RRF_K,
    HYBRID_SEARCH_ENABLED,
    RERANKING_ENABLED,
    RERANKER_MODEL,
    RERANKER_DEVICE,
    INDEX_SCHEMA_VERSION,
)
from rag.loader import load_subject_documents

_EMBED_MODEL_NAME = None
_RERANKER = None
_SNAPSHOT_MODELS = {}


def setup_model():
    """Load the configured local embedding model on CPU."""
    global _EMBED_MODEL_NAME
    if _EMBED_MODEL_NAME != EMBEDDING_MODEL:
        Settings.embed_model = HuggingFaceEmbedding(
            model_name=EMBEDDING_MODEL, device="cpu"
        )
        _EMBED_MODEL_NAME = EMBEDDING_MODEL
    return Settings.embed_model


def get_subject_store(subject, store_dir=None):
    if subject not in SUBJECTS and store_dir is None:
        raise ValueError(f"Unknown subject: {subject}. Available subjects: {SUBJECTS}")
    return Path(store_dir) if store_dir is not None else STORES_DIR / subject


def get_manifest_path(subject, store_dir=None):
    return get_subject_store(subject, store_dir) / "manifest.json"


def get_bm25_path(subject, store_dir=None):
    return get_subject_store(subject, store_dir) / "bm25_store.pkl"


def calculate_hash(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _config_signature():
    payload = {
        "schema": INDEX_SCHEMA_VERSION,
        "embedding_model": EMBEDDING_MODEL,
        "chunk_size": CHUNK_SIZE,
        "chunk_overlap": CHUNK_OVERLAP,
    }
    return calculate_hash(json.dumps(payload, sort_keys=True))


def create_manifest(documents):
    manifest = {}
    for document in documents:
        source_id = document["source_id"]
        manifest[source_id] = {
            "source": document["source"],
            "hash": calculate_hash(document["text"]),
        }
    return manifest


def read_manifest(subject, store_dir=None):
    path = get_manifest_path(subject, store_dir)
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {}


def save_manifest(subject, manifest, store_dir=None):
    path = get_manifest_path(subject, store_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(manifest, indent=4, ensure_ascii=False), encoding="utf-8"
    )


def get_documents(subject):
    if subject not in SUBJECTS:
        raise ValueError(f"Unsupported subject: {subject}")
    return load_subject_documents(
        subject_dir=SOURCES_DIR / subject, shared_dir=SHARED_SOURCES_DIR
    )


def convert_to_llama_documents(documents, subject):
    return [
        Document(
            text=item["text"],
            metadata={
                "source": item["source"],
                "source_id": item["source_id"],
                "subject": subject,
            },
        )
        for item in documents
    ]


def _tokenize(text):
    # English-oriented tokenizer; keeps technical tokens such as C++, train_test_split.
    return re.findall(r"[a-zA-Z0-9_+#.-]+", text.lower())


def _build_bm25_store(nodes, subject, store_dir=None):
    payload = [
        {
            "id": node.node_id,
            "text": node.get_content(),
            "metadata": dict(node.metadata),
        }
        for node in nodes
    ]
    tokenized = [_tokenize(item["text"]) for item in payload]
    bm25_data = {"nodes": payload, "tokenized_corpus": tokenized}
    path = get_bm25_path(subject, store_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("wb") as file:
        pickle.dump(bm25_data, file, protocol=pickle.HIGHEST_PROTOCOL)


def _load_bm25_store(subject, store_dir=None):
    path = get_bm25_path(subject, store_dir)
    if not path.exists():
        raise FileNotFoundError(
            f"BM25 index for '{subject}' is missing. Rebuild with build_index(..., force_rebuild=True)."
        )
    with path.open("rb") as file:
        data = pickle.load(file)
    retriever = BM25Okapi(data["tokenized_corpus"])
    return data["nodes"], retriever


def _make_stable_nodes(documents):
    splitter = SentenceSplitter(
        chunk_size=CHUNK_SIZE,
        chunk_overlap=CHUNK_OVERLAP,
    )
    nodes = splitter.get_nodes_from_documents(documents)
    for node in nodes:
        source_id = node.metadata.get("source_id", "")
        text_hash = calculate_hash(node.get_content())
        node.id_ = calculate_hash(f"{source_id}|{text_hash}")
    return nodes


def _build_faiss_index(nodes):
    dimension = len(Settings.embed_model.get_text_embedding("dimension check"))
    faiss_index = faiss.IndexFlatL2(dimension)
    vector_store = FaissVectorStore(faiss_index=faiss_index)
    storage_context = StorageContext.from_defaults(vector_store=vector_store)
    index = VectorStoreIndex(
        nodes,
        storage_context=storage_context,
        show_progress=True,
    )
    return index


def load_index(subject, *, store_dir=None):
    """Load the subject's persisted FAISS index after validating its config."""
    store_path = get_subject_store(subject, store_dir)
    manifest = read_manifest(subject, store_dir)
    if not (store_path / "index_store.json").exists():
        raise FileNotFoundError(f"No index found for {subject}. Build it first.")
    if store_dir is None and manifest.get("_index_config") != _config_signature():
        raise RuntimeError(
            f"The saved index for '{subject}' was built with a different embedding/chunk configuration. "
            "Run build_index(subject, force_rebuild=True) before retrieval."
        )

    # Immutable prepared snapshots carry their embedding model, including when a
    # newer active subject version uses another profile. Never query an old index
    # with embeddings from a different model.
    model = manifest.get('_index_profile', {}).get('embedding_model')
    if store_dir is not None and (not isinstance(model, str) or not model.strip()):
        raise ValueError('Prepared index has no embedding model profile')
    if model and model != EMBEDDING_MODEL:
        if model not in _SNAPSHOT_MODELS:
            _SNAPSHOT_MODELS[model] = HuggingFaceEmbedding(model_name=model, device='cpu')
        embed_model = _SNAPSHOT_MODELS[model]
    else:
        embed_model = setup_model()
    vector_store = FaissVectorStore.from_persist_dir(str(store_path))
    storage_context = StorageContext.from_defaults(
        vector_store=vector_store, persist_dir=str(store_path)
    )
    index = load_index_from_storage(storage_context, embed_model=embed_model)
    print(f"Loaded index for: {subject}")
    return index


def build_index(subject, force_rebuild=False, *, documents=None, store_dir=None):
    """Build or safely reuse a subject index.

    Any source change triggers a full rebuild so FAISS and BM25 remain synchronized.
    If no source/config change exists, the persisted indexes are reused.
    """
    if subject not in SUBJECTS and not (store_dir is not None and documents is not None):
        raise ValueError(f"Unsupported subject: {subject}")

    setup_model()
    print(f"\nBuilding RAG index for: {subject} [{EMBEDDING_MODEL}]")
    raw_documents = get_documents(subject) if documents is None else documents
    if not raw_documents:
        raise ValueError(f"No sources found for subject: {subject}")

    current_manifest = create_manifest(raw_documents)
    old_manifest = read_manifest(subject, store_dir)
    store_path = get_subject_store(subject, store_dir)
    index_exists = (store_path / "index_store.json").exists()
    config_changed = old_manifest.get("_index_config") != _config_signature()
    source_changed = {
        k: v["hash"] for k, v in old_manifest.items() if not k.startswith("_")
    } != {k: v["hash"] for k, v in current_manifest.items()}

    print("\n--- INDEX DEBUG INFO ---")
    print("Index exists:", index_exists)
    print("Config changed:", config_changed)
    print("Source changed:", source_changed)

    print("Old config:", old_manifest.get("_index_config"))
    print("Current config:", _config_signature())

    old_sources = {
        k: v["hash"] for k, v in old_manifest.items() if not k.startswith("_")
    }

    new_sources = {k: v["hash"] for k, v in current_manifest.items()}

    print("Old source count:", len(old_sources))
    print("Current source count:", len(new_sources))

    print("Added sources:", set(new_sources) - set(old_sources))
    print("Deleted sources:", set(old_sources) - set(new_sources))
    print(
        "Modified sources:",
        [
            key
            for key in set(old_sources) & set(new_sources)
            if old_sources[key] != new_sources[key]
        ],
    )

    print("--- END DEBUG INFO ---\n")

    if not force_rebuild and index_exists and not config_changed and not source_changed:
        print("No source or index-configuration changes. Reusing saved indexes.")
        return load_index(subject, store_dir=store_dir)

    print("Rebuilding FAISS and BM25 indexes to keep them synchronized...")
    if store_path.exists():
        shutil.rmtree(store_path)
    store_path.mkdir(parents=True, exist_ok=True)

    documents = convert_to_llama_documents(raw_documents, subject)
    nodes = _make_stable_nodes(documents)
    if not nodes:
        raise ValueError(f"No chunks were produced for subject: {subject}")

    index = _build_faiss_index(nodes)
    index.storage_context.persist(persist_dir=str(store_path))
    _build_bm25_store(nodes, subject, store_dir)

    current_manifest["_index_config"] = _config_signature()
    current_manifest["_index_profile"] = {
        "embedding_model": EMBEDDING_MODEL,
        "chunk_size": CHUNK_SIZE,
        "chunk_overlap": CHUNK_OVERLAP,
    }
    save_manifest(subject, current_manifest, store_dir)
    print(f"Index created successfully: {len(nodes)} chunks")
    return index


def _dense_results(query, index, candidate_count):
    retriever = index.as_retriever(similarity_top_k=candidate_count)
    return retriever.retrieve(query)


def _rrf_merge(dense_results, sparse_nodes, rrf_k=RRF_K):
    """Reciprocal Rank Fusion; avoids comparing incompatible raw score scales."""
    merged = {}
    for rank, result in enumerate(dense_results, start=1):
        node = result.node
        key = node.node_id
        merged.setdefault(
            key, {"node": node, "rrf_score": 0.0, "dense_score": result.score}
        )
        merged[key]["rrf_score"] += 1.0 / (rrf_k + rank)

    for rank, item in enumerate(sparse_nodes, start=1):
        key = item["id"]
        node = TextNode(
            id_=key,
            text=item["text"],
            metadata=item["metadata"],
        )
        merged.setdefault(key, {"node": node, "rrf_score": 0.0, "dense_score": None})
        merged[key]["rrf_score"] += 1.0 / (rrf_k + rank)

    return sorted(merged.values(), key=lambda item: item["rrf_score"], reverse=True)


def _get_reranker():
    global _RERANKER
    if _RERANKER is None:
        print(f"Loading local reranker on {RERANKER_DEVICE}: {RERANKER_MODEL}")
        _RERANKER = CrossEncoder(RERANKER_MODEL, device=RERANKER_DEVICE)
    return _RERANKER


def retrieve(query, subject, index=None, top_k=TOP_K, *, store_dir=None):
    """Retrieve relevant chunks; return the same dict keys used by QuestionWriter."""
    if not query or not query.strip():
        raise ValueError("query must be a non-empty string")
    if subject not in SUBJECTS and store_dir is None:
        raise ValueError(f"Unsupported subject: {subject}")
    if index is None:
        index = load_index(subject, store_dir=store_dir)

    dense_results = _dense_results(
        query, index, DENSE_CANDIDATES if HYBRID_SEARCH_ENABLED else top_k
    )

    if HYBRID_SEARCH_ENABLED:
        bm25_nodes, bm25 = _load_bm25_store(subject, store_dir)
        sparse_scores = bm25.get_scores(_tokenize(query))
        sparse_order = sorted(
            range(len(sparse_scores)), key=lambda i: sparse_scores[i], reverse=True
        )[:BM25_CANDIDATES]
        sparse_results = [bm25_nodes[i] for i in sparse_order if sparse_scores[i] > 0]
        candidates = _rrf_merge(dense_results, sparse_results)
    else:
        candidates = [
            {"node": item.node, "rrf_score": 0.0, "dense_score": item.score}
            for item in dense_results
        ]

    if RERANKING_ENABLED and candidates:
        reranker = _get_reranker()
        pairs = [(query, item["node"].get_content()) for item in candidates]
        scores = reranker.predict(pairs, show_progress_bar=False)
        for item, score in zip(candidates, scores):
            item["rerank_score"] = float(score)
        candidates.sort(key=lambda item: item["rerank_score"], reverse=True)

    results = []
    for item in candidates[:top_k]:
        node = item["node"]
        results.append(
            {
                "text": node.get_content(),
                "source": node.metadata.get("source"),
                "subject": node.metadata.get("subject"),
                "score": item.get(
                    "rerank_score", item.get("rrf_score", item.get("dense_score"))
                ),
                "dense_score": item.get("dense_score"),
                "rrf_score": item.get("rrf_score"),
                "rerank_score": item.get("rerank_score"),
            }
        )
    return results


if __name__ == "__main__":
    selected_subject = input(f"Enter subject {SUBJECTS}: ").strip().lower()
    subject_index = build_index(selected_subject)
    question = input("Enter a retrieval query: ").strip()
    for rank, result in enumerate(
        retrieve(question, selected_subject, subject_index), start=1
    ):
        print(f"\nResult {rank} | {result['score']}")
        print("Source:", result["source"])
        print("Text:", result["text"][:1000])
