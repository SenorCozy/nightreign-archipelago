"""Inspect the local player action chunk and build isolated native Hero Builder trials."""

from dataclasses import dataclass
import hashlib
import re
import struct


STOCK_HASH = "5f9e1fd6b2717bae758c3b8daaf2023216807bb2b9eb1a2219bf5fcf355338da"
DEBUG = re.compile(rb"\x00\x00\x00\x01(.{20})\x00{8}\x00{7}(.)([A-Za-z_][A-Za-z_0-9]{1,130})\x00", re.S)


@dataclass
class Function:
    name: str
    code: int
    count: int
    constants: list
    lines: tuple
    count_at: int
    debug: int
    line_start: int


def constants(data, pos, end):
    if pos + 4 > end:
        return None
    count, = struct.unpack_from(">I", data, pos)
    pos += 4
    if count > 4096:
        return None
    values = []
    for _ in range(count):
        if pos >= end:
            return None
        tag = data[pos]
        pos += 1
        if tag == 0:
            value = None
        elif tag == 1 and pos < end:
            value = bool(data[pos])
            pos += 1
        elif tag == 3 and pos + 4 <= end:
            value, = struct.unpack_from(">f", data, pos)
            pos += 4
        elif tag == 4 and pos + 8 <= end:
            length, = struct.unpack_from(">Q", data, pos)
            pos += 8
            if length < 1 or pos + length > end or data[pos + length - 1]:
                return None
            value = data[pos:pos + length - 1].decode("utf-8", errors="replace")
            pos += length
        else:
            return None
        values.append(value)
    return values if pos == end else None


def _parse(data):
    previous = 0
    result = {}
    for match in DEBUG.finditer(data):
        count, _, _, first_line, last_line = struct.unpack(">5I", match[1])
        if not count or first_line > last_line or len(match[3]) + 1 != match[2][0]:
            continue
        name = match[3].decode()
        # The instruction array is 4-byte aligned, with underscores after the length if needed.
        header = re.compile(re.escape(struct.pack(">I", count)))
        matches = []
        for candidate in header.finditer(data, previous, match.start()):
            start = candidate.end()
            code = (start + 3) & ~3
            if data[start:code] != b"_" * (code - start):
                continue
            table = constants(data, code + count * 4, match.start())
            if table is not None:
                matches.append((candidate.start(), code, table))
        if len(matches) != 1:
            raise ValueError(f"Cannot establish unique bytecode range for {name}")
        count_at, code, table = matches[0]
        lines = struct.unpack_from(f">{count}I", data, match.end())
        result.setdefault(name, []).append(Function(name, code, count, table, lines,
                                                   count_at, match.start(), match.end()))
        previous = match.end()
    if sum(map(len, result.values())) != 1632:
        raise ValueError("Expected 1632 named function records")
    return result


def functions(data):
    if hashlib.sha256(data).hexdigest() != STOCK_HASH:
        raise ValueError("Unrecognized player action script. Use the supported, unmodified stock copy.")
    return _parse(data)


HEROES = dict(Wylder="HERO_BALANCE", Guardian="HERO_TANK", Ironeye="HERO_SHOOTER",
              Duchess="HERO_SPEED", Raider="HERO_POWER", Revenant="HERO_NECROMANCER",
              Recluse="HERO_MAGIC", Executor="HERO_TECHNICAL", Scholar="HERO_BUFFER",
              Undertaker="HERO_ATTACKER")
PASSIVES = {"Duchess", "Guardian"}


def bonus_single_shot(actor, passive, ultimate):
    return actor == "Ironeye" and passive == "Undertaker" and ultimate in ("native", "Ironeye")


def capabilities(base, *, dlc=False, resident_armor=False, keep_base=False):
    roster = list(HEROES) if dlc else list(HEROES)[:8]
    if base not in roster:
        raise ValueError("Base Nightfarer is unavailable in this slot")
    passives = PASSIVES | {"Ironeye", "Raider", "Undertaker"} if resident_armor else PASSIVES
    passive = [h for h in roster if h in passives] + [None] if base in passives else [base]
    if keep_base:
        passive = [h for h in roster if h in passives or h == base] + [None]
    elif base in ("Wylder", "Revenant", "Executor", "Scholar") and resident_armor:
        passive += [h for h in roster if h in passives] + [None]
    return {"skill": ["native", *roster, None], "ultimate": ["native", *roster, None],
            "passive": ["native", *passive]}


