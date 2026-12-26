# Device names wait to be read

### Fixed
- **Who's where never offers Track for a phone you named.** In the first seconds after Home Assistant starts, PadSpan is still reading your device names. The card took that for "no names" and offered Track for every phone, and Track wrote Home Assistant's name for the phone over yours. Now the card says it is reading your device names, reads them again by itself, and shows Track only for a phone that has no name in PadSpan.
