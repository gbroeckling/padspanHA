# Audio starts music on a Music Assistant speaker

### New
- **Play on a Music Assistant speaker, from the room's card.** A Music Assistant player's lines in a room's Audio now have **Play ›**, while it is off too. Its card searches your music (playlists, albums, tracks and artists), lists what was **Recently played** and what is **Liked**, and one press starts it in that room. **Bring the music here** moves what another room's Music Assistant player is playing, with its queue, to this one.
- **It needs Home Assistant's Music Assistant integration** (Home Assistant 2025.1 or later), and shows what Music Assistant has from the services connected there, such as Spotify and SoundCloud. No radio stations, podcasts or audiobooks. PadSpan itself stores nothing of it and signs in to no music service: every list is asked from Music Assistant when the card shows it. Cover pictures are loaded by your browser from the address Music Assistant gives, which can be the music service's own picture server.
- **Nothing changes for any other player**, or for a house without Music Assistant: only Music Assistant players get the button.
- **The opt-in usage report only counts presses**: that the card was opened, that an item was started, that music was brought to a room. Never what was searched for or played. The report is still off unless you turn it on.
