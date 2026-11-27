"""Лабораторная №4, шаг 5: сравнение keyword и vector по hit@1 / hit@3."""

import argparse
import re
from functools import lru_cache
from statistics import mean

from agent import keyword_search_docs
import rag


# Вопросы сформулированы отдельно от текстов корпуса.
# Файл с ответом задан до измерения качества.
QUESTIONS = [
    ("Как узнать, сколько денег ещё доступно для путешествия?", "budget.md"),
    ("Сколько я могу расходовать ежедневно до возвращения домой?", "budget.md"),
    ("Можно ли узнать цену иностранной денежной единицы без подключения к сети?", "currency.md"),
    ("Каким способом перевести сумму из одной денежной единицы в другую?", "currency.md"),
    ("Где увидеть готовый пример путешествия с заполненными данными?", "faq.md"),
    ("В каком файле базы SQLite лежат сведения о путешествиях?", "storage.md"),
    ("Как различаются закончившиеся и ещё не начавшиеся путешествия в главном списке?", "features.md"),
    ("Как экраны получают обновлённое состояние от слоя логики?", "architecture.md"),
    ("Подойдёт ли смартфон с Android 7 для установки программы?", "requirements.md"),
    ("Какой командой запустить проверки на эмуляторе?", "testing.md"),
]


def source_files(result: str) -> list[str]:
    """Извлекает имена файлов источников из ответа любого из двух инструментов."""
    files = []
    for match in re.finditer(
        r"^\[([^\]\n]+?) (?:›|§) [^\n]*?\]\s+(?:\(score [\d.]+\)|cos=-?[\d.]+)",
        result,
        flags=re.MULTILINE,
    ):
        filename = match.group(1).replace("\\", "/")
        if filename.startswith("docs/"):
            filename = filename[len("docs/"):]
        files.append(filename)
    return files


def hit_at_k(search, k):
    """Доля вопросов, для которых правильный файл входит в первые k результатов."""
    hits = sum(
        expected in source_files(search(question, k))[:k]
        for question, expected in QUESTIONS
    )
    return hits / len(QUESTIONS)


def main():
    parser = argparse.ArgumentParser(description="Сравнение keyword и vector")
    parser.add_argument("--size", type=int, default=rag.CHUNK_SIZE)
    parser.add_argument("--overlap", type=int, default=rag.CHUNK_OVERLAP)
    args = parser.parse_args()

    @lru_cache(maxsize=None)
    def keyword(query, limit):
        return keyword_search_docs(query, limit)

    @lru_cache(maxsize=None)
    def vector(query, limit):
        if (args.size, args.overlap) == (rag.CHUNK_SIZE, rag.CHUNK_OVERLAP):
            return rag.search_docs(query, limit)
        return rag.render_results(
            rag.rank_chunks(query, args.size, args.overlap),
            limit,
        )

    def mark(files, expected, k):
        return "+" if expected in files[:k] else "-"

    print(f"EVAL: {len(QUESTIONS)} questions; model={rag.EMBED_MODEL}; "
          f"size={args.size}; overlap={args.overlap}; MIN_SCORE={rag.MIN_SCORE}")

    # Вычисляем и сохраняем ответы; результаты каждого поиска используются повторно
    # при построении таблицы и расчёте метрик.
    rows = []
    for i, (question, expected) in enumerate(QUESTIONS, 1):
        k1 = source_files(keyword(question, 1))
        k3 = source_files(keyword(question, 3))
        v1 = source_files(vector(question, 1))
        v3 = source_files(vector(question, 3))
        rows.append((i, question, expected, k1, k3, v1, v3))
        print(f"Q{i}: keyword={', '.join(k3) or 'нет'}; vector={', '.join(v3) or 'нет'}")

    print("\n| N | Вопрос | Где ответ | Keyword top-1 | Keyword top-3 | Vector top-1 | Vector top-3 |")
    print("|---|---|---|---|---|---|---|")
    for i, q, expected, k1, k3, v1, v3 in rows:
        print(f"| {i} | {q} | {expected} | {mark(k1, expected, 1)} | "
              f"{mark(k3, expected, 3)} | {mark(v1, expected, 1)} | "
              f"{mark(v3, expected, 3)} |")

    for name, search in (("KEYWORD", keyword), ("VECTOR", vector)):
        h1, h3 = hit_at_k(search, 1), hit_at_k(search, 3)
        # Длина именно текстового результата инструмента, включая метаданные.
        avg_chars = mean(len(search(q, 3)) for q, _ in QUESTIONS)
        print(f"{name}: hit@1={h1:.2f} ({h1:.0%}); hit@3={h3:.2f} ({h3:.0%}); "
              f"mean top-3 chars={avg_chars:.1f}")


if __name__ == "__main__":
    main()
