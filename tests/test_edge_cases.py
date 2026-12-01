"""Расширенные тесты граничных случаев и инвариантов Python-ядра HoldemIQ."""

from backend import (
    ActionRecordRequest,
    ActionType,
    AllInKind,
    CompleteHandRequest,
    HandParticipant,
    HoldemIQService,
    MidHandEntryRequest,
    ParticipantStatus,
    ProbabilityInput,
    RelativeTurnOrder,
    Street,
    SummaryTabMode,
    VerdictAction,
    calculate_base_probabilities,
    compute_seat_positions,
    get_remaining_deck,
)


def _assert_no_forbidden_hints(text: str) -> None:
    lowered = text.lower()
    assert "блеф" not in lowered


def test_incomplete_board_and_mid_hand_entry() -> None:
    svc = HoldemIQService()
    svc.set_my_card(0, "As")
    svc.set_my_card(1, "Kh")

    # 1 карта борда и 2 карты борда не должны ломать пересчёт
    snap_1 = svc.set_board_cards(["2c"])
    assert snap_1.engine.probabilities["has_full_hand"] is True
    assert snap_1.engine.probabilities["p_draw_plus"] >= 0.0
    _assert_no_forbidden_hints(snap_1.engine.verdict.reason_text)

    snap_2 = svc.set_board_cards(["2c", "7d"])
    assert len(snap_2.hand.board_cards) == 2
    assert snap_2.engine.two_numbers.mode == "EXACT_HAND"

    # Вход с середины раздачи на 4 картах борда (тёрн)
    snap_mid = svc.enter_mid_hand(
        MidHandEntryRequest(
            board_cards=["2c", "7d", "9s", "Th"],
            my_cards=("As", "Kh"),
            my_seat=2,
            btn_seat=0,
            folded_seat_indices=[1],
        )
    )
    assert snap_mid.hand.entry_mode == "MidHandEntry"
    assert snap_mid.hand.street == Street.TURN
    assert snap_mid.hand.participants[1].status == ParticipantStatus.FOLDED


def test_heads_up_positions_and_two_active_fold() -> None:
    svc = HoldemIQService()
    svc.set_table_size(2)
    svc.set_btn_seat(0)
    svc.set_my_seat(0)
    svc.set_my_card(0, "Qd")
    svc.set_my_card(1, "Jd")

    pos_pre = compute_seat_positions(2, 0, 0, Street.PRE)
    assert pos_pre["btn"] == 0
    assert pos_pre["sb"] == 0
    assert pos_pre["bb"] == 1

    # При 2 активных участниках FOLD не должен опускать N_active ниже 2
    snap = svc.record_action(
        ActionRecordRequest(
            seat_index=1,
            action=ActionType.FOLD,
            street=Street.PRE,
            rel_order=RelativeTurnOrder.BEFORE_ME,
        )
    )
    assert snap.engine.n_table == 2
    assert snap.engine.n_active == 2


def test_royal_board_tie_and_winner_not_defaulting_to_dealer() -> None:
    split_probs = calculate_base_probabilities(
        ProbabilityInput(
            my_cards=("2c", "3d"),
            board_cards=["As", "Ks", "Qs", "Js", "Ts"],
            n_table=2,
            n_active=2,
            iterations=400,
            seed=55,
        )
    )
    assert split_probs.has_full_hand is True
    assert split_probs.p_tie > 0.0
    assert split_probs.p_win_raw < 1.0
    assert abs((split_probs.p_win_raw + split_probs.p_tie + split_probs.p_lose_raw) - 1.0) < 1e-9

    svc = HoldemIQService()
    svc.set_table_size(5)
    svc.set_btn_seat(0)
    done = svc.complete_hand(
        CompleteHandRequest(
            winner_seat_indices=[3],
            is_showdown=False,
            auto_start_next_hand=False,
        )
    )
    assert done.engine.summary_tab.mode == SummaryTabMode.POST_ROUND_OR_HAND
    assert done.engine.summary_tab.winner_seat_indices == [3]
    assert 0 not in done.engine.summary_tab.winner_seat_indices


