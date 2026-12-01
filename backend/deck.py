"""Колода 52 карт, валидация, расчёт остатка D_rem и изоляция шоудаунов."""

from __future__ import annotations

from collections.abc import Iterable, Sequence

from .contracts import (
    INT_TO_RANK,
    RANK_TO_INT,
    RANKS_ASC,
    SUITS,
    Card,
    SessionState,
    Suit,
)


class CardValidationError(ValueError):
    """Ошибка при некорректном формате карты или дубликате известной карты."""


def is_valid_card(value: object) -> bool:
    """Проверяет, что значение является валидной картой формата '<Rank><Suit>'."""
    if not isinstance(value, str) or len(value) != 2:
        return False
    rank_char, suit_char = value[0], value[1]
    return rank_char in RANK_TO_INT and suit_char in SUITS


def parse_card(card: str) -> tuple[int, Suit]:
    """Разбирает карту вида 'As' в (ранг 2..14, масть)."""
    if not is_valid_card(card):
        raise CardValidationError(f"Invalid card literal: {card!r}")
    return RANK_TO_INT[card[0]], card[1]  # type: ignore[return-value]


def format_card(rank: int, suit: Suit) -> Card:
    """Форматирует ранг (2..14) и масть ('s','h','d','c') в строку карты."""
    if rank not in INT_TO_RANK:
        raise CardValidationError(f"Invalid card rank: {rank}")
    if suit not in SUITS:
        raise CardValidationError(f"Invalid card suit: {suit}")
    return f"{INT_TO_RANK[rank]}{suit}"


def create_standard_deck() -> list[Card]:
    """Возвращает стандартную колоду из 52 уникальных карт."""
    deck: list[Card] = []
    for suit in SUITS:
        for rank_char in RANKS_ASC:
            deck.append(f"{rank_char}{suit}")
    return deck


def _normalize_cards(
    cards: Iterable[Card | None] | None,
    *,
    strict_format: bool = True,
) -> list[Card]:
    if not cards:
        return []
    result: list[Card] = []
    for item in cards:
        if item is None:
            continue
        if not is_valid_card(item):
            if strict_format:
                raise CardValidationError(f"Invalid card in input: {item!r}")
            continue
        result.append(item)
    return result


def has_duplicate_cards(
    *,
    hand_cards: Sequence[Card | None] | None = None,
    board_cards: Sequence[Card | None] | None = None,
    known_dead_cards: Sequence[Card | None] | None = None,
) -> bool:
    """Проверяет наличие дубликатов среди карт «Я», борда и известных мёртвых карт."""
    seen: set[Card] = set()
    for group in (hand_cards, board_cards, known_dead_cards):
        for card in _normalize_cards(group, strict_format=False):
            if card in seen:
                return True
            seen.add(card)
    return False


def get_remaining_deck(
    *,
    hand_cards: Sequence[Card | None] | None = None,
    board_cards: Sequence[Card | None] | None = None,
    known_dead_cards: Sequence[Card | None] | None = None,
    allow_duplicates: bool = False,
) -> list[Card]:
    """
    Возвращает остаток колоды D_rem для ТЕКУЩЕЙ раздачи.

    Вскрытые карты прошлых шоудаунов сюда никогда не передаются и не
    исключаются автоматически, если не указаны явно в текущей раздаче.
    """
    norm_hand = _normalize_cards(hand_cards)
    norm_board = _normalize_cards(board_cards)
    norm_dead = _normalize_cards(known_dead_cards)

    if not allow_duplicates and has_duplicate_cards(
        hand_cards=norm_hand,
        board_cards=norm_board,
        known_dead_cards=norm_dead,
    ):
        raise CardValidationError("Duplicate known cards detected in current hand")

    excluded: set[Card] = set(norm_hand) | set(norm_board) | set(norm_dead)
    return [card for card in create_standard_deck() if card not in excluded]


def remaining_deck_count(
    *,
    hand_cards: Sequence[Card | None] | None = None,
    board_cards: Sequence[Card | None] | None = None,
    known_dead_cards: Sequence[Card | None] | None = None,
) -> int:
    """Возвращает размер доступного остатка колоды |D_rem| при неполных данных."""
    return len(
        get_remaining_deck(
            hand_cards=hand_cards,
            board_cards=board_cards,
            known_dead_cards=known_dead_cards,
        )
    )


def get_past_showdown_cards(session: SessionState) -> set[Card]:
    """
    Вспомогательная функция для аудита/логов: собирает карты из истории шоудаунов.
    Эти карты НЕ должны попадать в known_dead_cards следующей раздачи.
    """
    revealed: set[Card] = set()
    for rec in session.showdown_history:
        for cards in rec.revealed_cards_by_seat.values():
            for card in cards:
                if is_valid_card(card):
                    revealed.add(card)
    return revealed