# Voice control through Alexa

Studio Panel Lab can hand supported commands to Alexa for devices, groups and scenes already available to the same Alexa account. These devices do not need a dashboard slot. Use the names Alexa knows; this does not import every device as an on-screen control. Device capabilities and Alexa name resolution still apply.

Open Studio Panel Lab first, then say the command. To explicitly address the skill, say “Alexa, ask Studio Panel Lab to …”. Home Assistant requests one tone from the originating Show when it accepts a command, then dispatches the action without waiting for the sound. A chime confirms acceptance. Delivery can lag behind a fast device. The existing dashboard return behaviour still applies.

## Reusable installation

This feature ships in the public Home Assistant integration, both skill handler packages and the English UK interaction model. It uses each installer's own registered Echo, Alexa Media Player connection and Alexa device names. No private device IDs, credentials or household configuration are required in the published code.

Follow the [smart-home handoff setup in the README](README.md#enable-alexa-smart-home-voice-handoff). Existing users must update the integration, handler and interaction model together; updating only the Home Assistant integration does not teach Alexa the new phrases. Home Assistant hosted installations update/restart the Skill Host app; Lambda installations deploy the handler. Both rebuild the Alexa model. Existing private shortcut intents must be retained when merging model changes.

## Short brightness commands

While the skill is listening, try “desk lamp twenty percent”, “desk lamp to twenty percent” or “desk lamp at twenty percent”. Use a whole number from zero to one hundred. For direct Home Assistant control, select the light in voice settings and give it a unique name or alias. The skill uses the spoken name and the direct brightness route only accepts lights.

Update the handler and rebuild the English UK model together. If Alexa misses a particular name, add that name to the `PANEL_LIGHT_NAME` slot type in your own model and rebuild. Check the phrase in the Utterance Profiler for `PanelLightPercentIntent` with the correct light and level. “Set desk lamp to twenty percent” remains available.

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

## Stopping a ringing alarm or timer

Say **“Alexa, stop”** on the Show that is ringing. You can also say **“Alexa, stop the alarm”** or **“Alexa, stop the timer”**. If Alexa passes the request to the skill, it checks the originating Show before using its usual camera or music controls. “Stop music” still targets your selected speaker. The existing UK model already includes these Stop phrases.

Install `alerts.py` with the updated integration and update the Skill Host together. Enable Alexa Media Player’s **Next alarm** and **Next timer** sensors for the registered Show. They must belong to the same Home Assistant device as the Show. The watcher and delayed voice returns give a due alert priority for up to three minutes, ending earlier when the sensor clears. For 12 seconds after a reported dismissal, a repeated bare “stop” leaves music alone. Recovery settings and YouTube holds still apply.

Alexa Media Player reports schedules. A due time alone cannot confirm what you hear. For up to five minutes after an active alert falls due, a matching Stop can forward one request to dismiss the ringing alert on that Show. This never calls the services that disable, skip or delete scheduled alarms. Missing or delayed sensor updates, Alexa voice routing and Alexa’s handling of text requests can affect the result. If needed, use the Echo’s own dismiss control.

For timers created by this running Skill Host, the skill also checks the [Alexa Timers API](https://developer.amazon.com/en-US/docs/alexa/smapi/alexa-timers-api-reference.html). It can cancel a single timer after Amazon confirms that it is ringing. The host remembers timer IDs in memory for that user and Show. A host restart clears those records.

## Limits and checking

A custom skill receives Alexa's recognised intent and slots, not an unrestricted recording or transcript that can be recovered for every unmatched sentence. The model contains many carrier phrases, while its open-ended device slot accepts names beyond the dashboard. This is broad coverage, not a promise to understand every possible sentence. Pronouns, ambiguous names and unsupported device actions can still fail in Alexa.

The automated handler tests cover command normalisation, native handoff for names absent from the dashboard, acknowledgements and input restrictions. Amazon's Utterance Profiler has also recognised trailing on/off, polite switching, colour, covers, temperatures, appliance stop and percentage examples. These recognition tests do not operate devices or prove every device capability. Check the physical Echo before publishing a deployment.

## Direct Home Assistant control

Open **Studio Panel Lab → Smart-home voice control** in the manager card. Choose **Home Assistant directly**, select the entities the skill may control, optionally add semicolon-separated aliases, and save. Changes apply immediately. **Add entities exposed to Alexa** imports the explicitly enabled Home Assistant Alexa exposure list; it cannot import devices that exist only in Alexa. Review the selected entities before saving. Names changed only inside the Alexa app cannot be read by this import; add those names as additional aliases. Existing groups retain their member behaviour.

Alexa remains the default for existing and public installations. Choose **Alexa** to retain that route. Direct mode never forwards a failed or ambiguous command to Alexa. It matches selected entities' friendly names, entity IDs, Home Assistant aliases and additional aliases. A repeated name must be made unique. Missing or unavailable entities and unsupported actions return an explanation without sending a device command.

Direct control supports covers, lights, switches, helpers, scripts, scenes, buttons, fans, climate, media players, vacuums, humidifiers, automations and locking. Unlocking and disarming remain excluded. Percentage commands use e.g. “set office lights to 50 percent”. Read-only entities can be selected but do not gain actions. Existing registered-display authentication and `allow_voice_smart_home: true` remain required. Settings are administrator-only and persist in Home Assistant storage.

Install `direct_voice.py` alongside `__init__.py`; update the manager and skill handler together, check the Home Assistant configuration and restart Core once. Both Lambda and local-app hosting use the same public handler. Selecting this provider avoids the Alexa smart-home relay; speech recognition still uses the Alexa custom skill.

Direct commands retain the visual skill session. The integration validates the target and service before requesting a tone and checks every step of a routine first. Direct-mode errors explain the problem while retaining the dashboard. The Alexa provider still ends the session so Alexa can handle its relayed request.

## Targeted speaker volume in direct mode

For “volume down on the dot” or another named speaker, select that speaker’s Home Assistant media_player entity in Smart-home voice control and add any spoken aliases you use, including “the dot” if appropriate. The Alexa exposure import alone may omit Echo speakers, even when Alexa can control them natively. Targeted volume uses the selected speaker; untargeted “volume down” uses the display’s configured playback speaker. Confirm that the target speaker’s reported volume changes. This configuration does not change Spotify or other music handoffs.

## External YouTube

Say “YouTube play Bluey” or “play Bluey on YouTube”. See [YouTube setup](YOUTUBE.md) for manual dashboard-return routines and optional presence-based return. YouTube setup leaves [per-Show music routing](README.md#enable-voice-music) unchanged.

Say “camera”, “doorbell camera”, “show camera”, or “show doorbell camera” while Studio Panel Lab is active to open that Echo Show’s configured camera full-screen. From outside the skill, say “Alexa, ask Studio Panel Lab to show camera”. These singular aliases do not add or change Alexa routines; plural “cameras” is left available for existing routines.

Say “dashboard”, “home”, “exit”, or “close camera” in the skill to close the expanded camera and return to Room on that Show.
