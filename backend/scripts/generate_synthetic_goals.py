"""Синтетический граф целей и продуктов банка (Часть B, 2026-07-17).

Прежний файл-пример от ментора (пара руководителей, десяток целей — полезен
был только чтобы понять формат) утрачен при первом запуске этого скрипта:
перезаписал data/raw/goals_export.xlsx напрямую вместо предварительного
переименования, data/raw/* в .gitignore — бэкапа не нашлось. Для демонстрации
детектора рассинхрона, портфельного фильтра и тактического скоринга нужен
граф реалистичного масштаба — выдуманный, но правдоподобный, и, что важнее,
содержащий НАМЕРЕННО заложенные проблемы (осиротевшие цели, конфликты,
дубли), иначе детекторам нечего находить.

Детерминированный генератор (fixed seed) вместо разового хардкода — можно
перегенерировать с другими параметрами, воспроизводимо, тестируемо. Связи
CONTRIBUTES_TO между B-1 и B проставляются здесь явно (автор данных точно
знает, какие цели должны быть связаны) — эмбеддинги+LLM+ручное подтверждение
(link_goals_across_levels.py) для синтетики избыточны, это инструмент для
реальных данных с неизвестной структурой.

Результат:
- data/raw/goals_export.xlsx — в формате docs/DATA_SCHEMA.md (+ опциональная
  колонка metric_polarity, читает import_goals.py, T1.6).
- data/seed/own_products.yaml — переписывается с actual goal_id только что
  сгенерированных целей (иначе привязка product->goal была бы рассинхронена
  с тем, что реально создал генератор).

Запуск из backend/: python -m scripts.generate_synthetic_goals
"""

from __future__ import annotations

import json
import random
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pandas as pd
import structlog
import yaml

log = structlog.get_logger()

REPO_ROOT = Path(__file__).parents[2]
OUTPUT_XLSX = REPO_ROOT / "data" / "raw" / "goals_export.xlsx"
OUTPUT_PRODUCTS_YAML = REPO_ROOT / "data" / "seed" / "own_products.yaml"

SEED = 20260717
rng = random.Random(SEED)

GOAL_TYPES = ["КПЭ", "Цель", "Ключевой результат", "Метрика"]

# Первый goal_id синтетического графа. Реальные Sber goal_id из примера
# ментора были в районе 5 154 xxx; tests/test_sync_detector.py резервирует
# ВЕСЬ диапазон goal_id >= 9_000_000 под свою тестовую фикстуру (не только
# число 9_000_000 — любой goal_id больше него, включая 90 000 001!) —
# синтетика обязана оставаться СТРОГО НИЖЕ 9_000_000, чтобы не попадать под
# фильтр `goal_id >= BASE_ID` этого теста.
FIRST_GOAL_ID = 8_000_001
FIRST_KR_ID = 8_500_001


# ---------- Модель данных ----------


@dataclass
class ManagerSpec:
    emp_code: str
    fio: str
    post: str
    level: str  # B | B-1
    department: str
    domain: str  # тематический код для связывания B-1 -> B


@dataclass
class GoalSpec:
    manager: ManagerSpec
    name: str
    goal_type: str
    kr_name: str
    metric_polarity: str | None = None  # higher_is_better | lower_is_better
    contributes_to_domain: str | None = None  # None = сознательно осиротевшая
    weight: int = 0  # проставляется generate_weights()
    plan: float = 0.0
    fact: float = 0.0
    goal_id: int = 0  # проставляется при сборке DataFrame
    key_result_id: int = 0


# ---------- Руководители уровня B (5, 3-5 целей каждый) ----------

MANAGERS_B: list[ManagerSpec] = [
    ManagerSpec("B001", "Соколова Марина Викторовна",
                "Заместитель Председателя Правления, розничный бизнес", "B",
                "Розничный бизнес", "retail"),
    ManagerSpec("B002", "Волков Дмитрий Андреевич",
                "Заместитель Председателя Правления, риски и комплаенс", "B",
                "Риски и комплаенс", "risk"),
    ManagerSpec("B003", "Ковалёва Елена Сергеевна",
                "Заместитель Председателя Правления, цифровая трансформация", "B",
                "Цифровая трансформация", "digital"),
    ManagerSpec("B004", "Мельников Игорь Павлович",
                "Заместитель Председателя Правления, корпоративный бизнес и МСП", "B",
                "Корпоративный бизнес и МСП", "corporate"),
    ManagerSpec("B005", "Орлова Татьяна Николаевна",
                "Заместитель Председателя Правления, HR и устойчивое развитие", "B",
                "HR и устойчивое развитие", "hr_esg"),
]

