# Migrate an existing Studio Panel Lab skill to Home Assistant

This migration keeps your existing Alexa skill ID, invocation name, interaction model, permissions, registered Echo Shows, saved layouts, routines and doorbell settings. It moves the Node.js request handler and acknowledgement clips from Alexa-hosted storage to a Home Assistant OS app. An Amazon Developer account and reachable HTTPS Home Assistant address are still required; a separate AWS account is not.

Amazon's [migration instructions](https://developer.amazon.com/en-US/docs/alexa/hosted-skills/alexa-hosted-skills-create.html#unhosting) describe changing an existing skill to an HTTPS endpoint. Keep the old deployment until the new endpoint passes your checks.

## Upgrading to 0.3.20

1. Back up your current Alexa model from the JSON Editor, handler, private connection settings and integration. Keep your existing skill, endpoint, registrations, routines and room settings.
2. Update the Skill Host to 0.3.20 and rebuild it if installed from a local copy. If you host the handler separately, deploy the matching `lambda/index.js` instead. Preserve any private wrappers. The existing 0.3.19 integration already handles this light command. The 0.3.20 integration has the matching version number. If installing the integration, update the full folder, check the configuration and restart Home Assistant.
3. In your existing English UK skill, merge the `PanelLightPercentIntent` entry from `languageModel.intents` and `PANEL_LIGHT_NAME` from `languageModel.types` in [the UK model](skill-package/interactionModels/custom/en-GB.json). Keep all existing custom intents, names and slot types. Add your own light names to that slot type if needed. Save and build. If upgrading from an older release, also review the earlier changes below.
4. For direct Home Assistant control, select a dimmable light or group in voice settings and give it a unique name. In the Utterance Profiler check that “desk lamp twenty percent” selects the new intent and captures the correct name and level. Substitute your own light name.
5. With the dashboard open, try the phrase on that Show, then restore the original brightness. Check the light, the acknowledgement if enabled, and fresh foreground reports for at least 90 seconds. The dashboard should remain visible or return automatically.

To roll back, restore your saved model and rebuild it, then restore the matching handler and any integration files you changed.

## Upgrading to 0.3.19

Back up the integration, Skill Host, private connection file and any custom wrappers. Update the whole `custom_components/studio_panel_lab/` folder, including `alerts.py`, and **Studio Panel Lab Skill Host** to 0.3.19. Check the configuration and restart Home Assistant. Rebuild the app if you installed a local copy. If you host the handler separately, deploy the matching `lambda/index.js` and preserve your wrappers. Keep the existing endpoint, UK interaction model, room settings and recovery automations.

