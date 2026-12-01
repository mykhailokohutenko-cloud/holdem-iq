"""Единый контракт данных базового доменного ядра и сессии HoldemIQ."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Literal, TypedDict

RankChar = Literal["2", "3", "4", "5", "6", "7", "8", "9", "T", "J", "Q", "K", "A"]
Suit = Literal["s", "h", "d", "c"]
Card = str  # Формат '<RankChar><Suit>', например 'As', 'Td', '2c'

RANKS_ASC: tuple[RankChar, ...] = (
    "2",
    "3",
    "4",
    "5",
    "6",
    "7",
    "8",
    "9",
    "T",
    "J",
    "Q",
    "K",
    "A",
)
SUITS: tuple[Suit, ...] = ("s", "h", "d", "c")

RANK_TO_INT: dict[RankChar, int] = {
    "2": 2,
    "3": 3,
    "4": 4,
    "5": 5,
    "6": 6,
    "7": 7,
    "8": 8,
    "9": 9,
    "T": 10,
    "J": 11,
    "Q": 12,
    "K": 13,
    "A": 14,
}
INT_TO_RANK: dict[int, RankChar] = {v: k for k, v in RANK_TO_INT.items()}


class Street(StrEnum):
    PRE = "Pre"
    FLOP = "Flop"
    TURN = "Turn"
    RIVER = "River"
    SHOWDOWN = "Showdown"


class ActionType(StrEnum):
    FOLD = "FOLD"
    CHECK = "CHECK"
    CALL = "CALL"
    RAISE = "RAISE"
    ALL_IN = "ALL_IN"


class AllInKind(StrEnum):
    DELIBERATE = "deliberate"
    FORCED = "forced"


class ParticipantStatus(StrEnum):
    ACTIVE = "active"
    FOLDED = "folded"
    ELIMINATED = "eliminated"


class VerdictAction(StrEnum):
    FOLD = "FOLD"
    CHECK = "CHECK"
    CALL = "CALL"
    RAISE = "RAISE"


class RelativeTurnOrder(StrEnum):
    BEFORE_ME = "BEFORE_ME"
    AFTER_ME = "AFTER_ME"
    UNKNOWN = "UNKNOWN"


class MatrixZone(StrEnum):
    RAISE_ZONE = "RAISE_ZONE"
    CALL_CHECK_ZONE = "CALL_CHECK_ZONE"
    FOLD_ZONE = "FOLD_ZONE"
    BLOCKED = "BLOCKED"


class SummaryTabMode(StrEnum):
    IN_PLAY = "IN_PLAY"
    POST_ROUND_OR_HAND = "POST_ROUND_OR_HAND"


class PlayerStyleTag(StrEnum):
    NEUTRAL = "NEUTRAL"
    TIGHT_AGG = "TIGHT_AGG"
    TIGHT_PASSIVE = "TIGHT_PASSIVE"
    LOOSE_AGG = "LOOSE_AGG"
    LOOSE_PASSIVE = "LOOSE_PASSIVE"


class HandRankClass(StrEnum):
    HIGH_CARD = "HIGH_CARD"
    PAIR = "PAIR"
    TWO_PAIR = "TWO_PAIR"
    THREE_OF_A_KIND = "THREE_OF_A_KIND"
    STRAIGHT = "STRAIGHT"
    FLUSH = "FLUSH"
    FULL_HOUSE = "FULL_HOUSE"
    FOUR_OF_A_KIND = "FOUR_OF_A_KIND"
    STRAIGHT_FLUSH = "STRAIGHT_FLUSH"


ALL_HAND_RANK_CLASSES: tuple[HandRankClass, ...] = (
    HandRankClass.HIGH_CARD,
    HandRankClass.PAIR,
    HandRankClass.TWO_PAIR,
    HandRankClass.THREE_OF_A_KIND,
    HandRankClass.STRAIGHT,
    HandRankClass.FLUSH,
    HandRankClass.FULL_HOUSE,
    HandRankClass.FOUR_OF_A_KIND,
    HandRankClass.STRAIGHT_FLUSH,
)


@dataclass(slots=True)
class SeatConfig:
    seat_index: int
    player_id: str
    name: str
    is_me: bool = False


@dataclass(slots=True)
class HandParticipant:
    seat_index: int
    player_id: str
    status: ParticipantStatus = ParticipantStatus.ACTIVE
    is_all_in: bool = False
    all_in_kind: AllInKind | None = None
    all_in_street: Street | None = None
    folded_on_street: Street | None = None
    folded_facing_raise: Literal[0, 1] | None = None
    eliminated_on_hand_id: int | None = None
    eliminated_on_street: Street | None = None


@dataclass(slots=True)
class HandEvent:
    id: str
    street: Street
    seat_index: int
    player_id: str
    action: ActionType
    all_in_kind: AllInKind | None = None
    rel_order: RelativeTurnOrder = RelativeTurnOrder.UNKNOWN
    facing_raise: Literal[0, 1] = 0
    raise_seq_on_street: int = 0


@dataclass(slots=True)
class PlayerMemory:
    player_id: str
    name: str
    n_hands_decayed: float = 0.0
    n_flop_decayed: float = 0.0
    n_turn_decayed: float = 0.0
    n_river_decayed: float = 0.0
    n_raise_decayed: float = 0.0
    n_cc_decayed: float = 0.0
    n_fold_decayed: float = 0.0
    n_fold_to_raise_decayed: float = 0.0
    n_showdowns_total: int = 0
    n_wins_total: int = 0
    n_rev_decayed: float = 0.0
    s_q_decayed: float = 0.0
    phi: float = 0.0
    style_tag: PlayerStyleTag = PlayerStyleTag.NEUTRAL


@dataclass(slots=True)
class ShowdownRecord:
    hand_id: int
    end_street: Street
    is_showdown: bool
    winner_seat_indices: list[int] = field(default_factory=list)
    revealed_cards_by_seat: dict[int, list[Card]] = field(default_factory=dict)
    board_cards: list[Card] = field(default_factory=list)
    timestamp: int = 0


@dataclass(slots=True)
class SessionState:
    session_id: str
    n_table: int = 6
    seats: list[SeatConfig] = field(default_factory=list)
    players: dict[str, PlayerMemory] = field(default_factory=dict)
    showdown_history: list[ShowdownRecord] = field(default_factory=list)


@dataclass(slots=True)
class HandState:
    hand_id: int = 1
    street: Street = Street.PRE
    entry_mode: Literal["PreflopStart", "MidHandEntry"] = "PreflopStart"
    btn_seat: int = 0
    my_seat: int | None = 0
    my_cards: tuple[Card | None, Card | None] = (None, None)
    board_cards: list[Card] = field(default_factory=list)
    known_dead_cards: list[Card] = field(default_factory=list)
    participants: dict[int, HandParticipant] = field(default_factory=dict)
    events: list[HandEvent] = field(default_factory=list)
    awaiting_first_post_reset_pick: bool = False


class PositionsInfo(TypedDict):
    btn: int
    sb: int
    bb: int
    my_rel_pos: int | None
    pos_score: float


class TurnContextInfo(TypedDict):
    before_me: list[str]
    after_me: list[str]
    k_after: int
    facing_raise: Literal[0, 1]
    can_free_check: bool


class ProbabilityBreakdown(TypedDict):
    has_full_hand: bool
    p_win_raw: float
    p_win_adj: float
    p_tie: float
    p_lose_raw: float
    p_lose_adj: float
    combinations: dict[str, float]
    p_draw_plus: float


@dataclass(slots=True)
class TwoNumbersSummary:
    s_me: float
    t_opp: float
    delta_edge: float
    mode: Literal["EXACT_HAND", "BOARD_BASELINE"] = "BOARD_BASELINE"


@dataclass(slots=True)
class MatrixCellUI:
    row: int
    col: int
    label: str
    is_pair: bool
    is_suited: bool
    is_my_hand: bool
    blocked: bool
    e_eff: float
    zone: MatrixZone
    intensity: float


@dataclass(slots=True)
class VerdictDecision:
    action: VerdictAction
    reason_code: str
    reason_text: str
    e_eff: float
    theta_call: float
    theta_raise: float
    is_all_in_spot: bool = False
    all_in_kind: AllInKind | None = None
    raise_multiple_label: Literal["x2", "x4", "x8"] | None = None


@dataclass(slots=True)
class PlayerInsightUI:
    seat_index: int
    player_id: str
    name: str
    status: ParticipantStatus
    is_all_in: bool
    all_in_kind: AllInKind | None
    phi: float
    style_tag: PlayerStyleTag
    weight_mu: float


@dataclass(slots=True)
class SummaryTabState:
    mode: SummaryTabMode
    summary_text: str
    all_in_seats: list[int] = field(default_factory=list)
    raiser_seats: list[int] = field(default_factory=list)
    folded_seats: list[int] = field(default_factory=list)
    after_me_seats: list[int] = field(default_factory=list)
    is_showdown: bool = False
    winner_seat_indices: list[int] = field(default_factory=list)
    revealed_cards_by_seat: dict[int, list[Card]] = field(default_factory=dict)


@dataclass(slots=True)
class EngineOutput:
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
    probabilities: ProbabilityBreakdown
    two_numbers: TwoNumbersSummary
    matrix_13x13: list[MatrixCellUI]
    verdict: VerdictDecision
    player_insights: dict[str, PlayerInsightUI]
    summary_tab: SummaryTabState