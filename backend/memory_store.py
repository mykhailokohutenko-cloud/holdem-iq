"""Память сессии, EWMA-профиль игроков, статусы выбывших и режимы вкладки «Итог»."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from .context_verdict import compute_seat_positions, get_next_btn_seat
from .contracts import (
    ActionType,
    AllInKind,
    Card,
    HandEvent,
    HandParticipant,
    HandState,
    ParticipantStatus,
    PlayerMemory,
    PlayerStyleTag,
    SeatConfig,
    SessionState,
    ShowdownRecord,
    Street,
    SummaryTabMode,
    SummaryTabState,
)
from .deck import is_valid_card
from .evaluator import evaluate_hand

GAMMA_MEM = 0.985
GAMMA_SD = 0.95


@dataclass(slots=True)
class HandCompletionInput:
    hand_id: int
    end_street: Street
    participants: Mapping[int, HandParticipant]
    events: Sequence[HandEvent]
    final_board_cards: Sequence[Card] = ()
    winner_seat_indices: Sequence[int] | None = None
    is_showdown: bool | None = None
    revealed_cards_by_seat: Mapping[int, Sequence[Card]] | None = None


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def create_initial_player_memory(player_id: str, name: str) -> PlayerMemory:
    """Создаёт пустой профиль памяти игрока за сессию."""
    return PlayerMemory(
        player_id=player_id,
        name=name,
        n_hands_decayed=0.0,
        n_flop_decayed=0.0,
        n_turn_decayed=0.0,
        n_river_decayed=0.0,
        n_raise_decayed=0.0,
        n_cc_decayed=0.0,
        n_fold_decayed=0.0,
        n_fold_to_raise_decayed=0.0,
        n_showdowns_total=0,
        n_wins_total=0,
        n_rev_decayed=0.0,
        s_q_decayed=0.0,
        phi=0.0,
        style_tag=PlayerStyleTag.NEUTRAL,
    )


def recompute_player_profile(mem: PlayerMemory) -> tuple[float, PlayerStyleTag]:
    """
    Вычисляет агрессивно-лузовый индекс Phi in [-1, 1] с байесовским сглаживанием
    и классифицирует стиль оппонента.
    """
    n_eff = max(0.0, mem.n_hands_decayed)
    if n_eff < 0.5:
        return 0.0, PlayerStyleTag.NEUTRAL

    prior_n = 6.0
    total_act = max(
        0.001,
        mem.n_raise_decayed + mem.n_cc_decayed + mem.n_fold_decayed,
    )
    vpip_raw = (mem.n_raise_decayed + mem.n_cc_decayed) / total_act
    agg_raw = mem.n_raise_decayed / max(
        0.001, mem.n_raise_decayed + mem.n_cc_decayed
    )

    vpip_smooth = (n_eff * vpip_raw + prior_n * 0.32) / (n_eff + prior_n)
    agg_smooth = (n_eff * agg_raw + prior_n * 0.35) / (n_eff + prior_n)

    sd_factor = 0.0
    if mem.n_rev_decayed > 0.05:
        sd_factor = _clamp(mem.s_q_decayed / mem.n_rev_decayed, -1.0, 1.0) * _clamp(
            mem.n_rev_decayed / 4.0, 0.0, 1.0
        )

    raw_phi = (
        0.55 * ((vpip_smooth - 0.32) / 0.35)
        + 0.45 * ((agg_smooth - 0.35) / 0.40)
        + 0.25 * sd_factor
    )
    phi = round(_clamp(raw_phi, -1.0, 1.0), 4)

    if abs(phi) < 0.14 and n_eff < 4.0:
        style_tag = PlayerStyleTag.NEUTRAL
    elif vpip_smooth >= 0.38 and agg_smooth >= 0.38:
        style_tag = PlayerStyleTag.LOOSE_AGG
    elif vpip_smooth >= 0.38:
        style_tag = PlayerStyleTag.LOOSE_PASSIVE
    elif agg_smooth >= 0.38:
        style_tag = PlayerStyleTag.TIGHT_AGG
    else:
        style_tag = PlayerStyleTag.TIGHT_PASSIVE

    return phi, style_tag


def resolve_winner_seats(
    *,
    participants: Mapping[int, HandParticipant],
    winner_seat_indices: Sequence[int] | None,
    revealed_cards_by_seat: Mapping[int, Sequence[Card]] | None,
    board_cards: Sequence[Card],
) -> list[int]:
    """
    Определяет победителей раздачи без подстановки дилера по умолчанию:
    1) если явно переданы победители — фильтрует их по не-выбывшим участникам;
    2) при вскрытии и наличии 5 карт борда + 2 карт участника сравнивает силу комбинаций;
    3) иначе возвращает пустой список (требует явного выбора победителя).
    """
    eligible_seats = [
        p.seat_index
        for p in participants.values()
        if p.status != ParticipantStatus.ELIMINATED
    ]
    eligible_set = set(eligible_seats)

    if winner_seat_indices:
        explicit = [
            int(s) for s in winner_seat_indices if int(s) in eligible_set
        ]
        if explicit:
            return sorted(set(explicit))

    valid_board = [c for c in board_cards if is_valid_card(c)]
    if len(valid_board) == 5 and revealed_cards_by_seat:
        best_score: int | None = None
        best_seats: list[int] = []
        for seat_idx, hole in revealed_cards_by_seat.items():
            if int(seat_idx) not in eligible_set:
                continue
            valid_hole = [c for c in hole if is_valid_card(c)]
            if len(valid_hole) == 2 and len(set([*valid_hole, *valid_board])) == 7:
                ev = evaluate_hand([*valid_hole, *valid_board])
                if best_score is None or ev.score > best_score:
                    best_score = ev.score
                    best_seats = [int(seat_idx)]
                elif ev.score == best_score:
                    best_seats.append(int(seat_idx))
        if best_seats:
            return sorted(set(best_seats))

    return []


def apply_hand_completion_to_memory(
    players: Mapping[str, PlayerMemory],
    seats: Sequence[SeatConfig],
    completion: HandCompletionInput,
) -> tuple[dict[str, PlayerMemory], ShowdownRecord]:
    """
    Обновляет EWMA-память всех оппонентов по итогам раздачи и формирует ShowdownRecord.
    Карты прошлых шоудаунов остаются только в ShowdownRecord и не попадают в колоду
    следующей раздачи.
    """
    seat_by_id = {s.player_id: s for s in seats}

    non_eliminated_seats = [
        p.seat_index
        for p in completion.participants.values()
        if p.status != ParticipantStatus.ELIMINATED
    ]
    active_end_seats = [
        p.seat_index
        for p in completion.participants.values()
        if p.status == ParticipantStatus.ACTIVE
    ]

    revealed_clean: dict[int, list[Card]] = {}
    if completion.revealed_cards_by_seat:
        for seat_idx, cards in completion.revealed_cards_by_seat.items():
            valid_cards = [c for c in cards if is_valid_card(c)]
            if valid_cards:
                revealed_clean[int(seat_idx)] = valid_cards

    is_showdown = (
        completion.is_showdown
        if completion.is_showdown is not None
        else (
            len(revealed_clean) >= 2
            or (completion.end_street == Street.RIVER and len(active_end_seats) >= 2)
        )
    )

    winners = resolve_winner_seats(
        participants=completion.participants,
        winner_seat_indices=completion.winner_seat_indices,
        revealed_cards_by_seat=revealed_clean,
        board_cards=completion.final_board_cards,
    )
    if not winners and len(active_end_seats) == 1:
        winners = [active_end_seats[0]]

    winner_set = set(winners)

    events_by_player: dict[str, list[HandEvent]] = {}
    for ev in completion.events:
        events_by_player.setdefault(ev.player_id, []).append(ev)

    updated_players: dict[str, PlayerMemory] = {}
    all_player_ids = set(players.keys()) | {
        s.player_id for s in seats if not s.is_me
    }

    for pid in all_player_ids:
        seat_cfg = seat_by_id.get(pid)
        if seat_cfg and seat_cfg.is_me:
            continue

        base_mem = players.get(pid) or create_initial_player_memory(
            pid, seat_cfg.name if seat_cfg else pid
        )

        participant = None
        for p in completion.participants.values():
            if p.player_id == pid:
                participant = p
                break

        participated = (
            participant is not None
            and participant.status != ParticipantStatus.ELIMINATED
            and len(non_eliminated_seats) >= 2
        )

        if not participated:
            updated_players[pid] = PlayerMemory(
                player_id=base_mem.player_id,
                name=seat_cfg.name if seat_cfg else base_mem.name,
                n_hands_decayed=base_mem.n_hands_decayed,
                n_flop_decayed=base_mem.n_flop_decayed,
                n_turn_decayed=base_mem.n_turn_decayed,
                n_river_decayed=base_mem.n_river_decayed,
                n_raise_decayed=base_mem.n_raise_decayed,
                n_cc_decayed=base_mem.n_cc_decayed,
                n_fold_decayed=base_mem.n_fold_decayed,
                n_fold_to_raise_decayed=base_mem.n_fold_to_raise_decayed,
                n_showdowns_total=base_mem.n_showdowns_total,
                n_wins_total=base_mem.n_wins_total,
                n_rev_decayed=base_mem.n_rev_decayed,
                s_q_decayed=base_mem.s_q_decayed,
                phi=base_mem.phi,
                style_tag=base_mem.style_tag,
            )
            continue

        p_events = events_by_player.get(pid, [])
        raises_cnt = sum(
            1
            for e in p_events
            if e.action == ActionType.RAISE
            or (e.action == ActionType.ALL_IN and e.all_in_kind != AllInKind.FORCED)
        )
        cc_cnt = sum(
            1 for e in p_events if e.action in {ActionType.CHECK, ActionType.CALL}
        )
        folds_cnt = sum(1 for e in p_events if e.action == ActionType.FOLD)
        fold_to_raise_cnt = sum(
            1
            for e in p_events
            if e.action == ActionType.FOLD and e.facing_raise == 1
        )

        reached_flop = completion.end_street in {
            Street.FLOP,
            Street.TURN,
            Street.RIVER,
            Street.SHOWDOWN,
        } or any(e.street == Street.FLOP for e in p_events)
        reached_turn = completion.end_street in {
            Street.TURN,
            Street.RIVER,
            Street.SHOWDOWN,
        } or any(e.street == Street.TURN for e in p_events)
        reached_river = completion.end_street in {
            Street.RIVER,
            Street.SHOWDOWN,
        } or any(e.street == Street.RIVER for e in p_events)

        n_hands = base_mem.n_hands_decayed * GAMMA_MEM + 1.0
        n_flop = base_mem.n_flop_decayed * GAMMA_MEM + (1.0 if reached_flop else 0.0)
        n_turn = base_mem.n_turn_decayed * GAMMA_MEM + (1.0 if reached_turn else 0.0)
        n_river = base_mem.n_river_decayed * GAMMA_MEM + (1.0 if reached_river else 0.0)

        n_raise = base_mem.n_raise_decayed * GAMMA_MEM + float(raises_cnt)
        n_cc = base_mem.n_cc_decayed * GAMMA_MEM + float(cc_cnt)
        n_fold = base_mem.n_fold_decayed * GAMMA_MEM + float(folds_cnt)
        n_ftr = base_mem.n_fold_to_raise_decayed * GAMMA_MEM + float(fold_to_raise_cnt)

        seat_idx = participant.seat_index if participant else None
        is_winner = seat_idx is not None and seat_idx in winner_set

        n_sd_total = base_mem.n_showdowns_total + (1 if is_showdown else 0)
        n_wins_total = base_mem.n_wins_total + (1 if is_winner else 0)

        n_rev = base_mem.n_rev_decayed * GAMMA_SD
        s_q = base_mem.s_q_decayed * GAMMA_SD

        if is_showdown and seat_idx is not None and seat_idx in revealed_clean:
            n_rev += 1.0
            agg_signal = _clamp(
                raises_cnt / max(1, raises_cnt + cc_cnt + folds_cnt), 0.0, 1.0
            )
            q_obs = (1.0 if is_winner else -0.5) * (0.5 + 0.5 * agg_signal)
            s_q += _clamp(q_obs, -1.0, 1.0)

        draft = PlayerMemory(
            player_id=pid,
            name=seat_cfg.name if seat_cfg else base_mem.name,
            n_hands_decayed=n_hands,
            n_flop_decayed=n_flop,
            n_turn_decayed=n_turn,
            n_river_decayed=n_river,
            n_raise_decayed=n_raise,
            n_cc_decayed=n_cc,
            n_fold_decayed=n_fold,
            n_fold_to_raise_decayed=n_ftr,
            n_showdowns_total=n_sd_total,
            n_wins_total=n_wins_total,
            n_rev_decayed=n_rev,
            s_q_decayed=s_q,
            phi=0.0,
            style_tag=PlayerStyleTag.NEUTRAL,
        )
        phi, style_tag = recompute_player_profile(draft)
        draft.phi = phi
        draft.style_tag = style_tag
        updated_players[pid] = draft

    record = ShowdownRecord(
        hand_id=completion.hand_id,
        end_street=completion.end_street,
        is_showdown=is_showdown,
        winner_seat_indices=winners,
        revealed_cards_by_seat=revealed_clean,
        board_cards=[c for c in completion.final_board_cards if is_valid_card(c)],
        timestamp=completion.hand_id,
    )
    return updated_players, record


def eliminate_seat(
    hand: HandState,
    seat_index: int,
    street: Street | None = None,
) -> HandState:
    """Переводит место в статус ELIMINATED (если останется >= 2 невыбывших мест)."""
    non_eliminated = [
        p for p in hand.participants.values() if p.status != ParticipantStatus.ELIMINATED
    ]
    p = hand.participants.get(seat_index)
    if p is None or p.status == ParticipantStatus.ELIMINATED:
        return hand
    if len(non_eliminated) <= 2:
        return hand

    next_p = HandParticipant(
        seat_index=p.seat_index,
        player_id=p.player_id,
        status=ParticipantStatus.ELIMINATED,
        is_all_in=False,
        all_in_kind=None,
        all_in_street=None,
        folded_on_street=p.folded_on_street,
        folded_facing_raise=p.folded_facing_raise,
        eliminated_on_hand_id=hand.hand_id,
        eliminated_on_street=street or hand.street,
    )
    return HandState(
        hand_id=hand.hand_id,
        street=hand.street,
        entry_mode=hand.entry_mode,
        btn_seat=hand.btn_seat,
        my_seat=hand.my_seat,
        my_cards=hand.my_cards,
        board_cards=list(hand.board_cards),
        known_dead_cards=list(hand.known_dead_cards),
        participants={**hand.participants, seat_index: next_p},
        events=list(hand.events),
        awaiting_first_post_reset_pick=hand.awaiting_first_post_reset_pick,
    )


def revive_seat(hand: HandState, seat_index: int) -> HandState:
    """
    «Возобновить» выбывшего игрока: возвращает статус ACTIVE (is_all_in=False),
    сохраняя его накопленный профиль памяти Phi_i до ручного сброса.
    """
    p = hand.participants.get(seat_index)
    if p is None:
        return hand
    next_p = HandParticipant(
        seat_index=p.seat_index,
        player_id=p.player_id,
        status=ParticipantStatus.ACTIVE,
        is_all_in=False,
        all_in_kind=None,
        all_in_street=None,
        folded_on_street=None,
        folded_facing_raise=None,
        eliminated_on_hand_id=None,
        eliminated_on_street=None,
    )
    return HandState(
        hand_id=hand.hand_id,
        street=hand.street,
        entry_mode=hand.entry_mode,
        btn_seat=hand.btn_seat,
        my_seat=hand.my_seat,
        my_cards=hand.my_cards,
        board_cards=list(hand.board_cards),
        known_dead_cards=list(hand.known_dead_cards),
        participants={**hand.participants, seat_index: next_p},
        events=list(hand.events),
        awaiting_first_post_reset_pick=hand.awaiting_first_post_reset_pick,
    )


def compute_first_action_seat_after_reset(
    *,
    n_table: int,
    btn_seat: int,
    participants: Mapping[int, HandParticipant],
) -> int:
    """Вычисляет first_action_seat = (bb_seat + 1) mod N_table с пропуском ELIMINATED."""
    safe_table = max(2, min(15, int(n_table)))
    pos = compute_seat_positions(
        n_table=safe_table,
        btn_seat=btn_seat,
        my_seat=None,
        street=Street.PRE,
        participants=participants,
    )
    bb_seat = pos["bb"]
    for step in range(1, safe_table + 1):
        candidate = (bb_seat + step) % safe_table
        p = participants.get(candidate)
        if p is None or p.status != ParticipantStatus.ELIMINATED:
            return candidate
    return (bb_seat + 1) % safe_table


def build_full_reset_state(
    *,
    session_id: str,
    n_table: int,
    seats: Sequence[SeatConfig],
    btn_seat: int,
    my_seat: int | None,
) -> tuple[SessionState, HandState, int]:
    """
    «Полный сброс»: сбрасывает сессию/раздачу с сохранением N_table, места «Я» и BTN,
    вычисляет first_action_seat = (bb_seat + 1) mod N_table (с пропуском ELIMINATED)
    и взводит awaiting_first_post_reset_pick=True для автофокуса при первом выборе.
    """
    safe_table = max(2, min(15, int(n_table)))
    safe_btn = int(btn_seat) % safe_table
    safe_my = (
        int(my_seat)
        if my_seat is not None and 0 <= int(my_seat) < safe_table
        else None
    )

    fresh_players: dict[str, PlayerMemory] = {}
    participants: dict[int, HandParticipant] = {}
    for s in seats:
        if not s.is_me:
            fresh_players[s.player_id] = create_initial_player_memory(s.player_id, s.name)
        participants[s.seat_index] = HandParticipant(
            seat_index=s.seat_index,
            player_id=s.player_id,
            status=ParticipantStatus.ACTIVE,
        )

    first_action_seat = compute_first_action_seat_after_reset(
        n_table=safe_table,
        btn_seat=safe_btn,
        participants=participants,
    )

    fresh_session = SessionState(
        session_id=session_id,
        n_table=safe_table,
        seats=list(seats),
        players=fresh_players,
        showdown_history=[],
    )
    fresh_hand = HandState(
        hand_id=1,
        street=Street.PRE,
        entry_mode="PreflopStart",
        btn_seat=safe_btn,
        my_seat=safe_my,
        my_cards=(None, None),
        board_cards=[],
        known_dead_cards=[],
        participants=participants,
        events=[],
        awaiting_first_post_reset_pick=True,
    )
    return fresh_session, fresh_hand, first_action_seat


def build_summary_tab_state(
    *,
    session: SessionState,
    hand: HandState,
    winner_seat_indices: Sequence[int] | None = None,
    is_showdown: bool | None = None,
    revealed_cards_by_seat: Mapping[int, Sequence[Card]] | None = None,
) -> SummaryTabState:
    """
    Формирует состояние вкладки «Итог» в одном из двух режимов:
    - IN_PLAY: раздача в игре (ALL-IN, рейзеры, сбросившие, игроки после «Я»);
    - POST_ROUND_OR_HAND: завершение круга/раздачи/шоудауна (победитель и карты шоудауна).
    """
    all_in_seats = sorted(
        p.seat_index for p in hand.participants.values() if p.is_all_in
    )
    raiser_seats = sorted(
        {
            ev.seat_index
            for ev in hand.events
            if ev.action == ActionType.RAISE
            or (ev.action == ActionType.ALL_IN and ev.all_in_kind != AllInKind.FORCED)
        }
    )
    folded_seats = sorted(
        p.seat_index
        for p in hand.participants.values()
        if p.status == ParticipantStatus.FOLDED
    )
    after_me_seats = sorted(
        p.seat_index
        for p in hand.participants.values()
        if p.status == ParticipantStatus.ACTIVE
        and hand.my_seat is not None
        and p.seat_index != hand.my_seat
        and ((p.seat_index - hand.btn_seat) % max(2, session.n_table))
        > ((hand.my_seat - hand.btn_seat) % max(2, session.n_table))
    )

    last_record = session.showdown_history[-1] if session.showdown_history else None
    has_explicit_end = (
        hand.street == Street.SHOWDOWN
        or bool(winner_seat_indices)
        or bool(is_showdown)
        or (last_record is not None and last_record.hand_id == hand.hand_id)
    )

    if not has_explicit_end:
        text = (
            f"Раздача #{hand.hand_id} ({hand.street.value}) в игре: "
            f"ALL-IN мест {all_in_seats or 'нет'}, "
            f"рейзеров {raiser_seats or 'нет'}, "
            f"сбросили {folded_seats or 'нет'}."
        )
        return SummaryTabState(
            mode=SummaryTabMode.IN_PLAY,
            summary_text=text,
            all_in_seats=all_in_seats,
            raiser_seats=raiser_seats,
            folded_seats=folded_seats,
            after_me_seats=after_me_seats,
            is_showdown=False,
            winner_seat_indices=[],
            revealed_cards_by_seat={},
        )

    revealed_map: dict[int, list[Card]] = {}
    if revealed_cards_by_seat:
        for k, v in revealed_cards_by_seat.items():
            clean = [c for c in v if is_valid_card(c)]
            if clean:
                revealed_map[int(k)] = clean
    elif last_record is not None and last_record.hand_id == hand.hand_id:
        revealed_map = {
            int(k): list(v) for k, v in last_record.revealed_cards_by_seat.items()
        }

    sd_flag = (
        bool(is_showdown)
        if is_showdown is not None
        else (
            hand.street == Street.SHOWDOWN
            or (
                last_record is not None
                and last_record.hand_id == hand.hand_id
                and last_record.is_showdown
            )
            or len(revealed_map) >= 2
        )
    )

    winners = resolve_winner_seats(
        participants=hand.participants,
        winner_seat_indices=winner_seat_indices
        if winner_seat_indices is not None
        else (
            last_record.winner_seat_indices
            if last_record and last_record.hand_id == hand.hand_id
            else None
        ),
        revealed_cards_by_seat=revealed_map,
        board_cards=hand.board_cards,
    )

    next_btn = get_next_btn_seat(hand.btn_seat, session.n_table, hand.participants)
    winner_label = (
        f"победители — места {winners}" if winners else "победитель не выбран"
    )
    sd_label = "шоудаун" if sd_flag else "завершение до шоудауна"
    text = (
        f"Итог раздачи #{hand.hand_id} ({sd_label}): {winner_label}. "
        f"Следующий BTN — место #{next_btn + 1}."
    )

    return SummaryTabState(
        mode=SummaryTabMode.POST_ROUND_OR_HAND,
        summary_text=text,
        all_in_seats=all_in_seats,
        raiser_seats=raiser_seats,
        folded_seats=folded_seats,
        after_me_seats=after_me_seats,
        is_showdown=sd_flag,
        winner_seat_indices=winners,
        revealed_cards_by_seat=revealed_map,
    )