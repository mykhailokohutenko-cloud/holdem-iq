import type { Card, HandRankClass, RankChar } from './types';

export interface BaseProbabilitiesInput {
  myCards: readonly [Card | null, Card | null];
  boardCards?: readonly Card[];
  knownDeadCards?: readonly Card[];
  nTable: number;
  nActive: number;
  iterations?: number;
  seed?: number;
}

export interface BaseProbabilitiesOutput {
  hasFullHand: boolean;
  nActive: number;
  pWinRaw: number;
  pTie: number;
  pLoseRaw: number;
  pDrawPlus: number;
  combinations: Record<HandRankClass, number>;
}

const ALL_RANKS: readonly RankChar[] = [
  '2',
  '3',
  '4',
  '5',
  '6',
  '7',
  '8',
  '9',
  'T',
  'J',
  'Q',
  'K',
  'A',
] as const;

const ALL_SUITS = ['s', 'h', 'd', 'c'] as const;

const FULL_DECK: readonly Card[] = ALL_SUITS.flatMap((suit) =>
  ALL_RANKS.map((rank) => `${rank}${suit}` as Card)
);

const HAND_CLASSES: readonly HandRankClass[] = [
  'HIGH_CARD',
  'PAIR',
  'TWO_PAIR',
  'THREE_OF_A_KIND',
  'STRAIGHT',
  'FLUSH',
  'FULL_HOUSE',
  'FOUR_OF_A_KIND',
  'STRAIGHT_FLUSH',
];

