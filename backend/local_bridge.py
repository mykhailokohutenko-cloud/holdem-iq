"""Локальный HTTP/JSON-мост к HoldemIQService без внешних зависимостей."""

from __future__ import annotations

import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from .contracts import ActionType, AllInKind, ParticipantStatus, RelativeTurnOrder, Street
from .service import (
    ActionRecordRequest,
    CompleteHandRequest,
    HoldemIQService,
    MidHandEntryRequest,
    ServiceSnapshot,
)


def _serialize_snapshot(snap: ServiceSnapshot) -> dict[str, Any]:
    eng = snap.engine
    hand = snap.hand
    session = snap.session

    participants_map: dict[int, dict[str, Any]] = {}
    for seat_idx, p in hand.participants.items():
        participants_map[seat_idx] = {
            "seatIndex": p.seat_index,
            "playerId": p.player_id,
            "status": p.status.value if hasattr(p.status, "value") else str(p.status),
            "isAllIn": bool(p.is_all_in),
            "allInKind": p.all_in_kind.value if hasattr(p.all_in_kind, "value") else p.all_in_kind,
            "allInStreet": p.all_in_street.value if hasattr(p.all_in_street, "value") else p.all_in_street,
            "foldedOnStreet": p.folded_on_street.value if hasattr(p.folded_on_street, "value") else p.folded_on_street,
            "foldedFacingRaise": p.folded_facing_raise,
            "eliminatedOnHandId": p.eliminated_on_hand_id,
            "eliminatedOnStreet": p.eliminated_on_street.value if hasattr(p.eliminated_on_street, "value") else p.eliminated_on_street,
        }

    events_list = [
        {
            "id": ev.id,
            "street": ev.street.value if hasattr(ev.street, "value") else str(ev.street),
            "seatIndex": ev.seat_index,
            "playerId": ev.player_id,
            "action": (
                "CHECK_CALL"
                if ev.action in (ActionType.CHECK, ActionType.CALL)
                else (ev.action.value if hasattr(ev.action, "value") else str(ev.action))
            ),
            "allInKind": ev.all_in_kind.value if hasattr(ev.all_in_kind, "value") else ev.all_in_kind,
            "relOrder": ev.rel_order.value if hasattr(ev.rel_order, "value") else str(ev.rel_order),
            "facingRaise": ev.facing_raise,
            "raiseSeqOnStreet": ev.raise_seq_on_street,
        }
        for ev in hand.events
    ]

    players_map: dict[str, dict[str, Any]] = {}
    for pid, mem in session.players.items():
        players_map[pid] = {
            "playerId": mem.player_id,
            "name": mem.name,
            "nHandsDecayed": mem.n_hands_decayed,
            "nFlopDecayed": mem.n_flop_decayed,
            "nTurnDecayed": mem.n_turn_decayed,
            "nRiverDecayed": mem.n_river_decayed,
            "nRaiseDecayed": mem.n_raise_decayed,
            "nCcDecayed": mem.n_cc_decayed,
            "nFoldDecayed": mem.n_fold_decayed,
            "nFoldToRaiseDecayed": mem.n_fold_to_raise_decayed,
            "nShowdownsTotal": mem.n_showdowns_total,
            "nWinsTotal": mem.n_wins_total,
            "nRevDecayed": mem.n_rev_decayed,
            "sQDecayed": mem.s_q_decayed,
            "phi": mem.phi,
            "styleTag": mem.style_tag.value if hasattr(mem.style_tag, "value") else str(mem.style_tag),
        }

    insights_map: dict[str, dict[str, Any]] = {}
    non_elim_cnt = sum(
        1 for p in hand.participants.values() if p.status != ParticipantStatus.ELIMINATED
    )
    can_elim_global = non_elim_cnt > 2
    for pid, ins in eng.player_insights.items():
        st_val = ins.status.value if hasattr(ins.status, "value") else str(ins.status)
        mem_obj = session.players.get(pid)
        insights_map[pid] = {
            "playerId": ins.player_id,
            "seatIndex": ins.seat_index,
            "name": ins.name,
            "status": st_val,
            "isAllIn": bool(ins.is_all_in),
            "allInKind": ins.all_in_kind.value if hasattr(ins.all_in_kind, "value") else ins.all_in_kind,
            "canEliminate": st_val != "eliminated" and can_elim_global,
            "canResume": st_val == "eliminated",
            "phi": ins.phi,
            "styleTag": ins.style_tag.value if hasattr(ins.style_tag, "value") else str(ins.style_tag),
            "effectiveSamples": round(mem_obj.n_hands_decayed, 2) if mem_obj else 0.0,
            "nShowdownsTotal": mem_obj.n_showdowns_total if mem_obj else 0,
            "nWinsTotal": mem_obj.n_wins_total if mem_obj else 0,
        }

    matrix_list = [
        {
            "row": cell.row,
            "col": cell.col,
            "label": cell.label,
            "isPair": cell.is_pair,
            "isSuited": cell.is_suited,
            "isMyHand": cell.is_my_hand,
            "blocked": cell.blocked,
            "eEff": cell.e_eff,
            "zone": cell.zone.value if hasattr(cell.zone, "value") else str(cell.zone),
            "intensity": cell.intensity,
        }
        for cell in eng.matrix_13x13
    ]

    return {
        "session": {
            "sessionId": session.session_id,
            "nTable": session.n_table,
            "seats": [
                {
                    "seatIndex": s.seat_index,
                    "playerId": s.player_id,
                    "name": s.name,
                    "isMe": s.is_me,
                }
                for s in session.seats
            ],
            "players": players_map,
            "showdownHistory": [
                {
                    "handId": rec.hand_id,
                    "street": rec.end_street.value if hasattr(rec.end_street, "value") else str(rec.end_street),
                    "isShowdown": rec.is_showdown,
                    "winnerSeatIndices": list(rec.winner_seat_indices),
                    "revealedCardsBySeat": {
                        str(k): list(v) for k, v in rec.revealed_cards_by_seat.items()
                    },
                    "timestamp": rec.timestamp,
                }
                for rec in session.showdown_history
            ],
        },
        "hand": {
            "handId": hand.hand_id,
            "street": hand.street.value if hasattr(hand.street, "value") else str(hand.street),
            "entryMode": hand.entry_mode,
            "btnSeat": hand.btn_seat,
            "mySeat": hand.my_seat,
            "myCards": [hand.my_cards[0], hand.my_cards[1]],
            "boardCards": list(hand.board_cards),
            "knownDeadCards": list(hand.known_dead_cards),
            "participants": participants_map,
            "events": events_list,
        },
        "engine": {
            "nTable": eng.n_table,
            "nActive": eng.n_active,
            "nOpp": eng.n_opp,
            "nAiOpp": eng.n_ai_opp,
            "nAiOppDeliberate": eng.n_ai_opp_deliberate,
            "nAiOppForced": eng.n_ai_opp_forced,
            "aiMe": 1 if eng.ai_me else 0,
            "raisesOnStreet": eng.raises_on_street,
            "raiseMultipleLabel": eng.raise_multiple_label,
            "suggestAllInSlash": False,
            "positions": {
                "btn": eng.positions["btn"],
                "sb": eng.positions["sb"],
                "bb": eng.positions["bb"],
                "myRelPos": eng.positions["my_rel_pos"],
                "posScore": eng.positions["pos_score"],
            },
            "turnContext": {
                "beforeMe": list(eng.turn_context["before_me"]),
                "afterMe": list(eng.turn_context["after_me"]),
                "kAfter": eng.turn_context["k_after"],
                "facingRaise": eng.turn_context["facing_raise"],
                "canFreeCheck": eng.turn_context["can_free_check"],
            },
            "probabilities": {
                "pWinRaw": eng.probabilities["p_win_raw"],
                "pWinAdj": eng.probabilities["p_win_adj"],
                "pTie": eng.probabilities["p_tie"],
                "pLoseAdj": eng.probabilities["p_lose_adj"],
                "combinations": dict(eng.probabilities["combinations"]),
                "pDrawPlus": eng.probabilities["p_draw_plus"],
                "myHandStrengthPct": eng.two_numbers.s_me,
                "oppThreatPct": eng.two_numbers.t_opp,
            },
            "matrix13x13": matrix_list,
            "verdict": {
                "action": eng.verdict.action.value if hasattr(eng.verdict.action, "value") else str(eng.verdict.action),
                "reasonCode": eng.verdict.reason_code,
                "reasonText": eng.verdict.reason_text,
                "eEff": eng.verdict.e_eff,
                "thetaCall": eng.verdict.theta_call,
                "thetaRaise": eng.verdict.theta_raise,
                "raiseMultipleLabel": eng.verdict.raise_multiple_label,
                "isLockedAllIn": eng.verdict.action.value == "CHECK" and bool(eng.ai_me),
            },
            "playerInsights": insights_map,
        },
        "awaitingFirstPostResetPick": hand.awaiting_first_post_reset_pick,
        "firstActionSeatAfterReset": snap.first_action_seat_after_reset,
    }


