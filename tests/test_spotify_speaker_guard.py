"""Replay synthetic Alexa and Spotify events against the real automation templates."""
import ast
from datetime import datetime, timezone
from pathlib import Path
import re
from types import SimpleNamespace as NS
import unittest

from jinja2 import Environment, StrictUndefined
import yaml


BLUEPRINT = Path(__file__).parents[1] / "home_assistant/blueprints/spotify_speaker_guard.yaml"
SHOW, TARGET, WEST, ACCOUNT = ("media_player." + name for name in
                               ("east_show", "east_dot", "west_dot", "test_spotify"))
INPUTS = {"echo_show": SHOW, "speaker": TARGET, "spotify": ACCOUNT, "watched_players": [SHOW, WEST]}
NAMES = {SHOW: "East Echo Show", TARGET: "East Echo Dot", WEST: "West Echo Dot"}
START = 1750000000


class BlueprintLoader(yaml.SafeLoader):
    pass


BlueprintLoader.add_constructor("!input", lambda loader, node: INPUTS[loader.construct_scalar(node)])


def instant(seconds):
    return datetime.fromtimestamp(seconds, timezone.utc)


def record(summary="play music on the dot", response="Test Music from Spotify playing on West Echo Dot.",
           offset=-3):
    return {"timestamp": (START + offset) * 1000, "summary": summary, "response": response}


class States(dict):
    def __call__(self, entity):
        return self[entity].state if entity in self else "unknown"


class SpeakerGuardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.config = yaml.load(BLUEPRINT.read_text(), Loader=BlueprintLoader)
        cls.env = Environment(undefined=StrictUndefined)
        for name, method in [("regex_match", re.match), ("regex_search", re.search)]:
            def regex(value, pattern, ignorecase=False, *, fn=method):
                return bool(fn(pattern, value, re.I if ignorecase else 0))
            cls.env.filters[name] = regex
            cls.env.tests[name.removeprefix("regex_")] = regex
        cls.env.filters["regex_replace"] = lambda value, find="", replace="", ignorecase=False: re.sub(
            find, replace, value, flags=re.I if ignorecase else 0)

    def replay(self, *, source=WEST, history=None, old="idle", new="playing", last=None,
               active=True, playing=True, device=None, speaker_state="idle",
               sources=None, after_check=None):
        """Only the named read actions return fixtures. Record the transfer instead of sending it."""
        clock = START
        states = States({key: NS(state="idle", attributes={"friendly_name": name},
                                 last_changed=instant(START - 30)) for key, name in NAMES.items()})
        states[TARGET].state = speaker_state
        states[source].state = new
        states[source].last_changed = instant(START)
        states[ACCOUNT] = NS(state="playing", last_changed=instant(START), attributes={
            "source": NAMES[source],
            "source_list": list(NAMES.values()) if sources is None else sources})
        trigger = NS(entity_id=source, from_state=NS(state=old), to_state=states[source])
        context = {
            "trigger": trigger, "this": NS(attributes={"last_triggered": instant(last) if last else None}),
            "states": states, "now": lambda: instant(clock),
            "as_timestamp": lambda value, default=None: value.timestamp() if value else default,
            "state_attr": lambda key, attr: states[key].attributes.get(attr) if key in states else None,
            "is_state": lambda key, value: states(key) == value,
        }

        def render(value):
            if not isinstance(value, str) or ("{{" not in value and "{%" not in value):
                return value
            rendered = self.env.from_string(value).render(context).strip()
            try:
                return ast.literal_eval(rendered)
            except (SyntaxError, ValueError):
                return rendered

        def variables(mapping):
            for key, value in mapping.items():
                context[key] = render(value)

        def accepts(value, allowed):
            return value in allowed if isinstance(allowed, list) else value == allowed

        if not any(t["trigger"] == "state" and accepts(source, t["entity_id"])
                   and accepts(old, t["from"]) and accepts(new, t["to"]) for t in self.config["triggers"]):
            return []
        variables(self.config["variables"])
        transfers = []
        for step in self.config["conditions"] + self.config["actions"]:
            if "condition" in step:
                self.assertEqual(step["condition"], "template")
                if render(step["value_template"]) is not True:
                    break
            elif "variables" in step:
                variables(step["variables"])
            elif "delay" in step:
                delay = step["delay"]
                clock += delay["seconds"] if isinstance(delay, dict) else int(str(delay).split(":")[-1])
            else:
                action = step["action"]
                data = {key: render(value) for key, value in step.get("data", {}).items()}
                if action == "alexa_media.get_history_records":
                    self.assertEqual(data["entity_id"], SHOW)
                    states[SHOW].attributes["history_records"] = [record()] if history is None else history
                elif action == "spotifyplus.get_player_playback_state":
                    self.assertEqual(data["entity_id"], ACCOUNT)
                    context[step["response_variable"]] = {"result": {
                        "is_playing": playing, "device": {"is_active": active, "name": device or NAMES[source]}}}
                    if after_check:
                        after_check(states)
                else:
                    self.assertEqual(action, "spotifyplus.player_transfer_playback")
                    transfers.append(data)
        return transfers

    def test_redirect_once_for_each_supported_native_request(self):
        self.assertEqual(self.config["mode"], "single")
        self.assertEqual(self.config["trace"]["stored_traces"], 0)
        for source, history in [
                (WEST, [record()]),
                (WEST, [record("play music on my Echo Dot on Spotify.")]),
                (SHOW, [record("shuffle test music", "Shuffling Test Music from Spotify.")])]:
            with self.subTest(source=source):
                self.assertEqual(self.replay(source=source, history=history), [
                    {"entity_id": ACCOUNT, "device_id": NAMES[TARGET], "play": True}])
                self.assertEqual(self.replay(source=source, history=history, last=START), [])

    def test_automatic_reopen_is_ignored_but_a_newer_user_request_cancels(self):
        reopen = record("open studio panel lab", "", 1)
        newer = record("what is the weather", "Sunny", -1)
        for source, request in [(WEST, record()),
                                (SHOW, record("shuffle test music", "Shuffling Test Music from Spotify."))]:
            with self.subTest(source=source):
                self.assertEqual(self.replay(source=source, history=[reopen, request]), [
                    {"entity_id": ACCOUNT, "device_id": NAMES[TARGET], "play": True}])
                self.assertEqual(self.replay(source=source, history=[request, newer, reopen]), [])

    def test_no_transfer_without_recent_matching_request_and_reply(self):
        for history in [[], [{}], [None], [record(), record()], [record(offset=-90)], [record(offset=40)],
                        [record("stop", "", -1), record()], [record(), record("cancel", "", -1)],
                        [record("play music on West Echo Dot")], [record("play music")],
                        [record(response="Sorry, I cannot play music from Spotify playing on West Echo Dot.")],
                        [record(response="Test Music from Spotify playing on North Echo Dot.")],
                        [record(response="Test Music from Spotify playing on West Echo Dot Two.")],
                        [record(response="")]]:
            with self.subTest(history=history):
                self.assertEqual(self.replay(history=history), [])

    def test_no_capture_of_a_different_or_explicitly_named_speaker(self):
        for text in ["shuffle test music on the show", "play music on west echo dot", "pause music"]:
            with self.subTest(text=text):
                self.assertEqual(self.replay(source=SHOW, history=[
                    record(text, "Shuffling Test Music from Spotify.")]), [])
        self.assertEqual(self.replay(source=TARGET), [])
        self.assertEqual(self.replay(source=SHOW, history=[record()]), [])

    def test_no_repeated_or_stale_playback(self):
        for change in [dict(old="playing"), dict(old="unavailable"), dict(old="unknown"),
                       dict(new="paused"), dict(active=False), dict(playing=False),
                       dict(device=NAMES[TARGET]), dict(device="Other speaker"), dict(speaker_state="unavailable"),
                       dict(speaker_state="playing"), dict(sources=[]),
                       dict(sources=[*NAMES.values(), NAMES[TARGET]]),
                       dict(sources=[*NAMES.values(), NAMES[WEST].upper()])]:
            with self.subTest(change=change):
                self.assertEqual(self.replay(**change), [])

    def test_final_recheck_drops_pauses_restarts_and_target_changes(self):
        for change in [
                lambda states: setattr(states[WEST], "state", "paused"),
                lambda states: setattr(states[WEST], "last_changed", instant(START + 2)),
                lambda states: setattr(states[TARGET], "state", "playing"),
                lambda states: states[TARGET].attributes.update(friendly_name="Renamed Dot"),
                lambda states: states[ACCOUNT].attributes["source_list"].append(NAMES[WEST])]:
            with self.subTest(change=change):
                self.assertEqual(self.replay(after_check=change), [])
