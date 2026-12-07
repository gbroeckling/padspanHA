# Announce from the rail, and by voice

### New
- **📢 in the Atlas's rail opens Announce with the rooms that can speak now as buttons.** Before, the only way in was a room's own sheet, and on a wall a tap on a small room's floor often landed on one of its lights and switched it instead. A screen picks the room it announced in last again. Shown only while Tell a person is on.
- **🎤 Speak in Announce.** Where the screen's browser may use a microphone, say the message and Home Assistant's own speech-to-text (its preferred Assist pipeline's) writes it into the box; read it, then press Send. Nothing is sent by speaking. A browser allows a microphone only over https: a wall that opens Home Assistant over http needs Chrome started with `--unsafely-treat-insecure-origin-as-secure=http://<Home Assistant address>:8123` (the manual, Alerts → Announce in a room).
