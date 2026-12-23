"""Explicit, persistent smart-home voice permissions and deterministic HA routing."""
import asyncio
import re
import unicodedata

DOMAINS = {'cover','light','switch','input_boolean','fan','climate','media_player','scene','script','button','input_button','lock','vacuum','humidifier','automation'}

def normalise(text):
    return ' '.join(re.sub(r"[^\w\s]", ' ', unicodedata.normalize('NFKC', text).casefold()).split())

def plan(states, registry, settings, verb, target):
    """Resolve only explicitly selected entities. Never guess or fall back to Alexa."""
    value = None
    match = re.fullmatch(r'(.+?)\s+(?:to|at)\s+(\d+(?:\.\d+)?)\s*(?:%|percent|degrees)?', target, re.I)
    if match:
        target, value = match[1], float(match[2])
    wanted = normalise(target)
    matches = []
    for entity_id in settings.get('entities', []):
        state = states.get(entity_id)
        if state is None:
            continue
        entry = registry.async_get(entity_id) if registry else None
        names = [entity_id, state.attributes.get('friendly_name', entity_id)]
        names += list(getattr(entry, 'aliases', None) or [])
        names += settings.get('aliases', {}).get(entity_id, [])
        if wanted in {normalise(name) for name in names if isinstance(name, str)}:
            matches.append(entity_id)
    if len(matches) != 1:
        raise ValueError('That name matches more than one selected device. Add a unique alias.' if matches else 'No selected Home Assistant entity has that name.')
    entity_id = matches[0]
    state = states.get(entity_id)
    if state.state in ('unavailable','unknown'):
        raise ValueError('That Home Assistant entity is currently unavailable.')
    domain = entity_id.split('.')[0]
    data = {'entity_id': entity_id}
    service = None
    if verb in ('turn on','turn off') and domain in {'light','switch','input_boolean','fan','climate','media_player','humidifier','automation'}:
        service = verb.replace(' ', '_')
    elif domain == 'cover':
        service = {'open':'open_cover','close':'close_cover','stop':'stop_cover','raise':'open_cover','lower':'close_cover'}.get(verb)
        if verb == 'set' and value is not None and 0 <= value <= 100:
            service = 'set_cover_position'; data['position'] = value
    elif domain in ('scene','script') and verb in ('run','start','activate','turn on'):
        service = 'turn_on'
    elif domain in ('button','input_button') and verb in ('run','start','activate'):
        service = 'press'
    elif domain == 'lock' and verb == 'lock':
        service = 'lock'
    elif domain == 'media_player':
        service = {'pause':'media_pause','resume':'media_play','start':'media_play','stop':'media_stop','volume up on':'volume_up','volume down on':'volume_down'}.get(verb)
        if verb == 'set' and value is not None and 0 <= value <= 100:
            service = 'volume_set'; data['volume_level'] = value / 100
    elif domain == 'light' and verb in ('set','dim','brighten') and value is not None and 0 <= value <= 100:
        service = 'turn_on'; data['brightness_pct'] = value
    elif domain == 'fan' and verb == 'set' and value is not None and 0 <= value <= 100:
        service = 'set_percentage'; data['percentage'] = value
    elif domain == 'climate' and verb == 'set' and value is not None and 5 <= value <= 35:
        service = 'set_temperature'; data['temperature'] = value
    elif domain == 'vacuum':
        service = {'start':'start','stop':'stop','pause':'pause','resume':'start'}.get(verb)
    if not service:
        raise ValueError('That action is not supported for this Home Assistant entity. Nothing was changed.')
    return domain, service, data

async def execute(hass, settings, verb, target, *, before_dispatch=None):
    from homeassistant.helpers import entity_registry as er
    domain, service, data = plan(hass.states, er.async_get(hass), settings, verb, target)
    if not hass.services.has_service(domain, service):
        raise ValueError('This device does not provide the requested Home Assistant service.')
    if before_dispatch is not None:
        await before_dispatch()
    await hass.services.async_call(domain, service, data, blocking=True)
    return data['entity_id']

async def async_setup_voice(hass, runtime):
    import voluptuous as vol
    from homeassistant.components import websocket_api
    from homeassistant.helpers.storage import Store
    from homeassistant.helpers import config_validation as cv
    store = Store(hass, 1, 'studio_panel_lab.voice_control')
    runtime['voice_control'] = await store.async_load() or {'provider':'alexa','entities':[], 'aliases':{}}
    lock = asyncio.Lock()
    @websocket_api.websocket_command({
        vol.Required('type'): 'studio_panel_lab/voice_control',
        vol.Optional('settings'): {
            vol.Required('provider'): vol.In(('alexa','home_assistant')),
            vol.Required('entities'): vol.All([cv.entity_id], vol.Length(max=2000)),
            vol.Required('aliases'): {cv.entity_id: vol.All([vol.All(str, str.strip, vol.Length(min=1,max=120))], vol.Length(max=30))},
        },
    })
    @websocket_api.async_response
    async def manage(hass, connection, message):
        if not connection.user.is_admin:
            connection.send_error(message['id'], 'unauthorized', 'Administrator access required'); return
        async with lock:
            if 'settings' in message:
                settings = message['settings']
                selected = set(settings['entities'])
                if any(hass.states.get(e) is None for e in selected) or not set(settings['aliases']).issubset(selected):
                    connection.send_error(message['id'], 'invalid_entities', 'Select existing entities and attach aliases only to selected entities.'); return
                settings = {**settings, 'entities':sorted(selected)}
                await store.async_save(settings)
                runtime['voice_control'] = settings
            connection.send_result(message['id'], runtime['voice_control'])
    websocket_api.async_register_command(hass, manage)
