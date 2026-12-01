"""Расчёт вероятностей Win / Tie / Lose, pDrawPlus и работа при неполных данных."""

from __future__ import annotations

import random
from collections.abc import Sequence
from dataclasses import dataclass, field

from .contracts import ALL_HAND_RANK_CLASSES, Card, HandRankClass
from .deck import CardValidationError, get_remaining_deck, has_duplicate_cards
from .evaluator import evaluate_hand


@dataclass(slots=True)
class ProbabilityInput:
    my_cards: tuple[Card | None, Card | None]
    board_cards: Sequence[Card] = ()
    known_dead_cards: Sequence[Card] = ()
    n_table: int = 6
    n_active: int = 6
    iterations: int = 1200
    seed: int | None = None


@dataclass(slots=True)
class ProbabilityResult:
    has_full_hand: bool
    n_table: int
    n_active: int
    n_opp: int
    remaining_deck_count: int
    p_win_raw: float
    p_tie: float
    p_lose_raw: float
    combinations: dict[HandRankClass, float] = field(default_factory=dict)
    p_draw_plus: float = 0.0


def _empty_combinations() -> dict[HandRankClass, float]:
    return {rank_class: 0.0 for rank_class in ALL_HAND_RANK_CLASSES}


def _clamp_int(value: int, low: int, high: int) -> int:
    return max(low, min(high, int(value)))


def calculate_base_probabilities(inp: ProbabilityInput) -> ProbabilityResult:
    """
    Считает доли Win / Tie / Lose, распределение классов комбинаций и p_draw_plus.

    - n_table ∈ [2..15], n_active ∈ [2..n_table].
    - Борд: 0, 3, 4 или 5 карт; карты «Я»: 0, 1 или 2 карты.
    - При дележе «Я» с k оппонентами доля выигрыша «Я» равна 1 / (k + 1),
      а остаток (1 - 1 / (k + 1)) относится к p_tie (без ложных 100% побед при ничьей / общем борде).
    - При полной руке «Я» выполняется p_win_raw + p_tie + p_lose_raw == 1.0.
    """
    n_table = _clamp_int(inp.n_table, 2, 15)
    n_active = _clamp_int(inp.n_active, 2, n_table)
    n_opp = n_active - 1

    board = list(inp.board_cards)
    if len(board) not in (0, 3, 4, 5):
        raise ValueError(
            f"Invalid board_cards length: {len(board)}. Expected 0, 3, 4, or 5."
        )

    dead = list(inp.known_dead_cards)
    if has_duplicate_cards(
        hand_cards=inp.my_cards,
        board_cards=board,
        known_dead_cards=dead,
    ):
        raise CardValidationError("Duplicate cards detected in current hand state")

    remaining_deck = get_remaining_deck(
        hand_cards=inp.my_cards,
        board_cards=board,
        known_dead_cards=dead,
    )

    c0, c1 = inp.my_cards[0], inp.my_cards[1]
    has_full_hand = c0 is not None and c1 is not None

    if not has_full_hand:
        return ProbabilityResult(
            has_full_hand=False,
            n_table=n_table,
            n_active=n_active,
            n_opp=n_opp,
            remaining_deck_count=len(remaining_deck),
            p_win_raw=0.0,
            p_tie=0.0,
            p_lose_raw=0.0,
            combinations=_empty_combinations(),
            p_draw_plus=0.0,
        )

    assert c0 is not None and c1 is not None
    my_pair: tuple[Card, Card] = (c0, c1)

    board_needed = max(0, 5 - len(board))
    opp_cards_needed = n_opp * 2
    total_needed = board_needed + opp_cards_needed

    if total_needed > len(remaining_deck):
        raise ValueError(
            f"Not enough cards in D_rem ({len(remaining_deck)}) for "
            f"{board_needed} board + {opp_cards_needed} opp cards"
        )

    iterations = _clamp_int(inp.iterations, 200, 15000)
    rng_seed = (
        inp.seed
        if inp.seed is not None
        else (
            n_table * 100003
            + n_active * 7919
            + len(remaining_deck) * 131
            + len(board) * 17
        )
    )
    rng = random.Random(rng_seed)

    win_weight = 0.0
    tie_weight = 0.0
    draw_plus_hits = 0
    class_hits: dict[HandRankClass, int] = {rc: 0 for rc in ALL_HAND_RANK_CLASSES}

    current_eval = evaluate_hand([my_pair[0], my_pair[1], *board]) if len(board) >= 3 else None

    for _ in range(iterations):
        drawn = rng.sample(remaining_deck, total_needed)
        runout_board = drawn[:board_needed] if board_needed > 0 else []
        final_board = [*board, *runout_board]

        my_final_eval = evaluate_hand([my_pair[0], my_pair[1], *final_board])
        class_hits[my_final_eval.rank_class] += 1

        if (
            board_needed > 0
            and current_eval is not None
            and my_final_eval.score > current_eval.score
        ):
            draw_plus_hits += 1

        opp_scores: list[int] = []
        for opp_idx in range(n_opp):
            offset = board_needed + opp_idx * 2
            opp_hand = (drawn[offset], drawn[offset + 1])
            opp_eval = evaluate_hand([opp_hand[0], opp_hand[1], *final_board])
            opp_scores.append(opp_eval.score)

        best_opp_score = max(opp_scores)

        if my_final_eval.score > best_opp_score:
            win_weight += 1.0
        elif my_final_eval.score == best_opp_score:
            tied_opps = sum(1 for s in opp_scores if s == best_opp_score)
            share = 1.0 / (tied_opps + 1)
            win_weight += share
            tie_weight += max(0.0, 1.0 - share)

    p_win_raw = win_weight / iterations
    p_tie = tie_weight / iterations
    p_lose_raw = max(0.0, 1.0 - p_win_raw - p_tie)

    total_sum = p_win_raw + p_tie + p_lose_raw
    if total_sum > 0.0 and abs(total_sum - 1.0) > 1e-12:
        p_win_raw /= total_sum
        p_tie /= total_sum
        p_lose_raw = max(0.0, 1.0 - p_win_raw - p_tie)

    combinations_freq = {
        rc: class_hits[rc] / iterations for rc in ALL_HAND_RANK_CLASSES
    }
    p_draw_plus = (draw_plus_hits / iterations) if board_needed > 0 else 0.0

    return ProbabilityResult(
        has_full_hand=True,
        n_table=n_table,
        n_active=n_active,
        n_opp=n_opp,
        remaining_deck_count=len(remaining_deck),
        p_win_raw=p_win_raw,
        p_tie=p_tie,
        p_lose_raw=p_lose_raw,
        combinations=combinations_freq,
        p_draw_plus=p_draw_plus,
    )