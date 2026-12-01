import { useEffect, useRef, useState } from 'react';
import { RANK_CHARS, SUITS } from '../engine/deck';
import type {
  Card,
  EngineOutput,
  HandState,
  RankChar,
  SessionState,
  Suit,
  VerdictAction,
} from '../engine/types';
import {
  type AppLocale,
  type TranslationKey,
  translate,
  translateReasonCode,
  translateSituationLine,
  translateVerdictAction,
} from '../i18n';

export interface TopVerdictAndCardsProps {
  locale?: AppLocale;
  session: SessionState;
  hand: HandState;
  engine: EngineOutput;
  autoFocusBoardOnStreetClose?: boolean;
  onAcknowledgeBoardAutoFocus?: () => void;
  onSelectMyCard: (slotIndex: 0 | 1, card: Card | null) => void;
  onSetBoardCards: (cards: Card[]) => void;
  onEnterMidHand: (boardCards: Card[]) => void;
  onStartNewHand: () => void;
  onResetFullGame: () => void;
  onSetTableSize: (nTable: number) => void;
}

type ActiveCardPicker =
  | { target: 'my'; slot: 0 | 1; autoChain: boolean }
  | {
      target: 'board';
      slot: number;
      targetCount: 3 | 4 | 5;
      autoChain: boolean;
      midHand?: boolean;
    }
  | null;

const TABLE_SIZE_OPTIONS: ReadonlyArray<number> = Array.from(
  { length: 14 },
  (_, i) => i + 2
);

const ORDERED_RANKS: ReadonlyArray<RankChar> = [...RANK_CHARS].reverse();

const SUIT_VISUALS: Record<
  Suit,
  { symbol: string; labelKey: TranslationKey; color: string }
> = {
  s: { symbol: '♠', labelKey: 'suitSpades', color: '#34D399' },
  h: { symbol: '♥', labelKey: 'suitHearts', color: '#F43F5E' },
  d: { symbol: '♦', labelKey: 'suitDiamonds', color: '#38BDF8' },
  c: { symbol: '♣', labelKey: 'suitClubs', color: '#10B981' },
};

function getVerdictColor(action: VerdictAction): string {
  if (action === 'RAISE') return 'var(--op-accent-primary)';
  if (action === 'CALL') return 'var(--op-accent-call)';
  if (action === 'FOLD') return 'var(--op-accent-fold)';
  return 'var(--op-accent-check)';
}

function formatCardText(card: Card | null | undefined): string {
  if (!card) return '+';
  const rank = card[0] as RankChar;
  const suit = card[1] as Suit;
  return `${rank}${SUIT_VISUALS[suit]?.symbol ?? suit}`;
}

function makeEmptyBoardSlots(): Array<Card | null> {
  return [null, null, null, null, null];
}