# Каждая B-цель — одна тематическая "домен-метка", по которой B-1-цели
# находят своего родителя явной привязкой (contributes_to_domain).
GOALS_B: list[GoalSpec] = [
    GoalSpec(MANAGERS_B[0], "Устойчивый рост объёма привлечённых средств населения",
             "Цель", "Прирост остатков на счетах физических лиц", contributes_to_domain=None,
             ),
    GoalSpec(MANAGERS_B[0], "Рост розничного кредитного портфеля",
             "КПЭ", "Объём розничного кредитного портфеля"),
    GoalSpec(MANAGERS_B[0], "Повышение индекса потребительской лояльности",
             "КПЭ", "Индекс NPS розничных клиентов"),
    GoalSpec(MANAGERS_B[0], "Снижение оттока клиентов массового сегмента",
             "Метрика", "Отток клиентов массового сегмента"),

    GoalSpec(MANAGERS_B[1], "Снижение стоимости кредитного риска",
             "КПЭ", "Cost of Risk по розничному портфелю"),
    GoalSpec(MANAGERS_B[1], "Обеспечение достаточности резервов на возможные потери",
             "Цель", "Уровень покрытия резервами проблемной задолженности"),
    GoalSpec(MANAGERS_B[1], "Полное соответствие требованиям регулятора",
             "КПЭ", "Число предписаний ЦБ по итогам проверок"),
    GoalSpec(MANAGERS_B[1], "Снижение потерь от мошеннических операций",
             "Метрика", "Объём потерь от фрод-операций"),

    GoalSpec(MANAGERS_B[2], "Рост доли цифровых продаж в общем объёме продаж",
             "КПЭ", "Доля продаж через цифровые каналы"),
    GoalSpec(MANAGERS_B[2], "Сокращение срока вывода новых цифровых продуктов",
             "Цель", "Time-to-market нового продукта"),
    GoalSpec(MANAGERS_B[2], "Повышение доступности и надёжности ИТ-систем",
             "КПЭ", "Доступность ключевых ИТ-систем (SLA)"),
    GoalSpec(MANAGERS_B[2], "Развитие экосистемы цифровых сервисов",
             "Цель", "Число активных сервисов экосистемы"),

    GoalSpec(MANAGERS_B[3], "Рост кредитного портфеля малого и среднего бизнеса",
             "КПЭ", "Объём кредитного портфеля МСП"),
    GoalSpec(MANAGERS_B[3], "Рост комиссионного дохода от транзакционного бизнеса",
             "КПЭ", "Комиссионный доход от эквайринга и транзакций"),
    GoalSpec(MANAGERS_B[3], "Развитие инвестиционных и брокерских продуктов",
             "Цель", "Активы клиентов на брокерском обслуживании"),
    GoalSpec(MANAGERS_B[3], "Расширение эквайринговой сети партнёров",
             "Метрика", "Число торговых точек-партнёров по эквайрингу"),

    GoalSpec(MANAGERS_B[4], "Повышение ESG-рейтинга банка",
             "Цель", "ESG-рейтинг банка (внешняя оценка)"),
    GoalSpec(MANAGERS_B[4], "Рост индекса вовлечённости персонала",
             "КПЭ", "Индекс вовлечённости персонала (eNPS)"),
    GoalSpec(MANAGERS_B[4], "Сокращение показателя Cost-to-Income",
             "КПЭ", "Cost-to-Income Ratio"),
    GoalSpec(MANAGERS_B[4], "Повышение узнаваемости бренда среди целевой аудитории",
             "Метрика", "Уровень спонтанной узнаваемости бренда"),
]

# domain B-целей — для явной сшивки B-1 -> B по теме (не по позиции в списке)
_B_GOAL_DOMAIN = {
    "Устойчивый рост объёма привлечённых средств населения": "retail_passives",
    "Рост розничного кредитного портфеля": "retail_lending",
    "Повышение индекса потребительской лояльности": "nps",
    "Снижение оттока клиентов массового сегмента": "retention",
    "Снижение стоимости кредитного риска": "risk_cost",
    "Обеспечение достаточности резервов на возможные потери": "risk_reserves",
    "Полное соответствие требованиям регулятора": "compliance",
    "Снижение потерь от мошеннических операций": "fraud",
    "Рост доли цифровых продаж в общем объёме продаж": "digital_sales",
    "Сокращение срока вывода новых цифровых продуктов": "ttm",
    "Повышение доступности и надёжности ИТ-систем": "it_reliability",
    "Развитие экосистемы цифровых сервисов": "ecosystem",
    "Рост кредитного портфеля малого и среднего бизнеса": "sme_lending",
    "Рост комиссионного дохода от транзакционного бизнеса": "transactional_income",
    "Развитие инвестиционных и брокерских продуктов": "investments",
    "Расширение эквайринговой сети партнёров": "acquiring",
    "Повышение ESG-рейтинга банка": "esg",
    "Рост индекса вовлечённости персонала": "engagement",
    "Сокращение показателя Cost-to-Income": "cti",
    "Повышение узнаваемости бренда среди целевой аудитории": "brand",
}
for _g in GOALS_B:
    _g.contributes_to_domain = _B_GOAL_DOMAIN[_g.name]


