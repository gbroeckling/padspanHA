# The robot's floors and doorways, for every robot

### New
- **Doorways and openings for any robot vacuum.** A Dreame or MOVA robot's map lists its doors. For any other robot, PadSpan now finds them on its map: along each wall two rooms share, where the robot reached floor right across the wall line, it drove through. **Doorways and openings** in Furnish uses the robot's own list first and these after.
- **The robot's card says where its map goes in 3D.** Under **Setup and results**, **In 3D** points to Furnish's **From the robot's map**. For a robot that keeps photos of what it finds on the floor, **Photos of what it finds, for each floor's colour** switches them on or off on the robot. Those photos go through the robot maker's cloud; PadSpan sends them to your AI only when you ask, in Furnish.

### Changed
- **Rugs, tuned on a house with rugs and no carpet.** The robot's rugs show the first time PadSpan reads its map, with no second clean to wait for. A big area rug (14 or 16 m²) is no longer dropped as too big for furniture, and a speck under 0.3 m² is left out. Only a carpet covering nearly all of its room (85 % or more) counts as that room's fitted carpet. A bath mat over half the floor is a rug.
