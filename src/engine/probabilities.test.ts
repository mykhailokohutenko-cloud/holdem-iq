import { describe, expect, it } from 'vitest';
import { calculateBaseProbabilities } from './probabilities';

describe('base probabilities & combinations engine', () => {
  it('handles incomplete hand gracefully without throwing', () => {
    const res = calculateBaseProbabilities({
      myCards: ['As', null],
      boardCards: [],
      nTable: 6,
      nActive: 6,
      iterations: 200,
      seed: 101,
    });

    expect(res.hasFullHand).toBe(false);
    expect(res.pWinRaw).toBe(0);
    expect(res.pTie).toBe(0);
  });

  it('gives strong preflop equity for pocket aces and lowers it as nActive grows', () => {
    const headsUp = calculateBaseProbabilities({
      myCards: ['As', 'Ah'],
      boardCards: [],
      nTable: 6,
      nActive: 2,
      iterations: 1200,
      seed: 777,
    });

    const sixMax = calculateBaseProbabilities({
      myCards: ['As', 'Ah'],
      boardCards: [],
      nTable: 6,
      nActive: 6,
      iterations: 1200,
      seed: 777,
    });

    const nineWay = calculateBaseProbabilities({
      myCards: ['As', 'Ah'],
      boardCards: [],
      nTable: 9,
      nActive: 9,
      iterations: 1200,
      seed: 777,
    });

    expect(headsUp.hasFullHand).toBe(true);
    expect(headsUp.pWinRaw).toBeGreaterThan(0.75);
    expect(headsUp.pWinRaw).toBeGreaterThan(sixMax.pWinRaw);
    expect(sixMax.pWinRaw).toBeGreaterThan(nineWay.pWinRaw);

    const sumNine = nineWay.pWinRaw + nineWay.pTie + nineWay.pLoseRaw;
    expect(sumNine).toBeCloseTo(1, 3);
  });

  it('computes draw potential on turn and zero draw potential on river', () => {
    const turnRes = calculateBaseProbabilities({
      myCards: ['Ah', 'Kh'],
      boardCards: ['Qh', 'Jh', '2c', '9d'],
      nTable: 6,
      nActive: 4,
      iterations: 1000,
      seed: 505,
    });

    const riverRes = calculateBaseProbabilities({
      myCards: ['Ah', 'Kh'],
      boardCards: ['Qh', 'Jh', '2c', '9d', '3s'],
      nTable: 6,
      nActive: 4,
      iterations: 1000,
      seed: 505,
    });

    expect(turnRes.pDrawPlus).toBeGreaterThan(0);
    expect(riverRes.pDrawPlus).toBe(0);
  });

  it('clamps nActive to nTable and supports up to 15 players at the table', () => {
    const res = calculateBaseProbabilities({
      myCards: ['Kd', 'Qd'],
      boardCards: [],
      nTable: 15,
      nActive: 20,
      iterations: 800,
      seed: 909,
    });

    expect(res.nActive).toBe(15);
    expect(res.pWinRaw + res.pTie + res.pLoseRaw).toBeCloseTo(1, 3);
  });
});