# ---------- Руководители уровня B-1 (16, 4-7 целей каждый) ----------

MANAGERS_B1: list[ManagerSpec] = [
    ManagerSpec("B101", "Сидорова Анна Игоревна", "Директор департамента пассивных операций",
                "B-1", "Розничный бизнес", "retail_passives"),
    ManagerSpec("B102", "Гришин Павел Олегович", "Директор департамента розничного кредитования",
                "B-1", "Розничный бизнес", "retail_lending"),
    ManagerSpec("B103", "Тарасова Виктория Андреевна",
                "Директор департамента клиентского опыта", "B-1", "Розничный бизнес", "nps"),
    ManagerSpec("B104", "Кравцова Юлия Сергеевна",
                "Директор департамента развития сети отделений", "B-1",
                "Розничный бизнес", "branch_network"),
    ManagerSpec("B105", "Захаров Алексей Сергеевич",
                "Директор департамента кредитных рисков", "B-1",
                "Риски и комплаенс", "risk_cost"),
    ManagerSpec("B106", "Белова Ольга Дмитриевна", "Директор департамента комплаенс",
                "B-1", "Риски и комплаенс", "compliance"),
    ManagerSpec("B107", "Новиков Максим Викторович",
                "Директор департамента противодействия мошенничеству", "B-1",
                "Риски и комплаенс", "fraud"),
    ManagerSpec("B108", "Романова Ксения Павловна", "Директор департамента мобильных сервисов",
                "B-1", "Цифровая трансформация", "digital_sales"),
    ManagerSpec("B109", "Лебедев Артём Николаевич",
                "Директор департамента данных и аналитики", "B-1",
                "Цифровая трансформация", "ecosystem"),
    ManagerSpec("B110", "Кузнецова Дарья Романовна", "Директор департамента ИТ-инфраструктуры",
                "B-1", "Цифровая трансформация", "it_reliability"),
    ManagerSpec("B111", "Морозов Виктор Станиславович",
                "Директор департамента кредитования МСП", "B-1",
                "Корпоративный бизнес и МСП", "sme_lending"),
    ManagerSpec("B112", "Соловьёва Ирина Валерьевна",
                "Директор департамента транзакционного бизнеса", "B-1",
                "Корпоративный бизнес и МСП", "transactional_income"),
    ManagerSpec("B113", "Егоров Никита Дмитриевич",
                "Директор департамента инвестиционных продуктов", "B-1",
                "Корпоративный бизнес и МСП", "investments"),
    ManagerSpec("B114", "Фомина Светлана Юрьевна",
                "Директор департамента управления персоналом", "B-1",
                "HR и устойчивое развитие", "engagement"),
    ManagerSpec("B115", "Павлов Роман Игоревич",
                "Директор департамента устойчивого развития", "B-1",
                "HR и устойчивое развитие", "esg"),
    ManagerSpec("B116", "Дементьева Анна Олеговна",
                "Директор департамента операционной эффективности", "B-1",
                "HR и устойчивое развитие", "cti"),
]
MB = {m.domain: m for m in MANAGERS_B1}  # быстрый доступ по домену


def m(domain: str) -> ManagerSpec:
    return MB[domain]


GOALS_B1: list[GoalSpec] = []


def add(
    domain: str, name: str, goal_type: str, kr_name: str,
    parent_domain: str | None, polarity: str | None = None,
) -> None:
    GOALS_B1.append(
        GoalSpec(m(domain), name, goal_type, kr_name,
                 metric_polarity=polarity, contributes_to_domain=parent_domain)
    )


# --- retail_passives (Сидорова) ---
add("retail_passives", "Наращивание остатков на накопительных счетах", "КПЭ",
    "Объём остатков на накопительных счетах", "retail_passives")
add("retail_passives", "Рост объёма срочных вкладов физических лиц", "КПЭ",
    "Объём портфеля срочных вкладов", "retail_passives")
add("retail_passives", "Увеличение доли долгосрочных пассивов в структуре привлечения",
    "Ключевой результат", "Доля вкладов сроком свыше 12 месяцев", "retail_passives")