class LocalBridgeController:
    def __init__(self, service: HoldemIQService | None = None) -> None:
        self.service = service or HoldemIQService()

    def handle_command(self, cmd: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        data = payload or {}
        if cmd == "snapshot":
            snap = self.service.get_snapshot()
        elif cmd == "set_table_size":
            snap = self.service.set_table_size(int(data.get("nTable", 6)))
        elif cmd == "set_my_seat":
            my_seat = data.get("mySeat")
            snap = self.service.set_my_seat(int(my_seat) if my_seat is not None else None)
        elif cmd == "set_btn_seat":
            snap = self.service.set_btn_seat(int(data.get("btnSeat", 0)))
        elif cmd == "set_my_card":
            slot = int(data.get("slotIndex", 0))
            card = data.get("card")
            snap = self.service.set_my_card(slot, card if isinstance(card, str) else None)
        elif cmd == "set_board_cards":
            cards = data.get("boardCards") or []
            snap = self.service.set_board_cards([str(c) for c in cards if isinstance(c, str)])
        elif cmd == "enter_mid_hand":
            board_cards = [str(c) for c in (data.get("boardCards") or []) if isinstance(c, str)]
            raw_my = data.get("myCards")
            my_cards = (
                (raw_my[0] if isinstance(raw_my, list) and len(raw_my) > 0 else None),
                (raw_my[1] if isinstance(raw_my, list) and len(raw_my) > 1 else None),
            )
            snap = self.service.enter_mid_hand(
                MidHandEntryRequest(
                    board_cards=board_cards,
                    my_cards=my_cards,
                    my_seat=data.get("mySeat"),
                    btn_seat=data.get("btnSeat"),
                    folded_seat_indices=data.get("foldedSeatIndices") or (),
                    eliminated_seat_indices=data.get("eliminatedSeatIndices") or (),
                    known_dead_cards=data.get("knownDeadCards") or (),
                )
            )
        elif cmd == "record_action":
            raw_act = str(data.get("action", "CHECK_CALL"))
            action = ActionType.CALL if raw_act == "CHECK_CALL" else ActionType(raw_act)
            raw_kind = data.get("allInKind")
            ai_kind = AllInKind(raw_kind) if raw_kind in ("deliberate", "forced") else None
            raw_street = data.get("street")
            street = Street(raw_street) if raw_street in ("Pre", "Flop", "Turn", "River", "Showdown") else None
            raw_rel = data.get("relOrder")
            rel = RelativeTurnOrder(raw_rel) if raw_rel in ("BEFORE_ME", "AFTER_ME", "UNKNOWN") else None
            snap = self.service.record_action(
                ActionRecordRequest(
                    seat_index=int(data.get("seatIndex", 0)),
                    action=action,
                    all_in_kind=ai_kind,
                    street=street,
                    rel_order=rel,
                )
            )
        elif cmd == "eliminate_player":
            snap = self.service.eliminate_player(int(data.get("seatIndex", 0)))
        elif cmd == "resume_player":
            snap = self.service.revive_player(int(data.get("seatIndex", 0)))
        elif cmd == "complete_hand":
            snap = self.service.complete_hand(
                CompleteHandRequest(
                    winner_seat_indices=data.get("winnerSeatIndices"),
                    is_showdown=data.get("isShowdown"),
                    revealed_cards_by_seat=data.get("revealedCardsBySeat"),
                    auto_start_next_hand=bool(data.get("autoStartNextHand", False)),
                )
            )
        elif cmd == "start_new_hand":
            snap = self.service.start_new_hand()
        elif cmd == "full_reset":
            snap = self.service.full_reset()
        else:
            raise ValueError(f"Unsupported command: {cmd}")
        return _serialize_snapshot(snap)


def make_handler(controller: LocalBridgeController) -> type[BaseHTTPRequestHandler]:
    class BridgeHandler(BaseHTTPRequestHandler):
        def _send_json(self, code: int, body: dict[str, Any]) -> None:
            raw = json.dumps(body, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_OPTIONS(self) -> None:
            self._send_json(200, {"ok": True})

        def do_GET(self) -> None:
            if self.path == "/health":
                self._send_json(200, {"ok": True, "service": "holdemiq-python"})
                return
            if self.path == "/snapshot":
                self._send_json(200, controller.handle_command("snapshot"))
                return
            self._send_json(404, {"error": "Not found"})

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            raw_body = self.rfile.read(length) if length > 0 else b"{}"
            try:
                parsed = json.loads(raw_body.decode("utf-8")) if raw_body else {}
                cmd = self.path.lstrip("/")
                if cmd == "command" and isinstance(parsed, dict):
                    cmd = str(parsed.get("cmd", "snapshot"))
                    payload = parsed.get("payload") if isinstance(parsed.get("payload"), dict) else parsed
                else:
                    payload = parsed if isinstance(parsed, dict) else {}
                result = controller.handle_command(cmd, payload)
                self._send_json(200, result)
            except Exception as exc:
                self._send_json(400, {"error": str(exc)})

        def log_message(self, format: str, *args: Any) -> None:
            return

    return BridgeHandler


def serve_local_bridge(host: str = "127.0.0.1", port: int = 8765) -> None:
    controller = LocalBridgeController()
    server = ThreadingHTTPServer((host, port), make_handler(controller))
    print(f"HoldemIQ local Python bridge listening on http://{host}:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="HoldemIQ local Python bridge")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    serve_local_bridge(args.host, args.port)