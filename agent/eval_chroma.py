"""Бонус Lab 4: постоянный индекс Chroma и сравнение с NumPy."""

import argparse
import time
from pathlib import Path
from statistics import mean

import numpy as np

CHROMA_PATH = Path(__file__).parent / "index" / "chroma"


def open_collection(index):
    """Сохраняет те же готовые эмбеддинги в Chroma; повторно их не вычисляет."""
    import chromadb

    started = time.perf_counter()
    client = chromadb.PersistentClient(path=str(CHROMA_PATH))
    # Отдельная коллекция для каждого хэша корпуса/модели/настроек.
    name = f"travel_docs_{index['hash'][:24]}"
    metadata = {
        "corpus_hash": index["hash"],
        "model": index["model"],
        "size": index["size"],
        "overlap": index["overlap"],
    }
    collection = client.get_or_create_collection(
        name=name,
        embedding_function=None,
        configuration={"hnsw": {"space": "cosine"}},
        metadata=metadata,
    )
    if any(collection.metadata.get(key) != value for key, value in metadata.items()):
        raise RuntimeError("Метаданные Chroma не соответствуют индексу")

    chunks = index["chunks"]
    current_count = collection.count()
    if current_count == len(chunks):
        state = "cache hit"
    else:
        # upsert безопасен при повторном запуске после прерванной записи.
        if chunks:
            collection.upsert(
                ids=[f"chunk_{i}" for i in range(len(chunks))],
                embeddings=index["vectors"],
                documents=[chunk["text"] for chunk in chunks],
                metadatas=[
                    {"file": chunk["file"], "title": chunk["title"]}
                    for chunk in chunks
                ],
            )
        state = "rebuilt"
    count = collection.count()
    if count != len(chunks):
        raise RuntimeError("Число записей Chroma не совпадает с NumPy-индексом")

    print(f"CHROMA: {state}, {count} chunks, "
          f"time={time.perf_counter() - started:.4f}s")
    print(f"Collection: {name}; chromadb={chromadb.__version__}")
    print(f"Persistent path: {CHROMA_PATH}")
    return collection


def numpy_rank(chunks, matrix, query_vector, limit=3):
    """Точный поиск, такой же косинус и порядок сортировки, как в rag.py."""
    if not chunks:
        return []
    vector = np.asarray(query_vector, dtype=float)
    dots = matrix @ vector
    norms = np.linalg.norm(matrix, axis=1) * np.linalg.norm(vector)
    scores = np.divide(dots, norms, out=np.zeros_like(dots), where=norms > 0)
    scores = np.clip(scores, -1.0, 1.0)
    ordering = np.argsort(-scores, kind="stable")[:limit]
    return [
        {**chunks[i], "id": f"chunk_{i}", "score": float(scores[i])}
        for i in ordering
    ]


def chroma_rank(collection, query_vector, count, limit=3):
    """Поиск по собственному эмбеддингу, без встроенной embedding function."""
    if count == 0:
        return []
    raw = collection.query(
        query_embeddings=[query_vector],
        n_results=min(limit, count),
        include=["documents", "metadatas", "distances"],
    )
    return [
        {
            "id": id_,
            "file": meta["file"],
            "title": meta["title"],
            "text": text,
            # При cosine distance: distance = 1 - cosine similarity.
            "score": float(np.clip(1.0 - distance, -1.0, 1.0)),
        }
        for id_, meta, text, distance in zip(
            raw["ids"][0],
            raw["metadatas"][0],
            raw["documents"][0],
            raw["distances"][0],
        )
    ]


def accepted(ranked, min_score):
    """Такой же порог по лучшему результату, как в search_docs."""
    if not ranked or ranked[0]["score"] < min_score:
        return []
    return ranked


def hit_at_k(rows, key, k):
    return sum(
        expected in [hit["file"] for hit in results[key][:k]]
        for expected, results in rows
    ) / len(rows)


def evaluate(index, collection):
    import rag
    from eval_search import QUESTIONS

    chunks = index["chunks"]
    matrix = np.asarray(index["vectors"], dtype=float)
    count = len(chunks)
    if not count:
        print("ОШИБКА: docs/ пуста")
        return

    # Для честного сравнения обе реализации получают одни и те же векторы запросов.
    embed_started = time.perf_counter()
    query_vectors = rag.embed([question for question, _ in QUESTIONS])
    print(f"QUERY EMBEDDINGS: {len(query_vectors)}, "
          f"time={time.perf_counter() - embed_started:.4f}s")

    rows = []
    times = {"numpy": [], "chroma": []}
    identical = 0

    for i, ((question, expected), vector) in enumerate(
        zip(QUESTIONS, query_vectors), 1
    ):
        started = time.perf_counter()
        exact = numpy_rank(chunks, matrix, vector, limit=3)
        times["numpy"].append((time.perf_counter() - started) * 1000)

        started = time.perf_counter()
        db = chroma_rank(collection, vector, count, limit=3)
        times["chroma"].append((time.perf_counter() - started) * 1000)

        results = {
            "numpy": accepted(exact, rag.MIN_SCORE),
            "chroma": accepted(db, rag.MIN_SCORE),
        }
        rows.append((expected, results))
        same = [h["id"] for h in results["numpy"]] == [h["id"] for h in results["chroma"]]
        identical += int(same)
        details = "; ".join(
            f"{name}={', '.join(h['file'] for h in hits) or 'нет'}"
            for name, hits in results.items()
        )
        print(f"Q{i}: {details}; same_top3={'YES' if same else 'NO'}; "
              f"best_numpy={exact[0]['score']:.4f}; best_chroma={db[0]['score']:.4f}")

    print("\n| Метод | hit@1 | hit@3 | Среднее время поиска, мс |")
    print("|---|---:|---:|---:|")
    for name in ("numpy", "chroma"):
        h1, h3 = hit_at_k(rows, name, 1), hit_at_k(rows, name, 3)
        print(f"| {name} | {h1:.0%} | {h3:.0%} | {mean(times[name]):.3f} |")
    print(f"Одинаковый порядок top-3: {identical}/{len(rows)} "
          "(два пустых результата считаются совпадением)")
    print("Время поиска не включает вычисление эмбеддингов, "
          "построение индекса и открытие базы.")


def main():
    import rag

    parser = argparse.ArgumentParser(description="Сравнение Chroma и NumPy")
    parser.add_argument("--index-only", action="store_true",
                        help="Только открыть/создать постоянную коллекцию")
    args = parser.parse_args()

    print(f"CHROMA EVAL: model={rag.EMBED_MODEL}; size={rag.CHUNK_SIZE}; "
          f"overlap={rag.CHUNK_OVERLAP}; MIN_SCORE={rag.MIN_SCORE}")
    index = rag.load_or_build_index()
    collection = open_collection(index)
    if not args.index_only:
        evaluate(index, collection)


if __name__ == "__main__":
    main()
