"""Optional Hero Builder rebuild costs and token sources."""

from Options import Choice, Range


class HeroRebuildCost(Choice):
    """Unlimited permits free changes. Token grants the first changed build free, then spends one
    Hero Rebuild Token per changed build applied in the Hold. Requires Hero Builder."""
    display_name = "Hero Rebuild Cost"
    option_unlimited = 0
    option_token = 1
    default = 0


class HeroRebuildTokenSource(Choice):
    """AP items puts rebuild tokens in the multiworld. Bazaar guarantees a finite supply at the Small Jar
    Bazaar for bazaar_ap_price Murk each. Both enables both sources. Requires token rebuild costs."""
    display_name = "Hero Rebuild Token Source"

    @classmethod
    def get_option_name(cls, value):  # readable name only; YAML keeps ap_items / bazaar / both
        return {0: "Archipelago items", 1: "Small Jar Bazaar", 2: "Both"}.get(value) or super().get_option_name(value)
    option_ap_items = 0
    option_bazaar = 1
    option_both = 2
    default = 0


class HeroRebuildTokenCount(Range):
    """How many additional Hero Rebuild Tokens to place in the multiworld when using AP items or both sources."""
    display_name = "Hero Rebuild Tokens in Multiworld"
    range_start = 1
    range_end = 30
    default = 3


class HeroRebuildBazaarStock(Range):
    """How many Small Jar Bazaar AP listings to reserve for your own rebuild tokens. Creates enough listings
    when bazaar_ap_items is smaller. Each sells one token once at bazaar_ap_price and follows the seed's
    progressive Bazaar stock setting."""
    display_name = "Hero Rebuild Tokens in Bazaar"
    range_start = 1
    range_end = 3
    default = 1
