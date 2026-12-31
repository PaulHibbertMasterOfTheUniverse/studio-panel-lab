"""Scoped Home Assistant endpoint for the separate Studio Panel Lab skill."""

import asyncio
import hmac
from io import BytesIO
import json
import logging
import re
import time
from uuid import uuid4
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlencode, urlsplit

from aiohttp import ClientError, ClientTimeout

from aiohttp import web
import voluptuous as vol
from homeassistant.components.camera import async_get_image, async_get_stream_source, async_request_stream
from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.components.http import HomeAssistantView
from homeassistant.components import websocket_api
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.storage import Store

from .direct_voice import async_setup_voice, execute as execute_direct_voice
from .doorbell import DoorbellTakeover
from .music_routing import music_query
from .skill_host import SkillHostView, SkillSoundView, register_skill_cloudhook
from .recovery import RecoveryGuard
from .routines import storage_key as scoped_routine_key, select_routine, execute_routine

_LOGGER = logging.getLogger(__name__)

DOMAIN = "studio_panel_lab"
BASE_PATH = "/api/studio_panel_lab"
DISPLAY = "sensor.studio_panel_lab_display"
ROTATIONS = ("auto", "0", "90", "180", "270")
ROTATION_FILTERS = {"90": "transpose=clock,", "180": "hflip,vflip,", "270": "transpose=cclock,"}
PAGE_SLOTS = {1: 0, 2: 1, 3: 2}
QUICK_ACTIONS = {
    "script": "turn_on", "scene": "turn_on", "input_button": "press",
}
QUICK_DOMAINS = {*QUICK_ACTIONS, "lock"}
ROUTINE_ACTIONS = {
    "input_button": {"press"},
    "input_boolean": {"turn_on", "turn_off"},
    "light": {"turn_on", "turn_off", "brightness"},
    "switch": {"turn_on", "turn_off"},
    "cover": {"open_cover", "close_cover", "set_cover_position"},
    "fan": {"turn_on", "turn_off"},
    "scene": {"turn_on"},
    "script": {"turn_on"},
}


def routine_key(phrase):
    return " ".join(phrase.casefold().split())


def routine_service(step):
    domain = step["entity_id"].split(".", 1)[0]
    action = step["action"]
    if action not in ROUTINE_ACTIONS.get(domain, ()):
        raise ValueError("Choose an action supported by the selected entity.")
    data = {"entity_id": step["entity_id"]}
    if action in {"brightness", "set_cover_position"}:
        if "level" not in step:
            raise ValueError("Enter a percentage for this action.")
        data["brightness_pct" if action == "brightness" else "position"] = step["level"]
    return domain, "turn_on" if action == "brightness" else action, data


IMAGE_LIMIT = 16 * 1024 * 1024
MEDIA_ACTIONS = ("volume_set", "media_play_pause", "media_next_track", "media_previous_track")
SPOTIFY_ACTIONS = (
    "get_playlist_favorites", "search_all", "get_player_playback_state",
    "player_media_play_tracks", "player_media_play_context", "player_transfer_playback",
    "player_media_pause", "player_media_resume", "player_media_skip_next", "player_media_skip_previous",
    "get_player_recent_tracks", "get_playlist", "get_track",
)
FIELDS = {
    ("light", "turn_on"): {"brightness_pct", "rgb_color", "color_temp_kelvin"},
    ("media_player", "volume_set"): {"volume_level"},
    ("spotifyplus", "get_playlist_favorites"): {"limit"},
    ("spotifyplus", "get_player_recent_tracks"): {"limit"},
    ("spotifyplus", "get_playlist"): {"playlist_id"},
    ("spotifyplus", "get_track"): {"track_id"},
    ("spotifyplus", "search_all"): {"criteria", "criteria_type", "limit_total"},
    ("spotifyplus", "player_media_play_tracks"): {"uris", "device_id"},
    ("spotifyplus", "player_media_play_context"): {"context_uri", "device_id", "shuffle"},
    ("spotifyplus", "player_transfer_playback"): {"device_id", "play"},
    ("spotifyplus", "player_media_pause"): {"device_id"},
}
STATE_FIELDS = {
    "current_position", "supported_features", "brightness", "color_temp_kelvin", "supported_color_modes", "min_color_temp_kelvin", "max_color_temp_kelvin",
    "media_title", "media_artist", "media_album_name", "volume_level", "source", "media_content_id",
}


class CameraRendition:
    """One on-demand MPEG-TS HLS encoder for the Echo Show."""

    def __init__(self, hass, entity_id, rotation="auto", dewarp=False):
        self.hass = hass
        self.entity_id = entity_id
        self.rotation = rotation
        self.dewarp = dewarp
        self.lock = asyncio.Lock()
        self.process = None
        self.encoder_errors = None
        self.directory = None
        self.expire_task = None
        self.active_at = 0
        self.phase = "idle"
        self.direct_input = False
        self.playlists = 0
        self.segments = 0
        hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, self.shutdown)

    async def shutdown(self, _event):
        async with self.lock:
            if self.expire_task:
                self.expire_task.cancel()
            await self.stop()

    async def stop(self):
        if self.process and self.process.returncode is None:
            self.process.kill()
            await self.process.wait()
        self.process = None
        if self.encoder_errors:
            await self.encoder_errors
            self.encoder_errors = None
        if self.directory:
            await self.hass.async_add_executor_job(self.directory.cleanup)
            self.directory = None

    async def expire(self):
        while True:
            await asyncio.sleep(15)
            async with self.lock:
                if time.monotonic() - self.active_at >= 35:
                    await self.stop()
                    self.expire_task = None
                    return

    async def playlist_path(self, prefer_direct=True):
        async with self.lock:
            self.active_at = time.monotonic()
            if not self.process or self.process.returncode is not None:
                await self.stop()
                self.phase = "opening camera"
                try:
                    source = await async_get_stream_source(self.hass, self.entity_id) if prefer_direct else None
                    scheme = urlsplit(source or "").scheme
                    self.direct_input = scheme in {"rtsp", "rtsps", "http", "https", "rtmp", "rtmps"}
                    if not self.direct_input:
                        path = await async_request_stream(self.hass, self.entity_id, "hls")
                        if not isinstance(path, str) or not re.fullmatch(r"/api/hls/[A-Za-z0-9_/-]+\.m3u8", path):
                            raise web.HTTPBadGateway()
                        source = "http://127.0.0.1:8123" + path
                        input_flags = ("-live_start_index", "-1")
                    else:
                        input_flags = ("-rtsp_transport", "tcp", "-timeout", "10000000") if scheme in {"rtsp", "rtsps"} else ("-rw_timeout", "10000000")
                except (HomeAssistantError, web.HTTPException, ValueError) as exc:
                    self.phase = "Home Assistant camera source unavailable"
                    raise web.HTTPBadGateway() from exc
                self.directory = await self.hass.async_add_executor_job(TemporaryDirectory, None, "studio-panel-x16-")
                self.phase = "starting encoder"
                try:
                    self.process = await asyncio.create_subprocess_exec(
                        "ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error",
                        *(input_flags if self.direct_input else ("-rw_timeout", "10000000", *input_flags)),
                        *(("-noautorotate",) if self.rotation != "auto" else ()),
                        "-i", source,
                        "-f", "lavfi", "-i", "anullsrc=r=48000:cl=mono",
                        "-map", "0:v:0", "-map", "1:a:0", "-shortest",
                        "-vf", ROTATION_FILTERS.get(self.rotation, "")
                        + ("lenscorrection=k1=-0.16:k2=0.02:i=bilinear," if self.dewarp else "")
                        + "fps=20,scale=960:540:force_original_aspect_ratio=decrease:force_divisible_by=2",
                        "-c:v", "libx264", "-profile:v", "baseline", "-level:v", "3.1",
                        "-pix_fmt", "yuv420p", "-preset", "ultrafast", "-tune", "zerolatency",
                        "-g", "40", "-sc_threshold", "0", "-maxrate", "1400k", "-bufsize", "2800k",
                        "-c:a", "aac", "-b:a", "32k", "-f", "hls",
                        "-hls_time", "2", "-hls_start_number_source", "epoch", "-hls_list_size", "10",
                        "-hls_delete_threshold", "12", "-hls_segment_type", "mpegts",
                        "-hls_flags", "delete_segments+independent_segments+temp_file+omit_endlist+program_date_time",
                        "-hls_segment_filename", "x16-%09d.ts", "x16-live.m3u8",
                        cwd=self.directory.name, stdout=asyncio.subprocess.DEVNULL,
                        stderr=asyncio.subprocess.PIPE,
                    )
                except OSError as exc:
                    self.phase = "could not start FFmpeg"
                    await self.stop()
                    raise web.HTTPBadGateway() from exc
                self.encoder_errors = asyncio.create_task(self.collect_encoder_errors(self.process))
                if not self.expire_task:
                    self.expire_task = self.hass.async_create_background_task(self.expire(), "Studio Panel Lab camera idle stop")
            return Path(self.directory.name) / "x16-live.m3u8"

    @staticmethod
    async def collect_encoder_errors(process):
        tail = b""
        if process.stderr:
            while chunk := await process.stderr.read(4096):
                tail = (tail + chunk)[-8192:]
        return tail.lower()

    @staticmethod
    def encoder_failure(errors):
        for pattern, reason in (
            (b"401", "camera authentication rejected"),
            (b"403", "camera access denied"),
            (b"connection refused", "camera connection refused"),
            (b"timed out", "camera connection timed out"),
            (b"invalid data", "invalid camera stream"),
            (b"no route", "camera network unreachable"),
            (b"error initializing", "encoder initialization failed"),
            (b"option not found", "unsupported FFmpeg option"),
        ):
            if pattern in errors:
                return reason
        return "FFmpeg exited"

    async def playlist(self):
        path = await self.playlist_path()
        deadline = time.monotonic() + 17
        while time.monotonic() < deadline:
            process = self.process
            if process and process.returncode is not None:
                errors = await self.encoder_errors if self.encoder_errors else b""
                self.phase = f"{self.encoder_failure(errors)} ({process.returncode})"
                _LOGGER.warning("Studio Panel Lab X16 %s", self.phase)
                if self.direct_input:
                    path = await self.playlist_path(prefer_direct=False)
                    continue
                raise web.HTTPBadGateway()
            try:
                content = await self.hass.async_add_executor_job(path.read_text, "utf-8")
                self.phase = "playlist served"
                self.playlists += 1
                return content
            except FileNotFoundError:
                await asyncio.sleep(0.25)
        self.phase = "encoder timed out before first segment"
        raise web.HTTPGatewayTimeout()

    async def segment(self, filename):
        async with self.lock:
            if not self.directory:
                raise web.HTTPNotFound()
            self.active_at = time.monotonic()
            path = Path(self.directory.name) / filename
            try:
                content = await self.hass.async_add_executor_job(path.read_bytes)
                self.segments += 1
                self.phase = "video segments served"
                return content
            except FileNotFoundError as exc:
                raise web.HTTPNotFound() from exc


