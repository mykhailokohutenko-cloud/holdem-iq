"""Сквозная проверка HoldemIQService: неполные данные, ALL-IN, шоудауны, сброс и Итог."""

from backend import (
    ActionRecordRequest,
    ActionType,
    AllInKind,
    CompleteHandRequest,
    HoldemIQService,
    MidHandEntryRequest,
    ParticipantStatus,
    Street,
    SummaryTabMode,
)


def test_end_to_end_service_flow() -> None:
    svc = HoldemIQService()
    snap0 = svc.set_table_size(8)
    assert snap0.engine.n_table == 8
    assert snap0.engine.summary_tab.mode == SummaryTabMode.IN_PLAY

    # Неполная рука и вход с середины раздачи (флоп)
    snap1 = svc.enter_mid_hand(
        MidHandEntryRequest(
            board_cards=["As", "Kd", "2c"],
            my_cards=("Ah", None),
            my_seat=0,
            btn_seat=7,
        )
    )
    assert snap1.hand.street == Street.FLOP
    assert not snap1.engine.probabilities["has_full_hand"]

    # Дополняем вторую карту «Я», фиксируем ALL-IN оппонента и завершаем раздачу
    svc.set_my_card(1, "Ad")
    snap2 = svc.record_action(
        ActionRecordRequest(
            seat_index=1,
            action=ActionType.ALL_IN,
            all_in_kind=AllInKind.DELIBERATE,
        )
    )
    assert snap2.engine.n_ai_opp == 1

    snap3 = svc.complete_hand(
        CompleteHandRequest(
            winner_seat_indices=[0],
            is_showdown=True,
            revealed_cards_by_seat={0: ["Ah", "Ad"], 1: ["Ks", "Kc"]},
            auto_start_next_hand=False,
        )
    )
    assert snap3.engine.summary_tab.mode == SummaryTabMode.POST_ROUND_OR_HAND
    assert snap3.engine.summary_tab.winner_seat_indices == [0]

    # Новая раздача: карты шоудауна #1 не блокируют колоду раздачи #2
    snap4 = svc.start_new_hand()
    assert snap4.hand.hand_id == 2
    assert snap4.hand.known_dead_cards == []
    assert snap4.engine.summary_tab.mode == SummaryTabMode.IN_PLAY

    # Выбывание / Возобновить и Полный сброс на BB + 1
    svc.eliminate_player(3)
    assert svc.get_snapshot().hand.participants[3].status == ParticipantStatus.ELIMINATED
    svc.revive_player(3)
    assert svc.get_snapshot().hand.participants[3].status == ParticipantStatus.ACTIVE

    snap_reset = svc.full_reset()
    assert snap_reset.hand.awaiting_first_post_reset_pick is True
    assert snap_reset.first_action_seat_after_reset is not None
    assert "блеф" not in snap_reset.engine.verdict.reason_text.lower()


if __name__ == "__main__":
    test_end_to_end_service_flow()
    print("SERVICE OK")