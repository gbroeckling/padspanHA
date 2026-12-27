# The 3D house: a motion sensor's marker stays by its sensor

### Fixed
- **In the 3D house, a motion sensor's marker is no longer drawn rooms away from its sensor.** A lit motion marker moves a little so it does not cover a room's name or a temperature reading. Since 0.38.372 it could move as far as it liked when the whole house was in view: on a wall screen a Pantry sensor's marker stood almost 5 m away in the Living Room, with only a thin dashed line back, so the sensor looked as if it had been moved. It now stays within 1.6 m of its sensor, as it did up to 0.38.371; where nothing that near is clear, it stays put. Nothing saved was ever changed: every sensor's place on the map is where you put it.
