# Floor unsure where the map never measured

### Changed
- **Devices under or over a floor the map never measured now say Floor unsure.** With the signal map on, a phone upstairs in a room over one the robovac has cleaned reads just like a phone in the room below, and the map named the room below as if it were sure. Where most of a room the map measured lies under or over rooms of the next floor that it never measured, the device now says "Floor unsure" with both rooms, for example "Floor unsure: Entry or Office", on the Atlas, Objects, Devices and Follow. The room it is shown in, its Home Assistant state and its history stay as they were; its Area sensor gains two attributes, `floor_unsure` and `floor_unsure_or`, kept out of the recorder. Without the signal map nothing changes.
