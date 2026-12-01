# Player 0.0.127

Commit `243fe2a2e5da61d38f4ae6b731226b5b5d2079b0` descends from the .126 branch. A second archive from that commit reproduced the player ZIP byte for byte. The APWorld changes only the generator, option help and version metadata. The manifest records the ZIP, APWorld and DLL hashes.

For newly generated worlds, Hero Builder takes its base from Starting Nightfarer. A named eligible hero is fixed, Random Base uses the six base starters, Random Any uses the playable roster, and an unavailable DLC hero follows the existing base fallback. An existing room already contains its starter.

The packaged suite passed 33/33, the launch suites passed 19/19 solo and 19/19 co-op, and the solo audit passed 104 solo and eight two-slot fills. The 1,860-world starter matrix checked both Builder settings, items, slot data, own parts, DLC and random pools. Installer smoke, me3 discovery, church overlay and relic curse tests passed.

Two private single-player rooms loaded offline. The Ironeye test covers Builder, first Continue and stock abilities. The Everdark room covers normal offline launch and one Gladius victory credit persisting over reconnect. Both have 166 locations and Remembrances off. Live results are pending. The separate mixed-ability recipes use the private .108 Hero Batch fixture.

Compared with .126, all 30 launch scenarios and 67,931 simulated expedition observations matched. The race test saw zero split runs in 10,000 trials. Seven of eight placement comparisons matched. One historical Builder + Random Base profile changed 39 of 246 placements because its random selection now draws from six starters. Running the same profile with Random Any reproduced all its old placements. See the private regression report for the raw comparator exits and existing co-op caveats.
