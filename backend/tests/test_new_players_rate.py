"""Юнит-тесты доли новых игроков темы (A6) — чистые функции, без БД."""

from app.layer4_analytics.time_series import compute_new_players_rate, first_seen_months


def test_first_seen_months_takes_earliest() -> None:
    pairs = [
        ("2026-03-01", "Банк А"),
        ("2026-01-01", "Банк А"),  # раньше, должно победить
        ("2026-02-01", "Банк Б"),
    ]
    assert first_seen_months(pairs) == {"Банк А": "2026-01-01", "Банк Б": "2026-02-01"}


def test_new_players_rate_all_new_in_first_window() -> None:
    first_seen = {"А": "2026-05-01", "Б": "2026-05-01"}
    assert compute_new_players_rate(first_seen, "2026-05-01") == 1.0


def test_new_players_rate_drops_after_window_expires() -> None:
    """Игрок, впервые замеченный в январе, перестаёт быть «новым» уже в мае
    (окно 3 месяца: window_start мая = март, январь вне окна)."""
    first_seen = {"старый": "2026-01-01", "новый": "2026-05-01"}
    rate = compute_new_players_rate(first_seen, "2026-05-01")
    assert rate == 0.5  # из 2 всего игроков — 1 новый


def test_new_players_rate_zero_without_any_players() -> None:
    assert compute_new_players_rate({}, "2026-05-01") == 0.0


def test_new_players_rate_ignores_players_from_future() -> None:
    """Игрок, впервые появившийся ПОСЛЕ as_of_month, не должен учитываться
    ни в числителе, ни в знаменателе — no-lookahead для тайм-серии."""
    first_seen = {"давний": "2026-01-01", "будущий": "2026-08-01"}
    rate = compute_new_players_rate(first_seen, "2026-05-01")
    assert rate == 0.0  # только "давний" учтён (вне окна), "будущий" в будущем


def test_new_players_rate_window_boundary_inclusive() -> None:
    """window_months=3 для мая означает окно [март, май] включительно."""
    first_seen = {"мартовский": "2026-03-01", "февральский": "2026-02-01"}
    rate = compute_new_players_rate(first_seen, "2026-05-01")
    assert rate == 0.5  # мартовский внутри окна, февральский — нет
