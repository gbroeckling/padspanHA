# Licence fixes

### Changed
- **Buy links go through the licence server.** Each Buy link in Settings → Features → PadSpan licence opens the licence server, which sends you on to PayPal at today's price for your key, or says the item isn't on sale now. PadSpan no longer makes PayPal links itself.
- **PadSpan Pro stops on a home the key doesn't cover, after 14 days.** A key used on more homes than it allows (a third home or more while Help improve PadSpan is off on one of them, or too many new homes in one month) kept Pro on the extra home for good. That home now gets 14 days, and the licence card says what happened and how to fix it.
- **The free trial is offered once per home.** A home that had its trial, an add-on key's home included, is not offered or given another.
- **A trial key typed in by hand needs the usage report on**, as a tester key does, and keeps it on until the trial ends.
- **The 30% pair price** for Advanced map creation and Robot vacuum is offered only while the other add-on is running, not in the 14 days after it ends.
- **PadSpan Bright Pro and its changeover to Pro are no longer sold.** A PadSpan Bright install offers PadSpan Pro instead. A Bright Pro key you already have keeps working.

### Fixed
- **A free licence bought in place lets the usage report go.** A trial or a free year turned into a paid key kept the report locked on for the whole paid term. It is released once the licence server says the key is paid for.
- **A partial answer from the licence server changes nothing.** Entering a key while the server answered only in part could store an add-on key as Pro with no end date; the card now says the server didn't answer in full and stores nothing. The daily check no longer clears what the licence card says about this home on such an answer.
- **A home the licence server turned down no longer says the licence expired.** When a key is already on all its homes, is paused for new homes, or a home was removed from it, the licence card said the licence had expired and offered a renewal that would not have helped. It now says PadSpan Pro stops on this home, why, and what to do, for an add-on key too. Such a home is also no longer shown the end-of-trial card or the add-on sale card.
- **Restoring an older backup never brings back a key the licence server refused.**
- **An answer PadSpan can't read is treated as no answer**, and a refusal it doesn't recognise changes nothing.
