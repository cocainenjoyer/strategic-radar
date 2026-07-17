"""Реальный прогон очереди извлечения по ВСЕМ накопленным документам (T4.1).

В отличие от планировщика (один батч раз в интервал) и демо (синтетика в
demo_tactical.py), прогоняет все необработанные raw_documents (processed=false)
через GigaChat: извлечение → граф → тактический скоринг → карточки.

Идемпотентен: обрабатываются только непомеченные документы. Успех → processed=true,
ошибка → processing_error. Повторный запуск ничего не дублирует — уже обработанные
документы в выборку не попадают.

Пер-ран бюджет токенов сбрасывается на каждом батче (внутри process_pending),
поэтому реальный потолок расхода — суммарный gigachat_token_budget (5M).
Скрипт останавливается, когда очередь пуста, суммарный бюджет исчерпан или
достигнут --max-docs.

Запуск из backend/: python -m scripts.process_queue [--batch 15] [--max-docs N]
"""

import argparse
import asyncio

import structlog
from sqlalchemy import text

from app.config import settings
from app.layer2_extract.gigachat_client import GigaChatClient
from app.layer2_extract.pipeline import process_pending
from app.layer2_extract.usage import lifetime_tokens_used
from app.layer3_graph.neo4j_client import neo4j_client
from app.layer3_graph.postgres_client import postgres_client

log = structlog.get_logger()


async def _pending_count() -> int:
    async with postgres_client.engine.connect() as conn:
        result = await conn.execute(
            text(
                "SELECT count(*) FROM raw_documents "
                "WHERE processed = FALSE AND processing_error IS NULL"
            )
        )
        return int(result.scalar_one())


async def _card_count() -> int:
    async with postgres_client.engine.connect() as conn:
        result = await conn.execute(text("SELECT count(*) FROM recommendations"))
        return int(result.scalar_one())


async def main() -> None:
    parser = argparse.ArgumentParser(description="Реальный прогон очереди извлечения")
    parser.add_argument(
        "--batch", type=int, default=15,
        help="документов за батч (держи ниже пер-ран бюджета ~100k токенов)",
    )
    parser.add_argument(
        "--max-docs", type=int, default=0,
        help="максимум документов за прогон (0 = без ограничения, пока не кончится очередь)",
    )
    args = parser.parse_args()

    llm = GigaChatClient()  # бросит RuntimeError, если нет GIGACHAT_CREDENTIALS

    pending_start = await _pending_count()
    tokens_start = await lifetime_tokens_used()
    cards_start = await _card_count()
    print(
        f"Старт: в очереди {pending_start} док, "
        f"суммарно потрачено {tokens_start:,} токенов "
        f"(лимит {settings.gigachat_token_budget:,}), карточек {cards_start}"
    )

    totals = {"processed": 0, "failed": 0, "skipped_budget": 0}
    batch_no = 0
    while True:
        if args.max_docs and totals["processed"] + totals["failed"] >= args.max_docs:
            print(f"Достигнут --max-docs={args.max_docs}, останавливаюсь.")
            break

        counts = await process_pending(llm, limit=args.batch)
        selected = counts["processed"] + counts["failed"] + counts["skipped_budget"]
        if selected == 0:
            print("Очередь пуста — всё обработано.")
            break

        batch_no += 1
        for k in totals:
            totals[k] += counts[k]
        tokens_now = await lifetime_tokens_used()
        print(
            f"Батч {batch_no}: +{counts['processed']} обработано, "
            f"{counts['failed']} ошибок, {counts['skipped_budget']} по бюджету "
            f"| суммарно {tokens_now:,} токенов"
        )

        # Пер-ран бюджет исчерпался в этом батче — это норма для маленького batch,
        # но если ВЕСЬ батч ушёл в бюджет (0 обработано), значит уперлись в
        # суммарный лимит: следующий батч тоже не пройдёт, выходим.
        if counts["skipped_budget"] and counts["processed"] == 0:
            print(
                "Суммарный бюджет токенов исчерпан — повысь gigachat_token_budget "
                "или дождись сброса. Остаток очереди дообработается позже."
            )
            break

    tokens_end = await lifetime_tokens_used()
    cards_end = await _card_count()
    pending_end = await _pending_count()
    print(
        f"\nИтог: обработано {totals['processed']}, ошибок {totals['failed']}, "
        f"осталось в очереди {pending_end}."
    )
    print(
        f"Токенов потрачено за прогон: {tokens_end - tokens_start:,} "
        f"(суммарно {tokens_end:,} из {settings.gigachat_token_budget:,})."
    )
    print(f"Тактических карточек: было {cards_start}, стало {cards_end} "
          f"(+{cards_end - cards_start}).")

    await neo4j_client.close()
    await postgres_client.close()


if __name__ == "__main__":
    asyncio.run(main())
