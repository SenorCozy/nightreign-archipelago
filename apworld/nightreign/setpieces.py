"""Set-piece "replaced" roles (set_piece_roles): a seed-specific me3 package built on the PLAYER's machine from their
own game files (nothing game-derived ships). Core patching by Astra (tools/build_setpiece_override.py, task 17): the
reviewed vanilla event / talk files are patched so a replaced favor is granted by an AP entitlement flag instead of the
physical pickup (Woods 69781, Mountaintop 69782, Great Hollow 69783), Noklateo's revive pickup grants nothing, and the
Crater anvil's first use is a receipt that then leads to ordinary smithing. Inputs are checked against the reviewed
hashes; anything else refuses to build (so a game patch can't silently produce a broken package)."""
import argparse
import ast
import ctypes
import hashlib
import os
from pathlib import Path
import struct
import subprocess
import tempfile


# Reviewed PC event bodies. A new revision needs its side paths checked again.
DIGEST = {
    "common_func": "af4dc84afe74cba49286d48e9ef4c66ff59da8056f68e3454bf078696724ae32",
    "common": "3c43b4dce7632b716418fd42d188e416d55465a20ed303e460e90e980db43d18",
    "m10_00_00_00": "22032441ce800893a4d68fb138a537d37751b26af657b2f210f8e679616d6667",
    "m60_42_36_50": "de97c85b6c9d1825c493ff235f20d44cfa13063e032a9b6def7b3af057115d01",
    "m60_42_38_10": "6b9cc8e546837c7caaac372056d39cec4b2093f0f0b0724ac76f02d4a3994976",
    "m60_42_39_10": "a2890ed8b1b91392b375ea11ec952ea34fc641f05eaea588878e65e40e1ae06d",
    "m60_43_39_10": "e2c8fce855ae2d4646a1740df5d4f35a7c7e8b2840ead56d0854117680064bcb",
    "m60_44_37_40": "0576a20b1f554ae741e92e245061202f3174e8f5b81c27b44e2af9133755f99b",
}
TALK = "m60_00_00_00.talkesdbnd.dcx"
TALK_HASH = "9a46820f884ecc74151995581687bef3cfc6c592d0d6f02aa257b8a193304c9b"
ESD = "t701006000"
# (terrain, effect, pickup, popup, AP entitlement)
FAVORS = {"woods": (7603, 6999200, 9192, 3, 69781),
          "mountaintop": (7601, 6999300, 9193, 4, 69782),
          "hollow": (7604, 6999610, 9195, 13, 69783)}
# Night-boss flask "replaced" (Astra task 36): event -> (zero-based instruction indices of the 2004[86] flask
# charge, semantic SHA-256 of the whole original instruction stream). Each charge becomes a zero-argument label
# (1014[00] / 1014[01]): same count, offsets and refills; 2004[87] Refill Estus right after stays.
NIGHT_FLASK = {"night1": (1303, (3, 8), "5ce896b6fa252546170709bd45cb31cc7de1ca28e15604a5402f6926101e41d0"),
               "night2": (1304, (3, 10), "e21d5b3ad6b8c6f5affb618e49d8bda9403291fc0fd2d065803f4f391b091111")}
# Private 69790 decade, excluded from Armory stock. Only the companion writes these bits, in the Hold.
REPEAT_GATES = {"crater": ("Set Piece: Crater Legendary Anvil", 69791),
                "noklateo": ("Set Piece: Noklateo Revive", 69792),
                "night1": ("Day 1 Night Boss: Flask Charge", 69793),
                "night2": ("Day 2 Night Boss: Flask Charge", 69794)}
