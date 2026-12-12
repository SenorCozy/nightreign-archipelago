"""Optional Hero Builder rebuild costs and token sources."""

from Options import Choice, Range


class HeroRebuildCost(Choice):
    """Only used with Hero Builder on.
    Unlimited: change your build as often as you like.
    Token: the first changed build is free, then each changed build you apply in the Hold costs one Hero Rebuild Token."""
    display_name = "Hero Rebuild Cost"
    option_unlimited = 0
    option_token = 1
    default = 0


class HeroRebuildTokenSource(Choice):
    """Only used with Hero Rebuild Cost set to Token.
    Archipelago items: tokens are in the multiworld.
    Small Jar Bazaar: a fixed supply sold at the Bazaar for Small Jar Bazaar AP Item Price each.
    Both: both sources."""
    display_name = "Hero Rebuild Token Source"

    @classmethod
    def get_option_name(cls, value):  # readable name only; YAML keeps ap_items / bazaar / both
        return {0: "Archipelago items", 1: "Small Jar Bazaar", 2: "Both"}.get(value) or super().get_option_name(value)
    option_ap_items = 0
    option_bazaar = 1
    option_both = 2
    default = 0


class HeroRebuildTokenCount(Range):
    """Only used when tokens come from Archipelago items. How many extra tokens go into the multiworld."""
    display_name = "Hero Rebuild Tokens in Multiworld"
    range_start = 1
    range_end = 30
    default = 3


class HeroRebuildBazaarStock(Range):
    """Only used when tokens are sold at the Small Jar Bazaar. How many Bazaar AP listings are kept for your
    tokens. Extra listings are added if Small Jar Bazaar AP Items is lower. Each sells one token once and follows Small
    Jar Bazaar Hidden Listings."""
    display_name = "Hero Rebuild Tokens in Bazaar"
    range_start = 1
    range_end = 3
    default = 1
