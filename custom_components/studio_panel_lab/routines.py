"""Echo-scoped routines, with no fallback to another room."""
def storage_key(phrase, echo=""):
    phrase = " ".join(phrase.casefold().split())
    return echo + "::" + phrase if echo else phrase


def select_routine(routines, phrase, echo):
    normalized = storage_key(phrase)
    matches = [r for r in routines.values() if storage_key(r["phrase"]) == normalized]
    scoped = [r for r in matches if r.get("echo_show") == echo]
    if len(scoped) == 1:
        return scoped[0]
    # A room-specific phrase must never fall back to a different room or an
    # older global version of that same phrase.
    if scoped or any(r.get("echo_show") for r in matches):
        return None
    shared = [r for r in matches if not r.get("echo_show")]
    return shared[0] if len(shared) == 1 else None


async def execute_routine(hass, routine, service_for_step, *, before_dispatch=None):
    steps = [service_for_step(step) for step in routine["steps"]]
    if any(hass.states.get(data["entity_id"]) is None
           or not hass.services.has_service(domain, service)
           for domain, service, data in steps):
        raise ValueError("A routine action is unavailable.")
    if before_dispatch is not None:
        await before_dispatch()
    for domain, service, data in steps:
        await hass.services.async_call(domain, service, data, blocking=True)