# Noklateo Revive as an AP item (0.0.88, Astra task 34): flags in the AP-reserved 69780 decade. The client raises
# REQUEST for one outstanding receipt; event 69787 grants the Noklateo favor (6999100) once the expedition is under
# way (7500), nothing is armed, the favor isn't already there and the player is alive, then ARMED on / REQUEST off.
# Event 69788 is the spend witness: ARMED and the revive's own effect 6999101 (vanilla common 1181 grants it when
# the favor revives you) -> ARMED off, SPENT on. The client counts SPENT and clears it. Singleplayer only (as 1181).
# 0.0.89 review (task 39; SpEffectParam: 6999100 and 6999101 are both permanent, spCategory 200, so the revive's
# 6999101 REPLACES the favor and stays as a "used" marker for the rest of the expedition; 6999100 has saveCategory 7,
# so it may survive into the Hold):
# - grant also waits for 6999101 to be gone: at most one AP revive per expedition (as the vanilla pickup), and a new
#   favor never replaces the marker while the witness could still read it;
# - the witness also needs 6999100 gone (a real revive replaced it), so a lingering marker can't spend a new copy;
# - event 69789 reconciles an unused copy IN THE GAME (the client no longer clears ARMED): in an expedition, ARMED with
#   neither 6999100 nor 6999101 for 5 s (rechecked) = the favor was lost without a revive (a new expedition) -> ARMED
#   off, the client requests it again. A favor carried over from the Hold keeps ARMED, so its use is still counted.
REVIVE_REQUEST, REVIVE_ARMED, REVIVE_SPENT = 69784, 69785, 69786
REVIVE_EVENTS = (69787, 69788, 69789)
NOKLATEO_FAVOR, NOKLATEO_REVIVED = 6999100, 6999101
# Persist between map loads. The reviewed OFF -> ON transition of 7500 starts a new attempt.
REVIVE_READY, REVIVE_NEW_ATTEMPT, REVIVE_HOLD_EVENT = 69795, 69796, 69797
# AP shop placeholder cleanup (after 0.0.93; JP's live 0.0.93 report): buying an AP listing hands the player the placeholder
# goods row (60-68: Castle 60-62, Shelter 63-65, Bazaar / Wandering Merchant 66-68). The purchase itself already set
# the listing's stock flag (= the AP location flag), so the leftover item has no job: it showed "Archipelago Item",
# couldn't be used, could be dropped, picked up again and kept across a relaunch. One event per goods id removes
# each copy the player holds (vanilla common event 1180 removes goods 700 the same way), so a re-picked drop vanishes
# too. It never touches flags or Murk: the one payment, the one check and the AP item stay as they were. Goods 69 is
# not a shop placeholder and is left alone.
SHOP_PLACEHOLDER_CLEANUP = "shop_placeholder_cleanup"
SHOP_PLACEHOLDER_GOODS = tuple(range(60, 69))
SHOP_CLEANUP_EVENTS = tuple(69770 + i for i in range(len(SHOP_PLACEHOLDER_GOODS)))  # unused in reviewed common
SHOP_CLEANUP_WAIT = 1.0  # seconds after the item appears: the purchase finishes before the copy is removed
GOODS = 3  # EMEDF Item Type: Goods

# Per-seed named checks. Variant-local death flags can be remapped on duplicate tiles.
# The same common event records the NPCName after verifying the actual encounter death.
NAMED_BOSS_WITNESSES = "named_boss_witnesses_v1"
# Event, map-local defeat flag, native NPCName, global AP bit in the reserved set-piece decades.
BOSS_RECEIPTS = ((90015002, 38100810, 904355000, 69798), (90045002, 46600860, 904290310, 69799),
                 (90015002, 34100820, 903704522, 69790), (90015002, 34100810, 903700301, 69780),
                 (90015002, 32000810, 904270600, 69779))  # also the field site's native NPCName (46570800)


def named_boss_sets(slot_data):
    sets = {int(loc): list(flags) for loc, flags in (slot_data.get("location_flag_sets") or {}).items()}
    if slot_data.get("data_profile", "vanilla") == "vanilla":
        by_flag = {local: bit for _, local, _, bit in BOSS_RECEIPTS}
        for flags in sets.values():
            flags.extend(by_flag[f] for f in tuple(flags) if f in by_flag and by_flag[f] not in flags)
    return sets


def add_named_boss_witnesses(raw):
    from . import emevd as E
    model = E.parse(raw)
    require(E.serialize(model) == raw, "Unreviewed common function layout")
    for handler, _, npc, receipt in BOSS_RECEIPTS:
        event, = (event for event in model.events if event.eid == handler)
        emit, = (i for i, op in enumerate(event.instrs) if (op.bank, op.cmd) == (2003, 100))
        end = len(event.instrs) - 1
        tail = event.instrs[end]
        require((tail.bank, tail.cmd, tail.args) == (1000, 4, bytes(4)), "Unreviewed boss death exit")
        params = list(struct.iter_unpack("<qqqii", event.params))
        name, = (p for p in params if p[0] == emit and p[1] == 12 and p[3] == 4)
        require(all(p[0] < end for p in params), "Unexpected argument on the final END")
        # Preserve every original branch and parameter index. The sole fallthrough to this
        # END follows the native kill record and flag writes. SKIP 1 IF NPCName != expected.
        event.instrs[end:end] = [E.Instr(1000, 10, struct.pack("<BBxxII", 1, 1, 0, npc)),
                                 E.set_event_flag(receipt, True)]
        event.params += struct.pack("<qqqii", end, 4, *name[2:])
    result = E.serialize(model)
    require(E.serialize(E.parse(result)) == result, "Named boss receipt patch did not round-trip")
    return result


