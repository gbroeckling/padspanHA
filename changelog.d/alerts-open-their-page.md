# Alerts open the page they are about

### New
- **Tap an alert and PadSpan opens on what it is about.** A Follow alert opens Follow on that device, a guest notice opens Guests, a leak, smoke, gas or CO alarm and a Vacation Mode notice open the Atlas, the robovac's beacon alarm opens that robovac's card, and Yesterday at home opens Traceback on that day. It works while PadSpan is already open too. An email has the address on its last line, when your Home Assistant can be reached from outside, and a Home Assistant notification has a link in its text. Send Test in Follow carries the link as well, so you can try the tap. Who gets an alert, and when, hasn't changed.

### Changed
- **A new guest stay starts with the "Send notices to" the last one used.** You no longer pick your phone again for every guest. You can still change it before you start the stay, and stays already running keep theirs.
- **A link to a PadSpan screen works while PadSpan is open.** A link such as `/padspan-ha?view=guests` did nothing when PadSpan was already on the screen; now it opens that screen, every time you use it.