add("retail_passives", "Развитие премиального сберегательного продукта", "Метрика",
    "Число клиентов премиального сегмента", "retail_passives")
add("retail_passives", "Оптимизация тарифной сетки по накопительным продуктам",
    "Ключевой результат", "Средняя маржа по накопительным продуктам", None)  # осиротевшая

# --- retail_lending (Гришин) — широкий портфель кредитных продуктов ---
add("retail_lending", "Наращивание объёма выдач потребительских кредитов", "КПЭ",
    "Объём выдач потребительских кредитов", "retail_lending")
add("retail_lending", "Рост портфеля кредитных карт", "КПЭ",
    "Объём портфеля кредитных карт", "retail_lending")
add("retail_lending", "Рост объёма выдач ипотечных кредитов", "КПЭ",
    "Объём выдач ипотечных кредитов", "retail_lending")
add("retail_lending", "Развитие автокредитования", "Ключевой результат",
    "Объём выдач автокредитов", "retail_lending")
# конфликтная пара 1 (кредитование vs риски)
add("retail_lending", "Ускоренный рост портфеля потребительского кредитования",
    "Ключевой результат", "Темп роста портфеля потребительских кредитов",
    "retail_lending", polarity="higher_is_better")
# конфликтная пара 4 (кросс-продажи vs жалобы/NPS) — вторая сторона у Гришина
add("retail_lending", "Наращивание интенсивности кросс-продаж дополнительных продуктов",
    "Метрика", "Интенсивность кросс-продаж дополнительных продуктов",
    "retail_lending", polarity="higher_is_better")
# дубль-пара 1 (цифровизация продаж, вариант «от кредитования»)
add("retail_lending", "Рост доли онлайн-продаж в общем объёме продаж", "КПЭ",
    "Доля кредитных продуктов, проданных онлайн", "retail_lending")

# --- nps (Тарасова) ---
add("nps", "Повышение удовлетворённости клиентов дистанционным обслуживанием", "КПЭ",
    "CSI дистанционного обслуживания", "nps")
add("nps", "Снижение среднего времени решения обращений в поддержке",
    "Ключевой результат", "Среднее время закрытия обращения", "nps")
add("nps", "Развитие программы лояльности для клиентов", "Метрика",
    "Число участников программы лояльности", "nps")
# дубль-пара 3 (клиентский опыт в цифре, вариант «от NPS»)
add("nps", "Улучшение качества клиентского опыта в цифровых каналах", "Ключевой результат",
    "Индекс удобства цифровых каналов", "nps")
# конфликтная пара 4 (кросс-продажи vs жалобы/NPS)
add("nps", "Снижение доли жалоб, связанных с навязыванием доп.продуктов", "Метрика",
    "Интенсивность кросс-продаж дополнительных продуктов", "nps", polarity="lower_is_better")

# --- branch_network (Кравцова) ---
add("branch_network", "Повышение эффективности загрузки сети отделений", "КПЭ",
    "Среднее число операций на отделение", "retail_passives")
add("branch_network", "Модернизация формата флагманских отделений", "Ключевой результат",
    "Число отделений нового формата", "retail_passives")
add("branch_network", "Пилотный проект по биометрической идентификации в отделениях",
    "Ключевой результат", "Число отделений с биометрией", None)  # осиротевшая
# конфликтная пара 2 (цифровизация vs сеть отделений)
add("branch_network", "Поддержание загрузки отделений операциями клиентов", "Метрика",
    "Количество операций через отделения", "retail_passives", polarity="higher_is_better")
# дубль-пара 2 (ESG, вариант «от сети отделений»)
add("branch_network", "Сокращение углеродного следа за счёт оптимизации сети отделений",
    "Ключевой результат", "Углеродный след сети отделений", "retail_passives")

# --- risk_cost (Захаров) ---
add("risk_cost", "Снижение доли просроченной задолженности свыше 90 дней", "КПЭ",
    "Доля NPL 90+", "risk_cost")
add("risk_cost", "Развитие скоринговых моделей нового поколения", "Ключевой результат",
    "Gini скоринговой модели", "risk_cost")
add("risk_cost", "Автоматизация процесса андеррайтинга", "Метрика",
    "Доля автоматических решений по кредитным заявкам", None)  # осиротевшая
# конфликтная пара 1 (риски vs кредитование)
add("risk_cost", "Сдерживание темпов роста рискованных кредитных выдач", "КПЭ",
    "Темп роста портфеля потребительских кредитов", "risk_cost", polarity="lower_is_better")