def add_revive_events(data: bytes, *, expires=False) -> bytes:
    """Append the three Noklateo Revive events to common.emevd and start them first thing in event 0."""
    from . import emevd as E
    m = E.parse(data)
    require(E.serialize(m) == data, "common.emevd did not round-trip (unexpected layout)")
    require(not {e.eid for e in m.events} & set(REVIVE_EVENTS), "revive event ids already used")
    require(m.events[0].eid == 0, "event 0 not first")
    solo = [E.Instr(1003, 5, bytes.fromhex("01040000")),  # SKIP 1 IF Singleplayer (copied from 1181)
            E.Instr(1000, 4, bytes.fromhex("00000000"))]  # END
    grant = [E.network_sync_off(), *solo,
             E.if_event_flag(E.MAIN, True, 7500),  # Day 1 started
             E.if_event_flag(E.AND_01, True, REVIVE_REQUEST),
             E.if_event_flag(E.AND_01, False, REVIVE_ARMED),
             E.if_has_speffect(E.AND_01, 20000, NOKLATEO_FAVOR, False),
             E.if_has_speffect(E.AND_01, 20000, NOKLATEO_REVIVED, False),  # not revived this expedition
             E.if_hp_above_zero(E.AND_01, 10000),
             E.if_group(E.MAIN, True, E.AND_01),
             E.set_speffect(20000, NOKLATEO_FAVOR),
             E.set_event_flag(REVIVE_ARMED, True),
             E.set_event_flag(REVIVE_REQUEST, False),
             E.end_restart()]
    witness = [E.network_sync_off(), *solo,
               E.if_event_flag(E.AND_01, True, REVIVE_ARMED),
               E.if_has_speffect(E.AND_01, 20000, NOKLATEO_REVIVED, True),
               E.if_has_speffect(E.AND_01, 20000, NOKLATEO_FAVOR, False),  # the revive replaced the favor
               E.if_group(E.MAIN, True, E.AND_01),
               E.set_event_flag(REVIVE_ARMED, False),
               E.set_event_flag(REVIVE_SPENT, True),
               E.end_restart()]
    reconcile = [E.network_sync_off(), *solo,
                 E.if_event_flag(E.MAIN, True, 7500),
                 E.if_event_flag(E.AND_01, True, REVIVE_ARMED),
                 E.if_has_speffect(E.AND_01, 20000, NOKLATEO_FAVOR, False),
                 E.if_has_speffect(E.AND_01, 20000, NOKLATEO_REVIVED, False),
                 E.if_hp_above_zero(E.AND_01, 10000),
                 E.if_group(E.MAIN, True, E.AND_01),
                 E.wait_seconds(5.0),  # a just-granted favor is never mistaken for a lost one
                 E.skip_if_has_speffect(2, 20000, NOKLATEO_FAVOR, True),
                 E.skip_if_has_speffect(1, 20000, NOKLATEO_REVIVED, True),
                 E.set_event_flag(REVIVE_ARMED, False),
                 E.end_restart()]
    if expires:
        # Both the game and companion can reload in the middle of a run. Reopening a map where Day 1
        # has already started must never allocate another AP charge. Extend only the guarded vanilla
        # first-start edge. Its original flag still goes on, without waiting on the inventory or actor.
        day, = [e for e in m.events if e.eid == 1100]
        jump, start = day.instrs[3:5]
        require(not day.params and (jump.bank, jump.cmd, jump.args) == (1003, 1, struct.pack("<BBBxI", 1, 1, 0, 7500))
                and (start.bank, start.cmd, start.args) == (2003, 69, E.set_event_flag(7500, True).args),
                "Unreviewed new-expedition edge")
        day.instrs[3:5] = [E.Instr(1003, 1, struct.pack("<BBBxI", 3, 1, 0, 7500)),
                           E.set_event_flag(REVIVE_READY, False), E.set_event_flag(REVIVE_NEW_ATTEMPT, True), start]
        # A receipt may already be queued. Require an eligible attempt, no outstanding spend, and a live
        # expedition in this same condition group. Vanilla's own event 1100 identifies it as Game Mode 2.
        wait = next(i for i, op in enumerate(grant) if (op.bank, op.cmd) == (0, 0))
        grant[wait:wait] = [E.Instr(3, 41, struct.pack("<bBxx", E.AND_01, 2)),
                            E.if_event_flag(E.AND_01, True, REVIVE_READY),
                            E.if_event_flag(E.AND_01, False, REVIVE_NEW_ATTEMPT),
                            E.if_event_flag(E.AND_01, False, REVIVE_SPENT),
                            E.if_event_flag(E.AND_01, False, 7512),
                            E.if_event_flag(E.AND_01, False, 7516)]
        first_write = next(i for i, op in enumerate(grant) if (op.bank, op.cmd) == (2004, 8))
        grant[first_write:] = [E.set_event_flag(REVIVE_READY, False), E.set_event_flag(REVIVE_ARMED, True),
                               E.set_event_flag(REVIVE_REQUEST, False), E.set_speffect(20000, NOKLATEO_FAVOR),
                               E.end_restart()]
        # Publish the spend before releasing ownership. The companion acknowledges it only after ARMED
        # is off, so an intermediate read cannot queue another copy while this spend is being recorded.
        witness[-3:] = [E.set_event_flag(REVIVE_REQUEST, False), E.set_event_flag(REVIVE_SPENT, True),
                        E.set_event_flag(REVIVE_ARMED, False), E.end_restart()]
        # On a genuine new Day 1, resolve any older ARMED charge even if the Hold was missed. Persisted
        # NEW_ATTEMPT survives an unload before the player is ready. Only an AP-owned favor is cleared.
        reconcile = [E.network_sync_off(), *solo,
                     E.if_event_flag(E.AND_01, True, 7500),
                     E.if_event_flag(E.AND_01, True, REVIVE_NEW_ATTEMPT),
                     E.Instr(3, 41, struct.pack("<bBxx", E.AND_01, 2)),
                     E.if_hp_above_zero(E.AND_01, 10000), E.if_group(E.MAIN, True, E.AND_01),
                     *_expire_owned_revive(), E.set_event_flag(REVIVE_READY, True),
                     E.set_event_flag(REVIVE_NEW_ATTEMPT, False), E.end_restart()]
    bodies = (grant, witness, reconcile)
    for eid, body in zip(REVIVE_EVENTS, bodies):
        m.events.append(E.Event(eid, 1, body))
    m.events[0].instrs[0:0] = [E.initialize_event(0, eid) for eid in REVIVE_EVENTS]
    out = E.serialize(m)
    back = E.parse(out)  # read back what we wrote
    got = {e.eid: [(i.bank, i.cmd, i.args) for i in e.instrs] for e in back.events}
    require(all(got.get(eid) == [(i.bank, i.cmd, i.args) for i in body] for eid, body in zip(REVIVE_EVENTS, bodies))
            and len(back.events) == len(m.events), "revive events did not read back")
    return out


