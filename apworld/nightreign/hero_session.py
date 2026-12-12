"""AP-owned Hero Builder selection for the in-game overlay and the gameplay sync loop."""
import hashlib
from contextlib import contextmanager
import json
from pathlib import Path
import re
import secrets
import threading

from . import hero_budget, hero_package, herobuilder as rules


class StaleSelection(ValueError):
    pass


EDIT_MESSAGES = {
    "hold": "Edit your build in the Roundtable Hold.",
    "away": "Draft your next build here. Return to the Roundtable Hold to apply it.",
    "unknown": "Waiting for a loaded character in the Roundtable Hold. Your saved build is read-only.",
}
HOLD_MAP = "m10_00_00_00"


def edit_area(get):
    """Use the current player map, never the map overlay's last known world position."""
    if get("/flags?ids=6001") != "6001=1":
        return "unknown"
    try:
        player = json.loads(get("/player") or "null")
    except ValueError:
        return "unknown"
    if not isinstance(player, dict) or type(player.get("hp")) is not int or type(player.get("max_hp")) is not int:
        return "unknown"
    area = player.get("map")
    if not (0 < player["hp"] <= player["max_hp"] and isinstance(area, str)
            and re.fullmatch(r"m[0-9]{2}(?:_[0-9]{2}){3}", area)):
        return "unknown"
    # This exact map was recorded at the Bazaar and Collector Signboard. Other
    # m10/m11 maps have their own events and are not proven editor locations.
    return "hold" if area == HOLD_MAP else "away"


