"""Юнит-тесты чистой функции дедупа/валидации сигналов (A2)."""

from datetime import date

from app.layer4_analytics.signal_validation import (
    CONFIDENCE_EXCLUSION_THRESHOLD,
    SignalRecord,
    deduplicate_and_validate,
    fingerprint,
)


def _signal(
    signal_id: str,
    competitor: str | None = "Т-Банк",
    product: str | None = "накопительный счёт",
    signal_type: str = "rate_change",
    d: date = date(2026, 7, 6),  # понедельник, ISO-неделя 28
    credibility: float = 0.7,
    max_confidence: float = 0.9,
) -> SignalRecord:
    return SignalRecord(
        signal_id=signal_id,
        signal_type=signal_type,
        date=d,
        credibility=credibility,
        max_confidence=max_confidence,
        competitor=competitor,
        product=product,
    )


def test_fingerprint_none_without_competitor_and_product() -> None:
    s = _signal("s1", competitor=None, product=None)
    assert fingerprint(s) is None


def test_fingerprint_same_for_same_week_competitor_product_type() -> None:
    a = _signal("a", d=date(2026, 7, 6))  # понедельник
    b = _signal("b", d=date(2026, 7, 10))  # пятница той же недели
    assert fingerprint(a) == fingerprint(b)


def test_fingerprint_differs_across_weeks() -> None:
    a = _signal("a", d=date(2026, 7, 6))
    b = _signal("b", d=date(2026, 7, 13))  # следующая неделя
    assert fingerprint(a) != fingerprint(b)


def test_duplicate_pair_keeps_higher_credibility_as_original() -> None:
    less_credible = _signal("s1", credibility=0.5)
    more_credible = _signal("s2", credibility=0.9)

    results = {
        r.signal_id: r
        for r in deduplicate_and_validate([less_credible, more_credible])
    }

    assert results["s2"].is_duplicate_of is None
    assert results["s1"].is_duplicate_of == "s2"


def test_no_duplicate_for_different_fingerprints() -> None:
    a = _signal("a", competitor="Т-Банк")
    b = _signal("b", competitor="Сбербанк")

    results = {r.signal_id: r for r in deduplicate_and_validate([a, b])}

    assert results["a"].is_duplicate_of is None
    assert results["b"].is_duplicate_of is None


def test_low_confidence_excluded_from_timeseries() -> None:
    low = _signal("s1", max_confidence=CONFIDENCE_EXCLUSION_THRESHOLD - 0.01)
    high = _signal("s2", competitor="Сбербанк", max_confidence=0.9)

    results = {r.signal_id: r for r in deduplicate_and_validate([low, high])}

    assert results["s1"].excluded_from_timeseries is True
    assert results["s2"].excluded_from_timeseries is False


def test_exclusion_independent_of_duplicate_status() -> None:
    """Дубль с высокой уверенностью не исключается из тайм-серий только
    потому, что он дубль — is_duplicate_of и excluded_from_timeseries
    считаются независимо друг от друга."""
    original = _signal("orig", credibility=0.9, max_confidence=0.9)
    duplicate = _signal("dup", credibility=0.5, max_confidence=0.9)

    results = {r.signal_id: r for r in deduplicate_and_validate([original, duplicate])}

    assert results["dup"].is_duplicate_of == "orig"
    assert results["dup"].excluded_from_timeseries is False
