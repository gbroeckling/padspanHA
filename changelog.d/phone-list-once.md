# Track Your Phone lists each phone once, and says whose it is

### Fixed
- **Each phone is listed once on Track Your Phone.** A phone with a space or "_" in its name (Pixel 8 Pro, px30_evb) came back a second time from its location tracker, as an untracked row with "no IRK". PadSpan now lists each Home Assistant device once, whichever way it finds it.
- **A phone that calls itself just "iPhone" says whose it is.** Its row reads "iPhone — Jordan" (the Home Assistant person whose trackers include it), and the model shows by the name it is sold under ("iPhone 17", not "iPhone18,3").
- **An Android phone is no longer warned "no IRK".** It sends its own beacon and needs no key: only a key it has is shown, and Add IRK stays there for anyone who wants one. An iPhone, which PadSpan can only follow by its key, still says when it has none.
