# How the receivers hear the robovac's tag is kept all through a clean

### New
- **With the Beacon improvement program on, PadSpan keeps how strongly each receiver heard the robovac's tag all through a clean, every two seconds, with where the robovac was.** Until now it kept only the moments the robovac stood still, about a fifth of a clean. This is the data for the next step: a position that follows a moving tag much more closely. Nothing you see changes yet, and no calibration point is added by it. The last 40 cleans are kept, in small files on your own Home Assistant; nothing is sent anywhere. Home Assistant 2026.10 or newer hands PadSpan every signal; an older one gives it fewer.
