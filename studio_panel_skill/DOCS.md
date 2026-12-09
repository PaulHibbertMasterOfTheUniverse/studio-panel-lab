# Studio Panel Lab Skill Host

Hosts the same Alexa handler locally. See [the migration guide](https://github.com/PaulHibbertMasterOfTheUniverse/studio-panel-lab/blob/main/MIGRATION.md).

Configure the existing Alexa skill ID. Place the existing private connection JSON in this app's configuration directory as `private-connection.json`. The app reads `/config/private-connection.json`; it is never returned by the HTTP server. Startup reads Home Assistant's app options, then drops to UID/GID 1000. Keep the connection file readable by that user.

The internal server listens on port 8080 without publishing a host port. The Studio Panel Lab integration forwards the public Alexa callback through your existing HTTPS Home Assistant connection. Set `skill_host_url` to the hostname shown on the app's Info page, with `http://` and `:8080`.

No AWS credentials, Home Assistant Supervisor access or Docker access are requested. Requests are checked with Amazon's signature verifier, a strict timestamp check and the configured skill ID. Logs do not include request bodies.
