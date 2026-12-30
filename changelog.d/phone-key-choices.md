# Phone key choices

### New
- **Add a phone asks how, and offers only what works for your house.** Setup on an iPhone's row (Overview → Track Your Phone, Basic's focused view too) and the phone wizard's "I have an iPhone or Apple Watch" now open with "How do you want to add this phone?": your key reader, shown by the name the phone will see ("IRK HR 7F3A"), your Mac, or how to make a key reader. The one PadSpan recommends is marked: the key reader when it is online, making one when there is none. An offline key reader says since when, and to plug it in where it has Wi-Fi.
- **The key reader in a few taps.** Type the name and whose it is, pick iPhone or Apple Watch, press Start. PadSpan gets the board ready ("Getting the key reader ready…"), then says where to tap its name on the phone, and a line updated every 2 seconds says what the board is doing: waiting for a phone, pairing, key received ✓, or what went wrong and keeps saying how the last phone went until the next one pairs (a phone that paired without sharing its key is told which name to forget and which new name to tap). The key comes up with Save, and "Add another phone" keeps the key reader waiting for the next one. Leaving the screen stops the key reader and drops any key you didn't save. You can remove the pairing on the phone afterwards; PadSpan doesn't need it.
- **Your Mac, by Keychain Access.** For your own iPhone, iPad or Apple Watch (devices on the same Apple Account as the Mac, or paired with it): the Keychain Access steps in plain words, then paste everything from the password box and press Read the key. PadSpan finds the key, says whether it hears that phone right now (you can save it either way), and says plainly when an entry has no phone key. Someone else's phone needs the key reader.

### Changed
- **The phone wizard has two ways in**: "I have an iPhone or Apple Watch" and "I have an Android phone". The separate "I have an iPhone" and "I have an IRK Capture ESP32" paths are one now.
- **Gone from the key reader's steps**: setting BLE Profile first, finding the key by hand, the box for pasting the key from the ESP32's IRK sensor, removing the pairing and pressing Refresh BLE Identity before the next device. PadSpan looks after the board itself.
- The Detailed Setup Guide (Settings → Tracking → Phones and guest tags → Phone Tracking (Private BLE)), the IRK Manager's help and the manual describe these choices.

### Fixed
- **The Mac's Terminal command is gone everywhere.** It hasn't worked since macOS 12, yet the phone wizard, the Detailed Setup Guide, the IRK Manager's "Where to find an IRK" and the getting-started guide still showed it. The Keychain way replaces it, with the steps checked on macOS 27.