# конфликтная пара 3 (риски vs МСП)
add("risk_cost", "Ограничение необеспеченного кредитования МСП", "Ключевой результат",
    "Объём выданных кредитов МСП без залогового обеспечения", "risk_cost",
    polarity="lower_is_better")

# --- compliance (Белова) ---
add("compliance", "Устранение замечаний по итогам проверок регулятора", "КПЭ",
    "Число открытых предписаний ЦБ", "compliance")
add("compliance", "Актуализация внутренних нормативных документов", "Ключевой результат",
    "Доля актуализированных регламентов", "compliance")
add("compliance", "Обучение персонала требованиям комплаенс", "Метрика",
    "Доля сотрудников, прошедших обучение", "compliance")
add("compliance", "Развитие системы противодействия отмыванию доходов", "Ключевой результат",
    "Число выявленных подозрительных операций", "compliance")

# --- fraud (Новиков) ---
add("fraud", "Снижение объёма потерь от карточного мошенничества", "КПЭ",
    "Объём потерь от карточного фрода", "fraud")
add("fraud", "Развитие антифрод-системы реального времени", "Ключевой результат",
    "Доля транзакций, проверяемых антифродом в реальном времени", "fraud")
add("fraud", "Автоматизация отчётности по операционным рискам", "Метрика",
    "Время подготовки отчёта по операционным рискам", None)  # осиротевшая
add("fraud", "Повышение киберустойчивости платёжной инфраструктуры", "Ключевой результат",
    "Число инцидентов информационной безопасности", "fraud")

# --- digital_sales (Романова) ---
add("digital_sales", "Рост доли продаж вкладов через мобильное приложение", "КПЭ",
    "Доля вкладов, открытых через приложение", "digital_sales")
add("digital_sales", "Увеличение MAU мобильного приложения", "КПЭ",
    "Число активных пользователей приложения в месяц", "digital_sales")
# дубль-пара 1 (цифровизация продаж, вариант «от диджитал»)
add("digital_sales", "Развитие цифровых каналов продаж", "Ключевой результат",
    "Число продуктов, доступных к оформлению онлайн", "digital_sales")
add("digital_sales", "Расширение чат-бота поддержки на новые сценарии", "Метрика",
    "Доля обращений, закрытых чат-ботом", "digital_sales")
# конфликтная пара 2 (цифровизация vs сеть отделений)
add("digital_sales", "Снижение доли операций, совершаемых через отделения", "КПЭ",
    "Количество операций через отделения", "digital_sales", polarity="lower_is_better")

# --- ecosystem (Лебедев) ---
add("ecosystem", "Развитие платформы данных для персонализации предложений", "КПЭ",
    "Доля персонализированных предложений в продажах", "ecosystem")
add("ecosystem", "Развитие сервиса открытых API для партнёров", "Ключевой результат",
    "Число подключённых партнёров через Open API", None)  # осиротевшая
add("ecosystem", "Внедрение рекомендательных моделей в мобильном приложении", "Метрика",
    "Конверсия рекомендованных продуктов", "ecosystem")

# --- it_reliability (Кузнецова) ---
add("it_reliability", "Повышение доступности ключевых банковских систем", "КПЭ",
    "SLA доступности процессингового центра", "it_reliability")
add("it_reliability", "Сокращение времени восстановления после сбоя", "Ключевой результат",
    "Среднее время восстановления сервиса (MTTR)", "it_reliability")
add("it_reliability", "Миграция legacy-систем в облачную инфраструктуру", "Метрика",
    "Доля систем, мигрированных в облако", "it_reliability")
add("it_reliability", "Развитие партнёрской программы с образовательными платформами",
    "Ключевой результат", "Число партнёрств с образовательными платформами",
    None)  # осиротевшая

# --- sme_lending (Морозов) ---
add("sme_lending", "Рост объёма кредитования малого и среднего бизнеса", "КПЭ",
    "Объём выдач кредитов МСП", "sme_lending")
add("sme_lending", "Увеличение числа активных клиентов сегмента МСП", "КПЭ",
    "Число активных клиентов МСП", "sme_lending")
add("sme_lending", "Развитие продуктовой линейки для начинающих предпринимателей",
    "Ключевой результат", "Число выданных стартовых кредитов ИП", "sme_lending")
# конфликтная пара 3 (МСП vs риски)
add("sme_lending", "Упрощение выдачи необеспеченных кредитов МСП", "Метрика",
    "Объём выданных кредитов МСП без залогового обеспечения", "sme_lending",
    polarity="higher_is_better")

# --- transactional_income (Соловьёва) ---
add("transactional_income", "Рост комиссионного дохода от эквайринга", "КПЭ",
    "Комиссионный доход от эквайринга", "transactional_income")
