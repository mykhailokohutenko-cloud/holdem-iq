"""Сервисный фасад HoldemIQ: единый реактивный расчёт EngineOutput и управление сессией/раздачей."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

from .context_verdict import (
    ContextAndVerdictInput,
    ContextAndVerdictOutput,
    evaluate_context_and_verdict,
    get_next_btn_seat,
)
from .contracts import (
    ActionType,
    AllInKind,
    Card,
    EngineOutput,
    HandEvent,
    HandParticipant,
    HandState,
    ParticipantStatus,
    PlayerInsightUI,
    PlayerMemory,
    PlayerStyleTag,
    RelativeTurnOrder,
    SeatConfig,
    SessionState,
    ShowdownRecord,
    Street,
    SummaryTabState,
)
from .deck import get_remaining_deck, has_duplicate_cards, is_valid_card
from .memory_store import (
    HandCompletionInput,
    apply_hand_completion_to_memory,
    build_full_reset_state,
    build_summary_tab_state,
    create_initial_player_memory,
    eliminate_seat,
    revive_seat,
)
from .probabilities import ProbabilityInput, ProbabilityResult, calculate_base_probabilities


@dataclass(slots=True)
class ServiceSnapshot:
    session: SessionState
    hand: HandState
    engine: EngineOutput
    first_action_seat_after_reset: int | None = None


@dataclass(slots=True)
class MidHandEntryRequest:
    board_cards: Sequence[Card]
    my_cards: tuple[Card | None, Card | None] | None = None
    my_seat: int | None = None
    btn_seat: int | None = None
    folded_seat_indices: Sequence[int] = ()
    eliminated_seat_indices: Sequence[int] = ()
    known_dead_cards: Sequence[Card] = ()


@dataclass(slots=True)
class ActionRecordRequest:
    seat_index: int
    action: ActionType
    all_in_kind: AllInKind | None = None
    street: Street | None = None
    rel_order: RelativeTurnOrder | None = None


@dataclass(slots=True)
class CompleteHandRequest:
    winner_seat_indices: Sequence[int] | None = None
    is_showdown: bool | None = None
    revealed_cards_by_seat: Mapping[int, Sequence[Card]] | None = None
    auto_start_next_hand: bool = False


def normalize_table_size(n_table: int) -> int:
    """Нормализует размер стола в диапазон [2..15]."""
    return max(2, min(15, int(n_table)))


def normalize_seat_index(seat_index: int, n_table: int) -> int:
    """Нормализует индекс места по модулю n_table."""
    safe = normalize_table_size(n_table)
    return ((int(seat_index) % safe) + safe) % safe


def infer_street_from_board(board_count: int) -> Street:
    """Определяет улицу по числу открытых карт борда (0/3/4/5)."""
    if board_count >= 5:
        return Street.RIVER
    if board_count == 4:
        return Street.TURN
    if board_count >= 3:
        return Street.FLOP
    return Street.PRE


def create_seats_for_table(
    n_table: int,
    my_seat: int | None = 0,
    existing_players: Mapping[str, PlayerMemory] | None = None,
) -> list[SeatConfig]:
    """Создаёт список конфигов мест за столом (2..15)."""
    safe_table = normalize_table_size(n_table)
    valid_my_seat = (
        int(my_seat)
        if my_seat is not None and 0 <= int(my_seat) < safe_table
        else None
    )
    players_map = existing_players or {}
    seats: list[SeatConfig] = []
    for idx in range(safe_table):
        is_me = valid_my_seat == idx
        pid = "me" if is_me else f"seat-{idx}"
        name = (
            "Я"
            if is_me
            else (
                players_map[pid].name
                if pid in players_map and players_map[pid].name
                else f"Игрок #{idx + 1}"
            )
        )
        seats.append(
            SeatConfig(
                seat_index=idx,
                player_id=pid,
                name=name,
                is_me=is_me,
            )
        )
    return seats


def create_initial_session(
    n_table: int = 6,
    my_seat: int | None = 0,
    session_id: str = "session-local",
) -> SessionState:
    """Создаёт начальное состояние сессии без сетевых вызовов."""
    safe_table = normalize_table_size(n_table)
    seats = create_seats_for_table(safe_table, my_seat, {})
    players: dict[str, PlayerMemory] = {}
    for s in seats:
        if not s.is_me:
            players[s.player_id] = create_initial_player_memory(s.player_id, s.name)
    return SessionState(
        session_id=session_id,
        n_table=safe_table,
        seats=seats,
        players=players,
        showdown_history=[],
    )


def create_initial_hand(
    session: SessionState,
    *,
    hand_id: int = 1,
    btn_seat: int = 0,
    my_seat: int | None = None,
    my_cards: tuple[Card | None, Card | None] = (None, None),
    board_cards: Sequence[Card] = (),
    known_dead_cards: Sequence[Card] = (),
    entry_mode: str = "PreflopStart",
    folded_seat_indices: Sequence[int] = (),
    eliminated_seat_indices: Sequence[int] = (),
) -> HandState:
    """
    Создаёт состояние раздачи. Карты прошлых шоудаунов никогда не подмешиваются
    в known_dead_cards автоматически.
    """
    n_table = normalize_table_size(session.n_table)
    default_my = next((s.seat_index for s in session.seats if s.is_me), None)
    raw_my = default_my if my_seat is None and default_my is not None else my_seat
    safe_my = (
        int(raw_my) if raw_my is not None and 0 <= int(raw_my) < n_table else None
    )

    safe_btn = normalize_seat_index(btn_seat, n_table)
    valid_board = [c for c in board_cards if is_valid_card(c)][:5]
    c0 = my_cards[0] if my_cards[0] is not None and is_valid_card(my_cards[0]) else None
    c1 = my_cards[1] if my_cards[1] is not None and is_valid_card(my_cards[1]) else None
    if c0 is not None and c1 == c0:
        c1 = None

    clean_board: list[Card] = []
    for c in valid_board:
        if c not in clean_board and c != c0 and c != c1:
            clean_board.append(c)

    clean_dead = [
        c
        for c in known_dead_cards
        if is_valid_card(c) and c != c0 and c != c1 and c not in clean_board
    ]

    eliminated_set = {
        normalize_seat_index(idx, n_table) for idx in eliminated_seat_indices
    }
    folded_set = {
        normalize_seat_index(idx, n_table) for idx in folded_seat_indices
    } - eliminated_set

    participants: dict[int, HandParticipant] = {}
    for seat in session.seats:
        s_idx = seat.seat_index
        if s_idx in eliminated_set:
            st = ParticipantStatus.ELIMINATED
            folded_street = None
        elif s_idx in folded_set:
            st = ParticipantStatus.FOLDED
            folded_street = (
                Street.RIVER
                if infer_street_from_board(len(clean_board)) == Street.SHOWDOWN
                else infer_street_from_board(len(clean_board))
            )
        else:
            st = ParticipantStatus.ACTIVE
            folded_street = None

        participants[s_idx] = HandParticipant(
            seat_index=s_idx,
            player_id=seat.player_id,
            status=st,
            is_all_in=False,
            all_in_kind=None,
            all_in_street=None,
            folded_on_street=folded_street,
        )

    street: Street = (
        infer_street_from_board(len(clean_board))
        if entry_mode == "MidHandEntry"
        else Street.PRE
    )

    return HandState(
        hand_id=max(1, int(hand_id)),
        street=street,
        entry_mode="MidHandEntry" if entry_mode == "MidHandEntry" else "PreflopStart",
        btn_seat=safe_btn,
        my_seat=safe_my,
        my_cards=(c0, c1),
        board_cards=clean_board,
        known_dead_cards=clean_dead,
        participants=participants,
        events=[],
        awaiting_first_post_reset_pick=False,
    )


def _sanitize_board_for_probabilities(board_cards: Sequence[Card]) -> list[Card]:
    valid = [c for c in board_cards if is_valid_card(c)][:5]
    if len(valid) in (0, 3, 4, 5):
        return valid
    return []


def compute_engine_output(
    session: SessionState,
    hand: HandState,
    *,
    iterations: int = 900,
    summary_tab: SummaryTabState | None = None,
) -> EngineOutput:
    """
    Вычисляет полный EngineOutput для текущего состояния сессии и раздачи,
    корректно работая при неполных данных и пересчитываясь на каждое изменение.
    """
    n_table = normalize_table_size(session.n_table)
    btn_seat = normalize_seat_index(hand.btn_seat, n_table)

    non_eliminated = [
        p
        for p in hand.participants.values()
        if p.status != ParticipantStatus.ELIMINATED
    ]
    active_participants = [
        p for p in hand.participants.values() if p.status == ParticipantStatus.ACTIVE
    ]

    max_allowed_active = max(
        2, min(n_table, len(non_eliminated) if non_eliminated else n_table)
    )
    raw_active = len(active_participants) if active_participants else max_allowed_active
    n_active = max(2, min(max_allowed_active, raw_active))

    safe_board = _sanitize_board_for_probabilities(hand.board_cards)
    safe_dead = [
        c
        for c in hand.known_dead_cards
        if is_valid_card(c)
        and c != hand.my_cards[0]
        and c != hand.my_cards[1]
        and c not in safe_board
    ]

    if has_duplicate_cards(
        hand_cards=hand.my_cards,
        board_cards=safe_board,
        known_dead_cards=safe_dead,
    ):
        safe_dead = []

    rem_deck = get_remaining_deck(
        hand_cards=hand.my_cards,
        board_cards=safe_board,
        known_dead_cards=safe_dead,
    )
    board_needed = max(0, 5 - len(safe_board))
    max_opp_by_deck = max(1, (len(rem_deck) - board_needed) // 2)
    effective_active = max(2, min(n_active, min(n_table, max_opp_by_deck + 1)))

    seed = (
        hand.hand_id * 1009
        + n_table * 97
        + effective_active * 31
        + len(safe_board) * 13
        + len(hand.events) * 7
    )
    base_probs: ProbabilityResult = calculate_base_probabilities(
        ProbabilityInput(
            my_cards=hand.my_cards,
            board_cards=safe_board,
            known_dead_cards=safe_dead,
            n_table=n_table,
            n_active=effective_active,
            iterations=iterations,
            seed=seed,
        )
    )

    ctx: ContextAndVerdictOutput = evaluate_context_and_verdict(
        ContextAndVerdictInput(
            n_table=n_table,
            btn_seat=btn_seat,
            my_seat=hand.my_seat,
            street=hand.street,
            participants=hand.participants,
            events=hand.events,
            probabilities=base_probs,
            my_cards=hand.my_cards,
            board_cards=safe_board,
            known_dead_cards=safe_dead,
            seats=session.seats,
            player_memories_by_id=session.players,
        )
    )

    player_insights: dict[str, PlayerInsightUI] = {}
    for seat in session.seats:
        if seat.is_me:
            continue
        participant = hand.participants.get(seat.seat_index)
        mem = session.players.get(seat.player_id) or create_initial_player_memory(
            seat.player_id, seat.name
        )
        phi_clamped = max(-1.0, min(1.0, mem.phi))
        weight_mu = round(2.718281828459045 ** (0.35 * phi_clamped), 4)
        p_status = (
            participant.status if participant is not None else ParticipantStatus.ACTIVE
        )

        player_insights[seat.player_id] = PlayerInsightUI(
            seat_index=seat.seat_index,
            player_id=seat.player_id,
            name=seat.name,
            status=p_status,
            is_all_in=bool(participant.is_all_in) if participant else False,
            all_in_kind=participant.all_in_kind if participant else None,
            phi=round(phi_clamped, 4),
            style_tag=(
                mem.style_tag if mem.n_hands_decayed >= 0.5 else PlayerStyleTag.NEUTRAL
            ),
            weight_mu=weight_mu,
        )

    resolved_summary = summary_tab or build_summary_tab_state(
        session=session,
        hand=hand,
    )

    combinations_dict = {
        k.value if hasattr(k, "value") else str(k): v
        for k, v in base_probs.combinations.items()
    }

    return EngineOutput(
        n_table=ctx.n_table,
        n_active=ctx.n_active,
        n_opp=ctx.n_opp,
        n_ai_opp=ctx.n_ai_opp,
        n_ai_opp_deliberate=ctx.n_ai_opp_deliberate,
        n_ai_opp_forced=ctx.n_ai_opp_forced,
        ai_me=ctx.ai_me,
        raises_on_street=ctx.raises_on_street,
        escalation_multiplier=ctx.escalation_multiplier,
        raise_multiple_label=ctx.raise_multiple_label,
        positions=ctx.positions,
        turn_context=ctx.turn_context,
        probabilities={
            "has_full_hand": base_probs.has_full_hand,
            "p_win_raw": base_probs.p_win_raw,
            "p_win_adj": ctx.p_win_adj,
            "p_tie": ctx.p_tie,
            "p_lose_raw": base_probs.p_lose_raw,
            "p_lose_adj": ctx.p_lose_adj,
            "combinations": combinations_dict,
            "p_draw_plus": base_probs.p_draw_plus,
        },
        two_numbers=ctx.two_numbers,
        matrix_13x13=ctx.matrix_13x13,
        verdict=ctx.verdict,
        player_insights=player_insights,
        summary_tab=resolved_summary,
    )


class HoldemIQService:
    """Сервис управления сессией, раздачами, статусами игроков и реактивным выводом."""

    def __init__(
        self,
        *,
        session: SessionState | None = None,
        hand: HandState | None = None,
        iterations: int = 900,
    ) -> None:
        self._iterations = max(200, min(15000, int(iterations)))
        self._session = session or create_initial_session(6, 0)
        last_sd: ShowdownRecord | None = (
            self._session.showdown_history[-1]
            if self._session.showdown_history
            else None
        )
        default_my = next((s.seat_index for s in self._session.seats if s.is_me), 0)
        self._hand = hand or create_initial_hand(
            self._session,
            hand_id=(last_sd.hand_id if last_sd else 0) + 1,
            btn_seat=0,
            my_seat=default_my,
        )
        self._first_action_seat_after_reset: int | None = None
        self._summary_override: SummaryTabState | None = None
        self._listeners: list[Callable[[ServiceSnapshot], None]] = []
        self._engine: EngineOutput = compute_engine_output(
            self._session,
            self._hand,
            iterations=self._iterations,
        )

    def get_snapshot(self) -> ServiceSnapshot:
        return ServiceSnapshot(
            session=self._session,
            hand=self._hand,
            engine=self._engine,
            first_action_seat_after_reset=self._first_action_seat_after_reset,
        )

    def subscribe(self, callback: Callable[[ServiceSnapshot], None]) -> Callable[[], None]:
        self._listeners.append(callback)

        def _unsubscribe() -> None:
            if callback in self._listeners:
                self._listeners.remove(callback)

        return _unsubscribe

    def _recalculate_and_notify(self) -> ServiceSnapshot:
        summary_state = self._summary_override or build_summary_tab_state(
            session=self._session,
            hand=self._hand,
        )
        self._engine = compute_engine_output(
            self._session,
            self._hand,
            iterations=self._iterations,
            summary_tab=summary_state,
        )
        snap = self.get_snapshot()
        for cb in list(self._listeners):
            cb(snap)
        return snap

    def set_table_size(self, n_table: int) -> ServiceSnapshot:
        safe_table = normalize_table_size(n_table)
        current_my = (
            self._hand.my_seat
            if self._hand.my_seat is not None and self._hand.my_seat < safe_table
            else 0
        )
        updated_players = dict(self._session.players)
        seats = create_seats_for_table(safe_table, current_my, updated_players)
        for s in seats:
            if not s.is_me and s.player_id not in updated_players:
                updated_players[s.player_id] = create_initial_player_memory(
                    s.player_id, s.name
                )

        self._session = SessionState(
            session_id=self._session.session_id,
            n_table=safe_table,
            seats=seats,
            players=updated_players,
            showdown_history=list(self._session.showdown_history),
        )

        next_participants: dict[int, HandParticipant] = {}
        for s in seats:
            prev = self._hand.participants.get(s.seat_index)
            if prev is not None:
                next_participants[s.seat_index] = HandParticipant(
                    seat_index=s.seat_index,
                    player_id=s.player_id,
                    status=prev.status,
                    is_all_in=prev.is_all_in,
                    all_in_kind=prev.all_in_kind,
                    all_in_street=prev.all_in_street,
                    folded_on_street=prev.folded_on_street,
                    folded_facing_raise=prev.folded_facing_raise,
                    eliminated_on_hand_id=prev.eliminated_on_hand_id,
                    eliminated_on_street=prev.eliminated_on_street,
                )
            else:
                next_participants[s.seat_index] = HandParticipant(
                    seat_index=s.seat_index,
                    player_id=s.player_id,
                    status=ParticipantStatus.ACTIVE,
                )

        safe_btn = normalize_seat_index(self._hand.btn_seat, safe_table)
        self._hand = HandState(
            hand_id=self._hand.hand_id,
            street=self._hand.street,
            entry_mode=self._hand.entry_mode,
            btn_seat=safe_btn,
            my_seat=current_my,
            my_cards=self._hand.my_cards,
            board_cards=list(self._hand.board_cards),
            known_dead_cards=list(self._hand.known_dead_cards),
            participants=next_participants,
            events=list(self._hand.events),
            awaiting_first_post_reset_pick=self._hand.awaiting_first_post_reset_pick,
        )
        self._summary_override = None
        return self._recalculate_and_notify()

    def set_my_seat(self, my_seat: int | None) -> ServiceSnapshot:
        safe_table = self._session.n_table
        safe_my = (
            int(my_seat)
            if my_seat is not None and 0 <= int(my_seat) < safe_table
            else None
        )
        seats = create_seats_for_table(safe_table, safe_my, self._session.players)
        self._session = SessionState(
            session_id=self._session.session_id,
            n_table=safe_table,
            seats=seats,
            players=dict(self._session.players),
            showdown_history=list(self._session.showdown_history),
        )
        self._hand = HandState(
            hand_id=self._hand.hand_id,
            street=self._hand.street,
            entry_mode=self._hand.entry_mode,
            btn_seat=self._hand.btn_seat,
            my_seat=safe_my,
            my_cards=self._hand.my_cards,
            board_cards=list(self._hand.board_cards),
            known_dead_cards=list(self._hand.known_dead_cards),
            participants=dict(self._hand.participants),
            events=list(self._hand.events),
            awaiting_first_post_reset_pick=self._hand.awaiting_first_post_reset_pick,
        )
        return self._recalculate_and_notify()

    def set_btn_seat(self, btn_seat: int) -> ServiceSnapshot:
        safe_btn = normalize_seat_index(btn_seat, self._session.n_table)
        self._hand = HandState(
            hand_id=self._hand.hand_id,
            street=self._hand.street,
            entry_mode=self._hand.entry_mode,
            btn_seat=safe_btn,
            my_seat=self._hand.my_seat,
            my_cards=self._hand.my_cards,
            board_cards=list(self._hand.board_cards),
            known_dead_cards=list(self._hand.known_dead_cards),
            participants=dict(self._hand.participants),
            events=list(self._hand.events),
            awaiting_first_post_reset_pick=self._hand.awaiting_first_post_reset_pick,
        )
        return self._recalculate_and_notify()

    def set_my_card(self, slot_index: int, card: Card | None) -> ServiceSnapshot:
        if slot_index not in (0, 1):
            return self.get_snapshot()
        c0, c1 = self._hand.my_cards
        if card is not None:
            if not is_valid_card(card):
                return self.get_snapshot()
            other = c1 if slot_index == 0 else c0
            if other == card or card in self._hand.board_cards:
                return self.get_snapshot()
        next_cards: tuple[Card | None, Card | None] = (
            (card, c1) if slot_index == 0 else (c0, card)
        )
        self._hand = HandState(
            hand_id=self._hand.hand_id,
            street=self._hand.street,
            entry_mode=self._hand.entry_mode,
            btn_seat=self._hand.btn_seat,
            my_seat=self._hand.my_seat,
            my_cards=next_cards,
            board_cards=list(self._hand.board_cards),
            known_dead_cards=list(self._hand.known_dead_cards),
            participants=dict(self._hand.participants),
            events=list(self._hand.events),
            awaiting_first_post_reset_pick=False,
        )
        self._first_action_seat_after_reset = None
        return self._recalculate_and_notify()

    def set_board_cards(self, board_cards: Sequence[Card]) -> ServiceSnapshot:
        cleaned: list[Card] = []
        for c in board_cards:
            if not is_valid_card(c):
                continue
            if c in cleaned or c == self._hand.my_cards[0] or c == self._hand.my_cards[1]:
                continue
            cleaned.append(c)
            if len(cleaned) == 5:
                break

        next_street = (
            Street.SHOWDOWN
            if self._hand.street == Street.SHOWDOWN
            else infer_street_from_board(len(cleaned))
        )
        self._hand = HandState(
            hand_id=self._hand.hand_id,
            street=next_street,
            entry_mode=self._hand.entry_mode,
            btn_seat=self._hand.btn_seat,
            my_seat=self._hand.my_seat,
            my_cards=self._hand.my_cards,
            board_cards=cleaned,
            known_dead_cards=list(self._hand.known_dead_cards),
            participants=dict(self._hand.participants),
            events=list(self._hand.events),
            awaiting_first_post_reset_pick=False,
        )
        self._first_action_seat_after_reset = None
        return self._recalculate_and_notify()

    def enter_mid_hand(self, req: MidHandEntryRequest) -> ServiceSnapshot:
        n_table = self._session.n_table
        valid_board = [c for c in req.board_cards if is_valid_card(c)][:5]
        c0 = (
            req.my_cards[0]
            if req.my_cards is not None
            and req.my_cards[0] is not None
            and is_valid_card(req.my_cards[0])
            else self._hand.my_cards[0]
        )
        c1 = (
            req.my_cards[1]
            if req.my_cards is not None
            and req.my_cards[1] is not None
            and is_valid_card(req.my_cards[1])
            and req.my_cards[1] != c0
            else (
                self._hand.my_cards[1]
                if req.my_cards is None and self._hand.my_cards[1] != c0
                else None
            )
        )
        safe_board = [c for c in valid_board if c != c0 and c != c1]
        safe_dead = [
            c
            for c in req.known_dead_cards
            if is_valid_card(c) and c != c0 and c != c1 and c not in safe_board
        ]
        safe_my_seat = (
            int(req.my_seat)
            if req.my_seat is not None and 0 <= int(req.my_seat) < n_table
            else (self._hand.my_seat if req.my_seat is None else None)
        )
        safe_btn = (
            normalize_seat_index(req.btn_seat, n_table)
            if req.btn_seat is not None
            else self._hand.btn_seat
        )

        elim_set = {
            normalize_seat_index(idx, n_table) for idx in req.eliminated_seat_indices
        }
        folded_set = {
            normalize_seat_index(idx, n_table) for idx in req.folded_seat_indices
        } - elim_set

        next_participants: dict[int, HandParticipant] = {}
        for seat in self._session.seats:
            idx = seat.seat_index
            prev = self._hand.participants.get(idx)
            if idx in elim_set or (prev and prev.status == ParticipantStatus.ELIMINATED):
                next_participants[idx] = HandParticipant(
                    seat_index=idx,
                    player_id=seat.player_id,
                    status=ParticipantStatus.ELIMINATED,
                    eliminated_on_hand_id=self._hand.hand_id,
                    eliminated_on_street=infer_street_from_board(len(safe_board)),
                )
            elif idx in folded_set:
                next_participants[idx] = HandParticipant(
                    seat_index=idx,
                    player_id=seat.player_id,
                    status=ParticipantStatus.FOLDED,
                    folded_on_street=infer_street_from_board(len(safe_board)),
                )
            else:
                next_participants[idx] = HandParticipant(
                    seat_index=idx,
                    player_id=seat.player_id,
                    status=ParticipantStatus.ACTIVE,
                )

        self._hand = HandState(
            hand_id=self._hand.hand_id,
            street=infer_street_from_board(len(safe_board)),
            entry_mode="MidHandEntry",
            btn_seat=safe_btn,
            my_seat=safe_my_seat,
            my_cards=(c0, c1),
            board_cards=safe_board,
            known_dead_cards=safe_dead,
            participants=next_participants,
            events=[],
            awaiting_first_post_reset_pick=False,
        )
        self._first_action_seat_after_reset = None
        self._summary_override = None
        return self._recalculate_and_notify()

    def record_action(self, req: ActionRecordRequest) -> ServiceSnapshot:
        n_table = self._session.n_table
        seat_idx = normalize_seat_index(req.seat_index, n_table)
        seat_cfg = self._session.seats[seat_idx]
        cur_p = self._hand.participants.get(seat_idx) or HandParticipant(
            seat_index=seat_idx,
            player_id=seat_cfg.player_id,
            status=ParticipantStatus.ACTIVE,
        )
        if cur_p.status == ParticipantStatus.ELIMINATED:
            return self.get_snapshot()

        ev_street = req.street or (
            Street.RIVER if self._hand.street == Street.SHOWDOWN else self._hand.street
        )
        prior_raises = sum(
            1
            for ev in self._hand.events
            if ev.street == ev_street
            and (
                ev.action == ActionType.RAISE
                or (ev.action == ActionType.ALL_IN and ev.all_in_kind != AllInKind.FORCED)
            )
        )
        facing_raise: 0 | 1 = 1 if prior_raises > 0 else 0
        rel_order = req.rel_order or RelativeTurnOrder.UNKNOWN

        ai_kind = req.all_in_kind if req.action == ActionType.ALL_IN else None
        if req.action == ActionType.ALL_IN and ai_kind is None:
            ai_kind = AllInKind.DELIBERATE

        next_raise_seq = (
            prior_raises + 1
            if (
                req.action == ActionType.RAISE
                or (req.action == ActionType.ALL_IN and ai_kind != AllInKind.FORCED)
            )
            else prior_raises
        )

        event = HandEvent(
            id=f"ev-{self._hand.hand_id}-{len(self._hand.events) + 1}",
            street=ev_street,
            seat_index=seat_idx,
            player_id=seat_cfg.player_id,
            action=req.action,
            all_in_kind=ai_kind,
            rel_order=rel_order,
            facing_raise=facing_raise,
            raise_seq_on_street=next_raise_seq,
        )

        next_participants = dict(self._hand.participants)
        if req.action == ActionType.FOLD:
            active_cnt = sum(
                1
                for p in next_participants.values()
                if p.status == ParticipantStatus.ACTIVE
            )
            if cur_p.status == ParticipantStatus.ACTIVE and active_cnt > 2:
                next_participants[seat_idx] = HandParticipant(
                    seat_index=seat_idx,
                    player_id=seat_cfg.player_id,
                    status=ParticipantStatus.FOLDED,
                    is_all_in=False,
                    folded_on_street=ev_street,
                    folded_facing_raise=facing_raise,
                )
        elif req.action == ActionType.ALL_IN:
            next_participants[seat_idx] = HandParticipant(
                seat_index=seat_idx,
                player_id=seat_cfg.player_id,
                status=ParticipantStatus.ACTIVE,
                is_all_in=True,
                all_in_kind=ai_kind,
                all_in_street=ev_street,
            )
        else:
            next_participants[seat_idx] = HandParticipant(
                seat_index=seat_idx,
                player_id=seat_cfg.player_id,
                status=ParticipantStatus.ACTIVE,
                is_all_in=cur_p.is_all_in,
                all_in_kind=cur_p.all_in_kind,
                all_in_street=cur_p.all_in_street,
            )

        self._hand = HandState(
            hand_id=self._hand.hand_id,
            street=self._hand.street,
            entry_mode=self._hand.entry_mode,
            btn_seat=self._hand.btn_seat,
            my_seat=self._hand.my_seat,
            my_cards=self._hand.my_cards,
            board_cards=list(self._hand.board_cards),
            known_dead_cards=list(self._hand.known_dead_cards),
            participants=next_participants,
            events=[*self._hand.events, event],
            awaiting_first_post_reset_pick=False,
        )
        self._first_action_seat_after_reset = None
        return self._recalculate_and_notify()

    def eliminate_player(self, seat_index: int) -> ServiceSnapshot:
        """Переводит игрока в статус ELIMINATED (если останется >= 2 мест)."""
        safe_idx = normalize_seat_index(seat_index, self._session.n_table)
        self._hand = eliminate_seat(self._hand, safe_idx)
        return self._recalculate_and_notify()

    def revive_player(self, seat_index: int) -> ServiceSnapshot:
        """«Возобновить» игрока: возвращает статус ACTIVE с сохранением профиля Phi_i."""
        safe_idx = normalize_seat_index(seat_index, self._session.n_table)
        self._hand = revive_seat(self._hand, safe_idx)
        return self._recalculate_and_notify()

    def complete_hand(self, req: CompleteHandRequest | None = None) -> ServiceSnapshot:
        """
        Завершает раздачу/шоудаун: обновляет память оппонентов и историю шоудаунов,
        но НЕ переносит карты шоудауна в known_dead_cards следующей раздачи.
        """
        params = req or CompleteHandRequest()
        end_street: Street = (
            infer_street_from_board(len(self._hand.board_cards))
            if self._hand.street == Street.SHOWDOWN
            else self._hand.street
        )

        updated_players, record = apply_hand_completion_to_memory(
            self._session.players,
            self._session.seats,
            HandCompletionInput(
                hand_id=self._hand.hand_id,
                end_street=end_street,
                participants=self._hand.participants,
                events=self._hand.events,
                final_board_cards=self._hand.board_cards,
                winner_seat_indices=params.winner_seat_indices,
                is_showdown=params.is_showdown,
                revealed_cards_by_seat=params.revealed_cards_by_seat,
            ),
        )

        self._session = SessionState(
            session_id=self._session.session_id,
            n_table=self._session.n_table,
            seats=list(self._session.seats),
            players=updated_players,
            showdown_history=[*self._session.showdown_history, record],
        )

        if params.auto_start_next_hand:
            return self.start_new_hand()

        next_street = Street.SHOWDOWN if record.is_showdown else self._hand.street
        self._hand = HandState(
            hand_id=self._hand.hand_id,
            street=next_street,
            entry_mode=self._hand.entry_mode,
            btn_seat=self._hand.btn_seat,
            my_seat=self._hand.my_seat,
            my_cards=self._hand.my_cards,
            board_cards=list(self._hand.board_cards),
            known_dead_cards=list(self._hand.known_dead_cards),
            participants=dict(self._hand.participants),
            events=list(self._hand.events),
            awaiting_first_post_reset_pick=False,
        )
        self._summary_override = build_summary_tab_state(
            session=self._session,
            hand=self._hand,
            winner_seat_indices=record.winner_seat_indices,
            is_showdown=record.is_showdown,
            revealed_cards_by_seat=record.revealed_cards_by_seat,
        )
        return self._recalculate_and_notify()

    def start_new_hand(self) -> ServiceSnapshot:
        """
        Начинает новую раздачу со сдвигом BTN (с пропуском ELIMINATED) и
        полной изоляцией карт прошлых шоудаунов.
        """
        next_btn = get_next_btn_seat(
            self._hand.btn_seat,
            self._session.n_table,
            self._hand.participants,
        )
        eliminated_seats = [
            p.seat_index
            for p in self._hand.participants.values()
            if p.status == ParticipantStatus.ELIMINATED
        ]
        self._hand = create_initial_hand(
            self._session,
            hand_id=self._hand.hand_id + 1,
            btn_seat=next_btn,
            my_seat=self._hand.my_seat,
            my_cards=(None, None),
            board_cards=[],
            known_dead_cards=[],
            entry_mode="PreflopStart",
            folded_seat_indices=[],
            eliminated_seat_indices=eliminated_seats,
        )
        self._first_action_seat_after_reset = None
        self._summary_override = None
        return self._recalculate_and_notify()

    def full_reset(self) -> ServiceSnapshot:
        """
        «Полный сброс»: обнуляет память игроков, историю шоудаунов и раздачу №1,
        выставляя awaiting_first_post_reset_pick=True и фокус на BB + 1.
        """
        fresh_session, fresh_hand, first_seat = build_full_reset_state(
            session_id=self._session.session_id,
            n_table=self._session.n_table,
            seats=self._session.seats,
            btn_seat=self._hand.btn_seat,
            my_seat=self._hand.my_seat,
        )
        self._session = fresh_session
        self._hand = fresh_hand
        self._first_action_seat_after_reset = first_seat
        self._summary_override = None
        return self._recalculate_and_notify()