function createMulberry32(seed: number): () => number {
  let a = seed >>> 0;
  return function () {
    a |= 0;
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

function createZeroCombinations(): Record<HandRankClass, number> {
  return {
    HIGH_CARD: 0,
    PAIR: 0,
    TWO_PAIR: 0,
    THREE_OF_A_KIND: 0,
    STRAIGHT: 0,
    FLUSH: 0,
    FULL_HOUSE: 0,
    FOUR_OF_A_KIND: 0,
    STRAIGHT_FLUSH: 0,
  };
}

function buildRemainingDeck(
  myCards: readonly [Card | null, Card | null],
  boardCards: readonly Card[],
  knownDeadCards: readonly Card[]
): Card[] {
  const excluded = new Set<Card>();
  if (myCards[0]) excluded.add(myCards[0]);
  if (myCards[1]) excluded.add(myCards[1]);
  for (const c of boardCards) excluded.add(c);
  for (const c of knownDeadCards) excluded.add(c);
  return FULL_DECK.filter((c) => !excluded.has(c));
}

function drawRandomCards(
  deck: Card[],
  count: number,
  rand: () => number
): Card[] {
  const n = deck.length;
  const drawn: Card[] = [];
  for (let i = 0; i < count; i++) {
    const idx = i + Math.floor(rand() * (n - i));
    const tmp = deck[i];
    deck[i] = deck[idx];
    deck[idx] = tmp;
    drawn.push(deck[i]);
  }
  return drawn;
}

function rankVal(card: Card): number {
  return ALL_RANKS.indexOf(card[0] as RankChar);
}

function suitChar(card: Card): string {
  return card[1];
}

function findStraightHigh(ranksDescSorted: readonly number[]): number {
  const unique = Array.from(new Set(ranksDescSorted)).sort((a, b) => b - a);
  if (unique.length >= 5) {
    for (let i = 0; i <= unique.length - 5; i++) {
      const high = unique[i];
      if (
        unique[i + 1] === high - 1 &&
        unique[i + 2] === high - 2 &&
        unique[i + 3] === high - 3 &&
        unique[i + 4] === high - 4
      ) {
        return high;
      }
    }
  }
  // Wheel A-2-3-4-5 (A = 12, 5 = 3, 4 = 2, 3 = 1, 2 = 0)
  const hasA = unique.includes(12);
  const has5 = unique.includes(3);
  const has4 = unique.includes(2);
  const has3 = unique.includes(1);
  const has2 = unique.includes(0);
  if (hasA && has5 && has4 && has3 && has2) {
    return 3;
  }
  return -1;
}

function evaluateFive(cards5: readonly Card[]): {
  score: number;
  category: HandRankClass;
} {
  const rankCounts = new Map<number, number>();
  const suitCards = new Map<string, number[]>();

  for (const c of cards5) {
    const r = rankVal(c);
    const s = suitChar(c);
    rankCounts.set(r, (rankCounts.get(r) ?? 0) + 1);
    const arr = suitCards.get(s) ?? [];
    arr.push(r);
    suitCards.set(s, arr);
  }

  let flushRanks: number[] | null = null;
  for (const arr of suitCards.values()) {
    if (arr.length >= 5) {
      flushRanks = arr.slice().sort((a, b) => b - a);
      break;
    }
  }

  const allRanksSorted = cards5
    .map((c) => rankVal(c))
    .sort((a, b) => b - a);

  if (flushRanks) {
    const sfHigh = findStraightHigh(flushRanks);
    if (sfHigh >= 0) {
      return {
        score: 8_000_000 + sfHigh,
        category: 'STRAIGHT_FLUSH',
      };
    }
  }

  const groups = Array.from(rankCounts.entries()).sort((a, b) => {
    if (b[1] !== a[1]) return b[1] - a[1];
    return b[0] - a[0];
  });

  if (groups[0][1] === 4) {
    const quadRank = groups[0][0];
    const kicker = groups[1]?.[0] ?? 0;
    return {
      score: 7_000_000 + quadRank * 100 + kicker,
      category: 'FOUR_OF_A_KIND',
    };
  }

  if (groups[0][1] === 3 && groups[1]?.[1] >= 2) {
    const tripRank = groups[0][0];
    const pairRank = groups[1][0];
    return {
      score: 6_000_000 + tripRank * 100 + pairRank,
      category: 'FULL_HOUSE',
    };
  }

  if (flushRanks) {
    const fScore =
      5_000_000 +
      (flushRanks[0] ?? 0) * 50625 +
      (flushRanks[1] ?? 0) * 3375 +
      (flushRanks[2] ?? 0) * 225 +
      (flushRanks[3] ?? 0) * 15 +
      (flushRanks[4] ?? 0);
    return {
      score: fScore,
      category: 'FLUSH',
    };
  }

  const stHigh = findStraightHigh(allRanksSorted);
  if (stHigh >= 0) {
    return {
      score: 4_000_000 + stHigh,
      category: 'STRAIGHT',
    };
  }

  if (groups[0][1] === 3) {
    const tripRank = groups[0][0];
    const k1 = groups[1]?.[0] ?? 0;
    const k2 = groups[2]?.[0] ?? 0;
    return {
      score: 3_000_000 + tripRank * 400 + k1 * 20 + k2,
      category: 'THREE_OF_A_KIND',
    };
  }

  if (groups[0][1] === 2 && groups[1]?.[1] === 2) {
    const highPair = Math.max(groups[0][0], groups[1][0]);
    const lowPair = Math.min(groups[0][0], groups[1][0]);
    const kicker = groups[2]?.[0] ?? 0;
    return {
      score: 2_000_000 + highPair * 400 + lowPair * 20 + kicker,
      category: 'TWO_PAIR',
    };
  }

  if (groups[0][1] === 2) {
    const pairRank = groups[0][0];
    const kickers = groups
      .slice(1)
      .map((g) => g[0])
      .sort((a, b) => b - a);
    return {
      score:
        1_000_000 +
        pairRank * 8000 +
        (kickers[0] ?? 0) * 400 +
        (kickers[1] ?? 0) * 20 +
        (kickers[2] ?? 0),
      category: 'PAIR',
    };
  }

  return {
    score:
      allRanksSorted[0] * 50625 +
      allRanksSorted[1] * 3375 +
      allRanksSorted[2] * 225 +
      allRanksSorted[3] * 15 +
      allRanksSorted[4],
    category: 'HIGH_CARD',
  };
}

function evaluateBestUpToSeven(cards: readonly Card[]): {
  score: number;
  category: HandRankClass;
} {
  if (cards.length <= 5) {
    return evaluateFive(cards);
  }
  let best = { score: -1, category: 'HIGH_CARD' as HandRankClass };
  const n = cards.length;
  for (let i = 0; i < n; i++) {
    for (let j = i + 1; j < n; j++) {
      const sub: Card[] = [];
      for (let k = 0; k < n; k++) {
        if (k !== i && k !== j) sub.push(cards[k]);
      }
      const cand = evaluateFive(sub);
      if (cand.score > best.score) {
        best = cand;
      }
    }
  }
  return best;
}

function scoreWithBoard(
  holeCards: readonly [Card, Card],
  board: readonly Card[]
): { score: number; category: HandRankClass } {
  if (board.length >= 3) {
    return evaluateBestUpToSeven([holeCards[0], holeCards[1], ...board]);
  }
  const r0 = rankVal(holeCards[0]);
  const r1 = rankVal(holeCards[1]);
  const suited = holeCards[0][1] === holeCards[1][1] ? 1 : 0;
  const high = Math.max(r0, r1);
  const low = Math.min(r0, r1);
  const pairBonus = r0 === r1 ? 1_000_000 : 0;
  return {
    score: pairBonus + high * 400 + low * 20 + suited * 2,
    category: r0 === r1 ? 'PAIR' : 'HIGH_CARD',
  };
}

export function calculateBaseProbabilities(
  input: BaseProbabilitiesInput
): BaseProbabilitiesOutput {
  const boardCards = (input.boardCards ?? []).slice(0, 5);
  const knownDeadCards = input.knownDeadCards ?? [];
  const nTable = Math.max(2, Math.min(15, Math.trunc(input.nTable)));
  const nActive = Math.max(2, Math.min(nTable, Math.trunc(input.nActive)));
  const nOpp = Math.max(1, nActive - 1);

  const c0 = input.myCards[0];
  const c1 = input.myCards[1];
  if (!c0 || !c1 || c0 === c1) {
    return {
      hasFullHand: false,
      nActive,
      pWinRaw: 0,
      pTie: 0,
      pLoseRaw: 1,
      pDrawPlus: 0,
      combinations: createZeroCombinations(),
    };
  }

  const remaining = buildRemainingDeck([c0, c1], boardCards, knownDeadCards);
  const neededBoard = Math.max(0, 5 - boardCards.length);
  const neededOppCards = nOpp * 2;
  const totalNeeded = neededBoard + neededOppCards;

  if (remaining.length < totalNeeded) {
    return {
      hasFullHand: true,
      nActive,
      pWinRaw: 0,
      pTie: 0,
      pLoseRaw: 1,
      pDrawPlus: 0,
      combinations: createZeroCombinations(),
    };
  }

  const iterations = Math.max(
    100,
    Math.min(5000, Math.trunc(input.iterations ?? 900))
  );
  const rand = createMulberry32(input.seed ?? 42);

  const currentEval =
    boardCards.length >= 3 ? scoreWithBoard([c0, c1], boardCards) : null;

  let soloWinCount = 0;
  let tieCount = 0;
  let loseCount = 0;
  let drawPlusCount = 0;
  const comboCounts = createZeroCombinations();
  const workDeck = remaining.slice();

  for (let iter = 0; iter < iterations; iter++) {
    const drawn = drawRandomCards(workDeck, totalNeeded, rand);
    const runoutBoard =
      neededBoard > 0
        ? [...boardCards, ...drawn.slice(0, neededBoard)]
        : boardCards;
    const oppCardsSlice = drawn.slice(neededBoard);

    const myFinal = scoreWithBoard([c0, c1], runoutBoard);
    comboCounts[myFinal.category] += 1;

    if (currentEval && myFinal.score > currentEval.score) {
      drawPlusCount += 1;
    }

    let bestOppScore = -1;
    for (let o = 0; o < nOpp; o++) {
      const o0 = oppCardsSlice[o * 2];
      const o1 = oppCardsSlice[o * 2 + 1];
      const oppScore = scoreWithBoard([o0, o1], runoutBoard).score;
      if (oppScore > bestOppScore) {
        bestOppScore = oppScore;
      }
    }

    if (myFinal.score > bestOppScore) {
      soloWinCount += 1;
    } else if (myFinal.score === bestOppScore) {
      tieCount += 1;
    } else {
      loseCount += 1;
    }
  }

  const combinations = createZeroCombinations();
  for (const cls of HAND_CLASSES) {
    combinations[cls] = Number((comboCounts[cls] / iterations).toFixed(4));
  }

  return {
    hasFullHand: true,
    nActive,
    pWinRaw: Number((soloWinCount / iterations).toFixed(4)),
    pTie: Number((tieCount / iterations).toFixed(4)),
    pLoseRaw: Number((loseCount / iterations).toFixed(4)),
    pDrawPlus: Number((drawPlusCount / iterations).toFixed(4)),
    combinations,
  };
}