def shop_cleanup_bodies():
    """One body per placeholder goods id: wait until the player holds it, let the purchase finish, remove one copy,
    restart (a stack goes one copy per pass). No multiplayer guard: each game removes its own player's copies."""
    from . import emevd as E
    return [[E.network_sync_off(),
             E.if_player_has_item(E.MAIN, GOODS, goods, True),
             E.wait_seconds(SHOP_CLEANUP_WAIT),
             E.remove_item_from_player(GOODS, goods, 1),
             E.end_restart()] for goods in SHOP_PLACEHOLDER_GOODS]


def add_shop_cleanup(data: bytes) -> bytes:
    """Append the placeholder cleanup events to common.emevd and start them first thing in event 0."""
    from . import emevd as E
    m = E.parse(data)
    require(E.serialize(m) == data, "common.emevd did not round-trip (unexpected layout)")
    require(m.events[0].eid == 0 and not m.events[0].params, "event 0 not first")
    require(not {e.eid for e in m.events} & set(SHOP_CLEANUP_EVENTS), "shop cleanup event ids already used")
    bodies = shop_cleanup_bodies()
    for eid, body in zip(SHOP_CLEANUP_EVENTS, bodies):
        m.events.append(E.Event(eid, 1, body))
    m.events[0].instrs[0:0] = [E.initialize_event(0, eid) for eid in SHOP_CLEANUP_EVENTS]
    out = E.serialize(m)
    back = E.parse(out)
    got = {e.eid: [(i.bank, i.cmd, i.args) for i in e.instrs] for e in back.events}
    require(all(got.get(eid) == [(i.bank, i.cmd, i.args) for i in body] for eid, body in zip(SHOP_CLEANUP_EVENTS, bodies))
            and len(back.events) == len(m.events) and E.serialize(back) == out, "shop cleanup events did not read back")
    return out


def _expire_owned_revive():
    from . import emevd as E
    return [E.Instr(1003, 1, struct.pack("<BBBxI", 4, 0, 0, REVIVE_ARMED)),
            E.Instr(2004, 21, struct.pack("<Ii", 20000, NOKLATEO_FAVOR)),
            E.set_event_flag(REVIVE_REQUEST, False),
            E.set_event_flag(REVIVE_SPENT, True), E.set_event_flag(REVIVE_ARMED, False)]


