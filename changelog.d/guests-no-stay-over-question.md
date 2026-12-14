# Guests no longer asks whether a stay is over

### Changed
- **A guest who is away for a couple of days is left alone.** PadSpan no longer sends "is Sam's stay over?" after two days without the guest's tag being heard, because someone who has gone out and is coming back doesn't need it. A stay whose tag isn't heard for a week still ends by itself, and you are told. The `padspan_ha_guest` event no longer fires with `type` `reminder`.
