"""Канонизация имён сущностей (T2.6).

Уровень 1 — нормализация: нижний регистр, ё→е, без пунктуации,
без правовых форм (ПАО, АО, ...), слово «банк» убирается, если после
него остаётся осмысленное имя.
Уровень 2 — словарь алиасов data/seed/aliases.yaml.
Уровни 3 и 4 (эмбеддинги, LLM) — TODO: точки расширения ниже.
"""

import re
from functools import lru_cache
from pathlib import Path

import yaml

ALIASES_FILE = Path(__file__).parents[3] / "data" / "seed" / "aliases.yaml"

LEGAL_FORMS = {"пао", "ао", "ооо", "зао", "оао", "нко"}
_PUNCT = re.compile(r"[^\w\s]", re.UNICODE)


def normalize(name: str) -> str:
    """Уровень 1: детерминированная нормализация строки."""
    text = name.lower().replace("ё", "е")
    text = _PUNCT.sub(" ", text)
    tokens = [t for t in text.split() if t not in LEGAL_FORMS]
    # «банк» убираем только если остаётся что-то осмысленное:
    # «альфа банк» → «альфа», но «т банк» остаётся как есть
    without_bank = [t for t in tokens if t != "банк"]
    if without_bank and sum(len(t) for t in without_bank) >= 2:
        tokens = without_bank
    return " ".join(tokens)


@lru_cache(maxsize=1)
def _alias_index() -> dict[str, str]:
    """нормализованный алиас → каноническое имя."""
    with ALIASES_FILE.open() as f:
        aliases: dict[str, list[str]] = yaml.safe_load(f)["aliases"]
    index: dict[str, str] = {}
    for canonical, variants in aliases.items():
        index[normalize(canonical)] = canonical
        for variant in variants:
            index[normalize(variant)] = canonical
    return index


def canonicalize(name: str) -> str:
    """Каноническое имя сущности: словарь алиасов, иначе нормализация.

    TODO: уровень 3 — сопоставление по эмбеддингам с существующими узлами;
    уровень 4 — LLM-арбитраж спорных случаев. Точки расширения здесь.
    """
    normalized = normalize(name)
    return _alias_index().get(normalized, normalized)
