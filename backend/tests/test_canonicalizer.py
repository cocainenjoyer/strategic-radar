from app.layer2_extract.canonicalizer import canonicalize, normalize


def test_normalize_lowercase_punctuation_yo() -> None:
    assert normalize("Накопительный Счёт!") == "накопительный счет"


def test_normalize_removes_legal_forms() -> None:
    # правовая форма уходит, «банк» внутри слова не трогаем
    assert normalize("ПАО Сбербанк") == "сбербанк"


def test_normalize_keeps_bank_when_name_would_vanish() -> None:
    # «т банк»: без «банк» остаётся один символ — слово сохраняем
    assert normalize("Т-Банк") == "т банк"


def test_normalize_drops_bank_when_name_remains() -> None:
    assert normalize("Альфа-Банк") == "альфа"


def test_canonicalize_via_aliases() -> None:
    assert canonicalize("Тинькофф") == "Т-Банк"
    assert canonicalize("Т-Банк") == "Т-Банк"
    assert canonicalize("ПАО Сбербанк") == "Сбербанк"
    assert canonicalize("Банк России") == "ЦБ РФ"
    assert canonicalize("Альфа-Банк") == "Альфа-Банк"


def test_canonicalize_unknown_returns_normalized() -> None:
    assert canonicalize("Новый Неизвестный Финтех") == "новый неизвестный финтех"
