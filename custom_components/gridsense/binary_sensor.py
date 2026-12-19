"""Read-only GridSense device states."""

from collections.abc import Iterable

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .devices import GridSenseDevice
from .entity import GridSenseEntity, async_setup_entities

VEHICLE_CONNECTED = BinarySensorEntityDescription(
    key="vehicleConnected", name="Vehicle Connected", device_class=BinarySensorDeviceClass.PLUG
)
BINARY_SENSORS = {
    "evcharger": (VEHICLE_CONNECTED,),
    "connector": (
        VEHICLE_CONNECTED,
        BinarySensorEntityDescription(
            key="charging", name="Charging", device_class=BinarySensorDeviceClass.BATTERY_CHARGING
        ),
    ),
    "boiler": (
        BinarySensorEntityDescription(key="deviceState", name="Device State"),
        BinarySensorEntityDescription(key="relayState", name="Relay State"),
    ),
    "ups": (BinarySensorEntityDescription(key="onBattery", name="On Battery"),),
}


def _descriptions(device: GridSenseDevice) -> Iterable[BinarySensorEntityDescription]:
    if device.kind == "relay":
        for index, _ in enumerate(device.data.get("currentState") or [], start=1):
            yield BinarySensorEntityDescription(key=f"channel_{index}", name=f"Channel {index}")
    for description in BINARY_SENSORS.get(device.kind, ()):
        if description.key in device.data:
            yield description


class GridSenseBinarySensor(GridSenseEntity, BinarySensorEntity):
    """Report booleans without treating missing telemetry as off."""

    @property
    def is_on(self) -> bool | None:
        key = self.entity_description.key
        if key.startswith("channel_"):
            index = int(key.removeprefix("channel_")) - 1
            states = self.data.get("currentState") or []
            value = states[index] if index < len(states) else None
        else:
            value = self.data.get(key)
        return value if isinstance(value, bool) else None


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Set up GridSense binary sensors."""
    async_setup_entities(hass, entry, async_add_entities, GridSenseBinarySensor, _descriptions)