def display_chimes(runtime, echo):
    saved = runtime.get("chimes", {}).get(echo, {})
    return {
        "music": saved.get("music", True),
        "smart_home": saved.get("smart_home", runtime.get("legacy_device_chime", True)),
    }


async def show_chime(hass, echo, enabled, *, sound="processing3.mp3"):
    """Address the registered Show explicitly; suppress the skill's second chime."""
    if not enabled:
        return False
    if not hass.services.has_service("notify", "alexa_media"):
        return True
    recovery = getattr(hass, "data", {}).get(DOMAIN, {}).get("recovery")
    if recovery and recovery.config.get("check_local_host") is False:
        return True
    from homeassistant.helpers.network import get_url, NoURLAvailableError
    from xml.sax.saxutils import escape
    try:
        base = get_url(hass, allow_internal=False, require_ssl=True, prefer_cloud=True)
    except NoURLAvailableError:
        return True
    except Exception:
        _LOGGER.warning("Studio Panel Lab could not prepare the Show acknowledgement")
        return True
    url = base.rstrip("/") + BASE_PATH + "/skill_audio/" + sound

    async def play():
        try:
            await hass.services.async_call("notify", "alexa_media", {
                "target": [echo],
                "message": '<speak><audio src="' + escape(url, {'"': '&quot;'}) + '"/></speak>',
                "data": {"type": "tts"},
            }, blocking=True)
        except Exception:
            _LOGGER.warning("Studio Panel Lab could not deliver the Show acknowledgement")

    hass.async_create_task(play())
    # Start the notification before dispatch, without waiting for audio delivery.
    await asyncio.sleep(0)
    return False