class HeroSession:
    def __init__(self, config, seed, team, slot, directory, *, read_area=None, data_profile="vanilla",
                 paid_preflight=None, slot_name=None):
        rules.validate_config(config)
        if not seed or team is None or not slot:
            raise ValueError("Waiting for the AP seed and recipient.")
        self.config = config
        self.recipient = (seed, team, slot)
        self.slot_name = " ".join((slot_name or "").split())
        identity = json.dumps([seed, team, slot], ensure_ascii=False).encode()
        digest = hashlib.sha256(identity).hexdigest()
        legacy_path = Path(directory) / ("hero_" + digest + ".json")
        version = config["version"]
        self.path = legacy_path if version == 1 else Path(directory) / f"hero_v{version}_{digest}.json"
        self.scope = secrets.token_hex(16)  # An overlay still open after reconnect must reload.
        self.revision = 0
        self.lock = threading.RLock()
        self.probe_lock = threading.Lock()
        self.closed = False
        self.read_area = read_area
        self.data_profile = data_profile
        self.paid_preflight = paid_preflight
        self.area = None
        self.builder_items = rules.relevant_items(config)
        self.received = set()
        self.token_count = 0
        self.status = {}
        self.draft = {}  # Changed slots only. The sync loop reads the committed selection.
        self.own_hero = None  # the Nightfarer being played (sync loop, DLL /hero); None = the seed's base
        self.budget = {}
        self.browse_index = 0
        initial = rules.blank_selection(version)
        paths = [(self.path, initial)]
        if version == 2:
            paths.append((legacy_path, rules.blank_selection(1)))
        self.saved = initial
        for path, expected in paths:
            try:
                saved, self.budget = hero_budget.load(path, expected)
            except FileNotFoundError:
                continue
            if not isinstance(saved, dict) or set(saved) != set(expected):
                raise ValueError("Invalid saved Hero Builder selection.")
            self.saved = {**initial, **saved}
            break

    def update_receipts(self, names, *, token_count=None):
        with self.lock:
            if self.config.get("rebuild_cost") != "token":
                token_count = 0
            elif token_count is None:
                names = list(names)
                token_count = names.count("Hero Rebuild Token")
            new = self.builder_items.intersection(names)
            if self.received != new or self.token_count != token_count:
                before = self.selection()
                self.received = new
                self.token_count = token_count
                after = self.selection()
                for p in after:
                    if after[p] != before[p]:
                        self.status.pop(p, None)
                self.revision += 1

    def selection(self):
        # A reconnect may replay the inventory in stages. Hide unavailable selections
        # until the receipt arrives, without erasing the saved recipe.
        with self.lock:
            allowed = rules.available(self.config, self.received)
            return {p: self.saved[p] if self.saved[p] in donors else None for p, donors in allowed.items()}

    @contextmanager
    def _current_location(self):
        # Serialize overlay probes, without blocking receipt processing or gameplay
        # sync while a DLL request times out. Commit against the resulting revision.
        with self.probe_lock:
            area = self.read_area() if self.read_area and not self.closed else "unknown"
            with self.lock:
                if area not in EDIT_MESSAGES:
                    area = "unknown"
                if self.area is not None and self.area != area:
                    self.revision += 1
                self.area = area
                yield

    def leave_hold(self):
        """The ordinary sync loop also invalidates old panels when no editor is polling."""
        with self.lock:
            if self.area == "hold":
                self.area = "unknown"
                self.revision += 1

    @contextmanager
    def _editing(self, scope, revision, *, allow_draft_away=False):
        with self._current_location():
            if self.closed or self.scope != scope:
                raise StaleSelection("The seed or inventory changed. Refresh the builder.")
            if self.area != "hold" and not (allow_draft_away and self.area == "away"):
                raise StaleSelection(EDIT_MESSAGES[self.area])
            if str(self.revision) != revision:
                raise StaleSelection("The location, seed or inventory changed. Refresh the builder.")
            yield

    def own(self):
        """Whose own passive/skill/ultimate/loadout an Empty slot keeps."""
        hero = self.own_hero
        return hero if hero in self.config["eligible"] else self.config["base"]

    def _own_to_empty(self, part, donor, *, editor=False):
        # The pre-filled "Own" entry is the Empty slot under another name, so choosing it never needs an item
        # and applying it unchanged is a no-op. A received component for the same hero stays an explicit choice.
        movement = self.draft.get("movement", self.saved.get("movement")) if editor else self.saved.get("movement")
        if (part in rules.OWN_PARTS and donor is not None and donor == (movement or self.own())
                and donor not in rules.available(self.config, self.received)[part]):
            return None
        return donor

    def _check_donor(self, part, donor):
        if part not in self.config["parts"]:
            raise ValueError("This category is disabled for this seed.")
        if donor is not None and donor not in rules.available(self.config, self.received)[part]:
            raise ValueError(f"{rules.PART_NAMES[part]} donor is locked or excluded: {donor}")

    def _commit(self, updated, *, next_launch=None, library=False):
        self.budget = hero_budget.commit(self.path, self.scope, self.config, self.token_count,
                                         self.saved, updated, self.budget,
                                         library=library or self.config["version"] >= 3 or "templates" in self.budget,
                                         next_launch=next_launch)
        for part in updated:
            if updated[part] != self.saved[part]:
                self.status.pop(part, None)
        self.saved = updated
        self.revision += 1

    def equip(self, scope, revision, part, donor):
        """Older overlays apply one change immediately on their original unlimited seeds."""
        with self._editing(scope, revision):
            if self.config["version"] >= 3 or self.config.get("rebuild_cost") == "token" or self.draft:
                raise ValueError("Use the matched Hero Builder overlay with Apply Build.")
            donor = self._own_to_empty(part, donor)
            self._check_donor(part, donor)
            if donor != self.saved[part]:
                self._commit({**self.saved, part: donor})
            return self._snapshot()

    def edit_draft(self, scope, revision, part, donor):
        with self._editing(scope, revision, allow_draft_away=True):
            donor = self._own_to_empty(part, donor, editor=True)
            self._check_donor(part, donor)
            if donor != self.draft.get(part, self.saved[part]):
                if donor == self.saved[part]:
                    self.draft.pop(part, None)
                else:
                    self.draft[part] = donor
                self.revision += 1
            return self._snapshot(editor=True)

    def finish_draft(self, scope, revision, *, apply, library=False):
        with self._editing(scope, revision, allow_draft_away=not apply):
            if not self.draft:
                return self._snapshot(editor=True)
            if not apply:
                self.draft.clear()
                self.revision += 1
                return self._snapshot(editor=True)
            updated = {**self.saved, **self.draft}
            rules.validate_selection(self.config, self.received, updated)
            if reason := hero_package.apply_blocker(self.config, updated, self.received,
                                                    data_profile=self.data_profile):
                raise ValueError(reason)
            paid = hero_budget.rebuild_cost(self.config, self.saved, updated, self.budget)
            if paid > hero_budget.balance(self.token_count, self.budget):
                raise ValueError("This rebuild needs one Hero Rebuild Token.")
        # Compiling a native package may take seconds. Gameplay sync and inventory
        # delivery continue. Recheck the exact draft revision and Hold afterwards.
        if self.paid_preflight is not None and hero_package.needs_native_build(self.config, updated):
            self.paid_preflight(dict(updated))
        with self._editing(scope, revision):
            self._commit(updated, library=library)
            self.browse_index = self.budget.get("next_launch", 0)
            self.draft.clear()
            return self._snapshot(editor=True)

    def template_action(self, scope, revision, action, index):
        with self._editing(scope, revision):
            if self.draft:
                raise ValueError("Finish or discard your draft before choosing a template.")
            saved = hero_budget.templates(self.saved, self.budget)
            if action == "defaults":
                self._commit(self.saved, next_launch="stock", library=True)
            elif not 1 <= index <= len(saved):
                raise ValueError("Unknown saved template.")
            elif action == "browse":
                self.browse_index = index
                self.revision += 1
            elif action == "activate":
                rules.validate_selection(self.config, self.received, saved[index - 1])
                if reason := hero_package.apply_blocker(self.config, saved[index - 1], self.received,
                                                        data_profile=self.data_profile):
                    raise ValueError(reason)
                self._commit(self.saved, next_launch=index, library=True)
                self.browse_index = index
            else:
                raise ValueError("Unknown template action.")
            return self._snapshot(editor=True)

    def launch_choice(self):
        """Resolve a slot's chosen template, including recipes saved before the library existed."""
        with self.lock:
            target = self.budget.get("next_launch")
            if target == "stock":
                return "stock"
            recipe = self.saved if target is None else self.budget["templates"][target - 1]
            rules.validate_selection(self.config, self.received, recipe)
            if reason := hero_package.apply_blocker(self.config, recipe, self.received,
                                                    data_profile=self.data_profile):
                raise ValueError(reason)
            if recipe != self.saved:
                self._commit(recipe, next_launch=target, library=True)
            return "hero-trial" if hero_package.needs_native_build(self.config, recipe) else ""

    def applied(self, selected, statuses):
        with self.lock:
            if self.selection() == selected:
                self.status.update(statuses)

    def close(self):
        with self.lock:
            self.closed = True

    def snapshot(self, *, editor=False):
        with self._current_location():
            if self.closed:
                return "disabled\tArchipelago disconnected\n"
            return self._snapshot(editor=editor)

    def _snapshot(self, *, editor=False):
        with self.lock:
            area_status = EDIT_MESSAGES[self.area]
            if self.slot_name:
                area_status = f"{self.slot_name} | {area_status}"
            lines = [("scope", self.scope), ("revision", str(self.revision)), ("base", self.config["base"]),
                     ("status", area_status), ("access", self.area)]
            selected = self.selection()
            if editor and selected != self.saved:
                return "disabled\tWaiting for the saved build's Archipelago unlocks.\n"
            choices = rules.available(self.config, self.received)
            editing = {**selected, **self.draft} if editor else selected
            own = editing.get("movement") or self.own()
            if editor:
                saved = hero_budget.templates(self.saved, self.budget)
                lines.append(("target_actor", editing.get("movement") or self.config["base"]))
                index = self.browse_index or (saved.index(self.saved) + 1 if self.saved in saved else len(saved))
                target = self.budget.get("next_launch")
                lines.append(("next_launch", "Stock characters" if target == "stock" else
                              f"Template {target}" if target else "Saved build" if any(self.saved.values()) else "Stock characters"))
                lines.append(("templates", str(index), str(len(saved))))
                if index:
                    recipe = saved[index - 1]
                    details = [f"{rules.PART_NAMES[p]}: {recipe[p]}" for p in self.config["parts"] if recipe[p]]
                    lines.append(("template_summary", ", ".join(details) or "Default parts"))
                lines.append(("draft", "changed" if self.draft else "clean"))
                price = hero_budget.rebuild_cost(self.config, self.saved, editing, self.budget)
                balance = hero_budget.balance(self.token_count, self.budget)
                if cost := hero_budget.summary(self.config, self.token_count, self.budget):
                    if self.draft:
                        cost = f"Rebuild tokens: {balance}. Applying this draft costs {price}."
                    lines.append(("cost", cost))
                if self.draft:
                    reason = hero_package.apply_blocker(self.config, editing, self.received,
                                                        data_profile=self.data_profile)
                    if reason:
                        lines.append(("blocked", reason))
                    elif price > balance:
                        lines.append(("blocked", "This rebuild needs one Hero Rebuild Token."))
            for part in self.config["parts"]:
                lines.append(("part", part))
                default = ("A changed passive takes effect on your next /launch."
                           if part == "passive" else "Waiting for game sync")
                if part in rules.EXTRA_PARTS:
                    native = {"appearance": "appearance", "movement": "movement and dodge",
                              "stats": "stat growth"}[part]
                    if selected[part] and selected[part] != self.config["base"]:
                        default = f"Donor saved; a native {native} change is pending verification"
                    else:
                        default = f"Default: base Nightfarer {native}"
                status = self.status.get(part, default)
                if editor and part in self.draft:
                    current = selected[part]
                    if part in rules.OWN_PARTS:
                        applied_actor = selected.get("movement") or self.own()
                        default_name = f"{applied_actor}'s own ({rules.ability_label(part, applied_actor)})"
                    else:
                        default_name = "Base"
                    active = rules.ability_label(part, current) if current else default_name
                    status = f"Draft change. Applied selection: {active}"
                    if editing[part] is not None and editing[part] not in choices[part]:
                        status += ". Awaiting donor unlock."
                elif part == "movement":
                    status = rules.movement_trial_blocker(self.config, editing, self.received) or status
                lines.append(("part_status", part, status))
                if part in rules.OWN_PARTS:
                    # Pre-filled: the panel opens on the current Nightfarer's own entry instead of a blank slot
                    # (0.0.122). It is listed even before any AP item for it, and it stands for Empty.
                    rows = [own] + [donor for donor in choices[part] if donor != own]
                    shown = editing[part] if editing[part] is not None else own
                    if shown in rows:
                        lines.append(("selected", part, shown))
                    for donor in rows:
                        label = rules.ability_label(part, donor)
                        lines.append(("choice", part, donor, f"Own: {label}" if donor == own else label))
                    continue
                if editing[part] in choices[part]:
                    lines.append(("selected", part, editing[part]))
                for donor in choices[part]:
                    lines.append(("choice", part, donor, rules.ability_label(part, donor)))
            return "".join("\t".join(row) + "\n" for row in lines)
