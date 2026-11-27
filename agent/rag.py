"""Лабораторная №4: семантический поиск (шаги 1–4)."""
import argparse
import hashlib
import json
import os
import re
import time
from pathlib import Path

import numpy as np
from dotenv import load_dotenv
from openai import OpenAI

load_dotenv(Path(__file__).parent / ".env")

EMBED_MODEL = os.getenv("EMBED_MODEL", "bge-m3")
DOCS_DIR = Path(__file__).parent / "workspace" / "docs"
INDEX_PATH = Path(__file__).parent / "index" / "docs_index.json"
CHUNK_SIZE = 800
CHUNK_OVERLAP = 150
MIN_SCORE = float(os.getenv("RAG_MIN_SCORE", "0.50"))
SNIPPET_CHARS = 400
HEADING = re.compile(r"^\s{0,3}(#{1,3})[ \t]+(.+?)\s*$")


def embed(texts: list[str]) -> list[list[float]]:
    if not texts:
        return []
    client = OpenAI(
        base_url=os.getenv("EMBED_BASE_URL", "http://localhost:11434/v1"),
        api_key=os.getenv("EMBED_API_KEY", "ollama"),
        timeout=120,
    )
    response = client.embeddings.create(model=EMBED_MODEL, input=texts)
    return [item.embedding for item in sorted(response.data, key=lambda item: item.index)]


def cosine(a: list[float], b: list[float]) -> float:
    a, b = np.asarray(a, dtype=float), np.asarray(b, dtype=float)
    norm = np.linalg.norm(a) * np.linalg.norm(b)
    return float(np.dot(a, b) / norm) if norm else 0.0


PAIRS = [
    ("Перефраз", "Контроль расходов", "Отслеживание трат"),
    ("Перефраз", "Список вещей для поездки", "Перечень предметов для сборов"),
    ("Общее слово", "Курс валюты", "Курс лекций"),
    ("Общее слово", "Билет на самолёт", "Экзаменационный билет"),
    ("Не связанные", "Пересчёт бюджета", "Рецепт яблочного пирога"),
    ("Не связанные", "Отметить посещённое место", "Ремонт стиральной машины"),
]


def demo() -> None:
    vectors = embed([text for _, a, b in PAIRS for text in (a, b)])
    print(f"Модель: {EMBED_MODEL}")
    print(f"Размерность: {len(vectors[0])}")
    if EMBED_MODEL.split(":")[0] == "bge-m3":
        assert all(len(v) == 1024 for v in vectors)
    print("| Тип пары | Фраза 1 | Фраза 2 | Cosine |")
    print("|---|---|---|---:|")
    for i, (kind, a, b) in enumerate(PAIRS):
        print(f"| {kind} | {a} | {b} | {cosine(vectors[2*i], vectors[2*i+1]):.4f} |")


def markdown_sections(text: str, default_title: str):
    """Разбивает Markdown на непустые разделы по заголовкам #, ##, ###."""
    title = default_title
    lines = []
    fence = None

    for line in text.splitlines():
        fence_match = re.match(r"^ {0,3}(`{3,}|~{3,})", line)
        if fence_match:
            marker = fence_match.group(1)
            if fence is None:
                fence = marker
            elif marker[0] == fence[0] and len(marker) >= len(fence):
                fence = None
            lines.append(line)
            continue

        match = HEADING.match(line) if fence is None else None
        if match:
            body = "\n".join(lines).strip()
            if body:
                yield title, body
            title = re.sub(r"[ \t]+#+$", "", match.group(2)).strip()
            lines = []
        else:
            lines.append(line)

    body = "\n".join(lines).strip()
    if body:
        yield title, body


def split_windows(text: str, size: int, overlap: int):
    """Нарезает текст окнами с точным перекрытием в символах."""
    if size <= 0 or not 0 <= overlap < size:
        raise ValueError("Требуется size > 0 и 0 <= overlap < size")

    start = 0
    while start < len(text):
        end = min(start + size, len(text))
        yield text[start:end]
        if end == len(text):
            break
        start = end - overlap


