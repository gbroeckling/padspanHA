# Tell a person says why on an older Home Assistant

### Fixed
- **On Home Assistant before 2024.10, Tell a person now says it needs 2024.10 or later.** It used to answer "Tell a person is off. Turn it on in Settings", even with the switch on, which sent you to a switch that couldn't help. Tell a person still stays off there, as before: on those versions Home Assistant would run a message's words as a template.
