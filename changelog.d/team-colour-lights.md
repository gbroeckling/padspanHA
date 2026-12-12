# Lights that share a power team's colour and keep their own on and off

### New
- **Same colour, own on and off.** Lamps and uplights that switch by themselves (on a smart plug, say) can be in a power team for its colour alone. While one is on it shows the team's colour: the day's, one you picked, or Sleep. The team never switches it. Find it in Settings → Atlas → Power teams, under **Same colour, own on and off**. Pick the plug that powers the light and its colour is set as soon as it comes back on. The team's card lists these lights, and a tap opens that light's own card.
- **A colour set by hand can stay for the day.** Tick **A colour set by hand stays for the day** under Advanced on a team's card. The colour then comes back after off and on, and after a restart, until four in the morning. It is off unless you tick it.

### Changed
- **Lights follow the colour picker while it is open.** On a light's card, the colour was sent only once the picker closed.

### Fixed
- **A new light in a team follows the day from the start.** A light that reported its brightness and white a moment after coming on was taken as set by hand, and the team stopped following the day.
- **A colour set on one of a team's bulbs is kept even just after the day has moved it.** For 40 seconds after each step of the day, a change made in Home Assistant was put back a minute later.
- **A bulb that missed a colour picked for its team is sent it again.**
- **A bulb that can't go as warm as the day asks is no longer called missing.** One whose warmest white is 2700 K, asked for 2200 K after sunset, was asked again every minute and shown as not answering.
- **"Off" is only asked of a team that has a power source.** Settings showed it for teams without one too.
