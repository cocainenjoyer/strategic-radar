from scripts.link_goals_across_levels import select_candidates


def test_select_candidates_above_threshold() -> None:
    b1 = [(200, "Увеличить портфель вкладов"), (201, "Снизить отток клиентов")]
    b = [(100, "Рост розничного бизнеса")]
    # Векторы подобраны руками: первая цель близка к B-цели, вторая ортогональна
    b1_vectors = [[1.0, 0.1, 0.0], [0.0, 0.0, 1.0]]
    b_vectors = [[1.0, 0.0, 0.0]]

    candidates = select_candidates(b1, b, b1_vectors, b_vectors, threshold=0.75)

    assert len(candidates) == 1
    assert candidates[0].goal_b1 == 200
    assert candidates[0].goal_b == 100
    assert candidates[0].similarity > 0.99


def test_select_candidates_sorted_desc() -> None:
    b1 = [(1, "a"), (2, "b")]
    b = [(10, "x")]
    b1_vectors = [[0.8, 0.6], [1.0, 0.0]]
    b_vectors = [[1.0, 0.0]]

    candidates = select_candidates(b1, b, b1_vectors, b_vectors, threshold=0.5)

    assert [c.goal_b1 for c in candidates] == [2, 1]
    assert candidates[0].similarity >= candidates[1].similarity


def test_select_candidates_empty_inputs() -> None:
    assert select_candidates([], [(1, "x")], [], [[1.0]], 0.75) == []
    assert select_candidates([(1, "x")], [], [[1.0]], [], 0.75) == []
