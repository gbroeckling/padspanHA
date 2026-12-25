# Traceback names the receiver that hears a device best

### Fixed
- **Traceback names the receiver that hears a device best.** Its history (and the CSV export's scanner column), its live list's source column and the room it guesses for a device with none all took the receiver whose address comes first in the alphabet, not the one hearing the device best: a phone lying beside a receiver at -55 dBm showed a faint receiver on the floor below. It is now the loudest receiver heard within a minute of the device's newest reading, and the room guessed is that of the loudest receiver that has a room. History recorded before this update keeps what it recorded.
