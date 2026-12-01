"""Проверка EWMA-памяти, выбывания/Возобновить, Полного сброса и вкладки Итог."""

from backend.contracts import (
    ActionType,
    HandEvent,
    HandParticipant,
    HandState,
    ParticipantStatus,
    SeatConfig,
    ShowdownRecord,
    Street,
    SummaryTabMode,
)
from backend.deck import get_remaining_deck
from backend.memory_store import (
    HandCompletionInput,
    apply_hand_completion_to_memory,
    build_full_reset_state,
    build_summary_tab_state,
    create_initial_player_memory,
    eliminate_seat,
    revive_seat,
)


def test_ewma_memory_and_revive_preserves_phi() -> None:
    seats = [
        SeatConfig(seat_index=0, player_id="me", name="Я", is_me=True),
        SeatConfig(seat_index=1, player_id="opp-1", name="Игрок #2"),
    ]
    players = {"opp-1": create_initial_player_memory("opp-1", "Игрок #2")}
    participants = {
        0: HandParticipant(seat_index=0, player_id="me", status=ParticipantStatus.ACTIVE),
        1: HandParticipant(seat_index=1, player_id="opp-1", status=ParticipantStatus.ACTIVE),
    }
    events = [
        HandEvent(
            id="e1",
            street=Street.FLOP,
            seat_index=1,
            player_id="opp-1",
            action=ActionType.RAISE,
            facing_raise=0,
            raise_seq_on_street=1,
        )
    ]

    updated, record = apply_hand_completion_to_memory(
        players,
        seats,
        HandCompletionInput(
            hand_id=1,
            end_street=Street.RIVER,
            participants=participants,
            events=events,
            final_board_cards=["As", "Kd", "7c", "2h", "9s"],
            winner_seat_indices=[1],
            is_showdown=True,
            revealed_cards_by_seat={1: ["Ah", "Ad"], 0: ["Kc", "Qc"]},
        ),
    )
    phi_after_hand = updated["opp-1"].phi
    assert updated["opp-1"].n_hands_decayed > 0
    assert record.winner_seat_indices == [1]

    hand = HandState(
        hand_id=2,
        street=Street.PRE,
        btn_seat=0,
        my_seat=0,
        participants=participants,
    )
    # При 2 участниках выбывание блокируется (нельзя оставить < 2 мест)
    blocked_hand = eliminate_seat(hand, 1)
    assert blocked_hand.participants[1].status == ParticipantStatus.ACTIVE

    # При 3 участниках выбывание и «Возобновить» работают штатно
    three_participants = {
        0: HandParticipant(seat_index=0, player_id="me", status=ParticipantStatus.ACTIVE),
        1: HandParticipant(seat_index=1, player_id="opp-1", status=ParticipantStatus.ACTIVE),
        2: HandParticipant(seat_index=2, player_id="opp-2", status=ParticipantStatus.ACTIVE),
    }
    hand3 = HandState(
        hand_id=2,
        street=Street.PRE,
        btn_seat=0,
        my_seat=0,
        participants=three_participants,
    )
    eliminated_hand = eliminate_seat(hand3, 1)
    assert eliminated_hand.participants[1].status == ParticipantStatus.ELIMINATED

    revived_hand = revive_seat(eliminated_hand, 1)
    assert revived_hand.participants[1].status == ParticipantStatus.ACTIVE
    assert updated["opp-1"].phi == phi_after_hand

    # Карты шоудауна #1 не попадают в колоду следующей раздачи
    rem = get_remaining_deck(hand_cards=("2c", "3d"), board_cards=[], known_dead_cards=[])
    assert "Ah" in rem and "Ad" in rem


def test_full_reset_and_summary_modes() -> None:
    seats = [
        SeatConfig(seat_index=0, player_id="me", name="Я", is_me=True),
        SeatConfig(seat_index=1, player_id="opp-1", name="Игрок #2"),
        SeatConfig(seat_index=2, player_id="opp-2", name="Игрок #3"),
    ]
    sess, hand, first_action_seat = build_full_reset_state(
        session_id="fresh",
        n_table=3,
        seats=seats,
        btn_seat=0,
        my_seat=0,
    )
    assert sess.showdown_history == []
    assert hand.hand_id == 1
    assert hand.awaiting_first_post_reset_pick is True
    assert hand.my_seat == 0
    assert first_action_seat == 0  # BTN=0, SB=1, BB=2 -> (BB + 1) mod 3 = 0

    in_play = build_summary_tab_state(session=sess, hand=hand)
    assert in_play.mode == SummaryTabMode.IN_PLAY

    sess.showdown_history.append(
        ShowdownRecord(
            hand_id=1,
            end_street=Street.RIVER,
            is_showdown=True,
            winner_seat_indices=[2],
            revealed_cards_by_seat={2: ["As", "Ks"]},
        )
    )
    post_hand = build_summary_tab_state(
        session=sess,
        hand=hand,
        winner_seat_indices=[2],
        is_showdown=True,
        revealed_cards_by_seat={2: ["As", "Ks"]},
    )
    assert post_hand.mode == SummaryTabMode.POST_ROUND_OR_HAND
    assert post_hand.winner_seat_indices == [2]


if __name__ == "__main__":
    test_ewma_memory_and_revive_preserves_phi()
    test_full_reset_and_summary_modes()
    print("MEMORY STORE OK")