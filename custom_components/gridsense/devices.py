"""Index the devices in a GridSense gateway snapshot."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from homeassistant.helpers.device_registry import DeviceInfo

from .const import DOMAIN


@dataclass
class GridSenseDevice:
    """One source of readings. Connectors share their charger's device info."""

    kind: str
    info: DeviceInfo
    data: dict[str, Any]
    name_prefix: str = ""
    parent: str | None = None


def index_devices(payload: dict[str, Any], entry_id: str) -> dict[str, GridSenseDevice]:
    """Use hardware identities because the gateway regenerates map keys on restart."""
    devices: dict[str, GridSenseDevice] = {}

    def add(
        kind: str,
        model: str,
        data: dict[str, Any],
        *,
        parent: str | None = None,
        fallback_serial: str | None = None,
    ) -> str | None:
        if not isinstance(data, dict):
            return None
        manufacturer = data.get("manufacturer") or "unknown_manufacturer"
        serial = data.get("serialNumber") or fallback_serial
        if not serial:
            return None
        key = f"{kind}_{manufacturer}_{serial}"
        if key in devices:
            return None
        model = data.get("model") or model
        name = f"{manufacturer} {model}"
        if kind == "energymeter" and data.get("options"):
            name += f" ({data['options']})"
        info = DeviceInfo(
            identifiers={(DOMAIN, key)},
            manufacturer=manufacturer,
            name=name,
            model=model,
            sw_version=str(data["version"]) if data.get("version") is not None else None,
        )
        devices[key] = GridSenseDevice(kind, info, data, parent=parent)
        return key

    inverters = payload.get("inverters") or {}
    parents = {}
    for uuid, inverter in inverters.items():
        if not isinstance(inverter, dict):
            continue
        # If the serial is missing, use the gateway-local
        # port in that case, never the transient map key or a shared placeholder.
        port = inverter.get("portIdentifier")
        parents[uuid] = add(
            "inverter",
            "Inverter",
            inverter,
            fallback_serial=f"{entry_id}_port_{port}" if port else None,
        )
    for collection, kind, model in (
        ("batteries", "battery", "Battery"),
        ("energyMeters", "energymeter", "Energy Meter"),
    ):
        for uuid, group in (payload.get(collection) or {}).items():
            parent = parents.get(uuid)
            serial = (inverters.get(uuid) or {}).get("serialNumber") or parent
            grid_index = 0
            for index, data in enumerate(group or []):
                if not isinstance(data, dict):
                    continue
                # Preserve the old fallback IDs for attached import/export meters.
                if kind == "battery":
                    fallback = f"{serial}_b{index}"
                elif is_grid_meter(data):
                    fallback = f"{serial}_m{grid_index}"
                    grid_index += 1
                else:
                    fallback = f"{serial}_meter{index}"
                key = add(
                    kind, model, data, parent=parent, fallback_serial=fallback if parent else None
                )
                if kind == "battery" and data.get("bmsData"):
                    add("bms", "Battery Management System", data["bmsData"], parent=key)

    for collection, kind, model in (
        ("evChargers", "evcharger", "EV Charger"),
        ("relays", "relay", "Relay"),
        ("boilers", "boiler", "Boiler"),
        ("waterMeters", "watermeter", "Water Meter"),
        ("upses", "ups", "UPS"),
    ):
        for data in (payload.get(collection) or {}).values():
            key = add(kind, model, data)
            if key and kind == "evcharger":
                for connector in data.get("connectors") or []:
                    if not isinstance(connector, dict) or not isinstance(
                        connector.get("connectorIndex"), int
                    ):
                        continue
                    index = connector["connectorIndex"]
                    devices[f"{key}_connector_{index}"] = GridSenseDevice(
                        "connector", devices[key].info, connector, f"Connector {index} "
                    )

    if isinstance(snapshot := payload.get("sgReady"), dict) and snapshot:
        key = f"sgready_{entry_id}"
        info = DeviceInfo(
            identifiers={(DOMAIN, key)}, manufacturer="GridSense", name="GridSense SG Ready"
        )
        devices[key] = GridSenseDevice("sgready", info, snapshot)

    return devices


def is_grid_meter(data: dict[str, Any]) -> bool:
    """Identify both main and sub import/export meters."""
    options = data.get("options")
    return isinstance(options, str) and "export+import" in options.lower()
