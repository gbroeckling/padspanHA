# Two new choices for the floor: still things stay, and calibration helps where it is proven

### New
- **Still things stay where they are (Settings → Tracking → Positioning Choices, off by default).** A parked car or a bag on a shelf is heard a little louder or softer all day, and one such swing could put it in another room or on another floor and leave it there for days. With this on, PadSpan compares each receiver with its own last few minutes of that device. While its signal has not changed, one swing no longer moves it, and its floor is judged on everything heard since it last changed, so a wrong floor is put right within minutes. A device that really moves is followed about as quickly as before, also a weak tag that other receivers hear at its new spot. A tag that is only heard now and then is no longer placed afresh each time it is heard again, and adaptive learning no longer votes a still thing onto another floor.
- **Let calibration help pick the floor (same place, off by default).** PadSpan picks a device's floor by its loudest receivers. With this on it also tests, on your own calibration points, whether your calibration and the distances to every receiver pick the floor right more often, each spot tested with its neighbours and the rest of its sitting left out. It uses them only where they clearly do; everywhere else nothing changes. Calibration → Model says what it found, and it asks again when points, receivers or walls change.

### Changed
- Nothing about rooms or floors changes while both are off, as they are in every house until you turn them on.
