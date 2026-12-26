# Device names wait to be read

### Fixed
- **Who's where never offers Track for a phone you named.** In the first seconds after Home Assistant starts, PadSpan is still reading your device names. The card took that for "no names" and offered Track for every phone, and Track wrote Home Assistant's name for the phone over yours. Now the card says it is reading your device names, reads them again by itself, and shows Track only for a phone that has no name in PadSpan. If PadSpan could not load them at this start, the card says so at once, with why, as the Follow alerts do.
- **Counting for the usage report never stops real work.** PadSpan counts what happens (for the opt-in usage report) right beside the work itself, such as sending an alert. A count that went wrong could have stopped that work, and the alert with it. Now a count that goes wrong counts nothing and the work goes on.
- **Adaptive learning switched off learns nothing.** With the Adaptive learning switch off, PadSpan still noted each move from one floor to another in its learning file. Nothing used those notes, and now none are made while the switch is off, or while databases are suspended.