class PanelView(HomeAssistantView):
    """Expose only the named entities and actions used by the panel."""

    url = BASE_PATH + "/{kind}/{name}/{action}"
    extra_urls = [BASE_PATH + "/{kind}/{name}"]
    name = "api:studio_panel_lab"
    requires_auth = False

    def __init__(self, hass, key, photo_key, settings):
        self.hass = hass
        self.key = key
        self.allow_lock = settings.get("allow_lock") is True
        self.allow_unlock = settings.get("allow_unlock") is True
        self.allow_voice_music = settings.get("allow_voice_music") is True
        self.allow_voice_smart_home = settings.get("allow_voice_smart_home") is True
        self.quick_locks = {entity for entity in settings.get("quick_lock_entities", []) if isinstance(entity, str) and entity.startswith("lock.")}
        self.photo_key = photo_key
        self.allow_camera_snapshot = settings.get("allow_camera_snapshot") is True
        self.media_entity = settings.get("media_entity")
        self.spotify_entity = settings.get("spotify_entity")
        self.spotify_device = settings.get("spotify_device")
        self.photo_service_url = settings.get("photo_service_url")
        self.readable = {entity for entity in (self.media_entity, self.spotify_entity) if entity}
        self.allowed = {
            ("media_player", action): {self.media_entity}
            for action in MEDIA_ACTIONS if self.media_entity
        }
        if self.spotify_entity:
            self.allowed.update({("spotifyplus", action): {self.spotify_entity} for action in SPOTIFY_ACTIONS})
        self.cameras = {}
        self.playback_lock = asyncio.Lock()
        self.playback_checked_at = 0
        self.playback = None

    async def live_playback(self):
        if not self.spotify_entity:
            return None
        async with self.playback_lock:
            if time.monotonic() - self.playback_checked_at >= 3:
                self.playback_checked_at = time.monotonic()
                self.playback = None
                try:
                    async with asyncio.timeout(0.95):
                        response = await self.hass.services.async_call(
                            "spotifyplus", "get_player_playback_state", {"entity_id": self.spotify_entity},
                            blocking=True, return_response=True)
                except (HomeAssistantError, TimeoutError):
                    return None
                self.playback = response
            return self.playback

    def layout(self, request):
        fingerprint = request.query.get("device")
        runtime = self.hass.data[DOMAIN]
        sensor = runtime["display_bindings"].get(fingerprint)
        layout = runtime["layouts"].get(sensor)
        doorbell = runtime.get("doorbell")
        return doorbell.layout(runtime["echo_bindings"].get(fingerprint), layout) if doorbell else layout

    def playback_targets(self, request, layout):
        fingerprint = request.query.get("device")
        echo = self.hass.data[DOMAIN]["echo_bindings"].get(fingerprint)
        if not echo:
            return {"media": self.media_entity, "spotify": self.spotify_device}
        layout = layout or {}
        spotify_player = layout.get("spotify_player") or echo
        player_state = self.hass.states.get(spotify_player)
        spotify_name = layout.get("spotify_connect_name") or (
            player_state.name if player_state else None
        )
        return {"media": layout.get("volume_player") or echo, "spotify": spotify_name}

    def camera_for(self, entity, rotation="auto", dewarp=False):
        if not self.allow_camera_snapshot or not entity:
            return None
        key = (entity, rotation, dewarp)
        if key not in self.cameras:
            self.cameras[key] = CameraRendition(self.hass, entity, rotation, dewarp)
        return self.cameras[key]

    def authenticate(self, request):
        supplied = request.headers.get("Authorization", "")
        if not hmac.compare_digest(supplied.encode(), self.key):
            raise web.HTTPUnauthorized()

    def media_signature(self, scope, expires):
        return hmac.digest(self.key, f"{scope}:{expires}".encode(), "sha256").hex()

    def media_url(self, scope, expires=None):
        expires = expires or str(int(time.time()) + 900)
        query = urlencode({"expires": expires, "sig": self.media_signature(scope, expires)})
        return f"{BASE_PATH}/media/{scope}?{query}"

    def spotify_cover(self):
        state = self.hass.states.get(self.spotify_entity) if self.spotify_entity else None
        picture = state.attributes.get("entity_picture") if state else None
        if not isinstance(picture, str) or not picture:
            return None, None
        path = urlsplit(picture)
        if path.scheme or path.netloc or path.path != f"/api/media_player_proxy/{self.spotify_entity}":
            return None, None
        if not re.fullmatch(r"token=[a-f0-9]+(?:&cache=[a-f0-9]+)?", path.query):
            return None, None
        fingerprint = hmac.digest(self.key, picture.encode(), "sha256").hex()[:24]
        return f"spotify-cover-{fingerprint}", picture

    async def spotify_cover_response(self, scope, headers):
        current_scope, picture = self.spotify_cover()
        if scope != current_scope:
            raise web.HTTPNotFound()
        try:
            async with async_get_clientsession(self.hass).get(
                "http://127.0.0.1:8123" + picture,
                timeout=ClientTimeout(total=4), allow_redirects=False,
            ) as upstream:
                if upstream.status != 200 or upstream.content_type not in {"image/jpeg", "image/png", "image/webp"}:
                    raise web.HTTPBadGateway()
                content = bytearray()
                async for chunk in upstream.content.iter_chunked(65536):
                    content.extend(chunk)
                    if len(content) > 2 * 1024 * 1024:
                        raise web.HTTPBadGateway()
                return web.Response(body=bytes(content), content_type=upstream.content_type, headers=headers)
        except (ClientError, TimeoutError) as exc:
            raise web.HTTPBadGateway() from exc

    async def media(self, request, scope):
        expires = request.query.get("expires", "")
        signature = request.query.get("sig", "")
        if (
            not re.fullmatch(r"[0-9]{10}", expires)
            or not int(time.time()) <= int(expires) <= int(time.time()) + 900
            or not re.fullmatch(r"[a-f0-9]{64}", signature)
            or not hmac.compare_digest(signature, self.media_signature(scope, expires))
        ):
            raise web.HTTPUnauthorized()
        headers = {"Cache-Control": "private, no-store"}
        if scope.startswith("spotify-cover-"):
            return await self.spotify_cover_response(scope, headers)
        camera_entity = None
        prefix = ""
        rotation = "auto"
        dewarp = False
        match = re.fullmatch(r"cam-([a-z0-9_]+)~(?:(auto|0|90|180|270)~)?(dewarp~)?(x16(?:-live\.m3u8|-[0-9]{9,12}\.ts)?)", scope)
        if match:
            camera_entity = "camera." + match[1]
            rotation = match[2] or "auto"
            dewarp = bool(match[3])
            if not any(layout.get("camera") == camera_entity and layout.get("camera_rotation", "auto") == rotation
                       and layout.get("camera_dewarp", False) == dewarp
                       for layout in self.hass.data[DOMAIN]["layouts"].values()) and not (
                           self.hass.data[DOMAIN].get("doorbell") and
                           self.hass.data[DOMAIN]["doorbell"].camera_allowed(camera_entity, rotation, dewarp)):
                raise web.HTTPNotFound()
            prefix = f"cam-{match[1]}~" + (f"{rotation}~" if match[2] else "")
            if dewarp:
                prefix += "dewarp~"
            scope = match[4]
        camera_scope = scope == "x16" or scope == "x16-live.m3u8" or re.fullmatch(r"x16-[0-9]{9,12}\.ts", scope)
        rendition = self.camera_for(camera_entity, rotation, dewarp) if camera_scope else None
        if rendition and scope == "x16-live.m3u8":
            playlist = await rendition.playlist()
            lines = [
                self.media_url(prefix + line, expires) if re.fullmatch(r"x16-[0-9]{9,12}\.ts", line) else line
                for line in playlist.splitlines()
            ]
            return web.Response(text="\n".join(lines) + "\n", content_type="application/vnd.apple.mpegurl", headers=headers)
        if rendition and re.fullmatch(r"x16-[0-9]{9,12}\.ts", scope):
            segment = await rendition.segment(scope)
            return web.Response(body=segment, content_type="video/mp2t", headers=headers)
        if scope == "x16" and rendition:
            try:
                image = await async_get_image(self.hass, camera_entity)
            except HomeAssistantError as exc:
                raise web.HTTPBadGateway() from exc
            if rotation != "auto":
                def rotate_snapshot():
                    from PIL import Image

                    with Image.open(BytesIO(image.content)) as source:
                        result = source.rotate(-int(rotation), expand=True).convert("RGB")
                        output = BytesIO()
                        result.save(output, "JPEG", quality=86)
                        return output.getvalue()
                try:
                    content = await self.hass.async_add_executor_job(rotate_snapshot)
                except (OSError, ValueError) as exc:
                    raise web.HTTPBadGateway() from exc
                return web.Response(body=content, content_type="image/jpeg", headers=headers)
            return web.Response(body=image.content, content_type=image.content_type, headers=headers)
        if not re.fullmatch(r"photo-[0-7]", scope) or not (self.photo_key and self.photo_service_url):
            raise web.HTTPNotFound()
        return await self.nas("/photo", headers)

    async def nas(self, path, headers=None):
        client = async_get_clientsession(self.hass)
        try:
            async with client.get(
                self.photo_service_url + path, headers={"Authorization": "Bearer " + self.photo_key},
                timeout=ClientTimeout(total=6), allow_redirects=False,
            ) as upstream:
                if upstream.status != 200:
                    raise web.HTTPBadGateway()
                if path == "/settings":
                    return await upstream.json()
                if upstream.content_type not in {"image/jpeg", "image/png", "image/webp"}:
                    raise web.HTTPUnsupportedMediaType()
                data = bytearray()
                async for chunk in upstream.content.iter_chunked(65536):
                    if len(data) + len(chunk) > IMAGE_LIMIT:
                        raise web.HTTPBadGateway()
                    data.extend(chunk)
                return web.Response(body=bytes(data), content_type=upstream.content_type, headers=headers)
        except (ClientError, TimeoutError, ValueError) as exc:
            raise web.HTTPBadGateway() from exc

    def quick_lock_permissions(self, slot):
        if "lock_permissions" in slot:
            return slot["lock_permissions"]
        enabled = slot["entity_id"] in self.quick_locks
        return {"lock": enabled and self.allow_lock, "unlock": enabled and self.allow_unlock}

    def quick_status(self, layout):
        result = {}
        for slot in (layout or {}).get("quick_actions", []):
            entity_id = slot["entity_id"]
            if not entity_id.startswith("lock."):
                continue
            state = self.hass.states.get(entity_id)
            result[entity_id] = {
                "state": state.state if state else "unavailable",
                **self.quick_lock_permissions(slot),
            }
        return result

    async def run_quick_action(self, layout, entity_id, action):
        slot = next((slot for slot in (layout or {}).get("quick_actions", [])
                     if slot["entity_id"] == entity_id), None)
        if slot is None:
            raise web.HTTPForbidden()
        domain = entity_id.split(".", 1)[0]
        if domain == "lock":
            if action not in {"lock", "unlock"} or not self.quick_lock_permissions(slot).get(action, False):
                raise web.HTTPForbidden()
            state = self.hass.states.get(entity_id)
            if not state or state.state not in {"locked", "unlocked"}:
                raise web.HTTPConflict()
            if state.state == {"lock": "locked", "unlock": "unlocked"}[action]:
                return self.json(self.quick_status(layout))
        elif domain not in QUICK_ACTIONS or QUICK_ACTIONS[domain] != action:
            raise web.HTTPForbidden()
        await self.hass.services.async_call(domain, action, {"entity_id": entity_id}, blocking=True)
        return self.json(self.quick_status(layout))

    async def get(self, request, kind, name, action=None):
        if action is None and kind == "media":
            return await self.media(request, name)
        self.authenticate(request)
        if action is None and kind == "display" and name == "lab":
            sensor = self.display_sensor(request)
            previous = self.hass.states.get(sensor)
            pending = self.requested_page(sensor)
            layout = self.layout(request)
            runtime = self.hass.data[DOMAIN]
            echo = runtime["echo_bindings"].get(request.query.get("device"))
            chimes = display_chimes(runtime, echo)
            return self.json({
                "page": pending if pending is not None else previous.attributes.get("page", 0) if previous else 0,
                "layout": layout,
                "apply_layout": self.pending_layout(sensor),
                "playback_targets": self.playback_targets(request, layout),
                "voice_device_chime": chimes["smart_home"],
                "voice_music_chime": chimes["music"],
            })
        layout = self.layout(request)
        media_target = self.playback_targets(request, layout)["media"]
        if action is None and kind == "quick" and name == "status":
            return self.json(self.quick_status(layout))
        controls = {item["entity_id"] for item in layout["controls"]} if layout else set()
        if action is None and kind == "states" and (name in controls or name in self.readable or name == media_target):
            state = self.hass.states.get(name)
            if state is None:
                raise web.HTTPNotFound()
            attributes = {field: state.attributes[field] for field in STATE_FIELDS if field in state.attributes}
            picture = state.attributes.get("entity_picture")
            if name == self.spotify_entity and isinstance(picture, str):
                try:
                    image = urlsplit(picture)
                    if image.scheme == "https" and image.netloc in {"i.scdn.co", "image-cdn-ak.spotifycdn.com"}:
                        attributes["entity_picture"] = picture
                except ValueError:
                    pass
            if name == self.spotify_entity and "entity_picture" not in attributes:
                cover_scope, _ = self.spotify_cover()
                if cover_scope:
                    expiry = str((int(time.time()) + 600) // 60 * 60)
                    attributes["spotify_cover_path"] = self.media_url(cover_scope, expiry)
            return self.json({"state": state.state, "attributes": attributes})
        if action is None and kind == "playback" and name == "now":
            return self.json({"service_response": await self.live_playback()})
        if action is None and kind == "capabilities" and name == "lock":
            return self.json({"unlock": False})
        if action is None and kind == "camera":
            camera_entity = layout["camera"] if layout else None
            rotation = layout.get("camera_rotation", "auto") if layout else "auto"
            dewarp = layout.get("camera_dewarp", False) if layout else False
            rendition = self.camera_for(camera_entity, rotation, dewarp)
            if name == "status" and rendition:
                return self.json({"phase": rendition.phase, "playlists": rendition.playlists, "segments": rendition.segments})
            if name == "x16":
                prefix = f"cam-{camera_entity.split('.', 1)[1]}~{rotation}~" if layout and camera_entity else ""
                if prefix and dewarp:
                    prefix += "dewarp~"
                return self.json({
                    "path": self.media_url(prefix + "x16-live.m3u8") if rendition else None,
                    "poster": self.media_url(prefix + "x16") if rendition else None,
                }, headers={"Cache-Control": "no-store"})
        if action is None and kind == "photos" and name == "slideshow" and self.photo_key and self.photo_service_url:
            settings = await self.nas("/settings")
            seconds = settings.get("seconds", 30)
            if not isinstance(seconds, int) or not 10 <= seconds <= 300:
                seconds = 30
            return self.json({"seconds": seconds, "paths": [self.media_url(f"photo-{i}") for i in range(8)]},
                             headers={"Cache-Control": "no-store"})
        raise web.HTTPNotFound()

    def voice_music_player(self, request, echo):
        """Choose the registered Show's Alexa speaker independently of its volume target."""
        player = (self.layout(request) or {}).get("spotify_player")
        if not player or player == echo:
            return echo, ""
        entry = er.async_get(self.hass).async_get(player)
        if entry is None:
            raise web.HTTPConflict()
        if entry.platform != "alexa_media":
            # A Spotify-only player cannot receive Alexa text commands.
            return echo, ""
        state = self.hass.states.get(player)
        if not state or state.state in {"unknown", "unavailable"}:
            raise web.HTTPConflict()
        return player, state.name

    async def voice_playback(self, request, operation):
        """Play on the selected speaker while keeping the dashboard on the Show."""
        if not self.allow_voice_music:
            raise web.HTTPForbidden()
        echo = self.hass.data[DOMAIN]["echo_bindings"].get(request.query.get("device"))
        if not echo:
            raise web.HTTPForbidden()
        if operation == "pause":
            player, _ = self.voice_music_player(request, echo)
            await self.hass.services.async_call(
                "media_player", "media_pause", {"entity_id": player}, blocking=True
            )
            return self.json({})
        if request.content_type != "application/json":
            raise web.HTTPUnsupportedMediaType()
        if request.content_length is None or request.content_length > 768:
            raise web.HTTPBadRequest()
        try:
            data = await request.json()
        except ValueError as exc:
            raise web.HTTPBadRequest() from exc
        transport_commands = {
            "next": "next track",
            "previous": "previous track",
            "pause": "pause music",
            "resume": "resume music",
            "stop": "stop music",
        }
        if isinstance(data, dict) and set(data) == {"action"}:
            action = data["action"]
            if not isinstance(action, str) or action not in transport_commands:
                raise web.HTTPBadRequest()
            chime = display_chimes(self.hass.data[DOMAIN], echo)["music"]
            if action in {"next", "previous", "pause"} and self.spotify_entity:
                playback = self.hass.states.get(self.spotify_entity)
                source = playback.attributes.get("source") if playback else None
                target = self.playback_targets(request, self.layout(request))["spotify"]

                def connect_name(value):
                    return value.strip().casefold().replace("’", "'").replace("‘", "'") if isinstance(value, str) else ""

                # Keep punctuation and non-Latin characters that distinguish rooms.
                # SpotifyPlus treats "*" as a request for the default speaker.
                name = connect_name(target)
                if (playback and playback.state == "playing" and name not in {"", "*"}
                    and connect_name(source) == name
                    and sum(connect_name(s) == name for s in (playback.attributes.get("source_list") or [])) <= 1
                ):
                    service = {
                        "next": "player_media_skip_next",
                        "previous": "player_media_skip_previous",
                        "pause": "player_media_pause",
                    }[action]
                    if not self.hass.services.has_service("spotifyplus", service):
                        raise web.HTTPBadGateway()
                    reply_chime = await show_chime(self.hass, echo, chime, sound="padd_3.mp3")
                    try:
                        await self.hass.services.async_call(
                            "spotifyplus", service, {"entity_id": self.spotify_entity, "device_id": source, "delay": 0},
                            blocking=True,
                        )
                    except HomeAssistantError as exc:
                        raise web.HTTPBadGateway() from exc
                    self.playback_checked_at = 0
                    return self.json({"handled": True, "chime": reply_chime})
            player, _ = self.voice_music_player(request, echo)
            reply_chime = await show_chime(self.hass, echo, chime, sound="padd_3.mp3")
            self.hass.async_create_task(self.relay_alexa_command(
                echo, transport_commands[action], reopen_dashboard=True, reopen_delay=0.5,
                music_player=player,
            ))
            return self.json({"queued": True, "chime": reply_chime})
        if not isinstance(data, dict) or set(data) not in ({"query"}, {"query", "action"}):
            raise web.HTTPBadRequest()
        action = data.get("action", "play")
        if action not in ("play", "shuffle"):
            raise web.HTTPBadRequest()
        query = data["query"]
        if not isinstance(query, str) or not 1 <= len(query) <= 100:
            raise web.HTTPBadRequest()
        query = query.strip()
        if not re.fullmatch(r"[\w '’&.\-]+", query) or not any(char.isalnum() for char in query):
            raise web.HTTPBadRequest()
        if re.search(
            r"\b(?:and then|after that|unlock|disarm|disable|cancel|stop|turn on|turn off|set a timer)\b",
            query, re.IGNORECASE,
        ):
            raise web.HTTPBadRequest()
        player, speaker_name = self.voice_music_player(request, echo)
        try:
            query = music_query(query, speaker_name)
        except ValueError as exc:
            raise web.HTTPConflict() from exc
        reply_chime = await show_chime(self.hass, echo, display_chimes(self.hass.data[DOMAIN], echo)["music"], sound="padd_3.mp3")
        self.hass.async_create_task(self.relay_alexa_command(
            echo, f"{action} {query}", reopen_dashboard=True, music_player=player,
        ))
        return self.json({"queued": True, "chime": reply_chime})

    async def voice_smart_home(self, request):
        if not self.allow_voice_smart_home:
            raise web.HTTPForbidden()
        echo = self.hass.data[DOMAIN]["echo_bindings"].get(request.query.get("device"))
        if not echo:
            raise web.HTTPForbidden()
        if request.content_type != "application/json" or not 0 < (request.content_length or 0) <= 768:
            raise web.HTTPBadRequest()
        try:
            data = await request.json()
        except ValueError as exc:
            raise web.HTTPBadRequest() from exc
        if not isinstance(data, dict) or set(data) != {"verb", "target"}:
            raise web.HTTPBadRequest()
        verb, target = data["verb"], data["target"]
        if not isinstance(verb, str) or verb not in {
            "open", "close", "turn on", "turn off", "set", "run", "start", "lock",
            "volume up on", "volume down on",
            "raise", "lower", "increase", "decrease", "dim", "brighten",
            "stop", "pause", "resume", "activate",
        }:
            raise web.HTTPBadRequest()
        if not isinstance(target, str) or not 1 <= len(target) <= 120:
            raise web.HTTPBadRequest()
        target = target.strip()
        if not re.fullmatch(r"[\w '’&.%\-]+", target) or not any(ch.isalnum() for ch in target):
            raise web.HTTPBadRequest()
        if re.search(r"\b(?:and then|after that|unlock|disarm)\b", target, re.IGNORECASE):
            raise web.HTTPBadRequest()
        runtime = self.hass.data[DOMAIN]
        reply_chime = False

        async def acknowledge():
            nonlocal reply_chime
            reply_chime = await show_chime(self.hass, echo, display_chimes(runtime, echo)["smart_home"])

        # Known local routines take precedence over the Alexa smart-home relay,
        # including broad "run/start/activate" intent matches.
        if verb in {"run", "start", "activate", "turn on", "set"}:
            phrase = re.sub(r"^routine\s+", "", target, flags=re.IGNORECASE)
            routine = select_routine(runtime.get("routines", {}), phrase, echo)
            if routine is not None:
                try:
                    await execute_routine(self.hass, routine, routine_service, before_dispatch=acknowledge)
                except ValueError as exc:
                    raise web.HTTPConflict() from exc
                return self.json({"queued": True, "provider": "studio_panel_lab", "local_routine": True,
                                  "chime": reply_chime})
            if any(routine_key(r["phrase"]) == routine_key(phrase) for r in runtime.get("routines", {}).values()):
                # It exists in another room: fail closed, never send it to Alexa.
                return self.json({"queued": False, "error": "This routine is not configured for this Echo.", "chime": False})
        voice_settings = self.hass.data[DOMAIN].get("voice_control", {})
        if voice_settings.get("provider") == "home_assistant":
            try:
                entity_id = await execute_direct_voice(
                    self.hass, voice_settings, verb, target, before_dispatch=acknowledge
                )
            except (ValueError, HomeAssistantError) as exc:
                return self.json({"queued": False, "error": str(exc), "provider": "home_assistant", "chime": False})
            return self.json({"queued": True, "provider": "home_assistant", "entity_id": entity_id,
                              "chime": reply_chime})
        is_volume = verb in {"volume up on", "volume down on"}
        await acknowledge()
        self.hass.async_create_task(self.relay_alexa_command(
            echo, f"{verb} {target}", reopen_dashboard=True,
            reopen_delay=0.5 if is_volume else 3,
        ))
        return self.json({"queued": True, "chime": reply_chime})

    async def relay_alexa_command(self, echo, command, *, reopen_dashboard=False, reopen_delay=3,
                                  music_player=None):
        # Briefly yield so the silent skill response can close before dispatching.
        await asyncio.sleep(0.35)
        try:
            await self.hass.services.async_call(
                "media_player", "play_media",
                {
                    "entity_id": music_player or echo,
                    "media": {
                        "media_content_id": command,
                        "media_content_type": "custom",
                    },
                },
                blocking=True,
            )
        except HomeAssistantError:
            _LOGGER.warning("Studio Panel Lab could not relay an Alexa request to %s", echo)
            return
        if reopen_dashboard:
            await asyncio.sleep(reopen_delay)
            youtube = self.hass.data[DOMAIN].get("youtube")
            alerts = self.hass.data[DOMAIN].get("show_alerts")
            if (youtube and youtube.active(echo)) or (alerts and alerts.in_focus(echo)):
                return
            try:
                await self.hass.services.async_call(
                    "media_player", "play_media",
                    {"entity_id": echo, "media": {
                        "media_content_id": "open studio panel lab",
                        "media_content_type": "custom",
                    }},
                    blocking=True,
                )
            except HomeAssistantError:
                _LOGGER.warning("Studio Panel Lab could not reopen the dashboard on %s", echo)

    async def post(self, request, kind, name, action=None):
        self.authenticate(request)
        if action is None and kind == "voice" and name == "alert":
            runtime = self.hass.data[DOMAIN]
            fingerprint = request.query.get("device")
            if fingerprint not in runtime["echo_bindings"]:
                raise web.HTTPForbidden()
            if request.content_type != "application/json" or not 0 < (request.content_length or 0) <= 128:
                raise web.HTTPBadRequest()
            try:
                data = await request.json()
            except ValueError as exc:
                raise web.HTTPBadRequest() from exc
            if not isinstance(data, dict) or set(data) != {"stop"} or data["stop"] not in ("auto", "alarm", "timer"):
                raise web.HTTPBadRequest()
            return self.json({"handled": runtime["show_alerts"].stop(fingerprint, data["stop"])})
        if action is None and kind == "voice" and name == "youtube":
            runtime = self.hass.data[DOMAIN]
            echo = runtime["echo_bindings"].get(request.query.get("device"))
            if not echo:
                raise web.HTTPForbidden()
            if request.content_type != "application/json" or not 0 < (request.content_length or 0) <= 768:
                raise web.HTTPBadRequest()
            try:
                data = await request.json()
                if isinstance(data, dict) and data == {"action":"return"}:
                    result = await runtime["youtube"].manual_return(echo)
                elif isinstance(data, dict) and set(data) == {"query"}:
                    result = await runtime["youtube"].start(echo, data["query"])
                else:
                    raise ValueError()
            except (ValueError, TypeError) as exc:
                raise web.HTTPBadRequest() from exc
            return self.json(result)
        if action is None and kind == "voice" and name == "routine":
            runtime = self.hass.data[DOMAIN]
            echo = runtime["echo_bindings"].get(request.query.get("device"))
            if not echo:
                raise web.HTTPForbidden()
            try:
                data = json.loads(await request.content.read(1024))
                phrase = data["phrase"]
                if not isinstance(phrase, str) or not 1 <= len(phrase) <= 100:
                    raise ValueError()
            except (ValueError, TypeError, KeyError) as exc:
                raise web.HTTPBadRequest() from exc
            routine = select_routine(runtime["routines"], phrase, echo)
            if routine is None:
                raise web.HTTPNotFound()
            steps = [routine_service(step) for step in routine["steps"]]
            if any(self.hass.states.get(data["entity_id"]) is None
                   or not self.hass.services.has_service(domain, service)
                   for domain, service, data in steps):
                raise web.HTTPConflict()
            reply_chime = await show_chime(self.hass, echo, display_chimes(runtime, echo)["smart_home"])
            for domain, service, data in steps:
                await self.hass.services.async_call(domain, service, data, blocking=True)
            return self.json({"chime": reply_chime})
        if action is None and kind == "voice" and name == "smart_home":
            return await self.voice_smart_home(request)
        if action is None and kind == "voice" and name in {"music", "pause"}:
            return await self.voice_playback(request, name)
        if action is None and kind == "display" and name == "lab":
            body = await request.content.read(513)
            if len(body) > 512:
                raise web.HTTPBadRequest()
            try:
                data = json.loads(body)
            except ValueError as exc:
                raise web.HTTPBadRequest() from exc
            if not isinstance(data, dict) or data.get("visibility") not in ("foreground", "background", "hidden"):
                raise web.HTTPBadRequest()
            page = data.get("page")
            if type(page) is not int or page not in range(5):
                raise web.HTTPBadRequest()
            sensor = self.display_sensor(request)
            pending = self.requested_page(sensor)
            if data["visibility"] == "foreground" and page == pending:
                self.hass.data[DOMAIN]["page_requests"].pop(sensor, None)
                pending = None
            previous = self.hass.states.get(sensor)
            if page == 3:
                page = previous.attributes.get("page", 0) if previous else 0
            attributes = {
                "page": page,
                "device_fingerprint": request.query.get("device"),
                "friendly_name": "Studio Panel Lab display",
            }
            layout_ticket = self.pending_layout(sensor)
            if previous and "layout_applied_at" in previous.attributes:
                attributes["layout_applied_at"] = previous.attributes["layout_applied_at"]
            if layout_ticket and data["visibility"] == "foreground" and data.get("layout_ticket") == layout_ticket:
                attributes["layout_applied_at"] = time.time()
                self.hass.data[DOMAIN]["layout_requests"].pop(sensor, None)
                layout_ticket = None
            fingerprint = attributes["device_fingerprint"]
            runtime = self.hass.data[DOMAIN]
            echo = runtime["echo_bindings"].get(fingerprint)
            attributes["registered_echo"] = echo
            if echo:
                attributes["chimes"] = display_chimes(runtime, echo)
            self.hass.states.async_set(sensor, data["visibility"], attributes)
            guard = runtime.get("recovery_guard")
            if echo and guard:
                await guard.dashboard_reported(echo, data["visibility"])
            if fingerprint and not self.hass.data[DOMAIN]["display_bindings"]:
                discovery_sensor = f"{DISPLAY}_{fingerprint}"
                self.hass.states.async_set(discovery_sensor, data["visibility"], attributes)
            return self.json({"requested_page": pending, "apply_layout": layout_ticket})
        layout = self.layout(request)
        if kind == "quick" and action:
            return await self.run_quick_action(layout, name, action)
        action_key = (name, action)
        targets = self.playback_targets(request, layout)
        display_media = name == "media_player" and action in MEDIA_ACTIONS and targets["media"]
        configurable = {
            ("light", "turn_on"), ("light", "turn_off"), ("switch", "turn_on"), ("switch", "turn_off"),
            ("cover", "open_cover"), ("cover", "close_cover"), ("cover", "stop_cover"),
            ("cover", "set_cover_position"), ("script", "turn_on"),
        }
        if kind != "services" or action_key not in self.allowed and action_key not in configurable and not display_media:
            raise web.HTTPNotFound()
        if (request.content_length or 0) > 8192:
            raise web.HTTPRequestEntityTooLarge(max_size=8192, actual_size=request.content_length)
        body = await request.content.read(8193)
        if len(body) > 8192:
            raise web.HTTPRequestEntityTooLarge(max_size=8192, actual_size=len(body))
        try:
            data = json.loads(body)
        except ValueError as exc:
            raise web.HTTPBadRequest() from exc
        if not isinstance(data, dict):
            raise web.HTTPBadRequest()
        entity = data.get("entity_id")
        if display_media:
            allowed = {targets["media"]}
        elif layout and action_key in configurable:
            slots = layout["scripts"] if name == "script" else layout["controls"]
            allowed = {item["entity_id"] for item in slots if item["entity_id"].split(".", 1)[0] == name}
        else:
            allowed = self.allowed.get(action_key, set())
        if not isinstance(entity, str) or entity not in allowed:
            raise web.HTTPForbidden()
        fields = {"position"} if action_key == ("cover", "set_cover_position") else FIELDS.get(action_key, set())
        if action_key == ("cover", "set_cover_position") and (
            type(data.get("position")) is not int or not 0 <= data["position"] <= 100
        ):
            raise web.HTTPBadRequest()
        if data.keys() - {"entity_id"} - fields:
            raise web.HTTPBadRequest()
        for field in ("playlist_id", "track_id"):
            if field in data and not re.fullmatch(r"[A-Za-z0-9]{1,40}", str(data[field])):
                raise web.HTTPBadRequest()
        if "shuffle" in data and (
            data["shuffle"] is not True
            or not re.fullmatch(r"spotify:playlist:[A-Za-z0-9]+", str(data.get("context_uri", "")))
        ):
            raise web.HTTPBadRequest()
        if "device_id" in data or (name == "spotifyplus" and action == "player_transfer_playback"):
            if name != "spotifyplus" or not targets["spotify"]:
                raise web.HTTPForbidden()
            data["device_id"] = targets["spotify"]
        if (name, action) == ("spotifyplus", "player_transfer_playback"):
            data["play"] = True
        wants_response = (name, action) in {
            ("spotifyplus", "get_playlist_favorites"), ("spotifyplus", "search_all"),
            ("spotifyplus", "get_player_playback_state"), ("spotifyplus", "get_player_recent_tracks"),
            ("spotifyplus", "get_playlist"), ("spotifyplus", "get_track")
        }
        # Only voice requests opt in. Ordinary touches and background reads stay silent.
        feedback = {}
        category = request.query.get("voice_chime")
        if category is not None:
            music = action_key == ("spotifyplus", "player_transfer_playback")
            device = name in {"light", "switch"} and action in {"turn_on", "turn_off"}
            if not (music and category == "music" or device and category == "smart_home"):
                raise web.HTTPBadRequest()
            runtime = self.hass.data[DOMAIN]
            echo = runtime["echo_bindings"].get(request.query.get("device"))
            if not echo:
                raise web.HTTPForbidden()
            if not self.hass.services.has_service(name, action):
                raise web.HTTPBadGateway()
            feedback["chime"] = await show_chime(
                self.hass, echo, display_chimes(runtime, echo)[category],
                sound="padd_3.mp3" if music else "processing3.mp3",
            )
        result = await self.hass.services.async_call(
            name, action, data, blocking=True, return_response=wants_response
        )
        return self.json({"service_response": result} if wants_response else feedback)


    def display_sensor(self, request):
        runtime = self.hass.data[DOMAIN]
        fingerprint = request.query.get("device")
        if fingerprint is not None and not re.fullmatch(r"[a-f0-9]{64}", fingerprint):
            raise web.HTTPBadRequest()
        if not runtime["display_bindings"]:
            return DISPLAY
        if fingerprint is None:
            raise web.HTTPBadRequest()
        return runtime["display_bindings"].get(fingerprint, f"{DISPLAY}_{fingerprint}")

    def pending_layout(self, sensor):
        request = self.hass.data[DOMAIN]["layout_requests"].get(sensor)
        return request[0] if request and request[1] > time.monotonic() else None

    def requested_page(self, sensor):
        request = self.hass.data[DOMAIN]["page_requests"].get(sensor)
        return request[0] if request and request[1] > time.monotonic() else None


async def async_setup(hass, config):
    settings = config.get(DOMAIN) or {}
    token = settings.get("key", "")
    if not isinstance(token, str) or not re.fullmatch(r"[a-f0-9]{64}", token):
        return False
    photo_key = settings.get("photo_key", "")
    if not isinstance(photo_key, str) or not re.fullmatch(r"[a-f0-9]{64}", photo_key):
        photo_key = ""
    runtime = hass.data.setdefault(DOMAIN, {})
    await async_setup_voice(hass, runtime)
    echo_entity = settings.get("echo_entity")
    store = Store(hass, 1, f"{DOMAIN}.displays")
    saved_displays = await store.async_load()
    displays = saved_displays if saved_displays is not None else settings.get("displays") or {}
    if not isinstance(displays, dict):
        raise ServiceValidationError("studio_panel_lab.displays must map Echo entities to device fingerprints.")
    if any(
        not isinstance(entity, str) or not re.fullmatch(r"media_player\.[a-z0-9_]+", entity)
        or not isinstance(fingerprint, str) or not re.fullmatch(r"[a-f0-9]{64}", fingerprint)
        for entity, fingerprint in displays.items()
    ) or len(set(displays.values())) != len(displays):
        raise ServiceValidationError("Each Echo must have a unique Studio Panel Lab device fingerprint.")
    sensors = {entity: DISPLAY if entity == echo_entity else f"{DISPLAY}_{entity.split('.', 1)[1]}"
               for entity in displays}
    runtime.update(
        display_bindings={fingerprint: sensors[entity] for entity, fingerprint in displays.items()},
        echo_bindings={fingerprint: entity for entity, fingerprint in displays.items()},
        page_requests={},
        layout_requests={},
        layouts={},
    )
    from .youtube import YoutubeSessions
    runtime["youtube"] = YoutubeSessions(hass, runtime)
    await runtime["youtube"].setup()
    from .alerts import ShowAlerts
    runtime["show_alerts"] = ShowAlerts(hass, er, runtime["echo_bindings"])
    hass.bus.async_listen("alexa_media_notification_event", runtime["show_alerts"].notification)
    layout_store = Store(hass, 1, f"{DOMAIN}.layouts")
    layouts = runtime["layouts"]
    stored_layouts = await layout_store.async_load()
    if isinstance(stored_layouts, dict):
        layouts.update(stored_layouts)

    routine_store = Store(hass, 1, f"{DOMAIN}.routines")
    routines = await routine_store.async_load() or {}
    runtime["routines"] = routines
    routine_lock = asyncio.Lock()
    phrase_schema = vol.All(str, str.strip, vol.Length(min=1, max=100))

    @websocket_api.websocket_command({
        vol.Required("type"): f"{DOMAIN}/routines",
        vol.Optional("original"): phrase_schema,
        vol.Optional("original_echo_show"): cv.entity_id,
        vol.Optional("echo_show"): cv.entity_id,
        vol.Optional("delete"): phrase_schema,
        vol.Optional("routine"): {
            vol.Required("phrase"): phrase_schema,
            vol.Optional("echo_show"): cv.entity_id,
            vol.Required("steps"): vol.All([{
                vol.Required("entity_id"): cv.entity_id,
                vol.Required("action"): str,
                vol.Optional("level"): vol.All(
                    int, vol.Range(min=0, max=100)),
            }], vol.Length(min=1, max=12)),
        },
    })
    @websocket_api.async_response
    async def manage_routines(hass, connection, message):
        if not connection.user.is_admin:
            connection.send_error(message["id"], "unauthorized", "Administrator access required")
            return
        routine = message.get("routine")
        async with routine_lock:
            updated = dict(routines)
            try:
                if "delete" in message:
                    updated.pop(scoped_routine_key(message["delete"], message.get("echo_show", "")), None)
                elif routine:
                    key = scoped_routine_key(routine["phrase"], routine.get("echo_show", ""))
                    if routine.get("echo_show") and routine["echo_show"] not in runtime["echo_bindings"].values():
                        raise ValueError("Register the selected Echo first.")
                    original = scoped_routine_key(message.get("original", ""), message.get("original_echo_show", ""))
                    if key in updated and key != original:
                        raise ValueError("That phrase is already in use.")
                    for step in routine["steps"]:
                        routine_service(step)
                        if hass.states.get(step["entity_id"]) is None:
                            raise ValueError("One of the selected entities no longer exists.")
                    updated.pop(original, None)
                    updated[key] = routine
            except ValueError as exc:
                connection.send_error(message["id"], "invalid_routine", str(exc))
                return
            if updated != routines:
                await routine_store.async_save(updated)
                routines.clear()
                routines.update(updated)
            connection.send_result(message["id"], list(routines.values()))

    websocket_api.async_register_command(hass, manage_routines)

    slot_schema = {vol.Required("entity_id"): cv.entity_id, vol.Required("label"): str}

    @websocket_api.websocket_command({
        vol.Required("type"): f"{DOMAIN}/layout",
        vol.Required("echo_show"): cv.entity_id,
        vol.Optional("apply", default=False): bool,
        vol.Optional("layout"): vol.Schema({
            vol.Required("controls"): [slot_schema],
            vol.Required("scripts"): [slot_schema],
            vol.Optional("quick_actions"): [{
                **slot_schema,
                vol.Optional("lock_permissions"): {
                    vol.Required("lock"): bool,
                    vol.Required("unlock"): bool,
                },
            }],
            vol.Required("camera"): vol.Any(None, cv.entity_id),
            vol.Optional("camera_rotation", default="auto"): vol.In(ROTATIONS),
            vol.Optional("camera_dewarp", default=False): bool,
            vol.Optional("camera_fill_preview", default=False): bool,
            vol.Optional("spotify_player"): vol.Any(None, cv.entity_id),
            vol.Optional("spotify_connect_name"): vol.All(str, vol.Length(max=128)),
            vol.Optional("volume_player"): vol.Any(None, cv.entity_id),
            vol.Required("pages"): [vol.In(PAGE_SLOTS)],
        }),
    })
    @websocket_api.async_response
    async def manage_layout(hass, connection, message):
        if not connection.user.is_admin:
            connection.send_error(message["id"], "unauthorized", "Administrator access required")
            return
        sensor = sensors.get(message["echo_show"])
        if not sensor:
            connection.send_error(message["id"], "invalid_echo", "Register this Echo Show first")
            return
        layout = message.get("layout")
        if layout is not None:
            controls = layout["controls"]
            scripts = layout["scripts"]
            quick = layout.setdefault("quick_actions", layouts.get(sensor, {}).get("quick_actions", []))
            camera = layout["camera"]
            pages = layout["pages"]
            players = [layout.get(field) for field in ("spotify_player", "volume_player")]
            if (len(controls) > 6 or len(scripts) > 6 or len(quick) > 3 or not pages or len(set(pages)) != len(pages)
                or not all(item["entity_id"].split(".")[0] in {"light", "cover", "switch"} for item in controls)
                or not all(item["entity_id"].startswith("script.") for item in scripts)
                or camera and (not settings.get("allow_camera_snapshot") or not camera.startswith("camera."))
                or not all(item["entity_id"].split(".", 1)[0] in QUICK_DOMAINS for item in quick)
                or any("lock_permissions" in item and not item["entity_id"].startswith("lock.") for item in quick)
                or len({item["entity_id"] for item in quick}) != len(quick)
                or any(not item["label"].strip() or len(item["label"]) > 40 for item in controls + scripts + quick)
                or any(hass.states.get(item["entity_id"]) is None for item in controls + scripts + quick)
                or camera and hass.states.get(camera) is None
                or any(player and (not player.startswith("media_player.") or hass.states.get(player) is None) for player in players)):
                connection.send_error(message["id"], "invalid_layout", "Check the entity types, labels and page order")
                return
            async with layout_lock:
                await layout_store.async_save({**layouts, sensor: layout})
                layouts[sensor] = layout
                runtime["page_requests"].pop(sensor, None)
        if message["apply"]:
            panel = hass.states.get(sensor)
            onscreen = (panel is not None and panel.state == "foreground"
                        and time.time() - panel.last_reported.timestamp() < 12)
            runtime["layout_requests"][sensor] = (uuid4().hex, time.monotonic() + 60)
            if not onscreen:
                try:
                    await hass.services.async_call("media_player", "play_media", {
                        "entity_id": message["echo_show"],
                        "media": {"media_content_type": "custom", "media_content_id": "open studio panel lab"},
                    }, blocking=True)
                except HomeAssistantError as exc:
                    connection.send_error(message["id"], "launch_failed", str(exc))
                    return
            connection.send_result(message["id"], {"in_place": onscreen})
            return
        current = layouts.get(sensor)
        if current is None:
            current = {"controls": [], "scripts": [], "camera": None, "pages": list(PAGE_SLOTS)}
        quick = [
            {**slot, "lock_permissions": panel_view.quick_lock_permissions(slot)}
            if slot["entity_id"].startswith("lock.") else slot
            for slot in current.get("quick_actions", [])
        ]
        connection.send_result(message["id"], {**current, "quick_actions": quick})

    layout_lock = asyncio.Lock()
    websocket_api.async_register_command(hass, manage_layout)
    panel_view = PanelView(hass, ("Bearer " + token).encode(), photo_key, settings)
    hass.http.register_view(skill_host_view := SkillHostView(hass, settings.get("skill_host_url", "http://local-studio-panel-skill:8080")))
    register_skill_cloudhook(hass, skill_host_view)
    hass.http.register_view(SkillSoundView(hass, settings.get("skill_host_url", "http://local-studio-panel-skill:8080")))
    hass.http.register_view(panel_view)
    chime_store = Store(hass, 1, f"{DOMAIN}.chimes")
    saved_chimes = await chime_store.async_load()
    chimes = saved_chimes if isinstance(saved_chimes, dict) else {}
    runtime["chimes"] = chimes
    entries = hass.config_entries.async_entries(DOMAIN)
    runtime["legacy_device_chime"] = entries[0].options.get("voice_device_chime", True) if entries else True
    chime_lock = asyncio.Lock()

    @websocket_api.websocket_command({
        vol.Required("type"): f"{DOMAIN}/chime",
        vol.Required("echo_show"): cv.entity_id,
        vol.Required("kind"): vol.In(("music", "smart_home")),
        vol.Required("enabled"): bool,
    })
    @websocket_api.async_response
    async def set_chime(hass, connection, message):
        if not connection.user.is_admin:
            connection.send_error(message["id"], "unauthorized", "Administrator access required")
            return
        echo = message["echo_show"]
        sensor = sensors.get(echo)
        if not sensor:
            connection.send_error(message["id"], "invalid_echo", "Register this Echo Show first")
            return
        async with chime_lock:
            value = {**display_chimes(runtime, echo), message["kind"]: message["enabled"]}
            await chime_store.async_save({**chimes, echo: value})
            chimes[echo] = value
            if panel := hass.states.get(sensor):
                hass.states.async_set(sensor, panel.state, {**panel.attributes, "chimes": value})
        connection.send_result(message["id"], value)

    websocket_api.async_register_command(hass, set_chime)
    register_lock = asyncio.Lock()

    async def register_display(call):
        target = call.data["echo_show"]
        fingerprint = call.data["fingerprint"].strip().lower()
        if not target.startswith("media_player.") or hass.states.get(target) is None:
            raise ServiceValidationError("Choose an existing Echo Show media player.")
        if not re.fullmatch(r"[a-f0-9]{64}", fingerprint):
            raise ServiceValidationError("Enter the fingerprint reported by this Echo Show.")
        async with register_lock:
            if any(entity != target and value == fingerprint for entity, value in displays.items()):
                raise ServiceValidationError("That display is already registered to another Echo Show.")
            if not displays and echo_entity and target != echo_entity:
                raise ServiceValidationError("Register the default Echo Show first to preserve its watchdog.")
            discovery = hass.states.get(f"{DISPLAY}_{fingerprint}")
            if discovery is None and displays.get(target) != fingerprint:
                raise ServiceValidationError("Open the Lab on this display before registering it.")
            sensor = DISPLAY if target == echo_entity else f"{DISPLAY}_{target.split('.', 1)[1]}"
            updated = {**displays, target: fingerprint}
            await store.async_save(updated)
            old = displays.get(target)
            if old and old != fingerprint:
                runtime["display_bindings"].pop(old, None)
                runtime["echo_bindings"].pop(old, None)
                runtime["page_requests"].pop(sensor, None)
            displays[target] = fingerprint
            sensors[target] = sensor
            runtime["display_bindings"][fingerprint] = sensor
            runtime["echo_bindings"][fingerprint] = target

    hass.services.async_register(
        DOMAIN, "register_display", register_display,
        schema=vol.Schema({vol.Required("echo_show"): cv.entity_id,
                           vol.Required("fingerprint"): str}),
    )

    async def show_page(call):
        slot = call.data["page"]
        if slot not in PAGE_SLOTS:
            raise ServiceValidationError(f"Page {slot} isn't configured.")
        target = call.data.get("echo_show", echo_entity)
        if displays and target not in sensors:
            raise ServiceValidationError("This Echo Show is not registered in Studio Panel Lab.")
        if not displays and target != echo_entity:
            raise ServiceValidationError("Register this Echo Show in studio_panel_lab.displays first.")
        sensor = sensors.get(target, DISPLAY)
        layout = layouts.get(sensor)
        if layout and slot not in layout["pages"]:
            raise ServiceValidationError(f"Page {slot} is disabled on this Echo Show.")
        panel = hass.states.get(sensor)
        onscreen = (
            panel is not None
            and panel.state == "foreground"
            and time.time() - panel.last_reported.timestamp() < 12
        )
        if not onscreen and not target:
            raise ServiceValidationError("Set studio_panel_lab.echo_entity to the Echo Show media player first.")
        runtime["page_requests"][sensor] = (PAGE_SLOTS[slot], time.monotonic() + 60)
        if not onscreen:
            await hass.services.async_call(
                "media_player", "play_media",
                {"entity_id": target, "media_content_type": "custom",
                 "media_content_id": "open studio panel lab"},
                blocking=True,
            )

    hass.services.async_register(
        DOMAIN, "show_page", show_page,
        schema=vol.Schema({vol.Required("page"): vol.All(vol.Coerce(int), vol.Range(min=1, max=10)),
                           vol.Optional("echo_show"): cv.entity_id}),
    )
    runtime["recovery_guard"] = RecoveryGuard(hass, runtime, sensors, settings.get("skill_host_url", "http://local-studio-panel-skill:8080"))
    await runtime["recovery_guard"].setup()
    runtime["doorbell"] = DoorbellTakeover(hass, runtime, sensors, settings)
    await runtime["doorbell"].setup()
    return True


async def async_setup_entry(hass, entry):
    """Expose settings for the existing YAML-configured bridge."""
    return True


async def async_unload_entry(hass, entry):
    """Allow Home Assistant to unload the settings entry."""
    return True
