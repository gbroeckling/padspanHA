# Alerts open the page they are about

### New
- **Tap an alert and PadSpan opens on what it is about.** A Follow alert opens Follow on that device, a guest notice opens Guests, a leak, smoke, gas or CO alarm and a Vacation Mode notice open the Atlas, the robovac's beacon alarm opens that robovac's card, and Yesterday at home opens Traceback on that day. It works while PadSpan is already open too. If you have switched the Atlas's own page off, the Atlas ones open the Overview, and no robovac card. An email has the address on its last line, when your Home Assistant can be reached from outside, and a Home Assistant notification has a link in its text. Send Test in Follow carries the link as well, so you can try the tap. Who gets an alert, and when, hasn't changed.

### Changed
- **A new guest stay starts with the "Send notices to" the last one used.** You no longer pick your phone again for every guest. You can still change it before you start the stay, and stays already running keep theirs. If you don't keep finished stays at all, a new one starts on a Home Assistant notification, as before.
- **A link to a PadSpan screen works while PadSpan is open.** A link such as `/padspan-ha?view=guests` did nothing when PadSpan was already on the screen; now it opens that screen, every time you use it.

### Fixed
- **An email address typed for a Follow alert is where the alert goes.** With Notify service left on Auto-detect, PadSpan sent the alert to the first mail service Home Assistant had and never looked at the address. Now a line under the address says where alerts really go, and so does Send Test. If no mail service can send to that address, the alert still goes out the way it did before, and you are told. Leak, smoke, gas and CO alarms, the robovac's beacon notice and Vacation Mode's notice, which go where your Follow alerts go, use that address too, and nobody gets the same one twice for it. With no address typed, everything goes where it always went.
- **Changing a running guest stay keeps where its notices go.** If that phone wasn't in the list just then, or the list hadn't loaded yet, saving the stay switched its notices to a Home Assistant notification.
- **The robovac's card closes when you go to another page.** Opened from the Atlas, it stayed on top of the page you went to from a notification.
