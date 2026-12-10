# YouTube outside Studio Panel Lab

Say “Alexa, YouTube play Bluey” or “Alexa, play Bluey on YouTube” while Studio Panel Lab is open. The skill opens YouTube in the external browser with the requested title. The browser and YouTube control playback and may require a tap to allow autoplay.

YouTube is held open until you explicitly ask to return. A paused video or a missing dashboard heartbeat is not a reason to reopen Studio Panel Lab. Update the integration, skill handler, interaction model and recovery blueprint together; an older watchdog without the YouTube condition can still interrupt external playback.

## Recommended Alexa routines

Create a routine in the Alexa app with the voice trigger **dashboard home** and the custom action **open Studio Panel Lab**. Choose the Echo that should respond, or **the device you speak to** if that option is offered. You can make a second routine with the trigger **exit** and the same action. Alexa may reserve or reinterpret short phrases; test each routine on your Echo and use “dashboard home” if “exit” does not trigger it reliably.

You can always say **Alexa, open Studio Panel Lab**. Opening the dashboard explicitly clears the YouTube hold for that Echo only. Do not schedule a routine that periodically opens the dashboard while YouTube is active.

## Optional occupancy return

The public default does not assume any presence sensors. Advanced installations can configure their own sensor list and recovery automation for each registered Echo. When enabled, every configured sensor must report off continuously for 510 seconds before the dashboard is reopened. Presence, missing sensors, unknown and unavailable states reset the timer. A Home Assistant restart conservatively starts a new observation interval while retaining the hold. Never copy another household's entity IDs.

Configure optional presence return in `/config/studio_panel_lab_youtube.json`, using only your own registered Echo and entity IDs, then restart Home Assistant:

```json
{
  "media_player.example_echo": {
    "sensors": ["binary_sensor.example_presence"],
    "recovery": "automation.example_display_recovery"
  }
}
```

List every room presence sensor that must be clear. Omit a room from this file to retain manual return for that Echo. `recovery` is the existing display-recovery automation, which is temporarily disabled during YouTube and restored only if it was previously enabled. The updated recovery blueprint also checks the persistent hold sensor. Other automations that reopen the skill must use the same hold condition.

## Doorbell priority and replay prevention

A configured doorbell takeover interrupts the external-video hold on its target Echo only. After the camera duration, it returns to the configured dashboard instead of resuming the old video. Other Echo sessions remain independent. The launch command is sent once with a fresh request; restoring the saved launch screen does not automatically open its old video. The on-screen Open YouTube button remains available for an intentional retry.

Named launch routing, destination validation, session persistence, optional vacancy timing, manual return and doorbell priority have automated coverage. Actual autoplay is controlled by the Echo browser and may require a tap. The unsolicited playback report led to a replay safeguard, but its exact device-side trigger has not been conclusively reproduced.