def chunk_markdown(path, size=CHUNK_SIZE, overlap=CHUNK_OVERLAP):
    """Возвращает фрагменты документа: file, title, text."""
    path = Path(path)
    if size <= 0 or not 0 <= overlap < size:
        raise ValueError("Требуется size > 0 и 0 <= overlap < size")

    try:
        filename = path.resolve().relative_to(DOCS_DIR.resolve()).as_posix()
    except ValueError:
        filename = path.name

    chunks = []
    for title, body in markdown_sections(path.read_text(encoding="utf-8-sig"), path.stem):
        for part in split_windows(body, size, overlap):
            chunks.append({"file": filename, "title": title, "text": part})
    return chunks


def doc_paths():
    """Находит Markdown-файлы внутри docs, без переходов по ссылкам наружу."""
    root = DOCS_DIR.resolve()
    return [
        p for p in sorted(DOCS_DIR.rglob("*.md"))
        if p.is_file() and p.resolve().is_relative_to(root)
    ]


def demo_chunks():
    print(f"CHUNKING: size={CHUNK_SIZE}, overlap={CHUNK_OVERLAP}")
    all_chunks = []
    for path in doc_paths():
        chunks = chunk_markdown(path)
        all_chunks.extend(chunks)
        print(f"{path.name}: {len(chunks)} fragments")

    print(f"TOTAL: {len(all_chunks)} fragments")
    if not all_chunks:
        raise RuntimeError("В docs нет текстовых фрагментов")

    for i, chunk in enumerate(all_chunks[:3], 1):
        print(f"\n--- Фрагмент {i}: [{chunk['file']} § {chunk['title']}] "
              f"({len(chunk['text'])} символов) ---")
        print(chunk["text"])

    assert all(0 < len(c["text"]) <= CHUNK_SIZE for c in all_chunks)
    assert all(c["file"] and c["title"] for c in all_chunks)

    # Длинный контрольный раздел гарантирует проверку окон даже тогда,
    # когда реальные разделы короче 800 символов.
    sample = "Проверка перекрытия фрагментов. " * 100
    windows = list(split_windows(sample, CHUNK_SIZE, CHUNK_OVERLAP))
    assert len(windows) > 1
    assert all(len(w) <= CHUNK_SIZE for w in windows)
    assert all(a[-CHUNK_OVERLAP:] == b[:CHUNK_OVERLAP]
               for a, b in zip(windows, windows[1:]))
    assert list(markdown_sections("# Пустой\n## Непустой\nТекст", "test")) == [
        ("Непустой", "Текст")
    ]

    print("\nCHECK: длина фрагментов и метаданные — OK")
    print(f"CHECK: перекрытие {CHUNK_OVERLAP} символов — OK")
    print("CHECK: пустые разделы пропущены — OK")


def corpus_hash(paths, size, overlap):
    """Хэш зависит от модели, настроек нарезки, путей и байтов Markdown."""
    digest = hashlib.sha256()
    settings = {"model": EMBED_MODEL, "size": size, "overlap": overlap}
    digest.update(json.dumps(settings, sort_keys=True).encode("utf-8"))

    for path in paths:
        relative = path.relative_to(DOCS_DIR).as_posix().encode("utf-8")
        content = path.read_bytes()
        for part in (relative, content):
            digest.update(len(part).to_bytes(8, "big"))
            digest.update(part)
    return digest.hexdigest()


def load_or_build_index(size=CHUNK_SIZE, overlap=CHUNK_OVERLAP):
    """Загружает актуальный индекс либо пересчитывает эмбеддинги одной пачкой."""
    if size <= 0 or not 0 <= overlap < size:
        raise ValueError("Требуется size > 0 и 0 <= overlap < size")

    started = time.perf_counter()
    paths = doc_paths()
    current_hash = corpus_hash(paths, size, overlap)

    if INDEX_PATH.is_file():
        try:
            cached = json.loads(INDEX_PATH.read_text(encoding="utf-8"))
            if (cached["hash"] == current_hash
                    and cached["model"] == EMBED_MODEL
                    and cached["size"] == size
                    and cached["overlap"] == overlap
                    and len(cached["chunks"]) == len(cached["vectors"])):
                print(f"INDEX: cache hit, {len(cached['chunks'])} chunks, "
                      f"time={time.perf_counter() - started:.4f}s")
                return cached
        except (OSError, ValueError, KeyError, TypeError):
            pass  # повреждённый/старый индекс пересобирается

    chunks = [c for path in paths for c in chunk_markdown(path, size, overlap)]
    # Заголовок помогает модели понять тему даже у коротких фрагментов.
    vectors = embed([f"{c['title']}\n{c['text']}" for c in chunks]) if chunks else []
    if len(vectors) != len(chunks):
        raise RuntimeError("Количество эмбеддингов не совпадает с числом фрагментов")

    index = {
        "hash": current_hash,
        "model": EMBED_MODEL,
        "size": size,
        "overlap": overlap,
        "chunks": chunks,
        "vectors": vectors,
    }
    INDEX_PATH.parent.mkdir(parents=True, exist_ok=True)
    temporary = INDEX_PATH.with_suffix(".tmp")
    temporary.write_text(json.dumps(index, ensure_ascii=False), encoding="utf-8")
    temporary.replace(INDEX_PATH)

    print(f"INDEX: rebuilt, {len(chunks)} chunks, "
          f"time={time.perf_counter() - started:.4f}s")
    return index


