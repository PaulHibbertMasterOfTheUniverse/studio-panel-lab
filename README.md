# Studio Panel Lab

A native Echo Show dashboard for Home Assistant. Use your own private Alexa development skill to control selected lights, switches and covers, run Home Assistant scripts, open a camera and browse Spotify playlists. You can register more than one Echo and customise each display separately.

This repository is the **manual setup baseline**. Start with one Echo and one light. The Alexa Developer Console import still needs a clean-account test. The QR pairing trial is a separate project and does not form part of these instructions.

| What to install | Where it is |
| --- | --- |
| Alexa skill | `skill-package/` and `lambda/` |
| Home Assistant integration | `custom_components/studio_panel_lab/` |
| Home Assistant manager card | `frontend/manager.js` |
| Per-Echo recovery | `home_assistant/blueprints/display_recovery.yaml` |
| Guided setup | [INSTALL-WITH-CHATGPT.md](INSTALL-WITH-CHATGPT.md) |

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

## 2. Import the Alexa skill and connect it

1. Sign in to the [Alexa Developer Console](https://developer.amazon.com/alexa/console/ask). Create a **Custom**, **Alexa-hosted (Node.js)** skill with **English (UK)** as its primary language. Choose **Import skill** and paste this repository’s HTTPS clone URL ending in `.git`. Follow [Amazon’s Git import instructions](https://developer.amazon.com/en-GB/docs/alexa/hosted-skills/alexa-hosted-skills-git-import.html) if the labels differ.
2. In **Build → Interfaces**, enable **Alexa Presentation Language** if it is off. Save the interface and build the interaction model. Deploy the code if needed. In **Test**, choose **Development** if testing is off.
3. On the Echo Show say **Alexa, open Studio Panel Lab**. The demo opens before the bridge is connected. In the skill’s CloudWatch logs, find **Studio Panel Lab enrolment fingerprint** and copy the 64-character value from your own launch.
4. On the developer console’s **Code** page, open **S3 Storage**. In the skill’s regional bucket, upload a private file at the exact object path `Media/studio-panel-lab/private-connection.json`. Use the template below and fill it in locally. The key must match the key in Home Assistant.
5. Reopen the skill. In the Home Assistant manager choose the Echo and its discovered display, then select **Register**. Register the default Echo first. Under **Edit layout**, select your light and save. Select **Reopen on this Echo**.

```json
{
  "base": "https://your-home-assistant.example",
  "key": "YOUR_STUDIO_PANEL_LAB_KEY",
  "ownerFingerprint": "YOUR_ALEXA_OWNER_FINGERPRINT"
}
```

Keep this file private in your skill bucket. Do not paste it into a ChatGPT conversation or commit it to a repository.

## Recovery

Import `home_assistant/blueprints/display_recovery.yaml` into Home Assistant. Create one automation per Echo and select that Echo’s media player and its matching Studio Panel Lab display sensor. The automation reopens the skill if the display stops reporting. To expose its switch in the manager, add a mapping under `recovery` on the card, from Echo media-player entity ID to recovery automation entity ID.

## Optional dashboard features

- **Quick buttons.** Under **Edit layout → Quick buttons**, pick and name up to three locks, scripts, scenes or input buttons. Scripts and scenes run directly, and input buttons are pressed. Leave a slot unused to hide it. A lock shows **Lock** or **Unlock** based on its last reported state. For public installations, list the exact permitted `lock.*` entities under `quick_lock_entities` in the `studio_panel_lab:` YAML block and explicitly set `allow_lock: true` and, if wanted, `allow_unlock: true`. Lock and unlock each default to disabled. Restart Home Assistant after editing these permissions.

- **More room controls and shortcuts.** In **Edit layout**, choose existing lights, switches, covers or scripts. Add a label for each. Use the page controls to choose and reorder Room, Mac and Photos. Map computer actions to Home Assistant scripts that already work independently.
- **Camera.** Add `allow_camera_snapshot: true` under `studio_panel_lab:`, restart, then choose a camera in the display layout. The preview uses a snapshot and the live view needs a compatible Home Assistant camera stream and FFmpeg. The rotation control is per display. Check preview, fullscreen and return to preview before relying on it.
- **Spotify.** Install SpotifyPlus, then set `spotify_entity` and `spotify_device` in the Home Assistant block. Use your own SpotifyPlus entity ID and the target’s Spotify Connect device ID. Put the same values in the private connection file as `spotifyEntity` and `spotifyDevice`. Optional `spotifyDeviceName` takes the source name shown by SpotifyPlus and helps match current playback information. If you want hardware volume and transport controls, set `media_entity` in Home Assistant and `mediaEntity` in the private file. Restart Home Assistant and reopen the skill after the changes.
- **Photos.** For already-hosted photos, the private file can take a `photos` array of HTTPS image URLs the Echo can load. An existing compatible private photo service can instead use `photo_service_url` and `photo_key` on the Home Assistant side. That service must implement the existing authenticated `/settings` and `/photo` API. The NAS provider itself is a separate deployment and is not included here.

The stock bridge only exposes explicitly configured controls and media entities. It does not ship a household-specific door lock, scene or NAS configuration. This package covers the native Alexa setup. The separate Silk website setup is outside this repository baseline.

## Troubleshooting

- **Skill absent or Alexa Home opens:** check the Amazon account, skill invocation name and Echo language. Use **Test → Development** and confirm that the matching locale was built.
- **Demo works but no display is discovered:** check the exact S3 path, the Alexa fingerprint, key and HTTPS address. Look for connection errors in the skill logs and Home Assistant logs.
- **Dashboard closes:** check the matching display sensor and the watchdog’s Home Assistant Activity entries. Disable an older automation that reopens a competing dashboard on the same Echo while testing this one.


## Open YouTube from the dashboard

On the updated development skill, say **“Alexa, open YouTube”** while Studio Panel Lab is on screen. You can also say **“Alexa, ask Studio Panel Lab to open YouTube”** to address the skill explicitly. The skill opens the YouTube website in the Echo Show’s browser. This was confirmed on a physical Echo Show with Studio Panel Lab open and display recovery temporarily disabled.

The original baseline ZIP still needs the following changes to enable the command on your own development skill:

1. In the Alexa Developer Console, open **Build → Interaction Model → Intents**. Create a custom intent named `OpenYouTubeIntent`. Add the samples `open youtube`, `launch youtube` and `watch youtube`, then build the voice model for your Echo’s language.
2. In **Code → lambda → index.js**, append the handler below at the end of the file. Save and deploy the development skill.

```js
const handleStudioPanelRequest = exports.handler;
exports.handler = async envelope => {
  const request = envelope.request;
  if (request?.type !== 'IntentRequest' || request.intent?.name !== 'OpenYouTubeIntent') {
    return handleStudioPanelRequest(envelope);
  }
  if (!envelope.context?.System?.device?.supportedInterfaces?.['Alexa.Presentation.APL']) {
    return speech('Open Studio Panel Lab on an Echo Show.');
  }
  const status = 'youtubeLaunchStatus';
  const open = {
    type: 'OpenURL', source: 'https://www.youtube.com/',
    onFail: [setValue(status, 'text', 'Could not open YouTube.')],
  };
  return {version:'1.0',response:{directives:[{
    type:'Alexa.Presentation.APL.RenderDocument',token:'studio-panel-youtube',
    document:{type:'APL',version:'1.8',theme:'dark',onMount:[open],mainTemplate:{items:[
      container([t('Opening YouTube…',28,{id:status}),button('Open YouTube',open,c.purple,{width:180,height:48})],
        {width:'100%',height:'100%',alignItems:'center',justifyContent:'center'})
    ]}},datasources:{}
  }]}};
};
```

If your display recovery automation reopens Studio Panel Lab while you’re watching, temporarily switch off recovery for that Echo in Studio Panel Lab Manager. The voice handoff and display recovery operate independently.
