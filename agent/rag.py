"""Лабораторная №4: семантический поиск (шаг 1)."""
import os
from pathlib import Path

import numpy as np
from dotenv import load_dotenv
from openai import OpenAI

load_dotenv(Path(__file__).parent / ".env")

EMBED_MODEL = os.getenv("EMBED_MODEL", "bge-m3")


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


if __name__ == "__main__":
    demo()
