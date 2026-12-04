# Local player candidate 0.0.128

The parent is the player .127 branch at `304f98c`. The companion and APWorld use the frozen December 3 solo playtest source, with new rooms using fixed merchant listings and optional fees applying only to weapons. The inventory message reports the count returned by the DLL. Usable Fire Pot delivery remains under investigation.

The player DLL is the binary used for the December 3 solo tests, SHA-256 `55b2bbcc0f8484f690db20b49ba8abbb36098bf653bb8b5829ad4a02482f8310`. The Rust source includes the local expedition history overlay. The separate hover DLL, merchant badge assets, paging optimization and automatic Hold facility unlock are development tests.

The template defaults to free Armory selection. The bundled tracker reflects this world's item and location IDs. To verify the packed APWorld from this tree, run `python tools/build_world.py --check`. The player ZIP is built from the committed player tree with the project's release script and fixed ZIP timestamps.

Observed in solo play: two-page weapon selection, two selected weapons on departure, paid Black Knife delivery and expiry, stock restoration, the Wylder Dawn purchase check, named encounter checks, the two-invader milestone, AP orb choice, Nightfarer-specific wins, a two-Nightlord goal and the offline result list. The staged candidate still needs the normal player install and first expedition on another PC. Vouchers, goblets and starting sorcery have a dedicated candidate retest.
