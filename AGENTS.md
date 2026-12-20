# Studio Panel Lab project rules

## Verify dashboard return after every change

Treat dashboard return as a release requirement for every change, including configuration, voice commands, recovery, camera, audio and UI work. After the final edit, repeat the relevant checks before marking the work complete or publishing. Record the results and distinguish live observations from simulations.

1. Reproduce the affected action safely on the originating Show when a test device is available. Record the starting page and settings. Verify the expected page stays visible or returns automatically. Check other Shows keep their own controls, speaker and page. Restore temporary settings. Do not start unrelated media, trigger household devices or force a service outage to test recovery.
2. Verify new, advancing foreground reports from that Show after the action. Check Home Assistant's `last_reported` timestamp is less than 12 seconds old. A cached foreground label, an accepted Alexa request or an HTTP success alone cannot confirm a return. Observe through at least the next 90-second recovery deadline. Confirm no unexpected relaunch, pending attempt, block, connection problem or duplicate alert.
3. Exercise affected failure paths in isolation. A missing launch confirmation allows at most one additional launch after 90 seconds, only with enabled recovery, confirmed room occupancy, an idle Show, a fresh healthy connection check and no YouTube hold. Test through the second deadline. An unconfirmed retry must pause and notify once. A fresh foreground report clears the launch pause. Concurrent startup, blueprint and timer checks must not duplicate launches.
4. Preserve intentional exits, disabled recovery and YouTube holds. Check timed doorbell and person takeovers return to the configured dashboard and manual camera exit still works when those paths are affected. A failed display refresh must never repeat a device command.
5. Keep regression tests for every corrected failure. If hardware, access or dependencies prevent a required check, report exactly what is unverified. Do not claim a live pass or publish a known regression.

## Release checks

Use the current main branch and preserve unrelated user edits. Keep real device identifiers, private connection files, credentials, local wrappers, captures and backups out of published files. Test with synthetic identities.

- Run `python3 tools/build_skill_host.py` after handler changes and verify `cmp lambda/index.js studio_panel_skill/skill.js`.
- Run `python3 -B -m unittest discover -s tests -p 'test_*.py'` and every `tests/*.test.js` with Node. Use a full-history checkout for hosting parity and install the Skill Host's locked dependencies for its server tests.
- Rebuild the baseline ZIP from tracked public files, excluding the ZIP itself. Verify all paths and bytes. Check the published main tree against the tested tree before reporting success.
