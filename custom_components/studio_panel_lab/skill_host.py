"""Forward signed Alexa requests to the isolated local skill app."""

from urllib.parse import urlsplit

from aiohttp import ClientError, ClientTimeout, web
from homeassistant.components.http import HomeAssistantView
from homeassistant.components import webhook
from homeassistant.helpers.aiohttp_client import async_get_clientsession

BACKEND = "http://local-studio-panel-skill:8080"
SOUNDS = {"input_ok_4.mp3", "padd_3.mp3", "processing3.mp3", "scrshow.mp3"}
LIMIT = 1024 * 1024


class SkillHostView(HomeAssistantView):
    url = "/api/studio_panel_lab/alexa"
    name = "api:studio_panel_lab:alexa"
    requires_auth = False  # The app verifies Amazon's signature, timestamp and skill ID.

    def __init__(self, hass, backend=BACKEND):
        parsed = urlsplit(backend)
        if (parsed.scheme != "http" or not parsed.hostname or parsed.username or parsed.password
                or parsed.path not in ("", "/") or parsed.query or parsed.fragment):
            raise ValueError("skill_host_url must be the internal HTTP app address")
        self.hass = hass
        self.backend = backend.rstrip("/")

    async def post(self, request):
        headers = {name: request.headers[name] for name in
                   ("SignatureCertChainUrl", "Signature-256", "Signature") if name in request.headers}
        if "SignatureCertChainUrl" not in headers or not any(
                name in headers for name in ("Signature-256", "Signature")):
            raise web.HTTPUnauthorized()
        if getattr(request, "content_length", None) and request.content_length > LIMIT:
            raise web.HTTPRequestEntityTooLarge(max_size=LIMIT, actual_size=request.content_length)
        body = bytearray()
        stream = request.content
        while chunk := await stream.read(65536):
            body.extend(chunk)
            if len(body) > LIMIT:
                raise web.HTTPRequestEntityTooLarge(max_size=LIMIT, actual_size=len(body))
        try:
            async with async_get_clientsession(self.hass).post(
                self.backend + "/ask", data=bytes(body), headers=headers,
                timeout=ClientTimeout(total=9), allow_redirects=False,
            ) as response:
                result = bytearray()
                async for chunk in response.content.iter_chunked(65536):
                    result.extend(chunk)
                    if len(result) > LIMIT:
                        raise web.HTTPBadGateway()
                return web.Response(body=bytes(result), status=response.status, content_type="application/json")
        except (ClientError, TimeoutError) as exc:
            raise web.HTTPServiceUnavailable() from exc


class SkillSoundView(HomeAssistantView):
    url = "/api/studio_panel_lab/skill_audio/{filename}"
    name = "api:studio_panel_lab:skill_audio"
    requires_auth = False  # Only the four bundled, non-private acknowledgement clips.

    def __init__(self, hass, backend=BACKEND):
        parsed = urlsplit(backend)
        if (parsed.scheme != "http" or not parsed.hostname or parsed.username or parsed.password
                or parsed.path not in ("", "/") or parsed.query or parsed.fragment):
            raise ValueError("skill_host_url must be the internal HTTP app address")
        self.hass = hass
        self.backend = backend.rstrip("/")

    async def get(self, request, filename):
        if filename not in SOUNDS:
            raise web.HTTPNotFound()
        try:
            async with async_get_clientsession(self.hass).get(
                self.backend + "/media/" + filename, timeout=ClientTimeout(total=5),
                allow_redirects=False,
            ) as response:
                if response.status != 200:
                    raise web.HTTPNotFound()
                body = bytearray()
                async for chunk in response.content.iter_chunked(16384):
                    body.extend(chunk)
                    if len(body) > 65536:
                        raise web.HTTPBadGateway()
                return web.Response(body=bytes(body), content_type="audio/mpeg",
                                    headers={"Cache-Control": "public, max-age=86400"})
        except (ClientError, TimeoutError) as exc:
            raise web.HTTPServiceUnavailable() from exc


SKILL_WEBHOOK_ID = "studio_panel_lab_alexa"


def register_skill_cloudhook(hass, view):
    """Expose the same signed-request handler to HA's supported webhook relay."""
    async def handle(hass, webhook_id, request):
        try:
            return await view.post(request)
        except web.HTTPException as response:
            return response

    webhook.async_register(hass, "studio_panel_lab", "Studio Panel Lab Alexa skill",
                           SKILL_WEBHOOK_ID, handle, local_only=False,
                           allowed_methods=("POST",))