# Stock source line boundaries are part of the fingerprinted debug information. Each range is
# confined to one component: e.g. ExecAttack's heavy shield counters at 2255/2261 stay alone.
SKILL = {"ExecAttack": (2766, 2807), "ExecAirUlt": (3184, 3188),
         "GetAttackRequest": (2092, 2102)}
ULTIMATE = {"ExecAttack": (2810, 2835), "ExecAirUlt": (3198, 3226),
            "GetAttackRequest": (1914, 1926)}
SKILL_HELPERS = ("IsFookShotMode", "ExecFookShot", "ExecChangeDejavuBlend", "ExecDejavu",
                 "IsSummonNecromanceMode", "IsDemonSwordMode", "IsPhotoShootMode", "IsTranceMode",
                 "ExecChangeTranceBlend", "ExecTrance", "ExecTranceEnd")
ULT_HELPERS = ("IsDemonBeastMode", "ExecAttackerUltCounterReset")
PASSIVE_HELPERS = ("IsEnableHighGuard", "ExecGuard", "AddStamina", "ExecEvasion")
RAIDER_DAMAGE_LINES = (6514, 6547)

# In the fingerprinted stock functions, [start, stop) is the Undertaker gate
# plus its effect-controlled body. Both success and failure leave that body.
# Run a copy for the borrower at the join, after the actor's native selection.
# SpeedUpdate's MoveTypeIndex assignment is outside the copied body.
TRANCE_MOVEMENT = {
    # start, stop, hero global, join, stock exits
    "ExecEvasion": (584, 624, 588, 629, (624, 629)),
    "SpeedUpdate": (189, 244, 193, 249, (244, 249)),
}


def _append_trance_movement(code, lines, fn, actor_key):
    start, stop, hero, join, exits = TRANCE_MOVEMENT[fn.name]
    if fn.constants[code[hero] >> 8 & 65535] != HEROES["Undertaker"]:
        raise ValueError(f"Unexpected Trance gate in {fn.name}")
    resume = code[join:join + 2]
    if resume != _global(resume[0] >> 8 & 65535, resume[0] & 255):
        raise ValueError(f"Unexpected movement join in {fn.name}")
    dest = len(code)
    body = code[start:stop]
    body[hero-start:hero-start+2] = _global(actor_key, code[hero] & 255)
    for i, word in enumerate(body):
        if word >> 25 == 0x1c:
            target = start + i + 1 + ((word >> 8) & 0x1ffff) - 65535
            if target in exits:
                body[i] = _jump(dest+i, dest+len(body))
            elif not start <= target < stop:
                raise ValueError(f"Unexpected Trance branch in {fn.name}")
    code[join] = _jump(join, dest)
    code.extend(body + resume + [_jump(dest + len(body) + 2, join + 2)])
    lines.extend(fn.lines[start:stop] + fn.lines[join:join+2] + (fn.lines[join],))


def _global(key, reg):
    # Match the original HKS GETGLOBAL and its paired cache word.
    return [0xb6000000 | key << 8 | reg, 0x98000014 | (key + 1) << 8]


def _jump(pc, target):
    biased = target - (pc + 1) + 65535
    if not 0 <= biased <= 131071:
        raise ValueError("HKS branch out of range")
    return 0x38000000 | biased << 8


def _words(values):
    return struct.pack(f">{len(values)}I", *values)


