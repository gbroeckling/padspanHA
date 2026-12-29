# Phone key choices, the key reader in Add a phone, and irk-capture 1.8.2

## C. Firmware: the ready-made key reader

### Changed
- **The ready-made key reader is irk-capture 1.8.2.** The firmware the key reader page (padspan.traks.ca/guides/iphone-key-reader/) installs moves from irk-capture 1.7.12 to 1.8.2 by Derek Seaman, built with ESPHome 2026.12.3: advertising stays off when you turn it off, Bluetooth recovers when it never starts, a failed rename keeps the old name, and the firmware is smaller. Its public configs and the key reader's config in Bluetooth → ESPHome Configs move to 1.8.2 too, and now need ESPHome 2026.12 or newer.

### New
- **Key reader updates come to Home Assistant.** A board installed from the key reader page now checks the page for new versions: when there is one, open the board's page in Home Assistant, select Firmware, then Install. A board installed from the page before (1.7.12) needs one more install from the page to get this. A board adopted into the ESPHome Device Builder keeps getting its updates from the Builder, so its own key is never replaced.