add("transactional_income", "Рост числа торговых точек-партнёров", "Ключевой результат",
    "Число активных точек эквайринга", "transactional_income")
# дубль-пара 4 (МСП-клиентская база, вариант «от транзакционного бизнеса»)
add("transactional_income", "Рост клиентской базы малого и среднего бизнеса", "КПЭ",
    "Число клиентов МСП с активным РКО", "transactional_income")
add("transactional_income", "Развитие продаж дебетовых карт для сегмента МСП", "Метрика",
    "Число выпущенных корпоративных дебетовых карт", "transactional_income")

# --- investments (Егоров) ---
add("investments", "Рост активов клиентов на брокерском обслуживании", "КПЭ",
    "Активы под управлением на брокерских счетах", "investments")
add("investments", "Расширение линейки инвестиционных продуктов для начинающих инвесторов",
    "Ключевой результат", "Число розничных инвестиционных продуктов в линейке",
    None)  # осиротевшая
add("investments", "Рост числа клиентов с открытым брокерским счётом", "Метрика",
    "Число активных брокерских счетов", "investments")

# --- engagement (Фомина) ---
add("engagement", "Повышение индекса вовлечённости персонала", "КПЭ",
    "eNPS сотрудников", "engagement")
add("engagement", "Снижение текучести кадров на массовых позициях", "Ключевой результат",
    "Текучесть персонала на массовых позициях", "engagement")
add("engagement", "Развитие внутренней системы обучения и развития", "Метрика",
    "Число сотрудников, прошедших программы развития", "engagement")
add("engagement", "Внедрение системы электронного архива кадровых документов",
    "Ключевой результат", "Доля кадровых документов в электронном архиве",
    None)  # осиротевшая
add("engagement", "Программа ротации кадров между региональными подразделениями",
    "Метрика", "Число сотрудников, прошедших ротацию", None)  # осиротевшая

# --- esg (Павлов) ---
add("esg", "Повышение доли устойчивого финансирования в кредитном портфеле", "КПЭ",
    "Доля ESG-кредитов в портфеле", "esg")
add("esg", "Развитие программы благотворительности и социальных инициатив",
    "Ключевой результат", "Объём средств, направленных на социальные проекты",
    None)  # осиротевшая
# дубль-пара 2 (ESG, вариант «от устойчивого развития»)
add("esg", "Снижение экологического воздействия операционной деятельности", "Метрика",
    "Углеродный след операционной деятельности банка", "esg")

# --- cti (Дементьева) ---
add("cti", "Сокращение операционных расходов относительно доходов", "КПЭ",
    "Cost-to-Income Ratio по операционному блоку", "cti")
add("cti", "Оптимизация внутреннего документооборота", "Ключевой результат",
    "Доля процессов в электронном документообороте", None)  # осиротевшая
add("cti", "Автоматизация типовых бэк-офисных операций", "Метрика",
    "Доля автоматизированных бэк-офисных операций", "cti")
# конфликтная пара 5 (маркетинг/привлечение vs cost-to-income)
add("cti", "Ограничение расходов на привлечение новых клиентов", "Ключевой результат",
    "Расходы на маркетинг и привлечение клиентов", "cti", polarity="lower_is_better")

# добавим на другую сторону конфликтной пары 5 цель у Романовой (маркетинг/диджитал)
add("digital_sales", "Наращивание бюджета на цифровое привлечение клиентов", "Метрика",
    "Расходы на маркетинг и привлечение клиентов", "digital_sales",
    polarity="higher_is_better")


# ---------- Заполнение весов, плана/факта (детерминированный RNG) ----------


def assign_weights_plan_fact(goals: list[GoalSpec]) -> None:
    """Веса 3-25, сумма по руководителю ~80-120; план/факт с выполнением
    70-140%, большинство 90-115% (несколько выбросов для реалистичности)."""
    by_manager: dict[str, list[GoalSpec]] = {}
    for g in goals:
        by_manager.setdefault(g.manager.emp_code, []).append(g)

    for manager_goals in by_manager.values():
        n = len(manager_goals)
        target_sum = rng.randint(80, 120)
        raw = [rng.randint(3, 25) for _ in range(n)]
        scale = target_sum / sum(raw)
        weights = [max(3, min(25, round(w * scale))) for w in raw]
        # подгонка последнего веса, чтобы сумма не уезжала далеко от диапазона
        drift = target_sum - sum(weights)
        weights[-1] = max(3, min(25, weights[-1] + drift))

        for goal, weight in zip(manager_goals, weights, strict=True):
            goal.weight = weight
            plan = rng.uniform(40.0, 95.0) if rng.random() < 0.5 else rng.uniform(500, 50000)
            # 80% в реалистичном диапазоне 90-115%, 20% — выбросы 70-140%
            completion = (
                rng.uniform(0.90, 1.15) if rng.random() < 0.8 else rng.uniform(0.70, 1.40)
            )
            goal.plan = round(plan, 2)
            goal.fact = round(plan * completion, 2)


