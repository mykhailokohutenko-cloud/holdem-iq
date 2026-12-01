import type { AllInKind, Card, PlayerAction, Street } from '../engine/types';
import type {
  CompleteHandInput,
  MidHandEntryInput,
  PokerStoreSnapshot,
  RecordPlayerActionInput,
} from './store';

export const DEFAULT_PYTHON_BRIDGE_URL = 'http://127.0.0.1:8765';

export interface PythonBridgeClient {
  isAvailable(): Promise<boolean>;
  sendCommand(
    cmd:
      | 'snapshot'
      | 'set_table_size'
      | 'set_my_seat'
      | 'set_btn_seat'
      | 'set_my_card'
      | 'set_board_cards'
      | 'enter_mid_hand'
      | 'record_action'
      | 'eliminate_player'
      | 'resume_player'
      | 'complete_hand'
      | 'start_new_hand'
      | 'full_reset',
    payload?: Record<string, unknown>
  ): Promise<PokerStoreSnapshot | null>;
}

export function createHttpPythonBridge(
  baseUrl: string = DEFAULT_PYTHON_BRIDGE_URL,
  timeoutMs: number = 450
): PythonBridgeClient {
  const cleanUrl = baseUrl.replace(/\/+$/, '');

  async function postCmd(
    cmd: string,
    payload: Record<string, unknown> = {}
  ): Promise<PokerStoreSnapshot | null> {
    if (typeof fetch !== 'function') return null;
    const controller =
      typeof AbortController !== 'undefined' ? new AbortController() : null;
    const timer =
      controller && typeof setTimeout === 'function'
        ? setTimeout(() => controller.abort(), timeoutMs)
        : null;

    try {
      const res = await fetch(`${cleanUrl}/${cmd}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
        signal: controller?.signal,
      });
      if (!res.ok) return null;
      const json = (await res.json()) as PokerStoreSnapshot;
      if (!json || !json.engine || !json.hand || !json.session) return null;
      return json;
    } catch {
      return null;
    } finally {
      if (timer) clearTimeout(timer);
    }
  }

  return {
    async isAvailable(): Promise<boolean> {
      if (typeof fetch !== 'function') return false;
      const controller =
        typeof AbortController !== 'undefined' ? new AbortController() : null;
      const timer =
        controller && typeof setTimeout === 'function'
          ? setTimeout(() => controller.abort(), timeoutMs)
          : null;
      try {
        const res = await fetch(`${cleanUrl}/health`, {
          method: 'GET',
          signal: controller?.signal,
        });
        return res.ok;
      } catch {
        return false;
      } finally {
        if (timer) clearTimeout(timer);
      }
    },
    sendCommand(cmd, payload = {}) {
      return postCmd(cmd, payload);
    },
  };
}

export function buildBridgePayloadForAction(input: RecordPlayerActionInput): {
  seatIndex: number;
  action: PlayerAction;
  allInKind: AllInKind | null;
  street?: Exclude<Street, 'Showdown'>;
  relOrder?: RecordPlayerActionInput['relOrder'];
} {
  return {
    seatIndex: input.seatIndex,
    action: input.action,
    allInKind:
      input.action === 'ALL_IN' ? (input.allInKind ?? 'deliberate') : null,
    street: input.street,
    relOrder: input.relOrder,
  };
}

export function buildBridgePayloadForMidHand(
  input: MidHandEntryInput,
  eliminatedSeatIndices: readonly number[] = []
): Record<string, unknown> {
  return {
    boardCards: [...input.boardCards],
    myCards: input.myCards ? [input.myCards[0], input.myCards[1]] : undefined,
    mySeat: input.mySeat,
    btnSeat: input.btnSeat,
    foldedSeatIndices: input.foldedSeatIndices
      ? [...input.foldedSeatIndices]
      : [],
    eliminatedSeatIndices: [...eliminatedSeatIndices],
    knownDeadCards: input.knownDeadCards ? [...input.knownDeadCards] : [],
  };
}

export function buildBridgePayloadForCompleteHand(
  input: CompleteHandInput
): Record<string, unknown> {
  const revealed: Record<string, Card[]> = {};
  if (input.revealedCardsBySeat) {
    for (const [k, v] of Object.entries(input.revealedCardsBySeat)) {
      revealed[k] = [...v];
    }
  }
  return {
    winnerSeatIndices: input.winnerSeatIndices
      ? [...input.winnerSeatIndices]
      : undefined,
    isShowdown: input.isShowdown,
    revealedCardsBySeat: revealed,
    autoStartNextHand: Boolean(input.autoStartNextHand),
  };
}