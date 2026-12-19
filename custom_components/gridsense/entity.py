"""Shared discovery and availability for GridSense entities."""

from collections.abc import Callable, Iterable
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.entity import EntityDescription
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import GridSenseDataUpdateCoordinator
from .devices import GridSenseDevice


class GridSenseEntity(CoordinatorEntity[GridSenseDataUpdateCoordinator]):
    """Read the current snapshot using the same identity used for discovery."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: GridSenseDataUpdateCoordinator,
        device_id: str,
        description: EntityDescription,
    ) -> None:
        super().__init__(coordinator)
        device = coordinator.data[device_id]
        self._device_id = device_id
        self.entity_description = description
        self._attr_device_info = device.info
        self._attr_unique_id = f"{device_id}_{description.key}"
        self._attr_name = f"{device.name_prefix}{description.name}"

    @property
    def available(self) -> bool:
        return super().available and self._device_id in self.coordinator.data

    @property
    def data(self) -> dict[str, Any]:
        device = self.coordinator.data.get(self._device_id)
        return device.data if device else {}


@callback
def async_setup_entities(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
    entity_class: type[GridSenseEntity],
    descriptions: Callable[[GridSenseDevice], Iterable[EntityDescription]],
) -> None:
    """Discover devices and optional readings as the gateway starts reporting them."""
    coordinator: GridSenseDataUpdateCoordinator = hass.data[DOMAIN][entry.entry_id]
    known: set[tuple[str, str]] = set()
    parents: dict[str, str | None] = {}

    def register(info: dr.DeviceInfo) -> dr.DeviceEntry:
        registry = dr.async_get(hass)
        if hasattr(dr.DeviceInfo, "via_device_id"):
            return registry.async_get_or_create_from_info(
                config_entry_id=entry.entry_id, device_info=info
            )
        return registry.async_get_or_create(config_entry_id=entry.entry_id, **info)

    @callback
    def discover() -> None:
        entities = []
        for device_id, device in coordinator.data.items():
            new = [desc for desc in descriptions(device) if (device_id, desc.key) not in known]
            # A meter can report before its inverter. Reconcile the link even
            # when all its entities have already been added on a previous poll.
            link_changed = (
                device_id in parents and device.parent and parents[device_id] != device.parent
            )
            if not new and not link_changed:
                continue
            if device.parent:
                parent = register(coordinator.data[device.parent].info)
                if hasattr(dr.DeviceInfo, "via_device_id"):
                    device.info.via_device_id = parent.id
                else:
                    device.info["via_device"] = (DOMAIN, device.parent)
                if link_changed:
                    register(device.info)
            parents[device_id] = device.parent
            for description in new:
                known.add((device_id, description.key))
                entities.append(entity_class(coordinator, device_id, description))
        if entities:
            async_add_entities(entities)

    discover()
    entry.async_on_unload(coordinator.async_add_listener(discover))