assign_weights_plan_fact(GOALS_B)
assign_weights_plan_fact(GOALS_B1)


# ---------- Сборка DataFrame в формате docs/DATA_SCHEMA.md ----------


def build_dataframe() -> pd.DataFrame:
    rows: list[dict[str, object]] = []
    goal_id = FIRST_GOAL_ID
    kr_id = FIRST_KR_ID
    all_goals = GOALS_B + GOALS_B1
    for goal in all_goals:
        goal.goal_id = goal_id
        goal.key_result_id = kr_id
        rows.append(
            {
                "emp_code": goal.manager.emp_code,
                "fio": goal.manager.fio,
                "post": goal.manager.post,
                "entity": goal.manager.level,
                "department": goal.manager.department,
                "goal_id": goal.goal_id,
                "goal_name": goal.name,
                "goal_type": goal.goal_type,
                "goal_weight": goal.weight,
                "key_result_id": goal.key_result_id,
                "key_result_name": goal.kr_name,
                "result_plan": goal.plan,
                "result_fact": goal.fact,
                "prozt_fact": round(goal.fact / goal.plan * 100, 1) if goal.plan else None,
                "tracking_system": rng.choice(["SberDocs", "Jira", "Confluence"]),
                "tracking_link": f"https://tracking.internal/goal/{goal.goal_id}",
                "metric_polarity": goal.metric_polarity,
            }
        )
        goal_id += 1
        kr_id += 1
    return pd.DataFrame(rows)


def resolve_contributes_to() -> list[tuple[int, int]]:
    """(child_goal_id, parent_goal_id) для B-1 -> B. Осиротевшие (contributes_to_domain
    is None) сознательно не получают пару — это и есть находка детектора."""
    b_by_domain = {g.contributes_to_domain: g.goal_id for g in GOALS_B}
    links = []
    for g in GOALS_B1:
        if g.contributes_to_domain is None:
            continue
        parent_id = b_by_domain.get(g.contributes_to_domain)
        if parent_id is None:
            raise ValueError(f"неизвестный домен-родитель: {g.contributes_to_domain!r}")
        links.append((g.goal_id, parent_id))
    return links


# ---------- own_products.yaml — продукты с реальными goal_id ----------


def _goal_id_by_name(name: str) -> int:
    for g in GOALS_B + GOALS_B1:
        if g.name == name:
            return g.goal_id
    raise ValueError(f"цель не найдена: {name!r}")


