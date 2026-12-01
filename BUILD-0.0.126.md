# Player 0.0.126

Player commit `81dbe272d9f6cb2969b0ffef8e70019c1c213c0a` descends directly from .125. The archived APWorld differs in the save writer and version metadata. A second git archive reproduced the ZIP byte for byte. Hashes are in the release manifest.

Both the shipped and personal Wylder templates passed all three new starter conversions in solo and co-op seed save formats (12 cases). The seven other heroes retained the .125 edit plans. The packaged suite passed 33/33, the solo and co-op launch suites passed 19/19 each, and the audit passed 104 solo and eight two-slot fills. The launch suites mock game startup and inspect the prepared save.

Live test pending. Install the ZIP, generate a fresh solo room with Hero Builder off and starting Nightfarer Revenant, use /launch and Continue, then inspect the Hold model before Character Selection. Check a second Continue for persistence. Ironeye, Executor and co-op first Continue also await live verification.