export function TopVerdictAndCards({
  locale = 'en',
  session,
  hand,
  engine,
  autoFocusBoardOnStreetClose = false,
  onAcknowledgeBoardAutoFocus,
  onSelectMyCard,
  onSetBoardCards,
  onEnterMidHand,
  onStartNewHand,
  onResetFullGame,
  onSetTableSize,
}: TopVerdictAndCardsProps) {
  const t = (key: TranslationKey) => translate(locale, key);

  const [picker, setPicker] = useState<ActiveCardPicker>(null);
  const [pendingRank, setPendingRank] = useState<RankChar>('A');
  const [pendingSuit, setPendingSuit] = useState<Suit>('s');
  const [desiredBoardSlots, setDesiredBoardSlots] = useState<0 | 3 | 4 | 5>(0);
  const [boardSlotsState, setBoardSlotsState] = useState<Array<Card | null>>(() =>
    makeEmptyBoardSlots()
  );
  const [isMidHandSetupActive, setIsMidHandSetupActive] = useState(false);
  const [tableSizeMenuOpen, setTableSizeMenuOpen] = useState(false);

  const rankWheelRef = useRef<HTMLDivElement | null>(null);
  const cardPickerSectionRef = useRef<HTMLDivElement | null>(null);
  const tableSizeMenuRef = useRef<HTMLDivElement | null>(null);
  const prevHandIdRef = useRef<number>(hand.handId);
  const myCardChainActiveRef = useRef<boolean>(false);

  function closePicker() {
    myCardChainActiveRef.current = false;
    setPicker(null);
  }

  useEffect(() => {
    if (!tableSizeMenuOpen) return;
    function handleOutsideClick(e: MouseEvent) {
      if (
        tableSizeMenuRef.current &&
        !tableSizeMenuRef.current.contains(e.target as Node)
      ) {
        setTableSizeMenuOpen(false);
      }
    }
    document.addEventListener('mousedown', handleOutsideClick);
    return () => document.removeEventListener('mousedown', handleOutsideClick);
  }, [tableSizeMenuOpen]);

  useEffect(() => {
    if (prevHandIdRef.current !== hand.handId) {
      prevHandIdRef.current = hand.handId;
      myCardChainActiveRef.current = false;
      setBoardSlotsState(makeEmptyBoardSlots());
      setDesiredBoardSlots(0);
      setIsMidHandSetupActive(false);
      setPicker(null);
      return;
    }

    if (picker !== null || myCardChainActiveRef.current) {
      return;
    }

    if (hand.boardCards.length > 0) {
      setBoardSlotsState((prev) => {
        const next = [...prev];
        for (let i = 0; i < Math.min(5, hand.boardCards.length); i++) {
          const c = hand.boardCards[i];
          if (c && !next.includes(c)) {
            const emptyIdx = next.findIndex((item) => item === null);
            if (emptyIdx !== -1 && emptyIdx >= i) {
              next[emptyIdx] = c;
            } else if (next[i] === null) {
              next[i] = c;
            }
          }
        }
        return next;
      });
    }
  }, [hand.boardCards, hand.handId, picker]);

  const usedCards = new Set<Card>([
    ...(hand.myCards[0] ? [hand.myCards[0]] : []),
    ...(hand.myCards[1] ? [hand.myCards[1]] : []),
    ...boardSlotsState.filter((c): c is Card => Boolean(c)),
    ...hand.boardCards.filter((c): c is Card => Boolean(c)),
  ]);

  function syncPickerDraftToSlot(
    next: ActiveCardPicker,
    currentSlots: Array<Card | null> = boardSlotsState
  ) {
    if (!next) return;
    const existing =
      next.target === 'my'
        ? hand.myCards[next.slot]
        : currentSlots[next.slot] ?? hand.boardCards[next.slot] ?? null;
    if (existing) {
      setPendingRank(existing[0] as RankChar);
      setPendingSuit(existing[1] as Suit);
    } else {
      setPendingRank('A');
      setPendingSuit('s');
    }
  }

  function openMyCardSlot(slot: 0 | 1) {
    if (picker?.target === 'my' && picker.slot === slot) {
      closePicker();
      return;
    }
    myCardChainActiveRef.current = slot === 0;
    const next: ActiveCardPicker = {
      target: 'my',
      slot,
      autoChain: slot === 0,
    };
    setPicker(next);
    syncPickerDraftToSlot(next);
  }

  function openBoardSlot(
    slot: number,
    targetCount?: 3 | 4 | 5,
    slotsOverride?: Array<Card | null>,
    midHandFlag?: boolean
  ) {
    myCardChainActiveRef.current = false;
    const slotsToUse = slotsOverride ?? boardSlotsState;
    const resolvedTarget: 3 | 4 | 5 =
      targetCount ??
      (picker?.target === 'board'
        ? picker.targetCount
        : desiredBoardSlots === 5 ||
            desiredBoardSlots === 4 ||
            desiredBoardSlots === 3
          ? desiredBoardSlots
          : hand.boardCards.length >= 5
            ? 5
            : hand.boardCards.length === 4
              ? 4
              : 3);

    if (
      picker?.target === 'board' &&
      picker.slot === slot &&
      targetCount === undefined
    ) {
      closePicker();
      return;
    }

    const isMid =
      midHandFlag ??
      (picker?.target === 'board' ? Boolean(picker.midHand) : isMidHandSetupActive);

    setDesiredBoardSlots(resolvedTarget);
    const next: ActiveCardPicker = {
      target: 'board',
      slot,
      targetCount: resolvedTarget,
      autoChain: slot < resolvedTarget - 1,
      midHand: isMid,
    };
    setPicker(next);
    syncPickerDraftToSlot(next, slotsToUse);
  }

  useEffect(() => {
    if (!autoFocusBoardOnStreetClose) return;

    const filledCount = boardSlotsState.filter((c): c is Card => Boolean(c)).length;
    const nextTargetCount: 3 | 4 | 5 =
      filledCount < 3 ? 3 : filledCount < 4 ? 4 : 5;
    const startSlot =
      nextTargetCount === 3 ? 0 : nextTargetCount === 4 ? 3 : 4;

    const nextSlots = [...boardSlotsState];
    const firstEmptyInTarget = nextSlots
      .slice(0, nextTargetCount)
      .findIndex((c) => c === null);
    const resolvedSlot =
      firstEmptyInTarget !== -1 ? firstEmptyInTarget : startSlot;

    myCardChainActiveRef.current = false;
    setDesiredBoardSlots(nextTargetCount);
    const nextPicker: ActiveCardPicker = {
      target: 'board',
      slot: resolvedSlot,
      targetCount: nextTargetCount,
      autoChain: resolvedSlot < nextTargetCount - 1,
    };
    setPicker(nextPicker);
    syncPickerDraftToSlot(nextPicker, nextSlots);

    window.requestAnimationFrame(() => {
      cardPickerSectionRef.current?.scrollIntoView({
        behavior: 'smooth',
        block: 'center',
      });
    });

    onAcknowledgeBoardAutoFocus?.();
  }, [
    autoFocusBoardOnStreetClose,
    boardSlotsState,
    onAcknowledgeBoardAutoFocus,
  ]);

  useEffect(() => {
    if (!picker || !rankWheelRef.current) return;
    const idx = ORDERED_RANKS.indexOf(pendingRank);
    if (idx >= 0) {
      rankWheelRef.current.scrollTop = Math.max(0, (idx - 1) * 32);
    }
  }, [picker, pendingRank]);

  function getCurrentlyEditedCard(): Card | null {
    if (!picker) return null;
    if (picker.target === 'my') {
      return hand.myCards[picker.slot] ?? null;
    }
    return boardSlotsState[picker.slot] ?? hand.boardCards[picker.slot] ?? null;
  }

  function pushBoardSlotsToStore(
    slots: Array<Card | null>,
    limitCount: number,
    asMidHand = isMidHandSetupActive
  ) {
    const activeCards = slots
      .slice(0, limitCount)
      .filter((c): c is Card => Boolean(c));
    if (asMidHand && activeCards.length >= 3) {
      onEnterMidHand(activeCards);
      setIsMidHandSetupActive(false);
    } else {
      onSetBoardCards(activeCards);
    }
  }

  function commitSuitAndAdvance(suit: Suit) {
    if (!picker) return;
    const candidate = `${pendingRank}${suit}` as Card;
    const currentEdited = getCurrentlyEditedCard();

    if (usedCards.has(candidate) && candidate !== currentEdited) {
      return;
    }

    setPendingSuit(suit);

    if (picker.target === 'my') {
      if (picker.slot === 0) {
        myCardChainActiveRef.current = true;
        setPicker({
          target: 'my',
          slot: 1,
          autoChain: false,
        });
        setPendingRank('A');
        setPendingSuit('s');
        onSelectMyCard(0, candidate);
        return;
      }

      myCardChainActiveRef.current = false;
      setPicker(null);
      onSelectMyCard(1, candidate);
      return;
    }

    const limit = picker.targetCount;
    const updatedSlots = [...boardSlotsState];
    updatedSlots[picker.slot] = candidate;

    let nextEmptySlot: number | null = null;
    for (let i = picker.slot + 1; i < limit; i++) {
      if (!updatedSlots[i]) {
        nextEmptySlot = i;
        break;
      }
    }
    if (nextEmptySlot === null) {
      for (let i = 0; i < limit; i++) {
        if (!updatedSlots[i] && i !== picker.slot) {
          nextEmptySlot = i;
          break;
        }
      }
    }

    const nextPickerState: ActiveCardPicker =
      nextEmptySlot !== null
        ? {
            target: 'board',
            slot: nextEmptySlot,
            targetCount: limit,
            autoChain: nextEmptySlot < limit - 1,
            midHand: picker.midHand,
          }
        : null;

    setBoardSlotsState(updatedSlots);
    setDesiredBoardSlots(limit);
    setPicker(nextPickerState);
    if (nextEmptySlot !== null) {
      setPendingRank('A');
      setPendingSuit('s');
    }
    pushBoardSlotsToStore(updatedSlots, limit, picker.midHand);
  }

  function clearCurrentPickerSlot() {
    if (!picker) return;
    if (picker.target === 'my') {
      onSelectMyCard(picker.slot, null);
    } else {
      const updatedSlots = [...boardSlotsState];
      updatedSlots[picker.slot] = null;
      setBoardSlotsState(updatedSlots);
      pushBoardSlotsToStore(updatedSlots, picker.targetCount, false);
    }
    closePicker();
  }

  function applyBoardPreset(targetCount: 0 | 3 | 4 | 5) {
    setDesiredBoardSlots(targetCount);
    if (targetCount === 0) {
      closePicker();
      setIsMidHandSetupActive(false);
      setBoardSlotsState(makeEmptyBoardSlots());
      onSetBoardCards([]);
      return;
    }

    const trimmedSlots = Array.from({ length: 5 }, (_, idx) =>
      idx < targetCount ? (boardSlotsState[idx] ?? null) : null
    );
    setBoardSlotsState(trimmedSlots);
    pushBoardSlotsToStore(trimmedSlots, targetCount);

    const firstEmptyInTarget = trimmedSlots
      .slice(0, targetCount)
      .findIndex((c) => c === null);
    const safeSlot =
      firstEmptyInTarget !== -1 ? firstEmptyInTarget : targetCount - 1;
    openBoardSlot(safeSlot, targetCount, trimmedSlots, false);
  }

  function handleMidHandStart() {
    const activeBoard = boardSlotsState.filter((c): c is Card => Boolean(c));
    if (activeBoard.length >= 3) {
      const nextCount: 3 | 4 | 5 =
        activeBoard.length >= 5 ? 5 : activeBoard.length === 4 ? 4 : 3;
      setDesiredBoardSlots(nextCount);
      setIsMidHandSetupActive(false);
      closePicker();
      onEnterMidHand(activeBoard.slice(0, 5));
      return;
    }

    setIsMidHandSetupActive(true);
    setDesiredBoardSlots(5);
    const firstEmpty = boardSlotsState.slice(0, 5).findIndex((c) => c === null);
    const startSlot = firstEmpty !== -1 ? firstEmpty : 0;
    openBoardSlot(startSlot, 5, boardSlotsState, true);
  }

  const verdictColor = getVerdictColor(engine.verdict.action);
  const boardCount = hand.boardCards.length;
  const activeStageCount = Math.max(boardCount, desiredBoardSlots);
  const showBoardSlots = activeStageCount > 0 || picker?.target === 'board';
  const boardSlotsCount =
    picker?.target === 'board'
      ? Math.max(activeStageCount, picker.targetCount)
      : activeStageCount;
  const raisesCount = engine.raisesOnStreet ?? 0;
  const raiseMultiple = engine.raiseMultipleLabel;
  const showAllInSlash = Boolean(engine.verdict.suggestAllInSlash);

  const stageText =
    hand.street === 'Pre'
      ? t('stagePre')
      : hand.street === 'Flop'
        ? t('stageFlop')
        : hand.street === 'Turn'
          ? t('stageTurn')
          : hand.street === 'River'
            ? t('stageRiver')
            : t('stageShowdown');

  const modalContextLabel = picker
    ? picker.target === 'my'
      ? t('pickerContextMy')
      : picker.midHand
        ? t('pickerContextMidHand')
        : picker.targetCount === 3
          ? t('pickerContextFlop')
          : picker.targetCount === 4
            ? t('pickerContextTurn')
            : t('pickerContextRiver')
    : '';

  const verdictReasonText = translateSituationLine(
    locale,
    translateReasonCode(
      locale,
      engine.verdict.reasonCode,
      engine.verdict.reasonText
    )
  );

  return (
    <section
      style={{
        backgroundColor: 'var(--op-bg-surface)',
        borderColor: 'var(--op-border-subtle)',
        color: 'var(--op-text-primary)',
      }}
      className="min-w-0 space-y-3 rounded-2xl border p-3.5"
    >
      <div
        style={{ borderColor: 'var(--op-border-subtle)' }}
        className="flex flex-wrap items-center justify-between gap-2 border-b pb-2.5"
      >
        <div className="flex min-w-0 flex-wrap items-center gap-2">
          <div ref={tableSizeMenuRef} className="relative">
            <button
              type="button"
              aria-expanded={tableSizeMenuOpen}
              aria-label={t('tableAria')}
              onClick={() => setTableSizeMenuOpen((prev) => !prev)}
              style={{
                backgroundColor: 'var(--op-bg-elevated)',
                borderColor: tableSizeMenuOpen
                  ? 'var(--op-accent-gold)'
                  : 'var(--op-border-subtle)',
                color: 'var(--op-text-primary)',
              }}
              className="flex max-w-full items-center gap-1.5 rounded-xl border px-2.5 py-1 text-xs font-bold transition hover:brightness-110"
            >
              <span
                style={{ color: 'var(--op-text-secondary)' }}
                className="truncate font-normal"
              >
                {t('tableLabel')}
              </span>
              <span className="op-tabular shrink-0">{session.nTable}</span>
              <span
                style={{ color: 'var(--op-text-secondary)' }}
                className="shrink-0 text-[10px]"
              >
                ▾
              </span>
            </button>

            {tableSizeMenuOpen && (
              <div
                role="listbox"
                style={{
                  backgroundColor: 'var(--op-bg-surface)',
                  borderColor: 'var(--op-border-subtle)',
                }}
                className="absolute left-0 z-50 mt-1.5 w-44 max-w-[calc(100vw-2rem)] rounded-xl border p-1.5"
              >
                <div
                  style={{ color: 'var(--op-text-secondary)' }}
                  className="mb-1 truncate px-1 text-[10px] font-semibold"
                >
                  {t('tableSeatsTitle')}
                </div>
                <div className="grid grid-cols-4 gap-1">
                  {TABLE_SIZE_OPTIONS.map((n) => {
                    const active = n === session.nTable;
                    return (
                      <button
                        key={n}
                        type="button"
                        role="option"
                        aria-selected={active}
                        onClick={() => {
                          onSetTableSize(n);
                          setTableSizeMenuOpen(false);
                        }}
                        style={
                          active
                            ? {
                                backgroundColor: 'var(--op-accent-gold-soft)',
                                borderColor: 'var(--op-accent-gold)',
                                color: 'var(--op-accent-gold)',
                              }
                            : {
                                backgroundColor: 'var(--op-bg-elevated)',
                                borderColor: 'var(--op-border-subtle)',
                                color: 'var(--op-text-primary)',
                              }
                        }
                        className="op-tabular flex h-7 items-center justify-center rounded-lg border text-xs font-bold transition hover:brightness-110"
                      >
                        {n}
                      </button>
                    );
                  })}
                </div>
              </div>
            )}
          </div>

          <span
            style={{
              backgroundColor: 'var(--op-bg-elevated)',
              borderColor: 'var(--op-border-subtle)',
              color: 'var(--op-stat-me)',
            }}
            className="op-tabular max-w-full truncate rounded-xl border px-2.5 py-1 text-xs font-semibold"
          >
            {t('inPlayLabel')} {engine.nActive}/{session.nTable}
          </span>

          <span
            style={{
              backgroundColor: 'var(--op-bg-elevated)',
              borderColor: 'var(--op-border-subtle)',
              color: 'var(--op-text-secondary)',
            }}
            className="max-w-full truncate rounded-xl border px-2.5 py-1 text-xs"
          >
            {t('stageLabel')}{' '}
            <strong style={{ color: 'var(--op-text-primary)' }}>
              {stageText}
            </strong>
          </span>

          <span
            style={{
              backgroundColor: 'var(--op-bg-elevated)',
              borderColor: 'var(--op-border-subtle)',
              color: 'var(--op-text-secondary)',
            }}
            className="op-tabular max-w-full truncate rounded-xl border px-2.5 py-1 text-xs"
          >
            BTN {engine.positions.btn + 1} · SB {engine.positions.sb + 1} · BB{' '}
            {engine.positions.bb + 1}
          </span>
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          <button
            type="button"
            onClick={() => {
              closePicker();
              setDesiredBoardSlots(0);
              setIsMidHandSetupActive(false);
              setBoardSlotsState(makeEmptyBoardSlots());
              onResetFullGame();
            }}
            style={{
              backgroundColor: 'var(--op-bg-elevated)',
              borderColor: 'var(--op-border-subtle)',
              color: 'var(--op-text-secondary)',
            }}
            className="max-w-full truncate rounded-xl border px-3 py-1.5 text-xs font-semibold transition hover:brightness-110"
          >
            {t('resetFullGame')}
          </button>
          <button
            type="button"
            onClick={() => {
              closePicker();
              setDesiredBoardSlots(0);
              setIsMidHandSetupActive(false);
              setBoardSlotsState(makeEmptyBoardSlots());
              onStartNewHand();
            }}
            style={{
              backgroundColor: 'var(--op-bg-elevated)',
              borderColor: 'var(--op-accent-primary)',
              color: 'var(--op-accent-primary)',
            }}
            className="max-w-full truncate rounded-xl border px-3 py-1.5 text-xs font-bold transition hover:brightness-110"
          >
            {t('startNewHand')}
          </button>
        </div>
      </div>

      {raisesCount > 0 && (
        <div
          style={{
            backgroundColor: 'var(--op-accent-gold-soft)',
            borderColor: 'var(--op-accent-gold)',
          }}
          className="flex min-w-0 flex-wrap items-center justify-between gap-2 rounded-xl border px-3 py-1.5 text-xs"
        >
          <span
            style={{ color: 'var(--op-accent-gold)' }}
            className="op-tabular font-semibold"
          >
            {t('raiseStreakPrefix')} +{raisesCount}
            {raiseMultiple ? ` (${raiseMultiple})` : ''}
          </span>
          <span
            style={{ color: 'var(--op-text-secondary)' }}
            className="break-words text-[11px]"
          >
            {t('raiseStreakHint')}
          </span>
        </div>
      )}

      <div className="grid grid-cols-1 gap-3 md:grid-cols-12 md:items-center">
        <div
          style={{
            borderColor: verdictColor,
            backgroundColor: 'var(--op-bg-elevated)',
          }}
          className="min-w-0 rounded-2xl border p-3 md:col-span-7"
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span
              style={{ color: 'var(--op-text-secondary)' }}
              className="truncate text-[11px] font-bold uppercase tracking-wider"
            >
              {t('recommendationLabel')}
            </span>
            {raiseMultiple && (
              <span
                style={{
                  backgroundColor: 'var(--op-bg-surface)',
                  borderColor: 'var(--op-accent-gold)',
                  color: 'var(--op-accent-gold)',
                }}
                className="op-tabular rounded-md border px-2 py-0.5 text-[11px] font-extrabold"
              >
                {raiseMultiple}
              </span>
            )}
          </div>
          <div
            style={{ color: verdictColor }}
            className="mt-1 flex flex-wrap items-baseline gap-1.5 text-xl font-extrabold tracking-tight"
          >
            <span className="break-words">
              {translateVerdictAction(locale, engine.verdict.action)}
            </span>
            {showAllInSlash && (
              <>
                <span style={{ color: 'var(--op-text-secondary)' }}>/</span>
                <span
                  style={{ color: 'var(--op-accent-gold)' }}
                  className="font-black"
                >
                  ALL-IN
                </span>
              </>
            )}
          </div>
          <p className="mt-1 break-words text-xs leading-relaxed">
            {verdictReasonText}
          </p>
        </div>

        <div className="grid min-w-0 grid-cols-3 gap-2 md:col-span-5">
          <div
            style={{
              backgroundColor: 'var(--op-bg-elevated)',
              borderColor: 'var(--op-border-subtle)',
            }}
            className="min-w-0 rounded-xl border px-1.5 py-2.5 text-center"
          >
            <div
              style={{ color: 'var(--op-text-secondary)' }}
              className="truncate text-[10px] sm:text-[11px]"
            >
              {t('winLabel')}
            </div>
            <div
              style={{ color: 'var(--op-stat-me)' }}
              className="op-tabular mt-0.5 text-sm font-extrabold sm:text-base"
            >
              {(engine.probabilities.pWinAdj * 100).toFixed(1)}%
            </div>
          </div>
          <div
            style={{
              backgroundColor: 'var(--op-bg-elevated)',
              borderColor: 'var(--op-border-subtle)',
            }}
            className="min-w-0 rounded-xl border px-1.5 py-2.5 text-center"
          >
            <div
              style={{ color: 'var(--op-text-secondary)' }}
              className="truncate text-[10px] sm:text-[11px]"
            >
              {t('tieLabel')}
            </div>
            <div
              style={{ color: 'var(--op-accent-call)' }}
              className="op-tabular mt-0.5 text-sm font-bold sm:text-base"
            >
              {(engine.probabilities.pTie * 100).toFixed(1)}%
            </div>
          </div>
          <div
            style={{
              backgroundColor: 'var(--op-bg-elevated)',
              borderColor: 'var(--op-border-subtle)',
            }}
            className="min-w-0 rounded-xl border px-1.5 py-2.5 text-center"
          >
            <div
              style={{ color: 'var(--op-text-secondary)' }}
              className="truncate text-[10px] sm:text-[11px]"
            >
              {t('loseLabel')}
            </div>
            <div
              style={{ color: 'var(--op-accent-fold)' }}
              className="op-tabular mt-0.5 text-sm font-bold sm:text-base"
            >
              {(engine.probabilities.pLoseAdj * 100).toFixed(1)}%
            </div>
          </div>
        </div>
      </div>

      <div
        ref={cardPickerSectionRef}
        style={{
          backgroundColor: 'var(--op-bg-elevated)',
          borderColor: 'var(--op-border-subtle)',
        }}
        className="min-w-0 space-y-2.5 rounded-xl border p-3"
      >
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-2">
            <span
              style={{ color: 'var(--op-text-secondary)' }}
              className="truncate text-xs font-semibold"
            >
              {t('myCardsLabel')}
            </span>
            {([0, 1] as const).map((slot) => {
              const card = hand.myCards[slot];
              const isActiveSlot = picker?.target === 'my' && picker.slot === slot;
              const suitColor = card
                ? SUIT_VISUALS[card[1] as Suit]?.color
                : undefined;
              return (
                <button
                  key={slot}
                  type="button"
                  onClick={() => openMyCardSlot(slot)}
                  style={{
                    backgroundColor: 'var(--op-bg-surface)',
                    borderColor: isActiveSlot
                      ? 'var(--op-accent-gold)'
                      : card
                        ? 'var(--op-accent-gold)'
                        : 'var(--op-border-subtle)',
                    boxShadow: isActiveSlot
                      ? '0 0 0 2px var(--op-accent-gold)'
                      : undefined,
                    color: card && suitColor ? suitColor : 'var(--op-text-primary)',
                  }}
                  className={`op-tabular flex h-10 min-w-[46px] items-center justify-center rounded-xl border px-2.5 text-sm font-extrabold transition ${
                    !card ? 'border-dashed' : ''
                  }`}
                >
                  {formatCardText(card)}
                </button>
              );
            })}
            {(hand.myCards[0] || hand.myCards[1]) && (
              <button
                type="button"
                onClick={() => {
                  onSelectMyCard(0, null);
                  onSelectMyCard(1, null);
                  closePicker();
                }}
                style={{
                  backgroundColor: 'var(--op-bg-surface)',
                  borderColor: 'var(--op-border-subtle)',
                  color: 'var(--op-text-secondary)',
                }}
                className="max-w-full truncate rounded-lg border px-2.5 py-1 text-[11px]"
              >
                {t('clearBtn')}
              </button>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-1">
            <span
              style={{ color: 'var(--op-text-secondary)' }}
              className="mr-1 truncate text-xs"
            >
              {t('boardLabel')}
            </span>
            {([0, 3, 4, 5] as const).map((cnt) => {
              const activePreset =
                cnt === 0 ? activeStageCount === 0 : activeStageCount === cnt;
              return (
                <button
                  key={cnt}
                  type="button"
                  onClick={() => applyBoardPreset(cnt)}
                  style={
                    activePreset
                      ? {
                          backgroundColor: 'var(--op-bg-surface)',
                          borderColor: 'var(--op-accent-primary)',
                          color: 'var(--op-accent-primary)',
                        }
                      : {
                          backgroundColor: 'var(--op-bg-surface)',
                          borderColor: 'var(--op-border-subtle)',
                          color: 'var(--op-text-secondary)',
                        }
                  }
                  className="max-w-full truncate rounded-lg border px-2.5 py-1 text-[11px] font-semibold transition"
                >
                  {cnt === 0
                    ? t('boardPreflop')
                    : cnt === 3
                      ? t('boardFlop')
                      : cnt === 4
                        ? t('boardTurn')
                        : t('boardRiver')}
                </button>
              );
            })}
            <button
              type="button"
              onClick={handleMidHandStart}
              style={{
                backgroundColor:
                  isMidHandSetupActive || hand.entryMode === 'MidHandEntry'
                    ? 'var(--op-accent-gold-soft)'
                    : 'var(--op-bg-surface)',
                borderColor: 'var(--op-accent-gold)',
                color: 'var(--op-accent-gold)',
              }}
              className="max-w-full truncate rounded-lg border px-2.5 py-1 text-[11px] font-semibold transition"
            >
              {t('midHandBtn')}
            </button>
          </div>
        </div>

        {showBoardSlots && (
          <div className="flex flex-wrap items-center gap-2">
            <span
              style={{ color: 'var(--op-text-secondary)' }}
              className="truncate text-xs font-semibold"
            >
              {t('boardCardsLabel')}
            </span>
            {Array.from({ length: boardSlotsCount }, (_, idx) => {
              const card = boardSlotsState[idx] ?? null;
              const isActiveSlot =
                picker?.target === 'board' && picker.slot === idx;
              const suitColor = card
                ? SUIT_VISUALS[card[1] as Suit]?.color
                : undefined;
              return (
                <button
                  key={idx}
                  type="button"
                  onClick={() => openBoardSlot(idx)}
                  style={{
                    backgroundColor: 'var(--op-bg-surface)',
                    borderColor: isActiveSlot
                      ? 'var(--op-accent-gold)'
                      : card
                        ? 'var(--op-accent-primary)'
                        : 'var(--op-border-subtle)',
                    boxShadow: isActiveSlot
                      ? '0 0 0 2px var(--op-accent-gold)'
                      : undefined,
                    color: card && suitColor ? suitColor : 'var(--op-text-primary)',
                  }}
                  className={`op-tabular flex h-10 min-w-[46px] items-center justify-center rounded-xl border px-2.5 text-sm font-extrabold transition ${
                    !card ? 'border-dashed' : ''
                  }`}
                >
                  {formatCardText(card)}
                </button>
              );
            })}
          </div>
        )}

        {picker && (
          <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-3 backdrop-blur-md sm:static sm:inset-auto sm:z-auto sm:block sm:bg-transparent sm:p-0 sm:backdrop-blur-none">
            <div
              onClick={closePicker}
              className="fixed inset-0 sm:hidden"
              aria-hidden="true"
            />
            <div
              style={{
                backgroundColor: 'var(--op-bg-surface)',
                borderColor: 'var(--op-border-subtle)',
              }}
              className="relative z-10 w-full max-w-md space-y-2.5 rounded-2xl border p-3.5 sm:max-w-none sm:rounded-xl sm:p-3"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="min-w-0 space-y-0.5">
                  <div className="flex flex-wrap items-center gap-1.5 text-xs font-bold">
                    <span className="truncate">
                      {picker.target === 'my'
                        ? `${t('pickerMyTitlePrefix')} ${picker.slot + 1}`
                        : `${t('pickerBoardTitlePrefix')} ${picker.slot + 1}`}
                    </span>
                    <span
                      style={{
                        backgroundColor: 'var(--op-accent-gold-soft)',
                        color: 'var(--op-accent-gold)',
                      }}
                      className="max-w-full truncate rounded-md px-1.5 py-0.5 text-[10px] font-bold sm:hidden"
                    >
                      {modalContextLabel}
                    </span>
                  </div>
                  <div
                    style={{ color: 'var(--op-text-secondary)' }}
                    className="break-words text-[11px]"
                  >
                    {picker.autoChain
                      ? t('pickerAutoChainHint')
                      : t('pickerSingleHint')}
                  </div>
                </div>
                <div className="flex items-center gap-1.5">
                  <button
                    type="button"
                    onClick={clearCurrentPickerSlot}
                    style={{
                      backgroundColor: 'var(--op-bg-elevated)',
                      borderColor: 'var(--op-border-subtle)',
                      color: 'var(--op-text-secondary)',
                    }}
                    className="max-w-full truncate rounded-lg border px-2.5 py-1 text-[11px]"
                  >
                    {t('clearSlotBtn')}
                  </button>
                  <button
                    type="button"
                    onClick={closePicker}
                    style={{
                      backgroundColor: 'var(--op-bg-elevated)',
                      borderColor: 'var(--op-border-subtle)',
                      color: 'var(--op-text-secondary)',
                    }}
                    className="max-w-full truncate rounded-lg border px-2.5 py-1 text-[11px]"
                  >
                    {t('closeBtn')}
                  </button>
                </div>
              </div>

              <div className="flex flex-wrap items-center gap-1.5 sm:hidden">
                {picker.target === 'my'
                  ? ([0, 1] as const).map((slotIdx) => {
                      const card = hand.myCards[slotIdx];
                      const isCurrent = picker.slot === slotIdx;
                      return (
                        <button
                          key={slotIdx}
                          type="button"
                          onClick={() => {
                            myCardChainActiveRef.current = slotIdx === 0;
                            const nextState: ActiveCardPicker = {
                              target: 'my',
                              slot: slotIdx,
                              autoChain: slotIdx === 0,
                            };
                            setPicker(nextState);
                            syncPickerDraftToSlot(nextState);
                          }}
                          style={
                            isCurrent
                              ? {
                                  backgroundColor: 'var(--op-accent-gold-soft)',
                                  borderColor: 'var(--op-accent-gold)',
                                  color: 'var(--op-accent-gold)',
                                }
                              : {
                                  backgroundColor: 'var(--op-bg-elevated)',
                                  borderColor: 'var(--op-border-subtle)',
                                  color: 'var(--op-text-primary)',
                                }
                          }
                          className="op-tabular rounded-lg border px-2.5 py-1 text-[11px] font-bold"
                        >
                          {t('meShort')} {slotIdx + 1}: {formatCardText(card)}
                        </button>
                      );
                    })
                  : Array.from({ length: picker.targetCount }, (_, slotIdx) => {
                      const card = boardSlotsState[slotIdx] ?? null;
                      const isCurrent = picker.slot === slotIdx;
                      return (
                        <button
                          key={slotIdx}
                          type="button"
                          onClick={() => {
                            const nextState: ActiveCardPicker = {
                              target: 'board',
                              slot: slotIdx,
                              targetCount: picker.targetCount,
                              autoChain: slotIdx < picker.targetCount - 1,
                              midHand: picker.midHand,
                            };
                            setPicker(nextState);
                            syncPickerDraftToSlot(nextState);
                          }}
                          style={
                            isCurrent
                              ? {
                                  backgroundColor: 'var(--op-accent-gold-soft)',
                                  borderColor: 'var(--op-accent-gold)',
                                  color: 'var(--op-accent-gold)',
                                }
                              : {
                                  backgroundColor: 'var(--op-bg-elevated)',
                                  borderColor: 'var(--op-border-subtle)',
                                  color: 'var(--op-text-primary)',
                                }
                          }
                          className="op-tabular rounded-lg border px-2 py-1 text-[11px] font-bold"
                        >
                          {slotIdx + 1}: {formatCardText(card)}
                        </button>
                      );
                    })}
              </div>

              <div className="grid grid-cols-1 gap-3 sm:grid-cols-12 sm:items-center">
                <div className="sm:col-span-5">
                  <div
                    style={{ color: 'var(--op-text-secondary)' }}
                    className="mb-1 truncate text-[11px]"
                  >
                    {t('stepRankLabel')}
                  </div>
                  <div
                    ref={rankWheelRef}
                    style={{
                      backgroundColor: 'var(--op-bg-base)',
                      borderColor: 'var(--op-border-subtle)',
                    }}
                    className="hq-scroll max-h-[124px] snap-y snap-mandatory overflow-y-auto rounded-xl border p-1 sm:max-h-[108px]"
                  >
                    {ORDERED_RANKS.map((rank) => {
                      const selected = pendingRank === rank;
                      return (
                        <button
                          key={rank}
                          type="button"
                          onClick={() => setPendingRank(rank)}
                          style={
                            selected
                              ? {
                                  backgroundColor: 'var(--op-accent-gold-soft)',
                                  color: 'var(--op-accent-gold)',
                                }
                              : undefined
                          }
                          className="flex h-8 w-full snap-center items-center justify-center rounded-lg text-xs font-bold transition"
                        >
                          {rank}
                        </button>
                      );
                    })}
                  </div>
                </div>

                <div className="space-y-2 sm:col-span-7">
                  <div
                    style={{ color: 'var(--op-text-secondary)' }}
                    className="truncate text-[11px]"
                  >
                    {t('stepSuitLabel')}
                  </div>
                  <div className="grid grid-cols-2 gap-1.5">
                    {SUITS.map((suit) => {
                      const meta = SUIT_VISUALS[suit];
                      const candidate = `${pendingRank}${suit}` as Card;
                      const currentEdited = getCurrentlyEditedCard();
                      const isTaken =
                        usedCards.has(candidate) && candidate !== currentEdited;
                      const isSelected = pendingSuit === suit;
                      return (
                        <button
                          key={suit}
                          type="button"
                          disabled={isTaken}
                          onClick={() => commitSuitAndAdvance(suit)}
                          style={{
                            color: meta.color,
                            backgroundColor: 'var(--op-bg-elevated)',
                            borderColor: isSelected
                              ? 'var(--op-accent-gold)'
                              : 'var(--op-border-subtle)',
                          }}
                          className={`flex h-9 min-w-0 items-center justify-between gap-1 rounded-xl border px-2.5 text-xs font-bold transition ${
                            isTaken ? 'cursor-not-allowed opacity-30' : ''
                          }`}
                        >
                          <span className="shrink-0">
                            {pendingRank}
                            {meta.symbol}
                          </span>
                          <span
                            style={{ color: 'var(--op-text-secondary)' }}
                            className="truncate text-[11px] font-medium"
                          >
                            {t(meta.labelKey)}
                          </span>
                        </button>
                      );
                    })}
                  </div>
                </div>
              </div>
            </div>
          </div>
        )}
      </div>
    </section>
  );
}