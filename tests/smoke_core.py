"""Smoke-проверка базовых модулей ядра HoldemIQ."""

from backend import (
    HandRankClass,
    ProbabilityInput,
    SessionState,
    ShowdownRecord,
    Street,
    calculate_base_probabilities,
    create_standard_deck,
    evaluate_hand,
    get_past_showdown_cards,
    get_remaining_deck,
)


def run_smoke() -> None:
    # 1. Колода 52 карт и изоляция прошлых шоудаунов
    deck = create_standard_deck()
    assert len(deck) == 52

    past_session = SessionState(
        session_id="sess-1",
        n_table=8,
        showdown_history=[
            ShowdownRecord(
                hand_id=1,
                end_street=Street.RIVER,
                is_showdown=True,
                winner_seat_indices=[2],
                revealed_cards_by_seat={2: ["As", "Ad"], 4: ["Kh", "Kc"]},
            )
        ],
    )
    assert "As" in get_past_showdown_cards(past_session)

    rem_next_hand = get_remaining_deck(
        hand_cards=("7s", "2d"),
        board_cards=[],
        known_dead_cards=[],
    )
    assert len(rem_next_hand) == 50
    assert "As" in rem_next_hand and "Kh" in rem_next_hand

    # 2. Стрит-колесо A-2-3-4-5 и строгий тай-брейк
    wheel = evaluate_hand(["Ah", "2d", "3c", "4s", "5h", "Kd", "9c"])
    six_high = evaluate_hand(["6d", "5c", "4h", "3s", "2c", "Kd", "9c"])
    assert wheel.rank_class == HandRankClass.STRAIGHT
    assert wheel.tiebreaker == (5,)
    assert six_high.score > wheel.score

    # 3. Неполные данные и ничьи / общий борд без ложных 100% побед
    incomplete = calculate_base_probabilities(
        ProbabilityInput(
            my_cards=("Ah", None),
            board_cards=[],
            n_table=6,
            n_active=6,
        )
    )
    assert not incomplete.has_full_hand
    assert incomplete.remaining_deck_count == 51

    board_split = calculate_base_probabilities(
        ProbabilityInput(
            my_cards=("2c", "3d"),
            board_cards=["As", "Ks", "Qs", "Js", "Ts"],
            n_table=2,
            n_active=2,
            iterations=400,
            seed=101,
        )
    )
    assert board_split.has_full_hand
    assert abs((board_split.p_win_raw + board_split.p_tie + board_split.p_lose_raw) - 1.0) < 1e-9
    assert board_split.p_tie > 0.0
    assert board_split.p_win_raw < 1.0

    # 4. Флоп, N_table=15, N_active=7 и p_draw_plus
    flop_res = calculate_base_probabilities(
        ProbabilityInput(
            my_cards=("As", "Ks"),
            board_cards=["Qs", "Js", "2d"],
            n_table=15,
            n_active=7,
            iterations=500,
            seed=42,
        )
    )
    assert flop_res.has_full_hand
    assert flop_res.n_table == 15 and flop_res.n_active == 7 and flop_res.n_opp == 6
    assert abs((flop_res.p_win_raw + flop_res.p_tie + flop_res.p_lose_raw) - 1.0) < 1e-9
    assert flop_res.p_draw_plus >= 0.0

    print("SMOKE OK")


if __name__ == "__main__":
    run_smoke()