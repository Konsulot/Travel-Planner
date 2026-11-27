"""Лабораторная №4, шаг 6: измерение контекста с keyword и vector."""

import argparse
import json

from agent import (
    MODEL, SYSTEM_PROMPT, call_model, estimate_tokens,
    keyword_search_docs, search_docs,
)

QUERY = "бюджет демо-поездки"
QUESTION = "Найди в документации бюджет демо-поездки и назови его. Ничего не изменяй."


def with_search_result(base, result, limit):
    """Одинаковая структура tool_call для всех измерений."""
    call_id = "call_lab4_search"
    return base + [
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": call_id,
                    "type": "function",
                    "function": {
                        "name": "search_docs",
                        "arguments": json.dumps(
                            {"query": QUERY, "limit": limit},
                            ensure_ascii=False,
                        ),
                    },
                }
            ],
        },
        {
            "role": "tool",
            "tool_call_id": call_id,
            "content": result,
        },
    ]


def actual_prompt_tokens(messages):
    response = call_model(messages, retries=2)
    if response.usage is None or response.usage.prompt_tokens is None:
        raise RuntimeError("Сервер не вернул usage.prompt_tokens")
    return response.usage.prompt_tokens


def main():
    parser = argparse.ArgumentParser(description="Измерение размера контекста RAG")
    parser.add_argument("--offline", action="store_true",
                        help="Только оценка len//4, без запросов к чат-модели")
    args = parser.parse_args()

    print(f"TOKEN EVAL: model={MODEL}")
    print(f"Задача: {QUESTION}")
    print(f"Запрос инструмента: {QUERY}")

    base = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": QUESTION},
    ]
    base_estimate = estimate_tokens(base)

    cases = []
    for name, search in (
        ("keyword", keyword_search_docs),
        ("vector", search_docs),
    ):
        for k in (3, 5):
            result = search(QUERY, k)
            messages = with_search_result(base, result, k)
            cases.append((name, k, result, messages))

    # Сначала печатаем оценки: они доступны даже при недоступности OpenRouter.
    print("\nОценка len//4:")
    print(f"BASE: estimate={base_estimate}")
    for name, k, result, messages in cases:
        estimate = estimate_tokens(messages)
        print(f"{name} k={k}: chars={len(result)}, result_est={len(result)//4}, "
              f"estimate={estimate}, delta_est={estimate-base_estimate}")

    if args.offline:
        print("\nИзмерение prompt_tokens пропущено (--offline).")
        return

    print("\nФактические prompt_tokens (OpenRouter):", flush=True)
    try:
        base_actual = actual_prompt_tokens(base)
        print(f"BASE: prompt_tokens={base_actual}", flush=True)
        for name, k, result, messages in cases:
            actual = actual_prompt_tokens(messages)
            print(f"{name} k={k}: prompt_tokens={actual}, "
                  f"delta_prompt={actual-base_actual}", flush=True)
    except Exception as error:
        print(f"ОШИБКА измерения API: {error}", flush=True)
        print("Локальные оценки выше действительны. Фактические токены не выдумываем.")
        raise SystemExit(1)


if __name__ == "__main__":
    main()
