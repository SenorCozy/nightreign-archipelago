# Elden Ring Nightreign

## What does randomization do to this game?

Your expeditions (Nightlords) and Nightfarers are locked until you receive them from the multiworld. The game
enforces it: the Expeditions menu and Character Selection only list what you've received. Shifting Earth
changes, Deep of Night, relic effect groups, Armory loadout unlocks and more can be items too, depending on your
options.

Checks are things you do on expeditions. They send automatically, detected from the game's own event flags:

- defeating Nightlords and Everdark Sovereigns
- Remembrance steps for each Nightfarer
- field bosses, Day 1 / Day 2 night bosses, Evergaol bosses
- church flask charges, map events (Meteor Strike, Horde, Fell Omen...)
- milestones (e.g. "Field Bosses Defeated: 10")
- optional Nightlord-locked expedition checks: placed on that run's map when you start an expedition, shown in
  gold on the companion map page

## What is the goal?

Pick one in your options: Heolstor only, the 7 base Nightlords, the 7 plus Heolstor, every Everdark Sovereign
plus Heolstor, or a number of Nightlord defeats.

## What items can I receive?

- "Expedition: <Nightlord>" and Nightfarer unlocks (progression)
- Shifting Earth, Great Hollow (DLC), Deep of Night
- Murk Caches (filler, configurable Murk amount)
- optional: Relic Builds and Relic Effects groups (relic builder), Armory weapons / talismans / items and Armory
  Slots, Character Skill / Ultimate Art

## How do the companion pages work?

The client serves pages at http://127.0.0.1:38302/:

- a map of the current run's layout with the spots that still hold checks (how much it reveals is an option)
- the relic builder
- the Armory, where you choose each Nightfarer's starting loadout from your unlocks

## Is it safe for my normal game?

Yes. The game is started by the client through ModEngine 3, offline, with a separate save file per seed. Nothing
in the game folder is modified, and your normal save is never opened. Start the game from Steam as usual for
vanilla and online play.

## Status

Alpha. One player per slot, or (EXPERIMENTAL, not yet tested live) a co-op party of 2-3 on one slot with
Seamless Co-op: see the setup guide. Options marked (experimental) are built but not fully verified in-game.
