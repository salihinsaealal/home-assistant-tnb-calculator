"""Serve the dashboard cards and register them as a Lovelace resource.

A dashboard loads its resources before it builds the cards, so they are defined in time
on every device. A script added with add_extra_js_url races the dashboard: on slower
ones the card shows "Configuration error". It is only the fallback for YAML resources.
"""
import asyncio
import hashlib
import logging
import secrets
from pathlib import Path
from typing import Any

from aiohttp import web
from homeassistant.components.http import KEY_HASS, HomeAssistantView
from homeassistant.core import HomeAssistant

from .const import DOMAIN

try:
    from homeassistant.components.frontend import add_extra_js_url
except ImportError:  # A Home Assistant without the dashboard. The bills still count.
    add_extra_js_url = None

_LOGGER = logging.getLogger(__name__)

FOLDER = Path(__file__).parent / "frontend"
URL_PATH = f"/{DOMAIN}_cards"
CARDS_FILE = f"{URL_PATH}/tnb-cards.js"

DATA_URL = f"{DOMAIN}_cards_url"
_INJECTED = f"{DOMAIN}_cards_injected"
_WARNED = f"{DOMAIN}_cards_warned"
_LOCK = f"{DOMAIN}_cards_lock"


class CardFiles(HomeAssistantView):
    """Serve the card files and pictures, which a browser may keep for a month without asking.

    Home Assistant's own static paths would say the same of a file that is not there,
    as while an update replaces them, and a phone would remember that instead.
    """

    url = URL_PATH + "/{name:[a-z-]+[.](?:js|webp)}"
    name = f"{DOMAIN}:cards"
    requires_auth = False  # A script tag cannot sign in. There is nothing about the user in them.

    async def get(self, request: web.Request, name: str) -> web.Response:
        hass = request.app[KEY_HASS]
        try:
            body = await hass.async_add_executor_job((FOLDER / name).read_bytes)
        except OSError:
            return web.Response(status=404)
        headers = {"Cache-Control": "public, max-age=2678400"}
        if name.endswith(".webp"):  # Compressed already.
            return web.Response(body=body, content_type="image/webp", headers=headers)
        reply = web.Response(
            body=body,
            content_type="text/javascript",
            charset="utf-8",
            headers={**headers, "Vary": "Accept-Encoding"},
        )
        reply.enable_compression()  # A quarter of the size, which counts on a slow phone.
        return reply


def _digest() -> str:
    """Hash of the card files, so any change busts browser caches."""
    digest = hashlib.sha256()
    for path in sorted(FOLDER.rglob("*")):
        if path.is_file():
            digest.update(path.relative_to(FOLDER).as_posix().encode())
            digest.update(path.read_bytes())
    return digest.hexdigest()[:8]


def _lovelace(hass: HomeAssistant) -> tuple[str | None, Any]:
    """(resource mode, resource collection) across Home Assistant versions."""
    data = hass.data.get("lovelace")
    if data is None:
        return None, None
    if isinstance(data, dict):
        return data.get("mode"), data.get("resources")
    mode = getattr(data, "resource_mode", None) or getattr(data, "mode", None)
    return mode, getattr(data, "resources", None)


async def _ours(resources: Any) -> list[dict[str, Any]]:
    """The resources that point at our folder, whatever their ?v=."""
    if not getattr(resources, "loaded", True):
        await resources.async_get_info()  # Load the store, or we'd add a duplicate.
    return [
        item for item in resources.async_items() or []
        if str(item.get("url", "")).startswith(f"{URL_PATH}/")
    ]


def _report(hass: HomeAssistant, message: str, error: Exception | None) -> None:
    """Warn once per start that something went wrong; after that only for debugging."""
    level = logging.DEBUG if hass.data.get(_WARNED) else logging.WARNING
    hass.data[_WARNED] = True
    _LOGGER.log(level, message, exc_info=error)


def _inject(hass: HomeAssistant, url: str) -> bool:
    """Load the cards as a script on every page. False without `frontend:`."""
    if hass.data.get(_INJECTED):
        return True
    if add_extra_js_url is None:
        return False
    try:
        add_extra_js_url(hass, url)
    except KeyError:  # its list of scripts is not there
        return False
    hass.data[_INJECTED] = True
    return True


async def async_register_cards(hass: HomeAssistant) -> None:
    """Serve frontend/ once, then make sure the dashboard resource exists and is current.

    Never raises: the cards are not worth a failed setup.
    """
    async with hass.data.setdefault(_LOCK, asyncio.Lock()):
        try:
            url = hass.data.get(DATA_URL)
            if url is None:
                digest = await hass.async_add_executor_job(_digest)
                hass.http.register_view(CardFiles)
                # The browser keeps them without asking. So the address has to be new at each
                # start, also when the files are the same: while Home Assistant starts, the
                # file is "not found", and a proxy such as Cloudflare can keep that answer
                # for hours. tnb-cards.js gives the other files the same ending.
                url = hass.data[DATA_URL] = f"{CARDS_FILE}?v={digest}-{secrets.token_hex(4)}"

            mode, resources = _lovelace(hass)
            error = None
            if mode == "storage" and resources is not None:
                try:
                    ours = await _ours(resources)
                    item = {"res_type": "module", "url": url}
                    if not ours:
                        await resources.async_create_item(item)
                    else:
                        if ours[0].get("url") != url:
                            await resources.async_update_item(ours[0]["id"], item)
                        for extra in ours[1:]:
                            await resources.async_delete_item(extra["id"])
                    return
                except Exception as ex:  # noqa: BLE001 - the script below still loads the cards
                    error = ex

            if not _inject(hass, url):
                _report(
                    hass,
                    "Could not load the TNB Calculator dashboard cards: Home Assistant runs "
                    "without its frontend. The bills are not affected",
                    None,
                )
                if error:
                    _LOGGER.debug("Their dashboard resource failed too", exc_info=error)
            elif error:
                _report(
                    hass,
                    "Could not add the TNB Calculator dashboard cards to the dashboard "
                    "resources. They are loaded as a script on every page instead",
                    error,
                )
        except Exception as ex:  # noqa: BLE001 - never let the cards break setup
            _report(hass, "Could not load the TNB Calculator dashboard cards", ex)


async def async_unregister_cards(hass: HomeAssistant) -> None:
    """Remove the dashboard resource (when the last entry is deleted)."""
    async with hass.data.setdefault(_LOCK, asyncio.Lock()):
        mode, resources = _lovelace(hass)
        if mode != "storage" or resources is None:
            return
        try:
            for item in await _ours(resources):
                await resources.async_delete_item(item["id"])
        except Exception:  # noqa: BLE001
            _LOGGER.debug("Could not remove the dashboard cards resource", exc_info=True)
