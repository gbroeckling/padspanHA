# Alerts open the page they are about

### New
- **Tap an alert and PadSpan opens on what it is about.** A Follow alert opens Follow on that device, a guest notice opens Guests, a leak, smoke, gas or CO alarm and a Vacation Mode notice open the Atlas, the robovac's beacon alarm opens that robovac's card, and Yesterday at home opens Traceback on that day. It works while PadSpan is already open too. If you have switched the Atlas's own page off, the Atlas ones open the Overview, and no robovac card. An email (SMTP or Gmail) has the address on its last line, when your Home Assistant can be reached from outside, and a Home Assistant notification has a link in its text. Send Test in Follow carries the link as well, so you can try the tap. Who gets an alert changes only where you typed an email address and left the service on Auto-detect (see Fixed, below).

### Changed
- **A new guest stay starts with the "Send notices to" the last one used.** You no longer pick your phone again for every guest. You can still change it before you start the stay, and stays already running keep theirs. If you don't keep finished stays at all, a new one starts on a Home Assistant notification, as before.
- **A link to a PadSpan screen works while PadSpan is open.** A link such as `/padspan-ha?view=guests` did nothing when PadSpan was already on the screen; now it opens that screen, every time you use it.

### Fixed
- **An email address typed for a Follow alert is used.** With Notify service left on Auto-detect, PadSpan sent the alert to the first mail service Home Assistant had and never looked at the address. A Follow alert now goes to that address. If Home Assistant doesn't know the address, it could be a typo, so the alert also goes where it went before. If nothing can send to it, the alert goes only where it went before, and to nobody when that is unavailable. A line under the address, and Send Test, say which.
- **Leak, smoke, gas and CO alarms use that address too.** So do the robovac's beacon notice and Vacation Mode's notice. They go to the address as well as to where they went before, never instead, so nobody who got them is left out. PadSpan leaves out a second copy where it can tell that someone has the notice already; now and then it can't, and somebody gets it twice. With no address typed, everything goes where it always went.
- **Changing a running guest stay keeps where its notices go.** If that phone wasn't in the list just then, or the list hadn't loaded yet, saving the stay switched its notices to a Home Assistant notification.
- **The robovac's card closes when you go to another page.** Opened from the Atlas, it stayed on top of the page you went to from a notification.