def build_own_products_yaml() -> dict[str, Any]:
    passives_goal = _goal_id_by_name("Наращивание остатков на накопительных счетах")
    term_deposit_goal = _goal_id_by_name("Рост объёма срочных вкладов физических лиц")
    consumer_loan_goal = _goal_id_by_name("Наращивание объёма выдач потребительских кредитов")
    credit_card_goal = _goal_id_by_name("Рост портфеля кредитных карт")
    debit_card_goal = _goal_id_by_name("Развитие продаж дебетовых карт для сегмента МСП")
    mortgage_goal = _goal_id_by_name("Рост объёма выдач ипотечных кредитов")
    auto_loan_goal = _goal_id_by_name("Развитие автокредитования")
    brokerage_goal = _goal_id_by_name("Рост активов клиентов на брокерском обслуживании")

    return {
        "segments": [
            {"name": "массовая розница", "description": "Массовый розничный сегмент — физлица"},
            {"name": "премиум", "description": "Состоятельные розничные клиенты"},
            {"name": "мсп", "description": "Малый и средний бизнес"},
        ],
        "own_products": [
            {
                "canonical_name": "накопительный счёт", "category": "savings_account",
                "metric": "rate", "polarity": "higher_is_threat", "current_rate": 14.0,
                "margin": 0.02, "targets": ["массовая розница"],
                "substitutes": ["срочный вклад", "дебетовая карта", "брокерский счёт"],
                "contributes_to_goals": [{"goal_id": passives_goal, "weight": 0.4}],
            },
            {
                "canonical_name": "срочный вклад", "category": "term_deposit",
                "metric": "rate", "polarity": "higher_is_threat", "current_rate": 12.0,
                "margin": 0.03, "targets": ["массовая розница"],
                "substitutes": ["накопительный счёт"],
                "contributes_to_goals": [{"goal_id": term_deposit_goal, "weight": 0.5}],
            },
            {
                "canonical_name": "потребительский кредит", "category": "consumer_loan",
                "metric": "rate", "polarity": "lower_is_threat", "current_rate": 22.0,
                "margin": 0.07, "targets": ["массовая розница"],
                "substitutes": ["кредитная карта"],
                "contributes_to_goals": [{"goal_id": consumer_loan_goal, "weight": 0.4}],
            },
            {
                "canonical_name": "кредитная карта", "category": "credit_card",
                "metric": "cashback_rate", "polarity": "higher_is_threat", "current_rate": 5.0,
                "margin": 0.05, "targets": ["массовая розница", "премиум"],
                "substitutes": ["потребительский кредит"],
                "contributes_to_goals": [{"goal_id": credit_card_goal, "weight": 0.3}],
            },
            {
                "canonical_name": "дебетовая карта", "category": "debit_card",
                "metric": "cashback_rate", "polarity": "higher_is_threat", "current_rate": 3.0,
                "margin": 0.015, "targets": ["массовая розница", "мсп"],
                "substitutes": ["накопительный счёт"],
                "contributes_to_goals": [{"goal_id": debit_card_goal, "weight": 0.2}],
            },
            {
                "canonical_name": "ипотека", "category": "mortgage",
                "metric": "rate", "polarity": "lower_is_threat", "current_rate": 18.5,
                "margin": 0.025, "targets": ["массовая розница", "премиум"],
                "substitutes": [],
                "contributes_to_goals": [{"goal_id": mortgage_goal, "weight": 0.5}],
            },
            {
                "canonical_name": "автокредит", "category": "auto_loan",
                "metric": "rate", "polarity": "lower_is_threat", "current_rate": 19.0,
                "margin": 0.045, "targets": ["массовая розница"],
                "substitutes": [],
                "contributes_to_goals": [{"goal_id": auto_loan_goal, "weight": 0.4}],
            },
            {
                "canonical_name": "брокерский счёт", "category": "brokerage",
                "metric": "commission_rate", "polarity": "lower_is_threat", "current_rate": 0.3,
                "margin": 0.01, "targets": ["премиум", "массовая розница"],
                "substitutes": ["накопительный счёт"],
                "contributes_to_goals": [{"goal_id": brokerage_goal, "weight": 0.3}],
            },
        ],
    }


HEADER_COMMENT = """\
# Свои продукты («наш банк») с полярностью метрик и парами каннибализации.
# Полярность: higher_is_threat — выше значение у конкурента = угроза нам;
# lower_is_threat — наоборот. См. docs/ONTOLOGY.md.
#
# Сгенерировано backend/scripts/generate_synthetic_goals.py (Часть B,
# 2026-07-17) — goal_id ссылаются на синтетический граф целей
# (data/raw/goals_export.xlsx), не на реальную выгрузку Сбера.
"""


def main() -> None:
    df = build_dataframe()
    xlsx_columns = [
        "emp_code", "fio", "post", "entity", "department", "goal_id", "goal_name",
        "goal_type", "goal_weight", "key_result_id", "key_result_name", "result_plan",
        "result_fact", "prozt_fact", "tracking_system", "tracking_link", "metric_polarity",
    ]
    OUTPUT_XLSX.parent.mkdir(parents=True, exist_ok=True)
    df[xlsx_columns].to_excel(OUTPUT_XLSX, index=False)
    log.info("goals_export_written", file=str(OUTPUT_XLSX), rows=len(df))

    links = resolve_contributes_to()
    orphans = [g for g in GOALS_B1 if g.contributes_to_domain is None]
    log.info(
        "synthetic_graph_summary",
        b_goals=len(GOALS_B), b1_goals=len(GOALS_B1),
        contributes_to_links=len(links), orphans=len(orphans),
    )

    products = build_own_products_yaml()
    with OUTPUT_PRODUCTS_YAML.open("w", encoding="utf-8") as f:
        f.write(HEADER_COMMENT)
        yaml.dump(products, f, allow_unicode=True, sort_keys=False, default_flow_style=False)
    log.info("own_products_written", file=str(OUTPUT_PRODUCTS_YAML))

    # Связи CONTRIBUTES_TO применяются отдельным шагом после import_goals.py
    # (когда узлы Goal уже существуют в графе) — scripts.apply_synthetic_links.
    links_path = REPO_ROOT / "data" / "generated" / "synthetic_contributes_to.json"
    links_path.parent.mkdir(parents=True, exist_ok=True)
    links_path.write_text(json.dumps(links), encoding="utf-8")
    log.info("contributes_to_links_written", file=str(links_path), count=len(links))


if __name__ == "__main__":
    main()
