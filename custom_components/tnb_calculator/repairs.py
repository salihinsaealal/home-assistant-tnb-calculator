"""Repair notice that asks whether an impossible meter jump was real usage."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from homeassistant.components.repairs import RepairsFlow
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResult

from .const import DOMAIN


class PendingJumpFlow(RepairsFlow):
    """Ask whether to count or ignore the pending jump of one meter."""

    def __init__(self, entry_id: str, meter: str) -> None:
        """Initialize the flow."""
        self._entry_id = entry_id
        self._meter = meter
        self._shown: tuple[float, datetime] | None = None  # the jump asked about

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        """Ask the question."""
        return await self._async_handle(None)

    async def async_step_count(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        """Add the jump to the usage."""
        return await self._async_handle(True)

    async def async_step_ignore(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        """Leave the jump out."""
        return await self._async_handle(False)

    async def _async_handle(self, count: bool | None) -> FlowResult:
        """Carry out the answer, or ask first if this is not the jump that was shown."""
        entry_data = self.hass.data.get(DOMAIN, {}).get(self._entry_id)
        if entry_data is None:
            return self.async_abort(reason="not_loaded")
        coordinator = entry_data["coordinator"]
        pending = coordinator.pending_jump(self._meter)
        if pending is None:
            return self.async_abort(reason="resolved")

        # The jump can have grown since the dialog was opened.
        jump = (pending.kwh, pending.end)
        if count is None or jump != self._shown:
            self._shown = jump
            return self.async_show_menu(
                step_id="init",
                menu_options=["count", "ignore"],
                description_placeholders=coordinator.jump_placeholders(self._meter, pending),
            )
        await coordinator.async_resolve_pending(self._meter, count)
        return self.async_create_entry(title="", data={})


async def async_create_fix_flow(
    hass: HomeAssistant, issue_id: str, data: dict[str, Any]
) -> RepairsFlow:
    """Return the flow behind the notice's Fix button."""
    return PendingJumpFlow(data["entry_id"], data["meter"])
