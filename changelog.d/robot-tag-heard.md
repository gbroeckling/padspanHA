# The tag on the robot is heard when it sends the same packet every time

### Fixed
- **The robot's card says the tag on the robot is heard when the tag sends the same packet every time.** Home Assistant passes on only packets that change, so such a tag showed as last heard many minutes ago while every receiver heard it.
