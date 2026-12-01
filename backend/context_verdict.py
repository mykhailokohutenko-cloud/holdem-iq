"""Позиционно-событийный контекст, повторные рейзы, ALL-IN, матрица 13x13 и вердикт."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

from .contracts import (
    RANK_TO_INT,
    ActionType,
    AllInKind,
    Card,
    HandEvent,
    HandParticipant,
    MatrixCellUI,
    MatrixZone,
    ParticipantStatus,
    PlayerMemory,
    PositionsInfo,
    RankChar,
    RelativeTurnOrder,
    SeatConfig,
    Street,
    TurnContextInfo,
    TwoNumbersSummary,
    VerdictAction,
    VerdictDecision,
)
from .deck import is_valid_card
from .probabilities import ProbabilityResult

KAPPA_RE = 0.45
DELTA_RE = 0.55
TAU_RE = 0.75
LAMBDA_AI = 1.75
ALPHA_AI = 0.35
PI_MAX = 1.85
G_MAX = 2.80
THETA_AI_1 = 0.14
THETA_AI_EXTRA = 0.12

MATRIX_RANKS_DESC: tuple[RankChar, ...] = (
    "A",
    "K",
    "Q",
    "J",
    "T",
    "9",
    "8",
    "7",
    "6",
    "5",
    "4",
    "3",
    "2",
)


@dataclass(slots=True)
class ContextAndVerdictInput:
    n_table: int
    btn_seat: int
    my_seat: int | None
    street: Street
    participants: Mapping[int, HandParticipant]
    events: Sequence[HandEvent]
    probabilities: ProbabilityResult
    my_cards: tuple[Card | None, Card | None] = (None, None)
    board_cards: Sequence[Card] = ()
    known_dead_cards: Sequence[Card] = ()
    seats: Sequence[SeatConfig] = ()
    player_memories_by_id: Mapping[str, PlayerMemory] | None = None


@dataclass(slots=True)
class ContextAndVerdictOutput:
    n_table: int
    n_active: int
    n_opp: int
    n_ai_opp: int
    n_ai_opp_deliberate: int
    n_ai_opp_forced: int
    ai_me: bool
    raises_on_street: int
    escalation_multiplier: float
    raise_multiple_label: Literal["x2", "x4", "x8"] | None
    positions: PositionsInfo
    turn_context: TurnContextInfo
    p_win_adj: float
    p_tie: float
    p_lose_adj: float
    two_numbers: TwoNumbersSummary
    matrix_13x13: list[MatrixCellUI]
    verdict: VerdictDecision
    g_opp_eff: float
    table_pressure_eff: float


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _norm_seat(seat: int, n_table: int) -> int:
    safe = max(2, int(n_table))
    return ((int(seat) % safe) + safe) % safe


def _is_seat_eligible_for_role(
    seat_index: int,
    participants: Mapping[int, HandParticipant] | None,
) -> bool:
    if not participants:
        return True
    participant = participants.get(seat_index)
    if participant is None:
        return True
    return participant.status != ParticipantStatus.ELIMINATED


def get_next_btn_seat(
    current_btn: int,
    n_table: int,
    participants: Mapping[int, HandParticipant] | None = None,
) -> int:
    """Сдвигает BTN по кругу, пропуская выбывших (ELIMINATED) игроков."""
    safe = max(2, min(15, int(n_table)))
    start = _norm_seat(current_btn, safe)
    if not participants:
        return (start + 1) % safe

    for step in range(1, safe + 1):
        candidate = (start + step) % safe
        if _is_seat_eligible_for_role(candidate, participants):
            return candidate
    return (start + 1) % safe


def _find_next_eligible_seat(
    from_seat: int,
    n_table: int,
    participants: Mapping[int, HandParticipant],
    skip_seats: set[int] | None = None,
) -> int:
    safe = max(2, min(15, int(n_table)))
    start = _norm_seat(from_seat, safe)
    skipped = skip_seats or set()

    for step in range(1, safe + 1):
        candidate = (start + step) % safe
        if candidate not in skipped and _is_seat_eligible_for_role(candidate, participants):
            return candidate
    return start


def compute_seat_positions(
    n_table: int,
    btn_seat: int,
    my_seat: int | None,
    street: Street,
    participants: Mapping[int, HandParticipant] | None = None,
) -> PositionsInfo:
    """
    Вычисляет позиции BTN, SB, BB (включая heads-up при 2 неотсеянных игроках),
    относительную позицию «Я» и позиционный балл pos_score ∈ (0, 1].
    """
    safe = max(2, min(15, int(n_table)))
    btn = _norm_seat(btn_seat, safe)

    eligible_seats = [
        idx for idx in range(safe) if _is_seat_eligible_for_role(idx, participants)
    ]
    is_heads_up = len(eligible_seats) == 2

    if participants:
        if is_heads_up:
            sb = btn
            bb = _find_next_eligible_seat(btn, safe, participants, {btn})
        else:
            sb = _find_next_eligible_seat(btn, safe, participants)
            bb = _find_next_eligible_seat(sb, safe, participants, {sb})
    else:
        if safe == 2:
            sb = btn
            bb = (btn + 1) % safe
        else:
            sb = (btn + 1) % safe
            bb = (btn + 2) % safe

    if my_seat is None or my_seat < 0 or my_seat >= safe:
        return PositionsInfo(
            btn=btn,
            sb=sb,
            bb=bb,
            my_rel_pos=None,
            pos_score=0.5,
        )

    safe_my = int(my_seat)
    my_rel_pos = _norm_seat(safe_my - btn, safe)

    if street == Street.PRE:
        if safe_my == bb:
            pre_order = safe
        elif is_heads_up and safe_my == sb:
            pre_order = 1
        else:
            pre_order = _norm_seat(my_rel_pos - 3, safe) + 1
        pos_score = pre_order / safe
    else:
        post_order = safe if my_rel_pos == 0 else my_rel_pos
        pos_score = post_order / safe

    return PositionsInfo(
        btn=btn,
        sb=sb,
        bb=bb,
        my_rel_pos=my_rel_pos,
        pos_score=_clamp(pos_score, 1.0 / safe, 1.0),
    )


def compute_raise_escalation_multiplier(raise_index_one_based: int) -> float:
    """Множитель эскалации повторного рейза ψ_re(m) для m-го рейза на улице."""
    m = max(1, int(raise_index_one_based))
    return 1.0 + KAPPA_RE * ((1.0 + DELTA_RE) ** (m - 1) - 1.0)


def compute_raise_multiple_label(raises_on_street: int) -> Literal["x2", "x4", "x8"] | None:
    """Текстовый индикатор серии рейзов на улице без денежных сумм ('x2' | 'x4' | 'x8')."""
    count = max(0, int(raises_on_street))
    if count <= 0:
        return None
    if count == 1:
        return "x2"
    if count == 2:
        return "x4"
    return "x8"


def _get_street_weight(street: Street) -> float:
    if street in (Street.RIVER, Street.SHOWDOWN):
        return 1.25
    if street == Street.TURN:
        return 1.15
    if street == Street.FLOP:
        return 1.05
    return 1.0


def _get_draw_weight(street: Street) -> float:
    if street == Street.FLOP:
        return 0.25
    if street == Street.TURN:
        return 0.15
    if street == Street.PRE:
        return 0.15
    return 0.0


def _get_rel_order_weight(rel_order: RelativeTurnOrder) -> float:
    if rel_order == RelativeTurnOrder.AFTER_ME:
        return 1.18
    if rel_order == RelativeTurnOrder.BEFORE_ME:
        return 0.92
    return 1.0


def _build_matrix_13x13(
    *,
    my_cards: tuple[Card | None, Card | None],
    board_cards: Sequence[Card],
    known_dead_cards: Sequence[Card],
    e_eff: float,
    theta_call: float,
    theta_raise: float,
    facing_raise: Literal[0, 1],
) -> list[MatrixCellUI]:
    """Формирует матрицу 13x13 стартовых рук с подсветкой моей руки, блокеров и зон."""
    dead_set: set[Card] = {
        c for c in [*board_cards, *known_dead_cards] if is_valid_card(c)
    }

    my_pair_label: str | None = None
    c0, c1 = my_cards
    if is_valid_card(c0) and is_valid_card(c1):
        assert c0 is not None and c1 is not None
        r0_char, s0 = c0[0], c0[1]
        r1_char, s1 = c1[0], c1[1]
        r0_val = RANK_TO_INT[r0_char]  # type: ignore[index]
        r1_val = RANK_TO_INT[r1_char]  # type: ignore[index]
        if r0_val == r1_val:
            my_pair_label = f"{r0_char}{r1_char}"
        elif r0_val > r1_val:
            my_pair_label = f"{r0_char}{r1_char}{'s' if s0 == s1 else 'o'}"
        else:
            my_pair_label = f"{r1_char}{r0_char}{'s' if s0 == s1 else 'o'}"

    cells: list[MatrixCellUI] = []
    for row_idx, r_row in enumerate(MATRIX_RANKS_DESC):
        v_row = RANK_TO_INT[r_row]
        for col_idx, r_col in enumerate(MATRIX_RANKS_DESC):
            v_col = RANK_TO_INT[r_col]
            is_pair = row_idx == col_idx
            is_suited = row_idx < col_idx

            if is_pair:
                label = f"{r_row}{r_col}"
            elif is_suited:
                label = f"{r_row}{r_col}s"
            else:
                label = f"{r_col}{r_row}o"

            hi_rank = max(r_row, r_col, key=lambda ch: RANK_TO_INT[ch])
            lo_rank = min(r_row, r_col, key=lambda ch: RANK_TO_INT[ch])

            if is_pair:
                avail_cards = [s for s in ("s", "h", "d", "c") if f"{hi_rank}{s}" not in dead_set]
                blocked = len(avail_cards) < 2
            elif is_suited:
                blocked = not any(
                    f"{hi_rank}{s}" not in dead_set and f"{lo_rank}{s}" not in dead_set
                    for s in ("s", "h", "d", "c")
                )
            else:
                blocked = not any(
                    f"{hi_rank}{s1}" not in dead_set and f"{lo_rank}{s2}" not in dead_set
                    for s1 in ("s", "h", "d", "c")
                    for s2 in ("s", "h", "d", "c")
                    if s1 != s2
                )

            hi_val = max(v_row, v_col)
            lo_val = min(v_row, v_col)
            gap = hi_val - lo_val

            norm_strength = (
                (hi_val + lo_val - 4.0) / 24.0
                + (0.14 if is_pair else 0.0)
                + (0.05 if is_suited else 0.0)
                - 0.015 * max(0, gap - 1)
            )
            cell_e = _clamp(0.45 * _clamp(norm_strength, 0.05, 0.98) + 0.55 * e_eff, 0.0, 1.0)
            is_my_hand = my_pair_label == label
            if is_my_hand:
                cell_e = e_eff

            if blocked:
                zone = MatrixZone.BLOCKED
                intensity = 0.0
            elif cell_e >= theta_raise:
                zone = MatrixZone.RAISE_ZONE
                intensity = _clamp((cell_e - theta_raise) / max(0.05, 1.0 - theta_raise), 0.25, 1.0)
            elif cell_e >= theta_call or facing_raise == 0:
                zone = MatrixZone.CALL_CHECK_ZONE
                intensity = _clamp(cell_e, 0.15, 0.85)
            else:
                zone = MatrixZone.FOLD_ZONE
                intensity = _clamp(1.0 - cell_e, 0.15, 0.85)

            cells.append(
                MatrixCellUI(
                    row=row_idx,
                    col=col_idx,
                    label=label,
                    is_pair=is_pair,
                    is_suited=is_suited,
                    is_my_hand=is_my_hand,
                    blocked=blocked,
                    e_eff=round(cell_e, 4),
                    zone=zone,
                    intensity=round(intensity, 3),
                )
            )
    return cells


def evaluate_context_and_verdict(inp: ContextAndVerdictInput) -> ContextAndVerdictOutput:
    """
    Рассчитывает позиционно-событийный контекст, повторные рейзы, ALL-IN,
    корректирует вероятности, формирует «два числа», матрицу 13x13 и вердикт.
    """
    n_table = max(2, min(15, int(inp.n_table)))
    active_street = Street.RIVER if inp.street == Street.SHOWDOWN else inp.street

    positions = compute_seat_positions(
        n_table=n_table,
        btn_seat=inp.btn_seat,
        my_seat=inp.my_seat,
        street=inp.street,
        participants=inp.participants,
    )

    active_participants = [
        p for p in inp.participants.values() if p.status == ParticipantStatus.ACTIVE
    ]
    derived_active = (
        len(active_participants) if active_participants else inp.probabilities.n_active
    )
    n_active = max(2, min(n_table, int(derived_active)))
    n_opp = max(1, n_active - 1)

    ai_me = bool(
        inp.my_seat is not None
        and inp.participants.get(inp.my_seat) is not None
        and inp.participants[inp.my_seat].is_all_in
    )

    active_opp_participants = [
        p
        for p in active_participants
        if inp.my_seat is None or p.seat_index != inp.my_seat
    ]

    ai_opps = [p for p in active_opp_participants if p.is_all_in]
    n_ai_opp = len(ai_opps)
    n_ai_opp_deliberate = sum(
        1 for p in ai_opps if p.all_in_kind != AllInKind.FORCED
    )
    n_ai_opp_forced = sum(
        1 for p in ai_opps if p.all_in_kind == AllInKind.FORCED
    )

    street_events = [ev for ev in inp.events if ev.street == active_street]
    raise_events = [
        ev
        for ev in street_events
        if ev.action == ActionType.RAISE
        or (ev.action == ActionType.ALL_IN and ev.all_in_kind != AllInKind.FORCED)
    ]
    raises_on_street = len(raise_events)
    escalation_multiplier = (
        compute_raise_escalation_multiplier(raises_on_street)
        if raises_on_street > 0
        else 1.0
    )
    raise_multiple_label = compute_raise_multiple_label(raises_on_street)

    memories = inp.player_memories_by_id or {}

    raise_pressure_sum = 0.0
    after_me_raise_pressure = 0.0
    after_me_raises_count = 0
    g_opp_raise_term = 0.0

    for idx, ev in enumerate(raise_events):
        m = idx + 1
        psi_escal = compute_raise_escalation_multiplier(m)
        rel_w = _get_rel_order_weight(ev.rel_order)
        mem = memories.get(ev.player_id)
        phi = _clamp(mem.phi if mem else 0.0, -1.0, 1.0)
        mu = math.exp(0.35 * phi)
        all_in_boost = LAMBDA_AI if ev.action == ActionType.ALL_IN else 1.0

        w_re = psi_escal * rel_w * mu * all_in_boost
        raise_pressure_sum += w_re

        if ev.rel_order == RelativeTurnOrder.AFTER_ME:
            after_me_raise_pressure += w_re
            after_me_raises_count += 1

        if inp.my_seat is None or ev.seat_index != inp.my_seat:
            damped_escal = psi_escal ** TAU_RE
            g_opp_raise_term += 0.22 * rel_w * mu * damped_escal * all_in_boost

    g_opp_call_term = 0.0
    for ev in street_events:
        if ev.action not in (ActionType.CALL, ActionType.CHECK):
            continue
        if inp.my_seat is not None and ev.seat_index == inp.my_seat:
            continue
        mem = memories.get(ev.player_id)
        phi = _clamp(mem.phi if mem else 0.0, -1.0, 1.0)
        weight_base = 0.07 if ev.action == ActionType.CALL else 0.03
        g_opp_call_term += weight_base * _get_rel_order_weight(ev.rel_order) * (1.0 + 0.2 * phi)

    g_opp_profile_term = 0.0
    street_prior_factor = {
        Street.PRE: 0.14,
        Street.FLOP: 0.18,
        Street.TURN: 0.22,
        Street.RIVER: 0.25,
        Street.SHOWDOWN: 0.25,
    }[active_street]

    for opp in active_opp_participants:
        mem = memories.get(opp.player_id)
        if mem is None:
            continue
        g_opp_profile_term += street_prior_factor * _clamp(mem.phi, -1.0, 1.0)

    street_w = _get_street_weight(active_street)
    base_table_pressure = _clamp(
        street_w
        * (
            0.28 * raise_pressure_sum
            + 0.14 * after_me_raise_pressure
            + 0.22 * (after_me_raises_count / max(1, n_table - 1))
        ),
        0.0,
        PI_MAX,
    )

    ai_pressure_delta = 0.0
    if n_ai_opp > 0:
        for p in ai_opps:
            mem = memories.get(p.player_id)
            phi = _clamp(mem.phi if mem else 0.0, -1.0, 1.0)
            kind_scale = 0.45 if p.all_in_kind == AllInKind.FORCED else LAMBDA_AI
            ai_pressure_delta += street_w * ALPHA_AI * kind_scale * math.exp(0.35 * phi)

    table_pressure_eff = _clamp(base_table_pressure + ai_pressure_delta, 0.0, PI_MAX)
    g_opp_eff = _clamp(g_opp_call_term + g_opp_raise_term + g_opp_profile_term, -0.5, G_MAX)

    opp_raises_on_street = [
        ev
        for ev in raise_events
        if inp.my_seat is None or ev.seat_index != inp.my_seat
    ]
    has_opp_pressure = len(opp_raises_on_street) > 0 or n_ai_opp > 0
    facing_raise: Literal[0, 1] = 1 if has_opp_pressure else 0

    can_free_check = (
        facing_raise == 0
        and not ai_me
        and (
            active_street != Street.PRE
            or (inp.my_seat is not None and inp.my_seat == positions["bb"])
        )
    )

    multi_all_in_penalty = 0.08 * max(0, n_ai_opp - 1) if n_ai_opp > 1 else 0.0
    p_tie = _clamp(inp.probabilities.p_tie, 0.0, 1.0) if inp.probabilities.has_full_hand else 0.0
    p_win_raw = (
        _clamp(inp.probabilities.p_win_raw, 0.0, 1.0 - p_tie)
        if inp.probabilities.has_full_hand
        else 0.0
    )

    exp_factor = math.exp(
        -0.22 * g_opp_eff
        - 0.24 * table_pressure_eff
        - multi_all_in_penalty
        + 0.16 * (positions["pos_score"] - 0.5)
    )
    p_win_adj = _clamp(p_win_raw * exp_factor, 0.0, max(0.0, 1.0 - p_tie))
    p_lose_adj = _clamp(1.0 - p_win_adj - p_tie, 0.0, 1.0)

    draw_lambda = _get_draw_weight(active_street)
    p_draw_plus = _clamp(inp.probabilities.p_draw_plus, 0.0, 1.0)
    e_base = p_win_adj + (p_tie / max(1, n_active))
    e_eff = _clamp(e_base + draw_lambda * p_draw_plus * (1.0 - e_base), 0.0, 1.0)

    delta_theta_ai = (
        THETA_AI_1 + THETA_AI_EXTRA * (1.0 - math.exp(-max(0, n_ai_opp - 1)))
        if n_ai_opp >= 1
        else 0.0
    )
    if n_ai_opp > 0 and n_ai_opp_deliberate == 0:
        # Вынужденный ALL-IN оппонента по блайнду даёт меньший сдвиг порога, чем осознанный пуш
        delta_theta_ai *= 0.55

    theta_call = _clamp(
        0.42 / math.sqrt(max(2, n_active))
        + 0.14 * table_pressure_eff
        + delta_theta_ai
        + (0.14 if facing_raise == 1 else 0.0)
        - 0.08 * (positions["pos_score"] - 0.5),
        0.10,
        0.78,
    )
    theta_raise = _clamp(
        1.15 / math.sqrt(max(2, n_active))
        + 0.16 * table_pressure_eff
        + delta_theta_ai
        + (0.16 if facing_raise == 1 else 0.0)
        - 0.08 * (positions["pos_score"] - 0.5),
        theta_call + 0.12,
        0.90,
    )
    theta_all_in = _clamp(theta_raise + 0.14, 0.58, 0.95)

    is_all_in_spot = n_ai_opp > 0 or e_eff >= theta_all_in
    spot_all_in_kind: AllInKind | None = None
    if n_ai_opp > 0:
        spot_all_in_kind = (
            AllInKind.DELIBERATE if n_ai_opp_deliberate > 0 else AllInKind.FORCED
        )
    elif e_eff >= theta_all_in:
        spot_all_in_kind = AllInKind.DELIBERATE

    if ai_me:
        action = VerdictAction.CHECK
        reason_code = "LOCKED_ALL_IN"
        reason_text = (
            "Вы уже зафиксированы в ALL-IN — дальнейшие решения не требуются, "
            "ожидаем оставшиеся карты борда и вскрытие."
        )
    elif not inp.probabilities.has_full_hand:
        if facing_raise == 1 or n_ai_opp > 0:
            action = VerdictAction.FOLD
            reason_code = "INCOMPLETE_CARDS_PRESSURE"
            reason_text = (
                "Карты «Я» указаны не полностью против рейза/ALL-IN: "
                "без точной оценки руки безопаснее сбросить."
            )
        elif can_free_check:
            action = VerdictAction.CHECK
            reason_code = "INCOMPLETE_CARDS_FREE_CHECK"
            reason_text = (
                "Карты «Я» указаны не полностью: без рейза можно бесплатно "
                "посмотреть следующую карту."
            )
        else:
            action = VerdictAction.FOLD
            reason_code = "INCOMPLETE_CARDS_PREFLOP"
            reason_text = (
                "Карты «Я» указаны не полностью для входа в раздачу на префлопе."
            )
    elif facing_raise == 1:
        if (
            e_eff >= theta_raise
            and n_ai_opp == 0
            and table_pressure_eff < PI_MAX * 0.65
        ):
            action = VerdictAction.RAISE
            reason_code = "RERAISE_VALUE"
            reason_text = (
                f"Сила руки и потенциал ({e_eff * 100:.1f}%) выше порога перекрута "
                f"с учётом позиции и активности за столом."
            )
        elif e_eff >= theta_call:
            action = VerdictAction.CALL
            reason_code = "CALL_VS_ALL_IN" if n_ai_opp > 0 else "CALL_VS_RAISE"
            reason_text = (
                f"Эффективная сила ({e_eff * 100:.1f}%) достаточна для колла против "
                f"{'ALL-IN' if n_ai_opp > 0 else 'рейза'} соперников."
            )
        else:
            action = VerdictAction.FOLD
            reason_code = "FOLD_VS_ALL_IN" if n_ai_opp > 0 else "FOLD_VS_RAISE"
            reason_text = (
                f"Текущая сила и потенциал ({e_eff * 100:.1f}%) ниже порога продолжения "
                f"против {'ALL-IN' if n_ai_opp > 0 else 'агрессии'} за столом."
            )
    else:
        if e_eff >= theta_raise:
            action = VerdictAction.RAISE
            reason_code = "VALUE_RAISE"
            reason_text = (
                f"Высокая сила руки и потенциал ({e_eff * 100:.1f}%) против "
                f"{n_opp} соперников — выгодно проявить агрессию."
            )
        elif e_eff >= theta_call:
            if can_free_check:
                action = VerdictAction.CHECK
                reason_code = "FREE_CHECK_SOLID"
                reason_text = (
                    "Рейза нет — можно сделать бесплатный чек и контролировать "
                    "развитие борда без лишнего риска."
                )
            else:
                action = VerdictAction.CALL
                reason_code = "CALL_PREFLOP_ENTRY"
                reason_text = (
                    f"Шансов ({e_eff * 100:.1f}%) достаточно для входа в раздачу на префлопе."
                )
        elif can_free_check:
            action = VerdictAction.CHECK
            reason_code = "FREE_CHECK_LOW"
            reason_text = (
                "Рейза нет — бесплатный чек позволяет увидеть следующую карту "
                "без лишних потерь."
            )
        else:
            action = VerdictAction.FOLD
            reason_code = "FOLD_LOW_EQUITY"
            reason_text = (
                f"Шансы ({e_eff * 100:.1f}%) ниже порога входа на префлопе "
                f"с учётом позиции и числа участников."
            )

    seat_name_map: dict[int, str] = {}
    for s in inp.seats:
        seat_name_map[s.seat_index] = "Я" if s.is_me else s.name

    before_me: list[str] = []
    after_me: list[str] = []
    if inp.my_seat is not None and positions["my_rel_pos"] is not None:
        my_order = (
            _norm_seat(inp.my_seat - positions["bb"] - 1, n_table)
            if active_street == Street.PRE
            else _norm_seat(inp.my_seat - positions["btn"] - 1, n_table)
        )
        for p in sorted(active_opp_participants, key=lambda item: item.seat_index):
            opp_order = (
                _norm_seat(p.seat_index - positions["bb"] - 1, n_table)
                if active_street == Street.PRE
                else _norm_seat(p.seat_index - positions["btn"] - 1, n_table)
            )
            label = seat_name_map.get(p.seat_index, f"Игрок #{p.seat_index + 1}")
            if opp_order < my_order:
                before_me.append(label)
            else:
                after_me.append(label)

    # «Два числа»: S_me (сила «Я») и T_opp (угроза оппонентов)
    s_me = (
        round(100.0 * e_eff, 1)
        if inp.probabilities.has_full_hand
        else round(100.0 * (1.0 / n_active), 1)
    )
    board_base_threat = (
        0.24
        if len(inp.board_cards) >= 5
        else 0.20
        if len(inp.board_cards) == 4
        else 0.16
        if len(inp.board_cards) == 3
        else 0.12
    )
    per_opp_threat = _clamp(
        board_base_threat
        + 0.06 * min(3, raises_on_street)
        + 0.16 * min(2, n_ai_opp)
        + 0.05 * _clamp(g_opp_eff, -0.5, 1.5),
        0.04,
        0.78,
    )
    t_opp = round(100.0 * (1.0 - (1.0 - per_opp_threat) ** n_opp), 1)
    two_numbers = TwoNumbersSummary(
        s_me=s_me,
        t_opp=t_opp,
        delta_edge=round(s_me - t_opp, 1),
        mode="EXACT_HAND" if inp.probabilities.has_full_hand else "BOARD_BASELINE",
    )

    matrix_13x13 = _build_matrix_13x13(
        my_cards=inp.my_cards,
        board_cards=inp.board_cards,
        known_dead_cards=inp.known_dead_cards,
        e_eff=e_eff,
        theta_call=theta_call,
        theta_raise=theta_raise,
        facing_raise=facing_raise,
    )

    verdict = VerdictDecision(
        action=action,
        reason_code=reason_code,
        reason_text=reason_text,
        e_eff=round(e_eff, 4),
        theta_call=round(theta_call, 4),
        theta_raise=round(theta_raise, 4),
        is_all_in_spot=is_all_in_spot,
        all_in_kind=spot_all_in_kind,
        raise_multiple_label=raise_multiple_label,
    )

    return ContextAndVerdictOutput(
        n_table=n_table,
        n_active=n_active,
        n_opp=n_opp,
        n_ai_opp=n_ai_opp,
        n_ai_opp_deliberate=n_ai_opp_deliberate,
        n_ai_opp_forced=n_ai_opp_forced,
        ai_me=ai_me,
        raises_on_street=raises_on_street,
        escalation_multiplier=round(escalation_multiplier, 4),
        raise_multiple_label=raise_multiple_label,
        positions=positions,
        turn_context=TurnContextInfo(
            before_me=before_me,
            after_me=after_me,
            k_after=len(after_me),
            facing_raise=facing_raise,
            can_free_check=can_free_check,
        ),
        p_win_adj=p_win_adj,
        p_tie=p_tie,
        p_lose_adj=p_lose_adj,
        two_numbers=two_numbers,
        matrix_13x13=matrix_13x13,
        verdict=verdict,
        g_opp_eff=round(g_opp_eff, 4),
        table_pressure_eff=round(table_pressure_eff, 4),
    )