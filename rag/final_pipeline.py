import hashlib
import json
import shutil

from pathlib import Path

import faiss

from llama_index.core import (
    Document,
    Settings,
    StorageContext,
    VectorStoreIndex,
    load_index_from_storage,
)

from llama_index.core.node_parser import SentenceSplitter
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
)

from rag.loader import load_subject_documents

# ==========================================
# 1. MODEL SETUP
# ==========================================


def setup_model():
    Settings.embed_model = HuggingFaceEmbedding(model_name=EMBEDDING_MODEL)


# ==========================================
# 2. SUBJECT PATHS
# ==========================================


def get_subject_store(subject):

    if subject not in SUBJECTS:
        raise ValueError(
            f"Unknown subject: {subject}. " f"Available subjects: {SUBJECTS}"
        )

    return STORES_DIR / subject


def get_manifest_path(subject):

    return get_subject_store(subject) / "manifest.json"


# ==========================================
# 3. SOURCE HASHING
# ==========================================


def calculate_hash(text):

    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def create_manifest(documents):

    manifest = {}

    for document in documents:

        source_id = document["source_id"]

        manifest[source_id] = {
            "source": document["source"],
            "hash": calculate_hash(document["text"]),
        }

    return manifest


def read_manifest(subject):

    path = get_manifest_path(subject)

    if not path.exists():
        return {}

    return json.loads(path.read_text(encoding="utf-8"))


def save_manifest(subject, manifest):

    path = get_manifest_path(subject)

    path.parent.mkdir(parents=True, exist_ok=True)

    path.write_text(
        json.dumps(manifest, indent=4, ensure_ascii=False), encoding="utf-8"
    )


# ==========================================
# 4. LOAD DOCUMENTS FOR A SUBJECT
# ==========================================


def get_documents(subject):

    subject_dir = SOURCES_DIR / subject

    return load_subject_documents(
        subject_dir=subject_dir, shared_dir=SHARED_SOURCES_DIR
    )


def convert_to_llama_documents(documents, subject):

    result = []

    for item in documents:

        result.append(
            Document(
                text=item["text"],
                metadata={
                    "source": item["source"],
                    "source_id": item["source_id"],
                    "subject": subject,
                },
            )
        )

    return result


# ==========================================
# 5. LOAD EXISTING INDEX
# ==========================================


def load_index(subject):

    setup_model()

    store_path = get_subject_store(subject)

    if not store_path.exists():
        raise FileNotFoundError(f"No index found for {subject}. " f"Build it first.")

    vector_store = FaissVectorStore.from_persist_dir(str(store_path))

    storage_context = StorageContext.from_defaults(
        vector_store=vector_store, persist_dir=str(store_path)
    )

    index = load_index_from_storage(storage_context)

    print(f"Loaded index for: {subject}")

    return index


# ==========================================
# 6. BUILD OR UPDATE SUBJECT INDEX
# ==========================================


def build_index(subject, force_rebuild=False):

    if subject not in SUBJECTS:
        raise ValueError(f"Unsupported subject: {subject}")

    setup_model()

    print(f"\nBuilding RAG index for: {subject}")

    # Load subject sources + shared sources
    raw_documents = get_documents(subject)

    if not raw_documents:
        raise ValueError(f"No sources found for subject: {subject}")

    current_manifest = create_manifest(raw_documents)
    old_manifest = read_manifest(subject)

    store_path = get_subject_store(subject)

    store_exists = store_path.exists() and (store_path / "index_store.json").exists()

    old_ids = set(old_manifest.keys())
    current_ids = set(current_manifest.keys())

    changed_ids = {
        source_id
        for source_id in old_ids & current_ids
        if old_manifest[source_id]["hash"] != current_manifest[source_id]["hash"]
    }

    new_ids = current_ids - old_ids
    removed_ids = old_ids - current_ids

    # Decide whether to rebuild or update
    must_rebuild = (
        force_rebuild or not store_exists or bool(changed_ids) or bool(removed_ids)
    )

    if must_rebuild:

        print("Creating a fresh index...")

        if store_path.exists():
            shutil.rmtree(store_path)

        documents = convert_to_llama_documents(raw_documents, subject)

        splitter = SentenceSplitter(chunk_size=CHUNK_SIZE, chunk_overlap=CHUNK_OVERLAP)

        dimension = len(Settings.embed_model.get_text_embedding("dimension check"))

        faiss_index = faiss.IndexFlatL2(dimension)

        vector_store = FaissVectorStore(faiss_index=faiss_index)

        storage_context = StorageContext.from_defaults(vector_store=vector_store)

        index = VectorStoreIndex.from_documents(
            documents,
            storage_context=storage_context,
            transformations=[splitter],
            show_progress=True,
        )

        store_path.mkdir(parents=True, exist_ok=True)

        index.storage_context.persist(persist_dir=str(store_path))

        save_manifest(subject, current_manifest)

        print("Index created successfully!")

        return index

    # No new sources
    if not new_ids:

        print("No new or changed sources found.")
        print("Using the existing index.")

        return load_index(subject)

    # Add only new documents
    print("New sources detected:", len(new_ids))

    new_documents = [item for item in raw_documents if item["source_id"] in new_ids]

    documents = convert_to_llama_documents(new_documents, subject)

    splitter = SentenceSplitter(chunk_size=CHUNK_SIZE, chunk_overlap=CHUNK_OVERLAP)

    new_nodes = splitter.get_nodes_from_documents(documents)

    index = load_index(subject)

    index.insert_nodes(new_nodes)

    index.storage_context.persist(persist_dir=str(store_path))

    save_manifest(subject, current_manifest)

    print("New sources added successfully!")

    return index


# ==========================================
# 7. RETRIEVAL
# ==========================================


def retrieve(query, subject, index=None, top_k=TOP_K):

    if index is None:
        index = load_index(subject)

    retriever = index.as_retriever(similarity_top_k=top_k)

    results = retriever.retrieve(query)

    retrieved_chunks = []

    for result in results:

        retrieved_chunks.append(
            {
                "text": result.node.get_content(),
                "source": result.node.metadata.get("source"),
                "subject": result.node.metadata.get("subject"),
                "score": result.score,
            }
        )

    return retrieved_chunks


# ==========================================
# 8. QUICK TEST
# ==========================================

if __name__ == "__main__":

    subject = input("Enter subject (python, machine_learning, deep_learning ...): ")
    index = build_index(subject)

    question = "How do we define a function in Python?"

    results = retrieve(query=question, subject=subject, index=index)

    print("\nQuestion:", question)

    for number, result in enumerate(results, start=1):

        print(f"\nResult {number}")
        print("Subject:", result["subject"])
        print("Source:", result["source"])
        print("Text:", result["text"][:500])


# Then run the following command to test the retrieval: python -m rag.final_pipeline
