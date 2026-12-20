"""Base entity for Tizen Link."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import TizenLinkCoordinator


class TizenLinkEntity(CoordinatorEntity[TizenLinkCoordinator]):
    """Entity of one TV."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: TizenLinkCoordinator, key: str) -> None:
        """Initialize the entity."""
        super().__init__(coordinator)
        entry = coordinator.config_entry
        device_id = entry.unique_id or entry.entry_id
        self._attr_translation_key = key
        self._attr_unique_id = f"{device_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, device_id)},
            manufacturer="Samsung",
            name=entry.title,
        )
