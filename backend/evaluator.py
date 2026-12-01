"""Оценщик 5–7 карточных комбинаций Техасского Холдема (включая A-2-3-4-5)."""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from itertools import combinations

from .contracts import Card, HandRankClass, Suit
from .deck import CardValidationError, parse_card


@dataclass(frozen=True, slots=True)
class EvaluatedHand:
    """Результат оценки комбинации: класс, числовой ранг и тай-брейкер кортеж."""

    rank_class: HandRankClass
    class_order: int  # 0..8 (8 = STRAIGHT_FLUSH)
    tiebreaker: tuple[int, ...]
    score: int  # Монотонно возрастающий целочисленный ранг для сравнения
    best_five: tuple[Card, ...]


_CLASS_ORDER_MAP: dict[HandRankClass, int] = {
    HandRankClass.HIGH_CARD: 0,
    HandRankClass.PAIR: 1,
    HandRankClass.TWO_PAIR: 2,
    HandRankClass.THREE_OF_A_KIND: 3,
    HandRankClass.STRAIGHT: 4,
    HandRankClass.FLUSH: 5,
    HandRankClass.FULL_HOUSE: 6,
    HandRankClass.FOUR_OF_A_KIND: 7,
    HandRankClass.STRAIGHT_FLUSH: 8,
}


def _straight_high_rank(ranks_desc: Sequence[int]) -> int | None:
    """
    Возвращает старшую карту стрита (5..14), если 5 уникальных рангов образуют стрит.
    Поддерживает стрит-колесо A-2-3-4-5 -> возвращает 5.
    """
    unique_ranks = sorted(set(ranks_desc), reverse=True)
    if len(unique_ranks) != 5:
        return None

    if unique_ranks[0] - unique_ranks[4] == 4:
        return unique_ranks[0]

    if unique_ranks == [14, 5, 4, 3, 2]:
        return 5

    return None


def _pack_score(class_order: int, tiebreaker: Sequence[int]) -> int:
    """Упаковывает (class_order, tiebreaker) в целое число по основанию 16."""
    value = class_order
    padded = list(tiebreaker[:5]) + [0] * max(0, 5 - len(tiebreaker))
    for r in padded:
        value = value * 16 + max(0, min(15, r))
    return value


def evaluate_five_cards(cards: Sequence[Card]) -> EvaluatedHand:
    """Оценивает ровно 5 карт по правилам Техасского Холдема."""
    if len(cards) != 5:
        raise CardValidationError(f"Expected exactly 5 cards, got {len(cards)}")

    parsed: list[tuple[int, Suit, Card]] = []
    for raw in cards:
        rank, suit = parse_card(raw)
        parsed.append((rank, suit, raw))

    if len({item[2] for item in parsed}) != 5:
        raise CardValidationError("Duplicate cards in 5-card evaluation set")

    ranks = [item[0] for item in parsed]
    suits = [item[1] for item in parsed]
    is_flush = len(set(suits)) == 1
    straight_high = _straight_high_rank(ranks)

    if is_flush and straight_high is not None:
        rank_class = HandRankClass.STRAIGHT_FLUSH
        tiebreaker: tuple[int, ...] = (straight_high,)
    elif straight_high is not None:
        rank_class = HandRankClass.STRAIGHT
        tiebreaker = (straight_high,)
    elif is_flush:
        rank_class = HandRankClass.FLUSH
        tiebreaker = tuple(sorted(ranks, reverse=True))
    else:
        counts = Counter(ranks)
        grouped = sorted(counts.items(), key=lambda kv: (kv[1], kv[0]), reverse=True)
        freq_pattern = tuple(cnt for _, cnt in grouped)

        if freq_pattern[0] == 4:
            quad_rank = grouped[0][0]
            kicker = grouped[1][0]
            rank_class = HandRankClass.FOUR_OF_A_KIND
            tiebreaker = (quad_rank, kicker)
        elif freq_pattern[0] == 3 and freq_pattern[1] == 2:
            trips_rank = grouped[0][0]
            pair_rank = grouped[1][0]
            rank_class = HandRankClass.FULL_HOUSE
            tiebreaker = (trips_rank, pair_rank)
        elif freq_pattern[0] == 3:
            trips_rank = grouped[0][0]
            kickers = sorted((r for r, c in counts.items() if c == 1), reverse=True)
            rank_class = HandRankClass.THREE_OF_A_KIND
            tiebreaker = (trips_rank, *kickers)
        elif freq_pattern[0] == 2 and freq_pattern[1] == 2:
            high_pair = max(grouped[0][0], grouped[1][0])
            low_pair = min(grouped[0][0], grouped[1][0])
            kicker = grouped[2][0]
            rank_class = HandRankClass.TWO_PAIR
            tiebreaker = (high_pair, low_pair, kicker)
        elif freq_pattern[0] == 2:
            pair_rank = grouped[0][0]
            kickers = sorted((r for r, c in counts.items() if c == 1), reverse=True)
            rank_class = HandRankClass.PAIR
            tiebreaker = (pair_rank, *kickers)
        else:
            rank_class = HandRankClass.HIGH_CARD
            tiebreaker = tuple(sorted(ranks, reverse=True))

    class_order = _CLASS_ORDER_MAP[rank_class]
    score = _pack_score(class_order, tiebreaker)
    best_five = tuple(item[2] for item in parsed)
    return EvaluatedHand(
        rank_class=rank_class,
        class_order=class_order,
        tiebreaker=tiebreaker,
        score=score,
        best_five=best_five,
    )


def evaluate_hand(cards: Sequence[Card]) -> EvaluatedHand:
    """Оценивает набор из 5, 6 или 7 карт, выбирая лучшую 5-карточную комбинацию."""
    if len(cards) < 5 or len(cards) > 7:
        raise CardValidationError(f"Expected 5..7 cards, got {len(cards)}")

    if len(set(cards)) != len(cards):
        raise CardValidationError("Duplicate cards in hand evaluation set")

    if len(cards) == 5:
        return evaluate_five_cards(cards)

    best: EvaluatedHand | None = None
    for five in combinations(cards, 5):
        candidate = evaluate_five_cards(five)
        if best is None or candidate.score > best.score:
            best = candidate

    assert best is not None
    return best