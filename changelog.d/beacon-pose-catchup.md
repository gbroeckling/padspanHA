# A beacon reading no longer leaves the robot paused

### Fixed
- **A beacon reading left the robot paused, for good.** When the Beacon program paused a clean for a reading, it took the robot's last reported position as where it stood. On a Dreame robot that position can be a few seconds old, so the first one reported after the robot stopped looked like a move of more than 30 cm, "someone has the robot", and PadSpan let go without resuming it; the clean stood paused until someone pressed Resume. Now the first position reported in the 6 seconds after the pause shows is where the robot stopped, and only a move from there lets go.
