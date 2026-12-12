"""Point a launched movement actor's HUD and control guide at its selected donors."""
from .game_data import NIGHTFARERS
from .hero_body import DISPLAY_FIELDS, GUIDE_FIELDS


HERO_IDS = {hero.name: index for index, hero in enumerate(NIGHTFARERS, 1)}


async def apply(actor, selected, applied_parts, read, write):
    """Copy only display fields. Retry partial updates from the current values."""
    actor_id = HERO_IDS[actor]
    changes = {}
    for index, (part, fields) in enumerate(DISPLAY_FIELDS.items()):
        donor = selected.get(part)
        if part not in applied_parts or not donor or donor == actor:
            continue
        donor_id = HERO_IDS[donor]
        for table, target, source, offsets in (
                ("HeroParam", actor_id, donor_id, fields),
                ("HeroOperationExplanationParam", actor_id * 100 + index,
                 donor_id * 100 + index, GUIDE_FIELDS)):
            values = await read(table, source, offsets)
            if values is None:
                return False
            changes.setdefault((table, target), {}).update(values)

    for (table, target), desired in changes.items():
        current = await read(table, target, desired)
        if current is None:
            return False
        pending = [(target, offset, "u32", value) for offset, value in desired.items()
                   if current[offset] != value]
        if pending and (not await write(table, pending) or await read(table, target, desired) != desired):
            return False
    return True
