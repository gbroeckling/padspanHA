# A spare iPhone reads a visitor's phone key

### New
- **A spare iPhone can be the key reader, as the IRK Capture ESP32 is.** With PadSpan's iOS app and the reader's service on a Mac beside it, you press **Add a phone**, the visitor's iPhone pairs with the reader, and PadSpan offers the new key: name it, pick the person (or type a new one) and save. It is saved the way the key reader's steps save one, after a backup: followed, named and given to the person, and the person in Home Assistant gets its tracker, at once or as soon as PadSpan hears the phone, if the phone is still theirs then. A key PadSpan already has is named again, not added twice. The key is never shown, sent back or written to the log. Offered keys also show in Bluetooth → IRK Manager → "I have an IRK Capture ESP32" → **Find the key**, beside the ESP32's. Nothing changes in a house without a reader.

### Fixed
- **A phone's key is one key whichever way round it was typed.** A key saved from its base64 (the way Home Assistant's Private BLE Device takes it) and again from its hex was kept twice, and the IRK Manager's **Remove** took only one, so the phone stayed tracked. Now the second is refused as a key PadSpan has, Remove takes both, and a saved key is named and followed under the ID PadSpan tracks it by.