In Alexa Media Player, check that **Next alarm** and **Next timer** are enabled on the same device as each registered Show. Those sensors let recovery wait for a due alert. A delayed or missing sensor update can affect dismissal. See [voice commands and limitations](VOICE-CONTROL.md#stopping-a-ringing-alarm-or-timer).

With the dashboard visible, say “Alexa, set a timer for 20 seconds”. Once it rings, say “Alexa, stop” on that Show. Check that the sound stops, the dashboard stays visible or returns automatically and fresh foreground reports continue for at least 90 seconds without a recovery warning. To roll back, restore the backed-up integration and handler together, check the configuration and restart.

## Upgrading to 0.3.18

Back up the integration, Skill Host, private connection file and any custom wrappers. Update the entire `custom_components/studio_panel_lab/` folder and **Studio Panel Lab Skill Host** to 0.3.18. Check the Home Assistant configuration and restart Home Assistant. Rebuild the app if you installed it from a local copy. If you host the handler separately, deploy the matching `lambda/index.js` instead and preserve your wrappers. Keep your existing endpoint, Alexa interaction model, registrations, layouts and recovery automations. If upgrading from before 0.3.17, also review the earlier setup steps below using the latest files.

With Alexa Media Player notifications and a public HTTPS audio address available, the local integration requests one tone from the originating Show before it dispatches the action. The tone confirms that the skill accepted the command. A fast device may respond before you hear it. The legacy hosted route retains the skill reply tone.

Check **Smart-home chime** and **Music chime** on each Show. Try a normal voice command and listen for one tone on that Show if enabled. Verify that the expected page stays visible or returns automatically, foreground reports keep advancing for at least 90 seconds and recovery stays clear. Touch controls should remain silent. To roll back, restore the saved integration and handler together, check configuration and restart.

## Upgrading to 0.3.17

From 0.3.16, back up and update the entire `custom_components/studio_panel_lab/` folder, including `music_routing.py`. Check configuration and restart Home Assistant. Keep Skill Host 0.3.15, your existing skill model, registrations, layouts and recovery automations. From earlier versions, also follow the relevant sections below.

Review **Edit layout → Playback and volume** on each Show. With voice music enabled, a selected Alexa Media Player speaker now receives play, shuffle and Alexa transport commands. Select the Show itself if you want playback there. The volume slider remains independent. Try a request through the skill and verify the intended speaker, the original dashboard and fresh foreground reports for at least 90 seconds.

For requests answered by Alexa directly, [set up the optional Spotify speaker safeguard](README.md#correct-spotify-playback-after-a-native-alexa-request) only with the owner’s consent to access Alexa history. It is separate from recovery. For rollback, disable that automation and restore the backed-up integration.

## Upgrading to 0.3.16

From 0.3.15, back up the integration, update the full `custom_components/studio_panel_lab/` folder, check the Home Assistant configuration and restart Home Assistant. Keep Skill Host 0.3.15, the existing recovery blueprint, phone selections and room mappings. No Alexa model rebuild or device registration is needed. From an older version, also follow the [0.3.15 steps](#upgrading-to-0315) using the latest integration.

Check that each enabled Show sends fresh foreground reports on its expected dashboard for more than 90 seconds. The recovery sensor exposes pending launch times in `pending_since` and Shows on their one retry in `pending_retries`. A missed launch can still alert you in an empty room. A fresh foreground report ends that Show's incident. Automatic phone dismissal depends on the Companion app receiving the clear request. You can dismiss old alerts from previous versions manually.

## Upgrading to 0.3.15

Already hosting the skill in Home Assistant? Back up the installed integration, Skill Host configuration and any local customisations. Keep your existing skill ID, endpoint, private connection file, layouts and recovery switches.

1. Update the full `custom_components/studio_panel_lab/` folder and **Studio Panel Lab Skill Host** to 0.3.15. Rebuild the app if installed from a local copy. For a separately hosted handler deploy the matching `lambda/index.js` instead. Preserve custom wrappers. This update needs no new endpoint, skill model build or re-registration.
2. If upgrading from before 0.3.14, also install the current manager card and refresh its resource URL as described in the README. Check the Home Assistant configuration, restart Home Assistant and verify the Skill Host is running.
3. In **Recovery protection and phone alerts**, check the automation for each Show and select its room presence sensor if you want the single occupied-room retry. Leave deliberately disabled automations off. The retry requires an idle Show, a healthy connection and no YouTube hold.
4. On an idle test Show, note the starting volume and page. Try a small volume change and restore the original level. Verify the same page returns, foreground reports keep advancing for over 90 seconds and recovery stays clear. Check any configured timed camera return. Follow [the full return checks](AGENTS.md).

For rollback, restore the saved integration and host together, check configuration and restart. For a first migration from Alexa hosting, continue below.

## Before switching

1. Download the existing skill from the Alexa Developer Console's Code page. Keep it private if you have customised it with household details.
2. From Code → S3 Storage, download `Media/studio-panel-lab/private-connection.json`. This contains credentials. Keep it out of GitHub, dashboards, public `www` folders and chat messages.
3. Back up Home Assistant and the installed `custom_components/studio_panel_lab` folder. Note the existing skill endpoint and its regions for rollback.
4. Confirm your public Home Assistant URL works over HTTPS on port 443. A local-only URL is insufficient. Nabu Casa remote access is an option; the separate Nabu Casa Alexa smart-home skill is not the endpoint for this custom dashboard skill.

## Install the local skill host

1. In Home Assistant OS, open Settings → Apps → Install app. Add this repository to the app store's repositories, then install **Studio Panel Lab Skill Host**. Older Home Assistant releases call apps add-ons.
2. In the app's Configuration tab, enter the **existing** `amzn1.ask.skill.…` ID. It is visible in the Alexa console URL. Do not create a replacement skill.
3. Using a trusted file editor, Samba or SSH, copy your private connection file into the app's configuration folder as `private-connection.json`. From a file-access app this is `/addon_configs/<installed-app-slug>/private-connection.json`; inside the skill host it is `/config/private-connection.json`. Use the installed slug shown by Home Assistant, including its repository prefix. The local testing installation uses `local_studio_panel_skill`. The file and its parent directory must be readable by UID 1000; do not make the folder publicly accessible.
4. Update the entire Home Assistant integration folder, including `skill_host.py` and `doorbell.py`. Keep your existing YAML settings and credentials.
5. Copy the skill host's **Hostname** from its Info page. Add `skill_host_url: "http://HOSTNAME:8080"` to your existing `studio_panel_lab:` YAML block. Use the internal app hostname, not the public Home Assistant URL. A local installation defaults to `http://local-studio-panel-skill:8080`.
6. Start the app and confirm its log says `Studio Panel Lab skill host ready`. Enable Start on boot and Watchdog. Check Home Assistant's configuration, then restart Home Assistant to load its new endpoint.

The app bundles the public handler from `lambda/index.js` and four acknowledgement clips. If your installed handler has bespoke additions, port those deliberately and test them; do not replace a customised handler blindly with the public baseline. Developers can regenerate the bundled handler with `python3 tools/build_skill_host.py`.

## Switch the existing skill

1. In the Alexa Developer Console open your existing skill → Build → Endpoint.
2. Select HTTPS. With integration 0.3.13 and Nabu Casa, open Home Assistant Settings → Home Assistant Cloud (or Home Assistant Link) → Webhooks, enable **Studio Panel Lab Alexa skill**, and copy its generated cloud URL privately into the default endpoint. Treat that URL as private. Alternatively enter `https://YOUR-PUBLIC-HA-HOST/api/studio_panel_lab/alexa`. Keep the existing public HA address in `private-connection.json`; the webhook URL is only the Alexa request endpoint. Review any regional overrides so requests cannot continue going to the old Lambda endpoint.
3. Select the certificate type matching your HTTPS hostname, following [Amazon's certificate guidance](https://developer.amazon.com/en-US/docs/alexa/custom-skills/host-a-custom-skill-as-a-web-service.html). Save. Do not disable certificate checking or use a Home Assistant login URL as the endpoint.
4. Keep the same interaction model, APL interface, timer permissions, development testing and Amazon account. No model rebuild is required solely for the hosting move.
5. Test in the console, then reopen the skill on every registered Echo.

The endpoint accepts only requests passing Amazon signature and timestamp verification and matching the configured skill ID. It does not need a Home Assistant access token in the Alexa endpoint URL. Only the four bundled acknowledgement clips are exposed through `/api/studio_panel_lab/skill_audio/`; private files are not served.

## Verify before retiring Alexa-hosted resources

Check each feature you use: saved controls and sliders, brightness and colour, covers and position controls, quick buttons, permitted lock actions, scripts, routines and shortcut phrases, Spotify search/playback/transport and volume targets, acknowledgement sounds and toggles, photos, camera preview/fullscreen/close, doorbell zoom and timed return, timers, native Alexa handoffs, display recovery, and more than one Echo. Verify that the saved layout has loaded rather than demo controls.

The current YouTube policy keeps a persistent hold until an explicit dashboard request or configured room-vacancy return. Merge the current recovery blueprint and configure your own presence sensors as described in [YOUTUBE.md](YOUTUBE.md); moving hosting alone does not configure occupancy. Camera conversion still runs in Home Assistant and may be the main resource cost on a Raspberry Pi. ARM64 is included in the app's supported architectures; performance must be checked on the actual hardware and camera format.

Do not delete the old skill or its cloud storage until these checks pass. The repository does not use DynamoDB, but preserve any data you added yourself. After migration, private connection settings and acknowledgement audio no longer require Alexa-hosted S3 storage. If you added photos or other resources to the Alexa-hosted bucket yourself, move those files and update their URLs too; the bundled app only carries the four standard acknowledgement clips.

## Roll back

Restore the old endpoint and regional settings in the Alexa Developer Console, then reopen the skill on the Echo. Keep the old code and S3 settings intact during testing. If needed, restore the backed-up integration folder, check the configuration and restart Home Assistant. Avoid editing `.storage` or re-registering displays as part of rollback.

## Validation of this release

A response-forwarding defect found during physical testing has been corrected: Home Assistant now reads the complete backend response across all network chunks, with size limits retained. The same correction applies to acknowledgement audio. The user confirmed that a direct voice launch opens the dashboard and the light and cover sliders work after the fix.

The migration was exercised on an existing Home Assistant OS installation using its Nabu Casa HTTPS address and existing private skill. The HTTPS endpoint persisted after saving, a signed Alexa simulator launch rendered the dashboard, and both registered physical Echo Shows reported Room after normal launches. An isolated doorbell trigger showed Camera on the selected Echo while the other remained on Room, then returned to Room with the 30-second configuration. The real doorbell settings were restored afterwards.

Automated checks cover signature rejection, skill-ID binding, stale/malformed timestamps, raw-body forwarding, complete fragmented JSON/audio responses, request/response-size limits, the audio allowlist, local private settings, all interaction-model intent paths and main touch-control response parity against the pre-migration handler, plus the existing camera-return, slider and doorbell regressions. On the tested installation, bespoke handler logic was retained rather than overwritten with the public baseline.

These checks do not establish a Raspberry Pi performance benchmark or a clean-account installation test. Physical confirmation of every actuator, playback target and permission-dependent feature remains part of the verification checklist above. YouTube playback and natural Alexa home-screen transitions are not inferred; the supported automatic return uses configured room vacancy.


## Updating voice control and artist text (0.3.2)

This update is independent of the hosting migration. Keep your current endpoint and private connection settings. Update the integration and handler together, then merge the expanded `skill-package/interactionModels/custom/en-GB.json` into your existing model, preserving private shortcut intents. Save and build the model. Home Assistant hosted users update/restart the Skill Host app; Lambda users deploy the handler. Check the integration configuration and restart Home Assistant after updating its files. Reopen the dashboard to load the artist line.

The existing layout manager, stored settings, registration, routines, chime preferences, doorbell settings and recovery blueprint have not changed. Review [VOICE-CONTROL.md](VOICE-CONTROL.md) for the opt-in setting and examples.

Validation includes baseline intent/touch-response parity (apart from the intentional artist addition), camera return and fresh-session cover sliders, 38 voice phrase variants, voice handoff restrictions, artist metadata/live updates, skill-host authentication and fragmented response forwarding, plus 17 Python checks covering the bridge and doorbell. These are automated regression checks; they do not certify every physical device or combination of third-party integrations. The new voice model also passed Amazon recognition checks on the existing private skill. YouTube playback/paused/home-screen detection is not used for automatic return; a persistent hold and configured room-vacancy timing provide that behavior.

## Update recovery protection to 0.3.7

Follow the [quiet recovery upgrade steps](README.md#quiet-recovery-protection-integration-037): update the integration and manager, restart Home Assistant, and update the recovery blueprint (or use `studio_panel_lab.recover_display` in custom keep-alive automations). Choose Companion phone alerts in the manager. Existing layouts, camera settings, controls, shortcuts, chimes and YouTube holds are retained. Protection cannot silence a manual voice invocation or an old routine that still directly asks Alexa to open an unavailable skill.

## Acknowledgement and timing update (0.3.9)

Update the integration and local Skill Host app, restart Home Assistant, and rebuild/restart the app to load the louder routine tone. Existing installations keep their skill ID, saved controls, room mappings, camera and doorbell settings, and per-display chime switches. No model rebuild or registration reset is required.

For local hosting with Alexa Media Player notifications available, acknowledgements explicitly target the registered Show. They use its current volume, independently of the configured music player, and suppress the duplicate skill-response tone. The short acknowledgement delay and native handoff gap have been reduced; external Alexa/Spotify response time still varies. Legacy hosted deployments retain skill-response audio when local-host checking is disabled. See the [0.3.9 release notes](README.md#show-speaker-acknowledgements-and-faster-handoffs-039) for details.

If an existing camera view intermittently becomes diagonal, see [camera troubleshooting](README.md#troubleshooting). Existing rotation settings are preserved during upgrades; choose fixed 0° in each affected display layout for an upright camera rather than relying on stream rotation metadata.

## Playlist return correction (integration 0.3.10)

Update the Home Assistant integration to 0.3.10 and restart Home Assistant after checking its configuration. Normal voice play and shuffle requests now request a dashboard return on their registered Echo instead of relying solely on watchdog recovery. The existing YouTube hold still prevents an automatic reopen. The Skill Host app stays at 0.3.9; this fix requires no model rebuild, endpoint change, registration reset or layout changes. Physical verification of a complete playlist request and dashboard return remains outstanding on the reference installation; the relay and return paths are covered by automated checks.

## Recovery confirmation correction (integration 0.3.11)

Update the integration and restart Home Assistant after a configuration check. Authenticated foreground reports from a registered display now confirm its launch immediately, so a later background report cannot erase that success before the periodic recovery check. Genuine unconfirmed launches still pause repeated requests after 90 seconds. The correction does not clear a global connection outage or another display's pause. The Skill Host remains at 0.3.9; existing settings, registrations and layouts are retained.

## Optional person-triggered camera takeover (integration 0.3.12)

Update the integration's `doorbell.py` and manager JavaScript, check the configuration, restart Home Assistant and refresh the manager resource URL to `/local/studio-panel-lab-manager.js?v=0.3.12`. No Alexa code or interaction-model changes are needed for these additional trigger options. Existing settings migrate to Doorbell pressed selected and Person detected unselected. Administrators can then select either or both in Configure doorbell takeover and choose their own camera person-detection sensor. The selected targets, zoom, duration and return page apply to both triggers.

## Verify a cloud webhook switch

Allow several minutes for a saved Alexa endpoint change to propagate. Test the existing skill in the console, then on each Show; confirm fresh foreground dashboard reports rather than relying only on a successful health check. Test your normal controls and camera takeover, including its timed return. The webhook forwards the original body and Amazon signature headers to the existing verifying handler. Never disable signature, timestamp, skill-ID or TLS checks to make a test pass.

If the new route fails, restore the previous default endpoint and any regional overrides you recorded, save, and test again. Leave the local Skill Host and private connection settings intact. Disable the cloud webhook if no longer used. A Nabu Casa subscription is required for the cloud relay; other HTTPS installations can continue using the original route.

## First Echo registration (integration 0.3.14)

Update the integration and manager card together, check configuration, restart Home Assistant and refresh the manager resource version to `?v=0.3.14`. The card now uses an explicit binding marker from fresh integration reports to distinguish discovery from registration. Open the skill on the default Echo, wait for a new check-in, choose that Echo and its discovered display, then Register. Add further Shows afterwards. Existing registrations are retained; do not clear saved settings to apply this fix.