def rank_chunks(query, size=CHUNK_SIZE, overlap=CHUNK_OVERLAP):
    """Возвращает фрагменты, отсортированные по косинусной близости."""
    if not isinstance(query, str) or not query.strip():
        raise ValueError("Запрос не должен быть пустым")
    index = load_or_build_index(size, overlap)
    if not index["chunks"]:
        return []

    query_vector = np.asarray(embed([query])[0], dtype=float)
    matrix = np.asarray(index["vectors"], dtype=float)
    if matrix.ndim != 2 or matrix.shape[1] != query_vector.size:
        raise RuntimeError("Размерность запроса и индекса не совпадает")

    # Косинусная близость векторизованно для всех фрагментов.
    dots = matrix @ query_vector
    norms = np.linalg.norm(matrix, axis=1) * np.linalg.norm(query_vector)
    scores = np.divide(dots, norms, out=np.zeros_like(dots), where=norms > 0)
    scores = np.clip(scores, -1.0, 1.0)
    ordering = np.argsort(-scores, kind="stable")
    return [
        {**index["chunks"][i], "score": float(scores[i])}
        for i in ordering
    ]


def render_results(ranked, limit=3, min_score=MIN_SCORE):
    """Формат ответа инструмента, одинаковый для CLI и агента."""
    limit = int(limit)
    if not 1 <= limit <= 5:
        raise ValueError("limit должен быть от 1 до 5")
    if not ranked:
        return "ОШИБКА: docs/ пуста — нет фрагментов для поиска."
    best = ranked[0]["score"]
    if best < min_score:
        return (f"ОШИБКА: нет похожих фрагментов "
                f"(лучший cos={best:.4f}, порог={min_score:.4f}).")

    lines = []
    for hit in ranked[:limit]:
        text = " ".join(hit["text"].split())
        if len(text) > SNIPPET_CHARS:
            text = text[:SNIPPET_CHARS - 1] + "…"
        lines.append(f"[{hit['file']} § {hit['title']}] cos={hit['score']:.4f}\n{text}")
    return "\n\n".join(lines)


def search_docs(query, limit=3):
    """Векторный поиск с прежним интерфейсом инструмента."""
    limit = int(limit)
    if not 1 <= limit <= 5:
        raise ValueError("limit должен быть от 1 до 5")
    return render_results(rank_chunks(query), limit)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Лабораторная №4")
    parser.add_argument("mode", nargs="?", choices=["embed", "chunks", "index", "search"], default="embed")
    parser.add_argument("--size", type=int, default=CHUNK_SIZE)
    parser.add_argument("--overlap", type=int, default=CHUNK_OVERLAP)
    parser.add_argument("--query")
    parser.add_argument("--limit", type=int, default=3)
    parser.add_argument("--min-score", type=float, default=MIN_SCORE)
    args = parser.parse_args()
    if args.mode == "chunks":
        demo_chunks()
    elif args.mode == "index":
        index = load_or_build_index(args.size, args.overlap)
        print(f"Модель: {index['model']}; size={index['size']}; overlap={index['overlap']}")
    elif args.mode == "search":
        if not args.query:
            parser.error("Для search укажите --query")
        ranked = rank_chunks(args.query, args.size, args.overlap)
        if ranked:
            print(f"SEARCH: best={ranked[0]['score']:.4f}; MIN_SCORE={args.min_score:.4f}")
        print(render_results(ranked, args.limit, args.min_score))
    else:
        demo()