def test_check_vs_call_and_all_in_escalation() -> None:
    svc = HoldemIQService()
    svc.set_table_size(6)
    svc.set_my_seat(2)
    svc.set_my_card(0, "7h")
    svc.set_my_card(1, "2c")
    svc.set_board_cards(["As", "Kd", "9s"])

    # Без рейза (facingRaise == 0) при слабой руке должен быть CHECK, а не CALL/FOLD
    free_snap = svc.get_snapshot()
    assert free_snap.engine.turn_context["facing_raise"] == 0
    assert free_snap.engine.verdict.action == VerdictAction.CHECK

    # Повторный рейз + осознанный и вынужденный ALL-IN + повышение поверх ALL-IN
    svc.record_action(
        ActionRecordRequest(
            seat_index=3,
            action=ActionType.RAISE,
            street=Street.FLOP,
            rel_order=RelativeTurnOrder.AFTER_ME,
        )
    )
    svc.record_action(
        ActionRecordRequest(
            seat_index=4,
            action=ActionType.ALL_IN,
            all_in_kind=AllInKind.DELIBERATE,
            street=Street.FLOP,
            rel_order=RelativeTurnOrder.AFTER_ME,
        )
    )
    svc.record_action(
        ActionRecordRequest(
            seat_index=5,
            action=ActionType.ALL_IN,
            all_in_kind=AllInKind.FORCED,
            street=Street.FLOP,
            rel_order=RelativeTurnOrder.AFTER_ME,
        )
    )
    raised_over = svc.record_action(
        ActionRecordRequest(
            seat_index=3,
            action=ActionType.RAISE,
            street=Street.FLOP,
            rel_order=RelativeTurnOrder.AFTER_ME,
        )
    )
    assert raised_over.engine.turn_context["facing_raise"] == 1
    assert raised_over.engine.verdict.action != VerdictAction.CHECK
    assert raised_over.engine.n_ai_opp == 2
    assert raised_over.engine.n_ai_opp_deliberate == 1
    assert raised_over.engine.n_ai_opp_forced == 1
    assert raised_over.engine.raise_multiple_label in ("x2", "x4", "x8")


def test_showdown_isolation_eliminate_revive_and_reset_focus() -> None:
    svc = HoldemIQService()
    svc.set_table_size(4)
    svc.set_btn_seat(0)
    svc.set_my_seat(0)

    # Накапливаем профиль оппонента в раздаче #1 и завершаем шоудаун с картами As, Ad
    svc.record_action(
        ActionRecordRequest(seat_index=1, action=ActionType.RAISE, street=Street.PRE)
    )
    svc.complete_hand(
        CompleteHandRequest(
            winner_seat_indices=[1],
            is_showdown=True,
            revealed_cards_by_seat={1: ["As", "Ad"], 0: ["Kc", "Qc"]},
            auto_start_next_hand=True,
        )
    )
    phi_before_elim = svc.get_snapshot().session.players["seat-1"].phi
    assert phi_before_elim > 0.0

    # Изоляция карт шоудауна #1 в раздаче #2
    rem_h2 = get_remaining_deck(hand_cards=("2d", "3c"), board_cards=[], known_dead_cards=[])
    assert "As" in rem_h2 and "Ad" in rem_h2

    # Выбывание -> Возобновить с сохранением Phi_i
    svc.eliminate_player(1)
    assert svc.get_snapshot().hand.participants[1].status == ParticipantStatus.ELIMINATED
    svc.revive_player(1)
    assert svc.get_snapshot().hand.participants[1].status == ParticipantStatus.ACTIVE
    assert svc.get_snapshot().session.players["seat-1"].phi == phi_before_elim

    # Полный сброс и фокус на BB + 1
    reset_snap = svc.full_reset()
    assert reset_snap.hand.awaiting_first_post_reset_pick is True
    expected_bb_plus_1 = (
        reset_snap.engine.positions["bb"] + 1
    ) % reset_snap.engine.n_table
    assert reset_snap.first_action_seat_after_reset == expected_bb_plus_1

if __name__ == "__main__":
    test_incomplete_board_and_mid_hand_entry()
    test_heads_up_positions_and_two_active_fold()
    test_royal_board_tie_and_winner_not_defaulting_to_dealer()
    test_check_vs_call_and_all_in_escalation()
    test_showdown_isolation_eliminate_revive_and_reset_focus()
    print("EDGE CASES OK")