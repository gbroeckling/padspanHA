# One name on a crowd of addresses stays one small device

### Fixed
- **A crowd of passers-by under one name no longer grows one device without end.** Some services advertise from every phone that passes on a new throwaway address each time, and ESPresense gives them all one name (such as `sd:0xfef1`). PadSpan grouped them by that name into one device and carried every address it had ever seen, thousands of them, through each update and into every snapshot. A device now keeps its 96 most recent addresses, the same limit the object history already had, which is a full day for a phone that changes its address every 15 minutes. Ordinary devices are not affected. With Help improve PadSpan on, the report counts how often the limit is reached. Thanks @SouLLeSS313 (#91).

### New
- **Ingest rules can hide a device by its advertised name.** For something whose address, key and maker all change but whose name stays the same, add `"names": ["sd:0xfef1"]` to an ingest rule's `match`. The name has to match exactly (case does not matter), and as with every rule, nothing is deleted. Thanks @SouLLeSS313 (#91).
