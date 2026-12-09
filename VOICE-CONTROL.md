# Voice control through Alexa

Studio Panel Lab can hand supported commands to Alexa for devices, groups and scenes already available to the same Alexa account. These devices do not need a dashboard slot. Use the names Alexa knows; this does not import every device as an on-screen control. Device capabilities and Alexa name resolution still apply.

Open Studio Panel Lab first, then say the command. To explicitly address the skill, say “Alexa, ask Studio Panel Lab to …”. The skill plays its configured acknowledgement, hands the request to Alexa, and uses the existing dashboard return behaviour. A chime confirms that the request was queued; it does not establish that the device changed state.

## Reusable installation

This feature ships in the public Home Assistant integration, both skill handler packages and the English UK interaction model. It uses each installer's own registered Echo, Alexa Media Player connection and Alexa device names. No private device IDs, credentials or household configuration are required in the published code.

Follow the [smart-home handoff setup in the README](README.md#enable-alexa-smart-home-voice-handoff). Existing users must update the integration, handler and interaction model together; updating only the Home Assistant integration does not teach Alexa the new phrases. Home Assistant hosted installations update/restart the Skill Host app; Lambda installations deploy the handler. Both rebuild the Alexa model. Existing private shortcut intents must be retained when merging model changes.

## Phrase families

Replace X with an Alexa device/group/scene name. You can precede these forms with “please”, “can you”, “could you”, or “would you”. A final “please” is removed before dispatch.

| Action | Common forms |
| --- | --- |
| Power on | turn on X; switch on X; turn X on; switch X on; power X on |
| Power off | turn off X; switch off X; turn X off; switch X off; power X off |
| A setting | set X to a value; adjust X to a value; change X to a value; make X a colour; put X on/off |
| Brightness | dim X; brighten X; set X to fifty percent; increase X; decrease X |
| Covers | open X; close X; shut X; raise X; lift X; lower X; pull up X; pull down X; stop X |
| Temperature/fan settings | set X to twenty one degrees; increase X; decrease X; reduce X; turn X up/down |
| Appliances | start X; stop X; pause X; resume X; activate X; deactivate X |
| Scenes and native routines | run X; activate X |
| Lock | lock X |
| Speaker volume | volume up/down; volume up/down on X; turn the volume up/down on X |
| Desires | I want X to open; I would like X to be closed; I need X off; I want to turn off X |

Alexa converts some spoken values into symbols such as “21°” or “50%”. The handler normalises these before forwarding. One action is accepted per request. Existing exclusions on unlocking, disarming and chained commands remain.

Saved Studio Panel Lab routines keep “run routine NAME” and their existing shortcut phrases. Music, timers, camera, dashboard navigation and screen controls retain their own intent paths.

## Limits and checking

A custom skill receives Alexa's recognised intent and slots, not an unrestricted recording or transcript that can be recovered for every unmatched sentence. The model contains many carrier phrases, while its open-ended device slot accepts names beyond the dashboard. This is broad coverage, not a promise to understand every possible sentence. Pronouns, ambiguous names and unsupported device actions can still fail in Alexa.

The automated handler tests cover command normalisation, native handoff for names absent from the dashboard, acknowledgements and input restrictions. Amazon's Utterance Profiler has also recognised trailing on/off, polite switching, colour, covers, temperatures, appliance stop and percentage examples. These recognition tests do not operate devices or prove every device capability. Check the physical Echo before publishing a deployment.
