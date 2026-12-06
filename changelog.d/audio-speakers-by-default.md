# Audio offers the common speakers without the extra tick

### Changed
- **Audio's matching card offers the common speakers without the extra tick.** Sonos, HEOS, Music Assistant, Google Cast, Bluesound, LinkPlay, WiiM, Squeezebox, Snapcast and Bang & Olufsen speakers are now listed beside the whole-house systems, each under its own name, so a house with only those no longer opens the card to "No players found". The tick, now **Include other Home Assistant players**, only adds TVs and other players (ESPHome, DLNA and the like); a Chromecast on a TV stays behind it.
- **A house already set up stays exactly as it is.** Its rooms, its map and the names on its players' rows don't change until an administrator saves the matching card again (any pick in it); from then on the speakers follow the new rule there too.
- **One speaker, one guess.** Where the same speaker shows both natively and through Music Assistant, the card's first guess puts the Music Assistant one in the room.
- **The opt-in usage report also counts these speaker systems by name.** Counts only, as for the whole-house systems: how many Sonos, Google Cast or Music Assistant speakers a house has, never which. The report is still off unless you turn it on, and Preview shows exactly what would be sent.
