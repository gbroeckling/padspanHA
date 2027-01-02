# Less memory for Bluetooth signal readings

### Changed
- **Bluetooth updates use less memory, especially near a busy street.** Each update can now reuse the signal samples already in memory for each device and receiver. Home Assistant has less to copy each poll, and the readings used to place devices stay the same (#91, #118).
