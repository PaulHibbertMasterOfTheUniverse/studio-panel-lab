# Studio Panel Lab

A native Echo Show dashboard for Home Assistant. Use your own private Alexa development skill to control selected lights, switches and covers, run Home Assistant scripts, open a camera and browse Spotify playlists. You can register more than one Echo and customise each display separately.

This repository is the **manual setup baseline**. Start with one Echo and one light. The new-account enrolment workflow still needs a clean-account test. The QR pairing trial is a separate project and does not form part of these instructions.

| What to install | Where it is |
| --- | --- |
| Alexa skill | `skill-package/` and `lambda/` |
| Home Assistant skill host | `studio_panel_skill/` |
| Home Assistant integration | `custom_components/studio_panel_lab/` |
| Home Assistant manager card | `frontend/manager.js` |
| Per-Echo recovery | `home_assistant/blueprints/display_recovery.yaml` |
| Optional Spotify speaker safeguard | [Automation blueprint](home_assistant/blueprints/spotify_speaker_guard.yaml) |
| Guided setup | [INSTALL-WITH-CHATGPT.md](INSTALL-WITH-CHATGPT.md) |

## Short light commands (integration and Skill Host 0.3.20)

With the skill listening, say **“Alexa, desk lamp twenty percent”**. You can also say “desk lamp to twenty percent” or “desk lamp at twenty percent”. Use the name or alias of a light you have selected for voice control. Your existing “set” and “turn” commands still work.