def _sites(fn, data, base, choices):
    code = list(struct.unpack_from(f">{fn.count}I", data, fn.code))
    sites = []
    for i, ins in enumerate(code):
        if ins >> 24 != 0xb6:
            continue
        k = (ins >> 8) & 0xffff
        symbol = fn.constants[k]
        if not isinstance(symbol, str) or not symbol.startswith("HERO_"):
            continue
        component = None
        line = fn.lines[i]
        for category, ranges, helpers in [("skill", SKILL, SKILL_HELPERS),
                                          ("ultimate", ULTIMATE, ULT_HELPERS)]:
            lo, hi = ranges.get(fn.name, (1, 0))
            if lo <= line <= hi or fn.name in helpers:
                component = category
        if (fn.name in PASSIVE_HELPERS and symbol in {HEROES[h] for h in PASSIVES}
                and (fn.name != "ExecEvasion" or line in (5367, 5381, 5512))):
            # Double-step self-transitions and the follow-up backstep only. RollingVariationIndex,
            # travel direction and first-roll timing are properties of the actual movement hero.
            component = "passive"
        if fn.name == "ExecDamage" and line in RAIDER_DAMAGE_LINES and symbol == HEROES["Raider"]:
            component = "passive"
        if component is None:
            continue
        donor = choices[component]
        if component == "passive" and choices.get("keep_base") and symbol == HEROES[base]:
            continue  # The native branch already yields the required result.
        if donor == base:
            continue
        # Only the base's native or donor's own predicate changes its truth value.
        if symbol not in {HEROES[base], HEROES.get(donor, "HERO_NONE")}:
            continue
        qreg, rhs = code[i - 1] & 255, ins & 255
        env = (code[i - 4] >> 8) & 65535
        cmd = (code[i - 2] >> 8) & 65535
        if not (i >= 4 and fn.constants[env] == "env" and fn.constants[cmd] == 371 and
                code[i - 4:i - 2] == _global(env, qreg) and
                code[i - 2] == (0x32000000 | cmd << 8 | (qreg+1)) and
                code[i - 1] == (0x04040200 | qreg) and
                code[i:i + 2] == _global(k, rhs) and rhs == qreg + 1 and
                (code[i + 2] & ~1) == (0x08000000 | (qreg << 17) | rhs << 8) and
                code[i + 3] >> 25 == 0x1c and code[i + 3] & 255 == 0):
            raise ValueError(f"Unrecognized hero predicate in {fn.name} at source line {line}")
        sites.append((i, qreg, rhs, donor))
    return code, sites


