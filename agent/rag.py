"""Лабораторная №4: семантический поиск (шаги 1–3)."""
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


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Лабораторная №4")
    parser.add_argument("mode", nargs="?", choices=["embed", "chunks", "index"], default="embed")
    parser.add_argument("--size", type=int, default=CHUNK_SIZE)
    parser.add_argument("--overlap", type=int, default=CHUNK_OVERLAP)
    args = parser.parse_args()
    if args.mode == "chunks":
        demo_chunks()
    elif args.mode == "index":
        index = load_or_build_index(args.size, args.overlap)
        print(f"Модель: {index['model']}; size={index['size']}; overlap={index['overlap']}")
    else:
        demo()