[Upgrade the handler and rebuild the English UK interaction model](MIGRATION.md#upgrading-to-0320). See [short brightness commands](VOICE-CONTROL.md#short-brightness-commands) for tips on names Alexa misses.

## Stopping alarms and timers (integration and Skill Host 0.3.19)

When your Echo Show rings, say **“Alexa, stop”**. If the skill receives the command, it checks that Show for a due alarm or timer before using the music speaker or closing the camera. Dashboard recovery waits for the alert to clear for up to three minutes. “Stop music” still targets your selected speaker.

Enable **Next alarm** and **Next timer** in Alexa Media Player for each Show. See [how dismissal works and its limits](VOICE-CONTROL.md#stopping-a-ringing-alarm-or-timer) and [upgrading to 0.3.19](MIGRATION.md#upgrading-to-0319).

## Earlier voice acknowledgements (integration and Skill Host 0.3.18)

Studio Panel Lab now requests a tone on the Echo Show that heard you as soon as it accepts a smart-home, routine or music command. The action starts without waiting for the sound to play. Your chosen music speaker and per-Show chime switches stay the same. See [how acknowledgements work](#echo-show-acknowledgements) and [upgrading to 0.3.18](MIGRATION.md#upgrading-to-0318).

## Room music speakers (integration 0.3.17)

Choose a music speaker for each Show in **Edit layout → Playback and volume**. Skill requests use that Show’s selected Alexa speaker. Acknowledgements and the dashboard stay on the Show. Alexa can also answer music requests directly. An [optional Spotify automation](#correct-spotify-playback-after-a-native-alexa-request) checks for a recent request on the chosen Show before moving playback. See [upgrading to 0.3.17](MIGRATION.md#upgrading-to-0317).

## Recovery alerts (integration 0.3.16)

Each Show sends one alert per unresolved launch failure to each selected phone. Reconnecting, restarting Home Assistant or entering the room can trigger another recovery attempt without repeating the same alert. The message explains whether the guard skipped the retry or both attempts timed out. A fresh foreground report dismisses that Show's Home Assistant notice and asks the Companion app to clear its matching alert. Other Shows and connection outages have separate alerts.

The guard gives a dashboard up to 12 seconds to return from the background after a voice request before starting a new launch. Background reports cannot extend this window or confirm a launch. See [upgrading to 0.3.16](MIGRATION.md#upgrading-to-0316). The Skill Host stays at 0.3.15.

## Dashboard return (integration and Skill Host 0.3.15)

“Volume up” and “volume down” keep the current page on the originating Echo Show and refresh its volume slider. Missing speaker data or a failed adjustment produces an error with the dashboard still open. A display refresh failure cannot repeat the adjustment.

The integration now passes foreground reports directly to the recovery guard. A startup check and the recovery blueprint share the same launch attempt. An occupied room can receive one guarded retry if Alexa misses the first launch. See [upgrading to 0.3.15](MIGRATION.md#upgrading-to-0315) and the [dashboard return checks](AGENTS.md).

## First Echo registration correction (integration 0.3.14)

The manager now distinguishes a display checking in from a display being registered. On a fresh installation the first Show can appear in both the main status sensor and discovery; this previously hid it from the registration dropdown. Only an explicit binding reported by the integration now removes a display from discovery. Existing registered displays, layouts and recovery settings are preserved.

**Upgrade:** update the integration folder and `frontend/manager.js` together, check the Home Assistant configuration and restart. Refresh the manager resource URL to `/local/studio-panel-lab-manager.js?v=0.3.14`. Open the skill and wait for a fresh report, then register your configured default Echo first. Already-registered Shows disappear from discovery after their next check-in. This release also includes the optional 0.3.13 cloudhook transport below; switching endpoints is optional.

## Nabu Casa skill transport (integration 0.3.13)

Nabu Casa subscribers can now use a cloud webhook to deliver Alexa requests to the same local Skill Host. This provides an alternative when Alexa cannot reach the normal remote-access endpoint, even though the public health check succeeds. Amazon signature, timestamp and skill-ID verification and the request-size limit remain mandatory. The normal HTTPS endpoint remains available.

**Upgrade:** replace the integration folder, check the configuration and restart Home Assistant. In Settings → Home Assistant Cloud (Home Assistant Link on some releases) → Webhooks, enable **Studio Panel Lab Alexa skill** and copy its generated cloud URL privately. Set that URL as the existing skill's default HTTPS endpoint, using the trusted certificate-authority option; review regional overrides. Keep the existing public Home Assistant address in the private connection file for dashboard and audio access. Do not publish the generated webhook URL. No Skill Host update, model rebuild, re-pairing or layout changes are required. See [MIGRATION.md](MIGRATION.md) for verification and rollback.

The reference installation passed an isolated takeover test on both Shows: both opened the camera and reported Room again by 41 seconds with a 30-second timer. All original trigger settings were restored. This addresses failed request delivery; it does not change the takeover timer or prove the cause of every endpoint outage.

## Person-triggered camera takeover (integration 0.3.12)

The doorbell settings now offer independent **Doorbell pressed** and **Person detected** checkboxes. Select either or both, and choose your own person-detection binary sensor. A new off-to-on person detection opens the same full-screen camera with your configured targets, zoom, duration and return page; another selected trigger restarts the timer. Existing installations remain doorbell-only until person detection is enabled.

**Upgrade:** update the integration and copy `frontend/manager.js` to your manager resource, check the Home Assistant configuration and restart Home Assistant. Refresh the manager resource version to `/local/studio-panel-lab-manager.js?v=0.3.12` so the new controls appear. Skill Host stays at 0.3.9; no Alexa code update, model rebuild or re-pairing is needed. The reference installation has both options enabled and its GUI save/reload verified; a physical person-arrival test remains outstanding.

## Recovery confirmation correction (integration 0.3.11)

A successful foreground dashboard check-in now immediately confirms its pending launch and clears that display's launch-failure pause. Previously the 30-second recovery check could miss a successful check-in if the dashboard had already moved into the background, causing a false failure notification after 90 seconds. Background and hidden reports cannot confirm a launch; connection-outage handling and protection against repeated failed launches remain in place.

**Upgrade:** replace the integration folder with 0.3.11, check the Home Assistant configuration, and restart Home Assistant. The Skill Host app remains at 0.3.9. No model rebuild, re-pairing or layout changes are required.

## Playlist dashboard return (integration 0.3.10)

Voice play and shuffle requests now explicitly reopen Studio Panel Lab on the registered Echo after handing music to Alexa. Previously they relied on the recovery watchdog; a paused watchdog could leave the Echo on Alexa Home. The music return uses the same three-second reopening delay as other native handoffs and respects an active YouTube hold. This corrects the skipped return step; it cannot guarantee that Amazon accepts every launch command.

**Upgrade:** replace the integration folder with 0.3.10, check the Home Assistant configuration, and restart Home Assistant. The Skill Host app remains at 0.3.9. No interaction-model rebuild or re-pairing is needed for this integration-only fix. Existing display settings and music targets are retained.

## Echo Show acknowledgements

With the local Skill Host and Alexa Media Player notification service available, the integration sends the acknowledgement to the registered Echo Show as soon as it accepts a smart-home or music command. The original skill reply tone is suppressed to avoid duplicates. Music keeps its short playback tone. Smart-home actions use the louder routine tone. The existing per-display **Music chime** and **Smart-home chime** switches still apply. Audio uses the Show’s own current volume; the integration does not change music speaker selection or force a volume on every request.

After validation, the integration starts the tone request before dispatching the action. It does not wait for the sound to finish. A chime means the command was accepted. A device can still fail or respond faster than Alexa delivers the sound. The native Alexa handoff keeps its 0.35-second gap. On the legacy hosted-skill route, or without the notification service/public HTTPS address, the original skill-response acknowledgement remains the fallback.

To upgrade, update the integration and Skill Host together. Check the Home Assistant configuration, restart Home Assistant and rebuild the Skill Host app. Keep your existing private connection, skill ID, registrations and layouts. No Alexa interaction-model rebuild or re-pairing is needed. For the legacy hosted route, keep **Check the local Skill Host app** disabled in recovery settings as documented below.

## Room-specific routines and restart recovery (0.3.8)

In **Recovery protection and phone alerts**, select the recovery automation for each registered Echo. The integration supervises those enabled automations after Home Assistant starts and whenever the Echo reconnects. Startup allows 90 seconds for cloud and Alexa connections to settle. Optionally select a room presence sensor: an off-to-on change gives that room one fresh recovery attempt if a previous launch went unconfirmed. Existing YouTube holds and automation on/off switches are respected. An unconfirmed launch can receive one guarded retry as described below. Once attempts are exhausted, the integration pauses periodic requests and alerts your selected phones. Amazon or network outages can still prevent a dashboard opening; the manager reports that failure rather than promising an always-visible screen.

In **Manage routines**, choose **Run on** for a room-specific routine. Save the same phrase separately for each Echo, with its own Home Assistant actions. Leave **All Echo Shows (shared)** only for actions intended to be shared. An exact Echo match takes priority; a phrase assigned to another Echo fails without running a different room's version or handing it to Alexa. Known local routines also take priority when Alexa matches a broad run/start/activate command.

**Upgrade:** update the integration, manager and Skill Host app (or Lambda handler), restart Home Assistant and the host, then refresh the manager resource as `/local/studio-panel-lab-manager.js?v=0.3.8`. Reimport the recovery blueprint. Choose each recovery automation and optional presence sensor in the manager, and assign existing room-specific routines to their intended Echo. Existing shared routines stay shared until edited; no automatic guesses are made about rooms. Saved layouts, controls, cameras, doorbell settings and acknowledgement preferences are retained. For the recovery and room changes alone, no interaction-model rebuild or pairing reset is needed. For the additional playlist phrases, merge and build the supplied model. If an older model contains `MusicRelayTestIntent`, remove its generic music samples that duplicate `PlayPanelMusicIntent`; keep only a distinct test phrase such as “test music relay for {MusicQuery}”. Duplicate music patterns can make Alexa return a fallback instead of playing music. Preserve your other personal intents.

**Alexa routine collisions:** an Alexa app routine using the same spoken trigger can intercept the request before Studio Panel Lab receives it, even while its dashboard is visible. Disable that conflicting Alexa routine or give it a different trigger. To test the skill route explicitly, say “Alexa, ask Studio Panel Lab to run routine chill out mode.” The skill does not receive arbitrary speech unless Amazon routes it to the skill.

**Presence lighting:** the dashboard recovery feature only reopens the dashboard; it does not turn room lights on. Keep room-lighting automations separate, honour a room-specific mode helper in main-light conditions, and restore ambient lights independently of the main light's current state. A failed or offline ambient device should not prevent the remaining scene actions.

## Music status and photo recovery (0.3.8)

The play/pause button follows the configured Spotify speaker. When Spotify's playback API lags behind Home Assistant for the same speaker and track, the current Home Assistant state takes priority. Different speakers and tracks are kept separate. Voice music requests include playlist phrasing; the upgrade note above explains how to remove legacy duplicate music samples.

The photos page retries a failed provider and rebuilds the slideshow when images become available again. This does not start or repair an offline external photo service; its server must be running and reachable.

YouTube's external-page hold and optional room-vacancy return remain supported: playback or a paused video does not release the hold. With room sensors configured, all must remain clear for 510 seconds before the dashboard returns. Explicit dashboard requests and configured doorbell takeovers can also return the display. See [YouTube setup](YOUTUBE.md).

## Quiet recovery protection (integration 0.3.7, updated in 0.3.8)

Automatic recovery now checks the local Skill Host and the public HTTPS Home Assistant connection before asking Alexa to reopen a dashboard. If either is unavailable, reopening pauses silently. One Home Assistant notification and one alert to each selected Companion phone explain the problem. Silent checks continue every 30 seconds; two successful checks clear a connection pause automatically. Your recovery automation stays enabled or disabled exactly as you left it.

If a dashboard has not checked in 90 seconds after a launch, Studio Panel Lab tries once more on the next recovery check only when recovery is enabled, the configured room sensor confirms occupancy, the Show is idle, the connection passes a fresh check and there is no YouTube hold. Without confirmed occupancy there is no extra launch. If the second attempt also goes unconfirmed for 90 seconds, recovery pauses for that Show and alerts the selected phones once. A fresh foreground report clears the launch pause automatically. When Amazon's launch path cannot be checked silently, open the skill yourself or press **Retry recovery** once after resolving it. The manager displays the reason and links phone alerts back to the display page. Notification delivery depends on your phone and internet connection; the Home Assistant notification remains available locally.

**Existing users:** update `custom_components/studio_panel_lab/` and `frontend/manager.js`, restart Home Assistant, and refresh the manager. In Settings → Dashboards → Resources, change the manager resource version to `/local/studio-panel-lab-manager.js?v=0.3.8` if the new controls do not appear. Reimport `home_assistant/blueprints/display_recovery.yaml` so existing blueprint automations use `studio_panel_lab.recover_display`. If you wrote your own keep-alive automation, replace only its `media_player.play_media` launch with:

```yaml
action: studio_panel_lab.recover_display
data:
  echo_show: media_player.your_echo_show
```

Keep your existing triggers, conditions, YouTube holds and per-Echo mapping. All automatic recovery launch paths must use this action to receive protection. In the Lab manager choose **Recovery protection and phone alerts**, select your phone, and save. The public address is detected from Nabu Casa or Home Assistant's external URL; override it only if your skill uses a different HTTPS Home Assistant address. Leave **Check the local Skill Host app** enabled for local hosting; disable it for the older AWS Lambda route. Lambda-specific launch failures are caught by the missing-check-in protection, not by the local host health check. For the 0.3.7 protection alone, no skill handler update, Alexa model rebuild or re-pairing is required; 0.3.8 also needs the handler update described above. The fixed public health endpoint returns readiness only, never your settings, device IDs or credentials.

## Update 0.3.6 — camera voice commands

With Studio Panel Lab open, say “camera”, “doorbell camera”, “show camera”, or “show doorbell camera” to open the configured camera full-screen on the Echo Show you address. “Dashboard”, “home”, “exit”, and “close camera” return to Room. Existing plural “cameras” Alexa routines are left unchanged. Outside the skill, say “Alexa, ask Studio Panel Lab to show camera”.

Existing users must update both the Home Assistant skill app and the Alexa interaction model, then build the model. Keep any personal intents when adding `OpenPanelCameraIntent` and `OpenPanelDashboardIntent` from the supplied model. This update does not require changing saved display settings or routines.

## Update 0.3.5

This release also prevents the saved YouTube launch screen from automatically replaying a video when Alexa rebuilds it. Doorbell takeover takes priority over an external-video hold, then returns to the configured dashboard. A brief Alexa home-screen transition can occur while the skill reopens. Full-screen doorbell takeover was physically confirmed on the Dining Room Echo; both Echos subsequently reported Room. The cause of the earlier unsolicited video incidents has not been conclusively reproduced.

YouTube can open externally by title: “YouTube play Bluey” or “play Bluey on YouTube”. The public default holds YouTube open until you explicitly reopen Studio Panel Lab. Update the integration, skill handler, interaction model and recovery blueprint together. We recommend Alexa routines for “dashboard home” and “exit” with the custom action “open Studio Panel Lab”. See [YouTube setup and return controls](YOUTUBE.md). Optional room-presence return uses your own sensors; no household sensors are assumed or bundled.

## Update 0.3.4

Smart-home voice commands can now use Home Assistant directly or retain the Alexa relay. Open **Smart-home voice control** in the manager to choose the provider, select entities, import the Home Assistant Alexa exposure list, and add aliases. Alexa remains the default for existing installations. Direct mode never forwards failed or ambiguous commands to Alexa.

Update the integration folder, manager JavaScript and Skill Host app (or Lambda handler) together. Restart Home Assistant once and change the manager dashboard resource version to refresh its cache. Entity selections and aliases persist across restarts. Names changed only inside the Alexa app are not available to Home Assistant; add those names as aliases in the manager. See [VOICE-CONTROL.md](VOICE-CONTROL.md#direct-home-assistant-control).

## Update 0.3.3

The camera preview now renews its signed stream link before its 15-minute expiry, so it can keep playing while the Room dashboard stays open. Renewal runs only for the visible Room preview; full-screen camera playback and background apps keep their existing behaviour. Failed renewal requests retry with a delay.

Update and restart the Skill Host app, or replace the Lambda handler if you use that route. No integration update, Alexa model rebuild, re-pairing or layout reset is required for this fix. The local Echo preview stayed live for at least 45 minutes after installation; automated checks cover link renewal, retry delays and page isolation. YouTube uses a persistent hold with optional room-vacancy return; see [YouTube setup](YOUTUBE.md).

## Update 0.3.2

This update adds broader Alexa smart-home command wording and an artist line below the Spotify song title. Existing dashboard settings, layouts, permissions, routines and recovery behaviour are retained. YouTube holds and optional room-vacancy return are retained; see [YouTube setup](YOUTUBE.md).

Update the integration and Skill Host app (or Lambda handler), and merge/rebuild the English UK interaction model to receive the additional phrases. Preserve any private shortcut intents when merging. See [VOICE-CONTROL.md](VOICE-CONTROL.md) for setup and supported wording. No re-pairing or layout reset is required.

## What you need

- A running Home Assistant installation and an Echo Show. Use the same Amazon account for the Echo and the Alexa Developer Console.
- An HTTPS Home Assistant address the Alexa-hosted backend can reach. Use your existing Home Assistant Link address or an existing HTTPS reverse proxy. For a LAN-only Home Assistant, see [Home Assistant remote access](https://www.home-assistant.io/docs/configuration/remote/).
- An Alexa Media Player entity for the Echo Show in Home Assistant. The manager and watchdog use it when they need to open or restore the skill.

## 1. Install the Home Assistant integration

Download the repository ZIP from **Code → Download ZIP**. Copy **the whole** `custom_components/studio_panel_lab` folder into Home Assistant’s `config/custom_components/` folder. Generate a random key locally, for example with `openssl rand -hex 32`. Add it to `secrets.yaml` under `studio_panel_lab_key`.

Add the following to `configuration.yaml`. Replace the example entity ID with the **Echo Show** media player entity. If you already have a `studio_panel_lab:` block, merge the settings into it.

```yaml
studio_panel_lab:
  key: !secret studio_panel_lab_key
  echo_entity: media_player.your_echo_show
```

Check the configuration and restart Home Assistant. Copy `frontend/manager.js` to `config/www/studio-panel-lab-manager.js`. Add `/local/studio-panel-lab-manager.js` as a JavaScript module in **Dashboard resources**. Add a manual card on a dashboard you use as an administrator:

```yaml
type: custom:studio-panel-lab-manager
default_echo: media_player.your_echo_show
```

## 2. Host the Alexa skill on Home Assistant

Existing Alexa-hosted installations should follow [MIGRATION.md](MIGRATION.md), keeping their existing skill and model. New installations use the **Studio Panel Lab Skill Host** Home Assistant OS app and an HTTPS endpoint, rather than creating an Alexa-hosted skill. No separate AWS account is required.

1. In the Alexa Developer Console, create a Custom skill with English (UK), choose your own hosting, and keep its skill ID. Import `skill-package/interactionModels/custom/en-GB.json` in the interaction model JSON editor. Enable APL, build the model, enable the Timers permission if you use timers, and turn on Development testing.
2. Install and configure the Home Assistant app using the [migration guide's installation steps](MIGRATION.md#install-the-local-skill-host). Set its `skill_id` to your skill ID.
3. Create a private `private-connection.json` in the app configuration folder. Use the same random key as the Home Assistant integration, your public HTTPS Home Assistant address, and your Alexa owner fingerprint. For first-time enrolment, initially set `ownerFingerprint` to an empty string, launch the skill to display its demo, copy your own enrolment fingerprint from the app log into that field, and restart the app. Never place this file under `www` or in GitHub.
4. For Nabu Casa, use the cloud webhook setup above. Otherwise set the skill's HTTPS endpoint to your public Home Assistant URL followed by `/api/studio_panel_lab/alexa`, with the matching certificate type. Save the endpoint. The integration and app must be running before Alexa can call it.
5. Say “Alexa, open Studio Panel Lab” on each Echo, register its discovered display in the manager, and save its layout. Existing users keep their registered displays and layouts.

```json
{
  "base": "https://your-home-assistant.example",
  "key": "YOUR_STUDIO_PANEL_LAB_KEY",
  "ownerFingerprint": "YOUR_ALEXA_OWNER_FINGERPRINT"
}
```

For a new installation, the enrolment fingerprint is logged when the handler receives your first launch before a valid connection is loaded. Existing users should retain the value from their private connection file. The initial enrolment workflow must be checked on a clean account; the migration guide is the route for already paired installations.

## Recovery

Import `home_assistant/blueprints/display_recovery.yaml` into Home Assistant. Create one automation per Echo and select that Echo’s media player and its matching Studio Panel Lab display sensor. The automation reopens the skill if the display stops reporting or has not yet checked in after Home Assistant starts. To expose its switch in the manager, add a mapping under `recovery` on the card, from Echo media-player entity ID to recovery automation entity ID.

## Optional dashboard features

- **Quick buttons.** Under **Edit layout → Quick buttons**, select a lock, script, scene or input button. After selecting a lock, check **Lock**, **Unlock**, or both to grant those actions to this Echo and save the layout. Newly selected locks start with both boxes off. Previously configured YAML permissions remain the default for existing slots until you save them with explicit permissions. The button follows the lock’s reported state.

- **More room controls and shortcuts.** In **Edit layout**, choose existing lights, switches, covers or scripts. Add a label for each. Use the page controls to choose and reorder Room, Mac and Photos. Map computer actions to Home Assistant scripts that already work independently.
- **Camera.** Add `allow_camera_snapshot: true` under `studio_panel_lab:`, restart, then choose a camera in the display layout. The preview uses a snapshot and the live view needs a compatible Home Assistant camera stream and FFmpeg. Rotation, **Fisheye correction**, and **Fill preview** are per-display settings. Fisheye correction applies a fixed, mild lens correction to live video. Fill preview crops the preview tile to fill its frame. Check preview, fullscreen and return to preview before relying on it.
- **Spotify.** Install SpotifyPlus and set `spotify_entity` in the Home Assistant block and `spotifyEntity` in the private connection file. Registered displays use the per-display targets below. The legacy `spotify_device` / `spotifyDevice` and `media_entity` / `mediaEntity` settings still apply when no display is registered for the request. Restart Home Assistant after changing the integration settings.
- **Playback and volume per display.** In Studio Panel Lab Manager, open the Echo’s **Edit layout** and find **Playback and volume**. Both controls default to that Echo Show. Select separate media players for Spotify playback and the volume slider if needed. If the selected player has a different Spotify Connect name, enter that name or device ID in the override field. Save the layout and choose **Reopen on this Echo**.
- **Spotify transport.** Album artwork follows the active Spotify Plus track, even if it started outside the dashboard. Play resumes the session on the display’s configured Spotify speaker. The volume slider controls the separately configured volume speaker. Say “shuffle” followed by a playlist name, “next song”, “previous song”, “pause”, “play”, or “stop the music”. When the configured speaker is playing Spotify, voice pause and track skips can go straight to Spotify Plus. Other players use the Alexa relay.
- **Custom acknowledgement sounds.** The Home Assistant app bundles the four MP3s from `media/`. Add `"customAcknowledgements": true` to your private connection JSON and restart the skill host. Playback and volume use `padd_3.mp3`, lights use `scrshow.mp3`, blinds and curtains use `input_ok_4.mp3`, and routines use `processing3.mp3`. The existing per-display acknowledgement toggles still apply. For the wake tone, select the Echo in the Alexa app and enable **Sound → Request Sounds → Start of Request**.
- **Photos.** For already-hosted photos, the private file can take a `photos` array of HTTPS image URLs the Echo can load. An existing compatible private photo service can instead use `photo_service_url` and `photo_key` on the Home Assistant side. That service must implement the existing authenticated `/settings` and `/photo` API. The NAS provider itself is a separate deployment and is not included here.

The stock bridge only exposes explicitly configured controls and media entities. It does not ship a household-specific door lock, scene or NAS configuration. This package covers the native Alexa setup. The separate Silk website setup is outside this repository baseline.

## Troubleshooting

- **Skill absent or Alexa Home opens:** check the Amazon account, skill invocation name and Echo language. Use **Test → Development** and confirm that the matching locale was built.
- **Demo works but no display is discovered:** check the app’s private connection file, the Alexa fingerprint, key and HTTPS address. Look for connection errors in the skill logs and Home Assistant logs.
- **Dashboard closes:** check the matching display sensor and the watchdog’s Home Assistant Activity entries. Disable an older automation that reopens a competing dashboard on the same Echo while testing this one.
- **Camera becomes diagonal:** in **Edit layout**, select fixed **0°** rotation for an already upright camera instead of **Auto**. Auto allows FFmpeg to rotate the video using stream metadata; fixed rotation disables that automatic transform. Save/apply on every Show using that camera and allow the old stream connection to close before judging the result. Compare preview and full-screen video. Doorbell takeover retains the display’s rotation when it uses the same camera. Use another fixed angle only for a camera that is physically mounted sideways; this is a per-display setting, not a reason to rotate everyone’s camera.

## Voice controls

| Say this while Studio Panel Lab is open | What happens |
| --- | --- |
| **Alexa, play Fleetwood Mac** | A short chime confirms the request. The skill hands playback to the selected Alexa speaker and asks the originating Show to reopen the dashboard unless YouTube is being held open. |
| **Alexa, stop the music** or **Alexa, pause the music** | Requests stop or pause on the display's music speaker. The dashboard stays on or returns to the Show. |
| **Alexa, stop** | Ends the skill session. With voice playback enabled, Studio Panel Lab also asks the music speaker to stop. Recovery timing depends on the Echo and its automation. |
| **Alexa, set a timer for ten seconds** | Creates an audible Alexa timer without opening the countdown screen. Timers can run for up to two hours. |
| **Alexa, open YouTube** | Opens YouTube in the Echo's browser. Some Echo models or configurations may need you to select the on-screen button. |

### Voice control for dashboard devices

The skill can turn selected dashboard lights and switches on or off. For lights it can also set brightness. In **Edit layout**, choose a device and give it a unique spoken label, such as **Studio lights**. On that Echo, say **Alexa, turn on the studio lights**, **Alexa, set the studio lights to 40 percent**, or **Alexa, turn off the studio lights**. Each Echo uses its own saved layout. The dashboard stays open, and the integration uses the same permissions as its on-screen controls.

Successful light and switch commands play a short drumroll chime. Under **Studio Panel Lab → Displays**, use **Music chime** and **Smart-home chime** beside each registered Echo to control its acknowledgements independently.

### Enable voice music

To opt in, add `allow_voice_music: true` to your existing `studio_panel_lab:` Home Assistant configuration, check the configuration, and restart Home Assistant. Register the Echo in the manager. In **Edit layout → Playback and volume**, select an Alexa Media Player entity as the **Spotify playback target** to send that Show's voice play, shuffle and transport requests to a separate Echo. The volume slider has its own target. The chime and dashboard return stay on the Show that received the request.

If the selected Echo is unavailable, the integration declines Alexa relay requests. With the default layout or a Spotify-only player, Alexa text commands still go to the Show. Direct Spotify controls keep their configured destination.

For “play music on the Dot”, select an Echo Dot whose Home Assistant name includes the word “Dot”. The bridge removes the generic destination before relaying the request to that speaker. If it cannot confirm a Dot for this Show, it declines the request. Alexa can handle ordinary voice commands outside the skill independently. To test the skill route explicitly, say “Alexa, ask Studio Panel Lab to shuffle music”.

The bridge sends music requests as Alexa text commands through the Alexa Media Player integration. It checks requests and accepts them only for registered Echoes. Alexa interprets the final command. Leave voice music disabled if you do not want your skill to submit text-derived music commands to Alexa.

### Correct Spotify playback after a native Alexa request

Use this optional automation only if Alexa sometimes starts Spotify on the wrong Echo. The first few seconds may play there. This handles English replies like “Shuffling Jazz from Spotify” on the Show or “Jazz from Spotify playing on West Echo Dot” after “play music on the Dot”. It cannot change Amazon’s choice before playback starts.

1. Check that Alexa Media Player provides `alexa_media.get_history_records` with per-device timestamps, summaries and replies. SpotifyPlus must support `get_player_playback_state` and `player_transfer_playback`. Give the players unique Home Assistant names matching their Spotify Connect names. Use names ending in “Dot” for the Dot shortcut.
2. [Import the blueprint](https://github.com/PaulHibbertMasterOfTheUniverse/studio-panel-lab/blob/main/home_assistant/blueprints/spotify_speaker_guard.yaml) under **Settings → Automations & scenes → Blueprints**. Create one automation for the Show. Choose your Show, intended room speaker and SpotifyPlus account. Under **Players where music sometimes starts by mistake**, select the Show itself and only the other Dots you want checked. Leave the intended speaker out of this list.
3. On a new playback start, the automation waits three seconds and fetches up to five recent requests from that Show. Home Assistant may record this activity in the Alexa player’s attributes. The blueprint disables automation traces. Only enable it if you are comfortable with those history checks.
4. The latest request must precede playback by at most 12 seconds. For another Dot, both the generic Dot phrase and a reply naming that exact player are required. The automation checks the live Spotify session and the Echo again before one transfer. Missing evidence, paused playback, explicit room choices, duplicate player names and an already-playing destination prevent the transfer. It never launches the dashboard or replays the original voice command.
5. Check the destination and dashboard with your next normal request. Turn off this automation to disable automatic transfers independently of skill routing and recovery. Update its inputs if you change the room speaker.

Developer tests for the blueprint use PyYAML and Jinja2 alongside the existing Python test dependencies.

### Enable timers

In the Alexa Developer Console, verify that **Build → Permissions → Timers** is on for your imported skill. The first timer request may ask you to grant access in the Alexa app. Grant it and repeat the request. This feature creates timers through the skill. Alexa handles the expiration sound.

### Display recovery while watching YouTube

If the recovery automation reopens Studio Panel Lab while you are watching YouTube, temporarily switch off recovery for that Echo in Studio Panel Lab Manager. Turn it back on afterwards.

### Studio Panel Lab routines

In the Home Assistant manager, select **Routines → Manage routines**. Enter a trigger phrase and add one or more Home Assistant actions. You can control lights, switches, fans, covers and toggle helpers, press button helpers, or activate existing scenes and scripts. Actions run in the order shown.

On a registered Echo with the dashboard open, say **“Alexa, run routine Chill Out Mode”**, substituting your saved phrase. Update the integration, manager, skill code and English UK interaction model together. Rebuild the model and deploy the skill code once. Subsequent edits in the manager take effect without a rebuild.

The phrases **“chill out mode,” “sick mode,” “studio mode,”** and **“red alert”** also work without “run routine” when you save routines with those names. Set the actions in your own manager. Other names work with “run routine” followed by the saved phrase.

On a successful Home Assistant routine, the skill refreshes the current dashboard without asking Alexa to listen for a follow-up. Native Alexa handoffs still use their existing command and recovery flow.

### Doorbell takeover

Update the entire Home Assistant integration folder (including `doorbell.py`), `frontend/manager.js`, and the Alexa `lambda/index.js` together. Check the Home Assistant configuration and restart Home Assistant once; deploy the Alexa code and refresh the manager card. Subsequent doorbell settings changes take effect without another restart or skill rebuild.

In **Studio Panel Lab → Doorbell → Configure doorbell takeover**, tick **Doorbell pressed**, **Person detected**, or both. Choose a doorbell trigger for presses and a dedicated person-detection binary sensor for people (rather than general motion), then choose a camera and one or more registered Echo Shows. Set the zoom (100–200%, including 125%), display duration (5–300 seconds), and return dashboard (Room, Mac, or Photos). Each target must have a saved layout with that return page enabled. Camera access requires the existing `allow_camera_snapshot: true` option. Takeover is disabled until an administrator enables it.

A binary sensor or toggle helper triggers when it changes into the configured ringing state (usually `on`). An event entity triggers on each new event timestamp. Person detection triggers only on a new `off` → `on` transition; an existing detection at startup, unknown/unavailable recovery, and attribute-only changes do not trigger takeover. Existing installations retain doorbell-only triggering until person detection is selected. Disable your older doorbell automation when enabling this feature so that two routines do not compete for the display.

During takeover, the selected camera and zoom temporarily override the target's camera view. The saved layout and other Echo Shows remain unchanged. Existing rotation and fisheye correction are retained when the selected camera matches the display's normal camera. The display returns after the duration, even when its opening request fails; another selected trigger restarts the timer independently on each selected Echo. Close returns to the chosen dashboard immediately. Saving settings ends any active takeover. Home Assistant must remain running for timed return; restarting it interrupts an active timer.

Settings are stored privately through Home Assistant's storage API, with administrator-only read/write access in the manager. No household entity IDs, camera addresses, or credentials belong in the public repository.

### Enable Alexa smart-home voice handoff

Update the Home Assistant integration, the skill handler and the en-GB interaction model together. Rebuild the model in the Alexa developer console. For Home Assistant hosting, update and restart the Studio Panel Lab Skill Host app; for existing Lambda hosting, deploy the updated handler there. Register the Echo in the Studio Panel Lab manager. Add `allow_voice_smart_home: true` to the existing `studio_panel_lab:` configuration, then check the configuration and restart Home Assistant. Leave this option off if you do not want the skill to send smart-home commands to Alexa.

Try “Alexa, open the dining room curtains,” “Alexa, turn on the kitchen lights,” or “Alexa, set the bedroom lights to 50 percent.” Use the device, group or routine name that Alexa recognises. When Alexa discovers a newly exposed Home Assistant device, it is available to the handoff for supported commands without editing the skill. If it is missing from Alexa, say “Alexa, discover new devices.”

The handoff sends supported commands through the registered Echo's Alexa Media Player connection. Alexa resolves the target and executes the command. The dashboard briefly closes and Home Assistant requests that it reopen on that Echo three seconds after dispatch. Unlocking and disarming are excluded from the handoff.

See [Voice control through Alexa](VOICE-CONTROL.md) for supported wording, acknowledgement behaviour and limits. Devices already available to the same Alexa account do not need dashboard tiles or a household-specific list in the skill. The skill handles the voice commands configured in its interaction model. For other Alexa requests, exit the skill first or use the separate Silk dashboard setup.

### Relative speaker volume troubleshooting

“Volume down” and “volume up” adjust the speaker selected in the addressed Show's layout by ten percentage points, within 0–100%. The public handler reads that speaker's current level and sends `media_player.volume_set`, the same permitted bridge action as the volume slider. It must not send `volume_up` or `volume_down` through a bridge that only permits `volume_set`.

If a customised installed handler reports that the Alexa smart-home relay is not enabled for a bare volume command, inspect any additional intent interceptor before changing relay settings. A rejected bridge action can be misreported as a relay permission problem. Preserve per-Show speaker selection and owner checks; report unavailable volume state or a failed volume write as a volume error. Do not widen device access to silence the error.

Run `node tests/relative-volume.test.js` to exercise both model phrases, separate Show targets, volume limits, missing speaker data, failed writes and dashboard retention in existing and new sessions. The recovery tests cover startup races, overlapping checks, a successful return after retry and the pause after a second missed launch.