def _rewrite_function(data, fn, base, choices):
    code, sites = _sites(fn, data, base, choices)
    adds_trance = (fn.name in TRANCE_MOVEMENT and choices["skill"] == "Undertaker" and base != "Undertaker")
    bonus_shot = fn.name == "ExecAttack" and bonus_single_shot(base, choices["passive"], choices["ultimate"])
    if not (sites or adds_trance or bonus_shot):
        return []
    constants = list(fn.constants)
    added = bytearray()
    extra_lines = []

    def global_id(name):
        if name in constants:
            idx = constants.index(name)
            if constants[idx + 1:idx + 3] == [None, None]:
                return idx
        idx = len(constants)
        raw = name.encode("ascii") + b"\0"
        added.extend(b"\x04" + struct.pack(">Q", len(raw)) + raw + b"\0\0")
        constants.extend([name, None, None])
        return idx

    def number(value):
        if value not in constants:
            added.extend(b"\x03" + struct.pack(">f", value))
            constants.append(value)
        return constants.index(value)

    def give(effect, reg):
        # Stock act(2002, effect) uses the same three-register call as ExecTranceEnd.
        return (_global(global_id("act"), reg) +
                [0x32000000 | number(2002) << 8 | (reg+1),
                 0x32000000 | number(effect) << 8 | (reg+2), 0x04060100 | reg])

    for pc, hero_reg, target_reg, selected in sites:
        # Evaluate the selected base's predicate using the recipe. Everyone else runs the original
        # comparison. Both exits restore the original RHS value and leave the hero register intact.
        dest = len(code)
        original = code[pc:pc + 2]
        original_rhs = fn.constants[(original[0] >> 8) & 65535]
        match = HEROES.get(selected) == original_rhs
        branch = code[pc + 3]
        branch_target = pc + 4 + ((branch >> 8) & 0x1ffff) - 65535
        if not 0 <= branch_target < fn.count:
            raise ValueError(f"Invalid stock predicate jump in {fn.name}")
        continue_at = branch_target if match == bool(code[pc + 2] & 1) else pc + 4
        block = _global(global_id(HEROES[base]), target_reg)
        # Stock EQ A=0 skips the following JMP on equality (e.g. IsFookShotMode at line 1346).
        block += [0x08000000 | hero_reg << 17 | target_reg << 8, _jump(dest + 3, dest + 7)]
        block += original + [_jump(dest + 6, continue_at)]
        block += original + [_jump(dest + 9, pc + 2)]
        code[pc] = _jump(pc, dest)
        code.extend(block)
        extra_lines.extend([fn.lines[pc]] * len(block))

    if adds_trance:
        _append_trance_movement(code, extra_lines, fn, global_id(HEROES[base]))

    if bonus_shot:
        # Run Undertaker's stock true/false IsBonusUlt assignment before Single Shot.
        # Both paths join immediately before the original event call.
        shot, begin, end = 2406, 2497, 2517
        if (fn.constants[code[shot+2] >> 8 & 65535] != "W_LongBowSnipeStart"
                or fn.constants[code[begin+3] >> 8 & 65535] != 709300
                or fn.constants[code[begin+11] >> 8 & 65535] != "IsBonusUlt"
                or code[begin+8] != _jump(begin+8, begin+15)
                or code[begin+14] != _jump(begin+14, end)):
            raise ValueError("Unexpected stock Confluence assignment or Single Shot event")
        dest = len(code)
        # The bonus animation omits the ordinary gauge cost. Consume the opportunity once.
        block = code[begin:begin+14] + give(709301, 19)
        skip_paid = len(block)
        block.append(0)
        paid = len(block)
        block.extend(code[begin+15:end])
        block[8] = _jump(dest+8, dest+paid)
        block[skip_paid] = _jump(dest+skip_paid, dest+len(block))
        block.extend(code[shot:shot+2])
        code[shot] = _jump(shot, dest)
        code.extend(block + [_jump(dest+len(block), shot+2)])
        extra_lines.extend([fn.lines[shot]] * (len(block)+1))

    # All changes in length are multiples of four, so later code arrays retain their alignment.
    while len(added) % 4:
        added.append(0)
        constants.append(None)
    old_k = fn.code + 4 * fn.count
    end_lines = fn.line_start + fn.count * 4
    # Single replacement from header through line array avoids inserts sharing boundaries.
    replacement = (_words([len(code)]) + data[fn.count_at+4:fn.code] + _words(code) +
                   _words([len(constants)]) + data[old_k+4:fn.debug] + added +
                   data[fn.debug:fn.debug+4] + _words([len(code)]) +
                   data[fn.debug+8:fn.line_start] + data[fn.line_start:end_lines] + _words(extra_lines))
    return [(fn.count_at, end_lines, replacement)]


def build_trial(stock_bytes, base, skill, ultimate, passive, *, dlc=False, resident_armor=False, keep_base=False):
    """Build a static, experimental action override from stock. None selects a blank category.

    'native' leaves that category alone. The caller owns AP receipt validation and trial staging.
    This compiler does not establish component resource, animation, or engine-side passive behavior.
    """
    allowed = capabilities(base, dlc=dlc, resident_armor=resident_armor, keep_base=keep_base)
    choices = dict(skill=skill, ultimate=ultimate, passive=passive)
    for category, choice in choices.items():
        if choice not in allowed[category]:
            raise ValueError(f"Unsupported {category} trial on {base}: {choice}")
        if choice == "native":
            choices[category] = base
    choices["keep_base"] = keep_base
    parsed = functions(stock_bytes)
    names = set(SKILL) | set(ULTIMATE) | set(SKILL_HELPERS + ULT_HELPERS + PASSIVE_HELPERS) | {"ExecDamage"} | set(TRANCE_MOVEMENT)
    edits = []
    for name in names:
        fn, = parsed[name]
        edits.extend(_rewrite_function(stock_bytes, fn, base, choices))
    result = bytearray(stock_bytes)
    for start, end, body in sorted(edits, reverse=True):
        result[start:end] = body
    output = bytes(result)
    rebuilt = _parse(output)
    if parsed.keys() != rebuilt.keys():
        raise ValueError("Generated action chunk lost named functions")
    return output
