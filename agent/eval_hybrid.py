"""Бонус Lab 4: гибридный поиск Reciprocal Rank Fusion (RRF)."""

import argparse
import re

# Объединяем до пяти результатов каждого исходного поиска.
CANDIDATE_LIMIT = 5
RRF_K = 60

HEADER = re.compile(
    r"^\[([^\]\n]+?) (?:›|§) ([^\n]*?)\]\s+"
    r"(?:\(score [\d.]+\)|cos=-?[\d.]+)[ \t]*$",
    re.MULTILINE,
)


def parse_hits(result):
    """Извлекает общий формат источников из результатов keyword и vector."""
    matches = list(HEADER.finditer(result))
    hits = []
    for i, match in enumerate(matches):
        filename = match.group(1).replace("\\", "/")
        if filename.startswith("docs/"):
            filename = filename[len("docs/"):]
        end = matches[i + 1].start() if i + 1 < len(matches) else len(result)
        hits.append({
            "file": filename,
            "title": match.group(2).strip(),
            "text": result[match.end():end].strip(),
        })
    return hits


def fuse_rankings(keyword_hits, vector_hits, limit=3, rrf_k=RRF_K):
    """RRF по идентификатору (файл, раздел).

    score(d) = sum(1 / (rrf_k + rank_i(d))).
    Повтор одного раздела в одном поиске не получает дополнительного веса.
    Если векторный поиск отклонён порогом релевантности, остаётся keyword.
    """
    if not 1 <= limit <= 5:
        raise ValueError("limit должен быть от 1 до 5")
    if rrf_k <= 0:
        raise ValueError("rrf_k должен быть положительным")

    combined = {}
    for source, hits in (("keyword", keyword_hits), ("vector", vector_hits)):
        seen = set()
        for rank, hit in enumerate(hits, 1):
            key = (hit["file"], hit["title"])
            if key in seen:
                continue
            seen.add(key)
            item = combined.setdefault(key, {
                **hit,
                "score": 0.0,
                "ranks": {},
            })
            item["score"] += 1 / (rrf_k + rank)
            item["ranks"][source] = rank
            # Если раздел найден обоими методами, используем текст векторного фрагмента.
            if source == "vector":
                item["text"] = hit["text"]

    return sorted(
        combined.values(),
        key=lambda x: (-x["score"], min(x["ranks"].values()), x["file"], x["title"]),
    )[:limit]


def search_candidates(query):
    """Получает результаты двух исходных инструментов без изменения их кода."""
    from agent import keyword_search_docs
    from rag import search_docs as vector_search_docs

    return (
        parse_hits(keyword_search_docs(query, CANDIDATE_LIMIT)),
        parse_hits(vector_search_docs(query, CANDIDATE_LIMIT)),
    )


def hybrid_search_docs(query, limit=3):
    """Возвращает до limit гибридных результатов со ссылками на источники."""
    if not 1 <= limit <= 5:
        raise ValueError("limit должен быть от 1 до 5")
    keyword_hits, vector_hits = search_candidates(query)
    hits = fuse_rankings(keyword_hits, vector_hits, limit)
    if not hits:
        return "ОШИБКА: нет похожих фрагментов."
    lines = []
    for hit in hits:
        text = " ".join(hit["text"].split())
        if len(text) > 400:
            text = text[:399] + "…"
        lines.append(
            f"[{hit['file']} § {hit['title']}] rrf={hit['score']:.6f}\n{text}"
        )
    return "\n\n".join(lines)


def evaluate():
    from eval_search import QUESTIONS
    from rag import EMBED_MODEL, CHUNK_SIZE, CHUNK_OVERLAP, MIN_SCORE

    print(f"HYBRID EVAL: {len(QUESTIONS)} questions; model={EMBED_MODEL}; "
          f"size={CHUNK_SIZE}; overlap={CHUNK_OVERLAP}; MIN_SCORE={MIN_SCORE}; "
          f"RRF_K={RRF_K}; candidates={CANDIDATE_LIMIT}")

    rows = []
    methods = ("keyword", "vector", "hybrid")
    for i, (question, expected) in enumerate(QUESTIONS, 1):
        keyword_hits, vector_hits = search_candidates(question)
        hybrid_hits = fuse_rankings(keyword_hits, vector_hits, limit=5)
        results = {
            "keyword": [h["file"] for h in keyword_hits],
            "vector": [h["file"] for h in vector_hits],
            "hybrid": [h["file"] for h in hybrid_hits],
        }
        rows.append((i, question, expected, results))
        details = "; ".join(
            f"{name}={', '.join(results[name][:3]) or 'нет'}"
            for name in methods
        )
        print(f"Q{i}: {details}")

    print("\n| N | Вопрос | Где ответ | Keyword @1 | Keyword @3 | Vector @1 | Vector @3 | Hybrid @1 | Hybrid @3 |")
    print("|---|---|---|---|---|---|---|---|---|")
    for i, question, expected, results in rows:
        marks = [
            "+" if expected in results[name][:k] else "-"
            for name in methods for k in (1, 3)
        ]
        print(f"| {i} | {question} | {expected} | " + " | ".join(marks) + " |")

    print("\n| Метод | hit@1 | hit@3 |")
    print("|---|---:|---:|")
    for name in methods:
        h1, h3 = [
            sum(expected in results[name][:k]
                for _, _, expected, results in rows) / len(rows)
            for k in (1, 3)
        ]
        print(f"| {name} | {h1:.0%} | {h3:.0%} |")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Гибридный поиск RRF")
    parser.add_argument("--query", help="Поиск одного запроса вместо оценки на 10 вопросах")
    parser.add_argument("--limit", type=int, default=3)
    args = parser.parse_args()
    if args.query:
        print(hybrid_search_docs(args.query, args.limit))
    else:
        evaluate()