def _add_hold_expiry(data):
    from . import emevd as E
    model = E.parse(data)
    require(E.serialize(model) == data and model.events[0].eid == 0 and not model.events[0].params
            and all(e.eid != REVIVE_HOLD_EVENT for e in model.events), "Unreviewed Hold initializer")
    # The Hold map owns this one-shot. Wait for the local actor, clear only an AP-owned favor, leave the
    # spend bit for durable acknowledgement, and preserve pending requests for a future expedition.
    body = [E.network_sync_off(), E.Instr(1003, 5, bytes.fromhex("01040000")),
            E.Instr(1000, 4, bytes(4)), E.if_hp_above_zero(E.MAIN, 10000),
            E.set_event_flag(REVIVE_READY, False), E.set_event_flag(REVIVE_NEW_ATTEMPT, False),
            *_expire_owned_revive(), E.Instr(1000, 4, bytes(4))]
    model.events[0].instrs.insert(0, E.initialize_event(0, REVIVE_HOLD_EVENT))
    model.events.append(E.Event(REVIVE_HOLD_EVENT, 0, body))
    out = E.serialize(model)
    require(E.serialize(E.parse(out)) == out, "Hold revive expiry did not round-trip")
    return out


# Benefit and route conditions only. Acquisition, guardian death, objective
# completion and trophy handlers keep their original operands.
READS = {
    "m60_42_38_10": {1028102805: 1, 1028102810: 1, 1028102840: 1},
    "m60_42_39_10": {1029102810: 1, 1029102820: 1, 1029102850: 1},
    "m60_43_39_10": {1039102800: 2, 1039102820: 1, 1039102910: 1,
                     1039102920: 1, 1039102950: 1, 1039103000: 1,
                     1039103010: 1, 1039103020: 1},
    "m60_44_37_40": {1047402505: 1, 1047402506: 1},
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def _gate_native_rewards(name, data, selected):
    from . import emevd as E
    model = E.parse(data)
    require(E.serialize(model) == data, f"{name}: could not round-trip repeat reward file")
    for site in REPEAT_GATES:
        if "repeat_" + site not in selected or site == "crater":
            continue
        if site in NIGHT_FLASK and name == "common":
            event_id, sites, _hash = NIGHT_FLASK[site]
        elif site == "noklateo" and name == "m60_42_36_50":
            event_id, sites = 1026502215, (5, 11)
        else:
            continue
        event, = [e for e in model.events if e.eid == event_id]
        require(not event.params, f"{name}: unexpected reward event parameters")
        if site in NIGHT_FLASK:
            # The already-defeated branch skips to the MAIN wait. Its range now includes one new guard.
            branch = event.instrs[2]
            require((branch.bank, branch.cmd) == (1003, 1) and branch.args[0] == (3 if site == "night1" else 4),
                    f"{name}: unexpected flask branch")
            event.instrs[2] = E.Instr(1003, 1, bytes([branch.args[0] + 1]) + branch.args[1:], branch.layer)
        for index in reversed(sites):
            # Native 1003[01]: skip the following operation when the Hold gate is OFF.
            event.instrs.insert(index, E.Instr(1003, 1, struct.pack("<BBBxI", 1, 0, 0, REPEAT_GATES[site][1])))
    if name == "m60_42_36_50" and "revive_expiry_v1" in selected:
        event, = [e for e in model.events if e.eid == 1026502215]
        action = event.instrs[4]
        require(not event.params and (action.bank, action.cmd, action.args[0]) == (3, 24, E.MAIN),
                "Unreviewed Noklateo interaction")
        # The two sources share one native effect. Delay the physical pickup while an AP charge is
        # active. An unclaimed replaced AP check still works, since that first visit grants no favor.
        guards = [E.if_event_flag(E.OR_01, False, REPEAT_GATES["noklateo"][1])] if "repeat_noklateo" in selected else []
        event.instrs[4:5] = [*guards, E.if_event_flag(E.OR_01, False, REVIVE_ARMED),
                             E.Instr(3, 24, bytes([E.AND_01]) + action.args[1:], action.layer),
                             E.if_group(E.AND_01, True, E.OR_01), E.if_group(E.MAIN, True, E.AND_01)]
    out = E.serialize(model)
    require(E.serialize(E.parse(out)) == out, f"{name}: repeat reward guards did not round-trip")
    return out


def patch_event(name, original, selected):
    result = _patch_event_core(name, original, selected)
    if name == "common" and SHOP_PLACEHOLDER_CLEANUP in selected:
        result = add_shop_cleanup(result)
    return result


def _patch_event_core(name, original, selected):
    require(hashlib.sha256(original).hexdigest() == DIGEST[name], f"Unreviewed event file: {name}")
    if name == "common_func" and NAMED_BOSS_WITNESSES in selected:
        return add_named_boss_witnesses(original)
    if name == "m10_00_00_00" and "revive_expiry_v1" in selected:
        return _add_hold_expiry(original)
    if name == "m60_42_36_50" and "noklateo" not in selected and "revive_expiry_v1" in selected:
        return _gate_native_rewards(name, original, selected)
    out = bytearray(original)
    count, events = struct.unpack_from("<QQ", out, 0x10)
    instructions, = struct.unpack_from("<Q", out, 0x28)
    arguments, = struct.unpack_from("<Q", out, 0x78)
    edits = {}
    if name == "common":
        for role in selected.intersection(FAVORS):
            terrain, effect, pickup, popup, grant = FAVORS[role]
            args = struct.pack("<9I", 0, 90015003, effect, terrain, 0, pickup, 0, popup, 1075838976)
            edits[0, 2000, 6, args] = (20, grant)
    elif name in READS:
        pickup, _, grant = FAVORS["hollow" if name.endswith("_40") else "mountaintop"][2:]
    nights = {NIGHT_FLASK[r][0]: NIGHT_FLASK[r] for r in selected.intersection(NIGHT_FLASK)} if name == "common" else {}
    changed = 0
    for i in range(count):
        eid, n, start = struct.unpack_from("<QQQ", original, events + 48*i)
        hits = 0
        if eid in nights:
            _e, sites, digest = nights.pop(eid)
            h = hashlib.sha256()
            ops = []
            for j in range(n):
                bank, cmd, size, offset = struct.unpack_from("<IIqq", original, instructions + start + 32*j)
                ptr = arguments + offset
                h.update(struct.pack("<IIQ", bank, cmd, size) + (original[ptr:ptr+size] if size else b""))
                ops.append((bank, cmd, size))
            require(h.hexdigest() == digest, f"common event {eid}: unreviewed night flask event (game updated?)")
            repeat = "repeat_night1" if eid == 1303 else "repeat_night2"
            for label, j in enumerate(sites):
                require(ops[j] == (2004, 86, 0) and ops[j + 1][:2] == (2004, 87),
                        f"common event {eid}: flask charge not at instruction {j}")
                if repeat not in selected:
                    struct.pack_into("<II", out, instructions + start + 32*j, 1014, label)
            changed += len(sites)
            continue
        for j in range(n):
            ip = instructions + start + 32*j
            bank, cmd, size, offset = struct.unpack_from("<IIqq", original, ip)
            ptr = arguments + offset
            args = original[ptr:ptr+size]
            key = (eid, bank, cmd, args)
            if key in edits:
                off, value = edits.pop(key)
                struct.pack_into("<I", out, ptr+off, value)
            elif (eid in READS.get(name, {}) and (bank, cmd) == (3, 0)
                  and size == 8 and struct.unpack_from("<I", args, 4)[0] == pickup):
                struct.pack_into("<I", out, ptr+4, grant)
            elif name == "m60_42_36_50" and eid == 1026502215 and (
                    (bank, cmd, args) == (2004, 8, struct.pack("<II", 20000, 6999100))
                    or (bank, cmd, args) == (2003, 108, struct.pack("<I", 2))):
                # SKIP Unconditionally(0): same instruction count and branch indices.
                if "repeat_noklateo" not in selected:
                    struct.pack_into("<IIq", out, ip, 1000, 3, 4)
                    struct.pack_into("<I", out, ptr, 0)
            else:
                continue
            hits += 1
        if eid in READS.get(name, {}):
            require(hits == READS[name][eid], f"{name} event {eid}: predicate mismatch")
        changed += hits
    require(not nights, f"night flask events not found: {sorted(nights)}")
    expected = (len(selected.intersection(FAVORS)) + 2 * len(selected.intersection(NIGHT_FLASK)) if name == "common" else
                sum(READS[name].values()) if name in READS else 2)
    require(not edits and changed == expected, f"{name}: expected {expected} edits, got {changed}")
    result = bytes(out)
    if selected.intersection({"repeat_night1", "repeat_night2", "repeat_noklateo"}):
        result = _gate_native_rewards(name, result, selected)
    if name == "common" and "revive_item" in selected:
        return add_revive_events(result, expires="revive_expiry_v1" in selected)
    return result


def compress_event(library, envelope, original, edited):
    p, s, i = ctypes.c_void_p, ctypes.c_ssize_t, ctypes.c_int
    encode, decode = library.OodleLZ_Compress, library.OodleLZ_Decompress
    encode.argtypes = [i,p,s,p,i,p,p,p,p,s]
    decode.argtypes = [p,s,p,s,i,i,i,p,s,p,p,p,s,i]
    encode.restype = decode.restype = s
    require(envelope[:4] == b"DCX\0" and envelope[40:44] == b"KRAK", "Expected DCX_KRAK")
    off = envelope.index(b"DCA\0") + 8
    length, packed = struct.unpack_from(">II", envelope, 28)
    require(length == len(original) and packed <= len(envelope)-off, "Bad DCX size")
    def verify(payload, expected):
        n = len(expected)
        result = ctypes.create_string_buffer(n)
        require(decode(payload, len(payload), result, n, 1,0,0,None,0,None,None,None,0,3) == n
                and result.raw == expected, "DCX verification failed")
    verify(envelope[off:off+packed], original)
    new_len = len(edited)  # the Noklateo Revive events make common.emevd longer
    buf = ctypes.create_string_buffer(new_len + 65536)
    size = encode(8, edited, new_len, buf, 6, None,None,None,None,0)
    require(0 < size <= len(buf), "Kraken compression failed")
    compressed = buf.raw[:size]
    verify(compressed, edited)
    head = bytearray(envelope[:off])
    struct.pack_into(">I", head, 28, new_len)
    struct.pack_into(">I", head, 32, size)
    return head + compressed


def build_anvil(source, executable, work, package, *, repeat=False):
    require(hashlib.sha256(source.read_bytes()).hexdigest() == TALK_HASH, "Unreviewed anvil talk binder")
    def run(*args):
        subprocess.run([executable, "-nr", "-noannotate", "-basedir", work, *args],
                       cwd=executable.parent, check=True, stdout=subprocess.PIPE,
                       env={"DOTNET_ROLL_FORWARD": "Major", **os.environ})
    def extract(bnd, folder):
        folder.mkdir()
        run("-i", bnd, "-f", ESD, "-writepy", folder / "%e.py")
        return folder / (ESD + ".py")
    script = extract(source, work/"source")
    text = script.read_text(encoding="utf-8-sig")
    node, = [f for f in ast.parse(text).body if f.name == ESD+"_x3"]
    require("t701006000_x4()" in ast.get_source_segment(text, node), "Missing legendary anvil branch")
    replacement = '''def t701006000_x3(flag1=9194):
    if not GetEventFlag(flag1):
        assert t701006000_x0(actionbutton1=6251, flag2=6001, flag3=6000, flag4=6000, flag5=6000, flag6=6000, flag7=6000)
        SetEventFlag(flag1, FlagState.On)
    t701006000_x5()
    Quit()
'''
    lines = text.splitlines(keepends=True)
    if repeat:
        # Leave the native legendary/cancel/distance loop intact. Only an uncleared AP visit consumes the
        # shrine before that loop. The native once-per-expedition flag also handles immediate reopening.
        first_use, = [s for s in node.body if isinstance(s, ast.If)]
        require(ast.unparse(first_use.test) == "not GetEventFlag(flag1)", "Unreviewed anvil first-use branch")
        lines.insert(first_use.lineno-1, f"""    if not GetEventFlag({REPEAT_GATES["crater"][1]}) and not GetEventFlag(flag1):
        assert t701006000_x0(actionbutton1=6251, flag2=6001, flag3=6000, flag4=6000, flag5=6000, flag6=6000, flag7=6000)
        SetEventFlag(flag1, FlagState.On)
""")
    else:
        lines[node.lineno-1:node.end_lineno] = [replacement]
    script.write_text("".join(lines), encoding="utf-8")
    target = package/"script/talk"
    target.mkdir(parents=True)
    run("-i", source, "-i", script, "-writebnd", target)
    checked = extract(target/TALK, work/"roundtrip").read_text(encoding="utf-8-sig")
    branch, = [n for n in ast.parse(checked).body if n.name == ESD+"_x3"]
    body = ast.get_source_segment(checked, branch)
    require("6251" in body and "SetEventFlag" in body and "_x5(" in body and ("_x4(" in body) == repeat,
            "Compiled anvil did not round-trip")
    if repeat:
        require(str(REPEAT_GATES["crater"][1]) in body and "DidYouDoSomethingInTheMenu(8)" in body
                and "GetDistanceToPlayer()" in body, "Compiled anvil lost the restore gate or native menu controls")


EVENT_FILES = {"woods": ["common"], "mountaintop": ["common", "m60_42_38_10", "m60_42_39_10", "m60_43_39_10"],
               NAMED_BOSS_WITNESSES: ["common_func"],
               "hollow": ["common", "m60_44_37_40"], "noklateo": ["m60_42_36_50"],
               "night1": ["common"], "night2": ["common"], "revive_item": ["common"],
               "revive_expiry_v1": ["common", "m10_00_00_00", "m60_42_36_50"],
               SHOP_PLACEHOLDER_CLEANUP: ["common"]}


def _decompress(library, envelope: bytes) -> bytes:
    """DCX_KRAK -> raw bytes (the extractor gives us the packed files only)."""
    p, s = ctypes.c_void_p, ctypes.c_ssize_t
    decode = library.OodleLZ_Decompress
    decode.argtypes = [p, s, p, s, ctypes.c_int, ctypes.c_int, ctypes.c_int, p, s, p, p, p, s, ctypes.c_int]
    decode.restype = s
    require(envelope[:4] == b"DCX\0" and envelope[40:44] == b"KRAK", "Expected DCX_KRAK")
    off = envelope.index(b"DCA\0") + 8
    length, packed = struct.unpack_from(">II", envelope, 28)
    out = ctypes.create_string_buffer(length)
    require(decode(envelope[off:off + packed], packed, out, length, 1, 0, 0, None, 0, None, None, None, 0, 3) == length,
            "DCX decompression failed")
    return out.raw


def build_for_seed(selected, out_pkg: Path, work: Path, log, game: Path, esdtool=None, extract=None) -> bool:
    """Build the package for the replaced sites (subset of woods / mountaintop / hollow / noklateo / crater) into
    out_pkg (replaced only when the whole build succeeded). extract(game, out_dir, paths) reads files from the game's
    archives (localmods.extract); game is the Nightreign Game folder (read-only: its Oodle DLL is loaded from there)."""
    import shutil
    selected = set(selected)
    work, out_pkg = Path(work).resolve(), Path(out_pkg).resolve()  # esdtool runs from its own folder
    names = sorted({n for r in selected for n in EVENT_FILES.get(r, ())})
    paths = [f"/event/{n}.emevd.dcx" for n in names]
    if selected.intersection(FAVORS) and "common_func" not in names:
        paths.append("/event/common_func.emevd.dcx")
    if "crater" in selected:
        if esdtool is None:
            log("Set pieces: the replaced Crater anvil needs esdtool (see /buildmods).")
            return False
        paths += ["/script/talk/" + TALK, "/msg/engus/item_dlc01.msgbnd.dcx", "/msg/engus/menu_dlc01.msgbnd.dcx",
                  "/msg/engus/ngword.msgbnd.dcx"]
    oodle = game / "oo2core_9_win64.dll"
    if names and not oodle.is_file():
        log(f"Set pieces: {oodle} not found (it ships with the game).")
        return False
    base = work / "base"
    if base.exists():
        shutil.rmtree(base)
    log("Set pieces: reading the event scripts from your game ...")
    extract(game, base, paths, log)
    stage = work / "out"
    if stage.exists():
        shutil.rmtree(stage)
    package = stage / "package"
    package.mkdir(parents=True)
    try:
        if names:
            library = ctypes.CDLL(str(oodle))
            if selected.intersection(FAVORS):
                cf = _decompress(library, (base / "event/common_func.emevd.dcx").read_bytes())
                require(hashlib.sha256(cf).hexdigest() ==
                        "af4dc84afe74cba49286d48e9ef4c66ff59da8056f68e3454bf078696724ae32",
                        "Unreviewed common_func event definitions (game updated?)")
            (package / "event").mkdir()
            for name in names:
                envelope = (base / "event" / (name + ".emevd.dcx")).read_bytes()
                original = _decompress(library, envelope)
                result = compress_event(library, envelope, original, patch_event(name, original, selected))
                (package / "event" / (name + ".emevd.dcx")).write_bytes(result)
        if "crater" in selected:
            shutil.copy2(game / "regulation.bin", base / "regulation.bin")
            build_anvil(base / "script/talk" / TALK, Path(esdtool), base, package, repeat="repeat_crater" in selected)
    except (ValueError, OSError, subprocess.CalledProcessError) as e:
        log(f"Set pieces: build refused: {e}")
        return False
    (stage / "package" / "REPLACED.txt").write_text(" ".join(sorted(selected)) + "\n", encoding="utf-8")
    if out_pkg.exists():
        shutil.rmtree(out_pkg)
    out_pkg.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(package), str(out_pkg))
    log(f"Set pieces: built the replaced set pieces ({', '.join(sorted(selected))}) into {out_pkg}")
    return True
