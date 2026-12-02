# The same robot features for every robot vacuum

### New
- **Cleaning presets on a Roborock, Ecovacs or a robot running Valetudo over MQTT.** Where its Home Assistant integration has Home Assistant's own room cleaning, a preset of your rooms now cleans just those rooms: PadSpan asks Home Assistant to clean the areas of the same names. The robot's rooms must be tied to your areas in Home Assistant (the robot's settings there); the card says so if they are not. The first such clean on a kind of robot asks you once before it goes. Full house is unchanged.
- **How far the clean has got, for more robots.** The Atlas's percentage now also comes from a progress or cleaned-area sensor on the robot's device (Roborock, Ecovacs, Valetudo over MQTT), and for a robot running Valetudo at its address from its own clean statistics, read at most every 30 seconds while it cleans.
- **A Roborock's or Ecovacs's map picture on its card.** Where the robot has no map camera, the map image Home Assistant shows for it is used for the card's picture. Importing a map still needs a map camera.
- **A robot running Valetudo at its address gets the card's newer parts:** its own Home Assistant vacuum, where there is one, for its own settings, and its map drawn from the map PadSpan already reads.
- **Valetudo over MQTT: the Beacon improvement program.** "What works with this robot" now lists it, with the same step as room location runs and Wi-Fi: give the robot's own address.
- **Furniture after a clean for a robot running Valetudo at its address.** Its map is read for Furnish when a clean ends, as it is for robots through Home Assistant.

### Changed
- **The same start rule for every robot.** A room location run on a robot running Valetudo at its address now starts only with the robot on its dock and 40 % battery or more, as on every other robot. A robot left off its dock is asked to go back first.
