# An alarm that reached nobody shows in Home Assistant

### Fixed
- **An alarm is never counted as sent when nobody got it.** Home Assistant skips a notification target that is unavailable, and says nothing. A leak, smoke, gas or carbon monoxide alarm sent there reached nobody, and PadSpan took it as told and never said it again. Now PadSpan first asks whether a target can take the notice. When no target could, the alarm shows in Home Assistant's own notifications, which only the people of the house see. The same goes for the robovac's beacon that fell off and for Vacation Mode turned off. No other phone or mailbox is sent it instead. Where every target is up, nothing changes.
- **A notice to an unavailable target counts as not sent.** This is for a Follow alert, a guest's notice, Yesterday at home and Tell a person. Each is logged as not sent, and nothing stands in for the target. Follow's Send Test now says that nobody got the test, where it used to say "Test sent".
