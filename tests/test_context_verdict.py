"""Проверка позиций, повторных рейзов, ALL-IN, матрицы 13x13 и вердикта."""

from backend.context_verdict import (
    ContextAndVerdictInput,
    compute_raise_escalation_multiplier,
    compute_raise_multiple_label,
    compute_seat_positions,
    evaluate_context_and_verdict,
    get_next_btn_seat,
)
from backend.contracts import (
    ActionType,
    AllInKind,
    HandEvent,
    HandParticipant,
    ParticipantStatus,
    RelativeTurnOrder,
    SeatConfig,
    Street,
    VerdictAction,
)
from backend.probabilities import ProbabilityInput, calculate_base_probabilities


def test_positions_and_eliminated_skip() -> None:
    participants = {
        0: HandParticipant(seat_index=0, player_id="me", status=ParticipantStatus.ACTIVE),
        1: HandParticipant(seat_index=1, player_id="seat-1", status=ParticipantStatus.ELIMINATED),
        2: HandParticipant(seat_index=2, player_id="seat-2", status=ParticipantStatus.ACTIVE),
        3: HandParticipant(seat_index=3, player_id="seat-3", status=ParticipantStatus.ACTIVE),
    }
    pos = compute_seat_positions(
        n_table=4,
        btn_seat=0,
        my_seat=0,
        street=Street.PRE,
        participants=participants,
    )
    # Место 1 выбыло -> SB на 2, BB на 3
    assert pos["btn"] == 0
    assert pos["sb"] == 2
    assert pos["bb"] == 3
    assert get_next_btn_seat(0, 4, participants) == 2

    # Heads-up: остались только 0 и 2 -> BTN == SB == 0, BB == 2
    hu_participants = {
        0: HandParticipant(seat_index=0, player_id="me", status=ParticipantStatus.ACTIVE),
        1: HandParticipant(seat_index=1, player_id="seat-1", status=ParticipantStatus.ELIMINATED),
        2: HandParticipant(seat_index=2, player_id="seat-2", status=ParticipantStatus.ACTIVE),
        3: HandParticipant(seat_index=3, player_id="seat-3", status=ParticipantStatus.ELIMINATED),
    }
    hu_pos = compute_seat_positions(
        n_table=4,
        btn_seat=0,
        my_seat=0,
        street=Street.PRE,
        participants=hu_participants,
    )
    assert hu_pos["btn"] == 0
    assert hu_pos["sb"] == 0
    assert hu_pos["bb"] == 2


def test_reraises_all_in_and_verdict() -> None:
    assert compute_raise_multiple_label(0) is None
    assert compute_raise_multiple_label(1) == "x2"
    assert compute_raise_multiple_label(2) == "x4"
    assert compute_raise_multiple_label(3) == "x8"
    assert compute_raise_escalation_multiplier(2) > compute_raise_escalation_multiplier(1)

    seats = [
        SeatConfig(seat_index=0, player_id="me", name="Я", is_me=True),
        SeatConfig(seat_index=1, player_id="seat-1", name="Игрок #2"),
        SeatConfig(seat_index=2, player_id="seat-2", name="Игрок #3"),
    ]
    participants = {
        0: HandParticipant(seat_index=0, player_id="me", status=ParticipantStatus.ACTIVE),
        1: HandParticipant(
            seat_index=1,
            player_id="seat-1",
            status=ParticipantStatus.ACTIVE,
            is_all_in=True,
            all_in_kind=AllInKind.DELIBERATE,
            all_in_street=Street.FLOP,
        ),
        2: HandParticipant(seat_index=2, player_id="seat-2", status=ParticipantStatus.ACTIVE),
    }
    events = [
        HandEvent(
            id="ev-1",
            street=Street.FLOP,
            seat_index=1,
            player_id="seat-1",
            action=ActionType.ALL_IN,
            all_in_kind=AllInKind.DELIBERATE,
            rel_order=RelativeTurnOrder.BEFORE_ME,
            facing_raise=1,
            raise_seq_on_street=1,
        )
    ]

    probs = calculate_base_probabilities(
        ProbabilityInput(
            my_cards=("As", "Ah"),
            board_cards=["Ad", "7c", "2s"],
            n_table=3,
            n_active=3,
            iterations=400,
            seed=7,
        )
    )
    out = evaluate_context_and_verdict(
        ContextAndVerdictInput(
            n_table=3,
            btn_seat=0,
            my_seat=0,
            street=Street.FLOP,
            participants=participants,
            events=events,
            probabilities=probs,
            my_cards=("As", "Ah"),
            board_cards=["Ad", "7c", "2s"],
            seats=seats,
        )
    )
    assert out.n_ai_opp == 1
    assert out.n_ai_opp_deliberate == 1
    assert out.verdict.action in (VerdictAction.CALL, VerdictAction.RAISE)
    assert len(out.matrix_13x13) == 169
    assert sum(1 for c in out.matrix_13x13 if c.is_my_hand) == 1
    assert out.two_numbers.mode == "EXACT_HAND"
    assert "блеф" not in out.verdict.reason_text.lower()


if __name__ == "__main__":
    test_positions_and_eliminated_skip()
    test_reraises_all_in_and_verdict()
    print("CONTEXT & VERDICT OK")