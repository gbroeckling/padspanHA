# Calibration points change only after a backup

### Fixed
- **The Radio verifier's Remove takes a backup first, and its Undo survives a closed tab.** "Remove this check" and "Remove them" deleted calibration points with no backup. Their Undo lived only in the open page: it saved each check again under a new id, and lost the readings of a receiver you had disabled since. Now a check removed or moved goes through one way on the server. It takes a backup of calibration first and changes nothing without one. Undo puts each check back exactly as it was, with the same id and every reading. If you close the page, the card offers that Undo again the next time you open it.
