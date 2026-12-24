# Whole house Set on the Atlas keeps your lights, and the preset bars say what happened

### Fixed
- **Whole house → Set on the Atlas page saves your lights and fans again.** It saved an empty preset there ("Set ✓ — 0 devices"), which vanished a moment later; and with the name of a preset you already had, that preset was lost. Set now remembers the lights and fans the map shows, on the Atlas page and in Mapping alike. If none can be read, it says so and saves nothing, and a preset you already had stays as it was unless the new one was really saved.
- **The preset bars say what the server answered.** Set, Delete and Apply, on the Whole house bar and the look presets bar, now say "Not saved", "Not deleted" or "Not applied" with the reason when Home Assistant didn't take it, instead of a tick or nothing at all. If no answer comes, the bar says that too.
- **Deleting or replacing a saved preset asks first.** Delete, and Set or Save current on a name you already have, now take two taps, the way Whole house Apply already did: the button turns into its question ("Yes, delete it", "Yes, replace it"), then a second tap does it. It turns back on its own after ten seconds.
- **Reset view asks first.** On the classic Atlas layout, Reset view saves the starting view for every screen, the Overview's map included. It now asks "Yes, reset it for every screen" before it does.
