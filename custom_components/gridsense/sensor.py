"""Sensor platform for GridSense."""

from collections.abc import Iterable
from dataclasses import dataclass
from math import isfinite

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    PERCENTAGE,
    UnitOfElectricCurrent,
    UnitOfElectricPotential,
    UnitOfEnergy,
    UnitOfFrequency,
    UnitOfPower,
    UnitOfTemperature,
    UnitOfTime,
    UnitOfVolume,
    UnitOfVolumeFlowRate,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .devices import GridSenseDevice, is_grid_meter
from .entity import GridSenseEntity, async_setup_entities


@dataclass(frozen=True, kw_only=True)
class GridSenseSensorDescription(SensorEntityDescription):
    """Map a gateway field to a stable Home Assistant entity key."""

    field: str
    divisor: int = 1


def _measurement(
    key: str, name: str, field: str, device_class: SensorDeviceClass | None, unit: str
) -> GridSenseSensorDescription:
    return GridSenseSensorDescription(
        key=key,
        name=name,
        field=field,
        device_class=device_class,
        native_unit_of_measurement=unit,
        state_class=SensorStateClass.MEASUREMENT,
    )


def _power(key: str, name: str, field: str) -> GridSenseSensorDescription:
    return _measurement(key, name, field, SensorDeviceClass.POWER, UnitOfPower.WATT)


def _temperature(key: str, name: str, field: str) -> GridSenseSensorDescription:
    return _measurement(key, name, field, SensorDeviceClass.TEMPERATURE, UnitOfTemperature.CELSIUS)


def _energy(key: str, name: str, field: str, *, total: bool = True) -> GridSenseSensorDescription:
    return GridSenseSensorDescription(
        key=key,
        name=name,
        field=field,
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        state_class=SensorStateClass.TOTAL_INCREASING if total else None,
        divisor=1000,
    )


def _text(key: str, name: str, field: str) -> GridSenseSensorDescription:
    return GridSenseSensorDescription(key=key, name=name, field=field)


AC_POWER = _power("power_ac", "AC Power", "powerAc")
DC_POWER = _power("power_dc", "DC Power", "powerDc")
TEMPERATURE = _temperature("temperature", "Temperature", "temperature")
TOTAL_CHARGED = _energy("total_energy_charged", "Total Energy Charged", "totalEnergyCharged")
BATTERY_SENSORS = (
    _power("power_dc", "Battery Power", "powerDc"),
    _measurement(
        "state_of_energy", "State of Energy", "soe", SensorDeviceClass.BATTERY, PERCENTAGE
    ),
    _energy("available_energy", "Available Energy", "availableEnergy", total=False),
    TOTAL_CHARGED,
    _energy("total_energy_discharged", "Total Energy Discharged", "totalEnergyDischarged"),
)
METER_TOTALS = (
    _energy("grid_import_total", "Imported Energy", "totalImportAc"),
    _energy("grid_export_total", "Exported Energy", "totalExportAc"),
)
CHARGER_SENSORS = (
    AC_POWER,
    DC_POWER,
    TEMPERATURE,
    TOTAL_CHARGED,
    _energy("daily_energy_charged", "Daily Energy Charged", "dailyEnergyCharged"),
    _energy("session_energy", "Session Energy", "currentSessionEnergyCharged", total=False),
    _measurement(
        "last_written_current",
        "Current Setpoint",
        "lastWrittenCurrent",
        SensorDeviceClass.CURRENT,
        UnitOfElectricCurrent.AMPERE,
    ),
)
SENSORS = {
    "inverter": (
        AC_POWER,
        DC_POWER,
        _power("power_dc_pv_total", "PV Total Power", "powerDcPvTotal"),
        _energy("energy_injected_total", "Energy Injected", "totalEnergyInjected"),
        _temperature("heatsink_temperature", "Heatsink Temperature", "temperatureHeatsink"),
    ),
    "battery": BATTERY_SENSORS,
    "bms": (
        *BATTERY_SENSORS,
        TEMPERATURE,
        _measurement("state_of_health", "State of Health", "soh", None, PERCENTAGE),
        _measurement(
            "voltage_dc",
            "DC Voltage",
            "voltageDc",
            SensorDeviceClass.VOLTAGE,
            UnitOfElectricPotential.VOLT,
        ),
        _measurement(
            "current_dc",
            "DC Current",
            "currentDc",
            SensorDeviceClass.CURRENT,
            UnitOfElectricCurrent.AMPERE,
        ),
    ),
    "energymeter": (_power("grid_power", "AC Power", "powerAc"), *METER_TOTALS),
    "grid": (_power("grid_power", "Grid Power", "powerAc"), *METER_TOTALS),
    "evcharger": (
        *CHARGER_SENSORS,
        _text("status", "Status", "vendorStatusString"),
    ),
    "connector": (
        *CHARGER_SENSORS,
        _text("status", "Status", "status"),
        _measurement("soc", "State of Charge", "soc", SensorDeviceClass.BATTERY, PERCENTAGE),
        _measurement(
            "session_duration",
            "Session Duration",
            "currentSessionDuration",
            SensorDeviceClass.DURATION,
            UnitOfTime.SECONDS,
        ),
    ),
    "boiler": (
        AC_POWER,
        TEMPERATURE,
        _temperature("temperature_2", "Temperature 2", "temperature2"),
        _temperature("temperature_3", "Temperature 3", "temperature3"),
        _temperature("temperature_4", "Temperature 4", "temperature4"),
        _temperature("target_temperature", "Target Temperature", "targetTemperature"),
        _temperature("minimum_temperature", "Minimum Temperature", "minimumTemperature"),
        _power("available_power", "Available Power", "availablePower"),
        _power("last_written_power", "Power Setpoint", "lastWrittenPower"),
        _text("mode", "Mode", "boilerMode"),
        _text("status", "Status", "vendorStatusString"),
    ),
    "watermeter": (
        _measurement(
            "flow_rate",
            "Flow Rate",
            "flowRate",
            SensorDeviceClass.VOLUME_FLOW_RATE,
            UnitOfVolumeFlowRate.LITERS_PER_MINUTE,
        ),
        GridSenseSensorDescription(
            key="total_volume",
            name="Total Volume",
            field="totalVolume",
            device_class=SensorDeviceClass.WATER,
            native_unit_of_measurement=UnitOfVolume.CUBIC_METERS,
            state_class=SensorStateClass.TOTAL_INCREASING,
            divisor=1000,
        ),
    ),
    "ups": (
        _text("output_source", "Output Source", "outputSource"),
        _text("battery_status", "Battery Status", "batteryStatus"),
        _measurement(
            "battery_charge",
            "Battery Charge",
            "batteryCharge",
            SensorDeviceClass.BATTERY,
            PERCENTAGE,
        ),
        _measurement(
            "battery_voltage",
            "Battery Voltage",
            "batteryVoltage",
            SensorDeviceClass.VOLTAGE,
            UnitOfElectricPotential.VOLT,
        ),
        _temperature("battery_temperature", "Battery Temperature", "batteryTemperature"),
        _measurement(
            "time_on_battery",
            "Time on Battery",
            "secondsOnBattery",
            SensorDeviceClass.DURATION,
            UnitOfTime.SECONDS,
        ),
        _measurement(
            "runtime_remaining",
            "Runtime Remaining",
            "estimatedMinutesRemaining",
            SensorDeviceClass.DURATION,
            UnitOfTime.MINUTES,
        ),
        _power("output_power", "Output Power", "outputPower"),
        _measurement("output_load", "Output Load", "outputLoad", None, PERCENTAGE),
        *(
            _measurement(
                f"{side}_frequency",
                f"{side.title()} Frequency",
                f"{side}Frequency",
                SensorDeviceClass.FREQUENCY,
                UnitOfFrequency.HERTZ,
            )
            for side in ("input", "output")
        ),
        *(
            _measurement(
                f"{side}_voltage_l{phase}",
                f"{side.title()} Voltage L{phase}",
                f"{side}VoltageL{phase}",
                SensorDeviceClass.VOLTAGE,
                UnitOfElectricPotential.VOLT,
            )
            for side in ("input", "output")
            for phase in (1, 2, 3)
        ),
        *(
            _measurement(
                f"output_current_l{phase}",
                f"Output Current L{phase}",
                f"outputCurrentL{phase}",
                SensorDeviceClass.CURRENT,
                UnitOfElectricCurrent.AMPERE,
            )
            for phase in (1, 2, 3)
        ),
    ),
    "sgready": (
        _text("mode", "Mode", "mode"),
        _text("state", "State", "stateName"),
        _power("grid_power", "Grid Power", "gridPowerWatts"),
    ),
}


def _descriptions(device: GridSenseDevice) -> Iterable[GridSenseSensorDescription]:
    kind = device.kind
    if kind == "energymeter" and is_grid_meter(device.data):
        kind = "grid"
    for description in SENSORS.get(kind, ()):
        # Keep the original sensor sets even when a reading is temporarily missing.
        if (
            kind in ("inverter", "battery", "grid")
            or device.data.get(description.field) is not None
        ):
            yield description


class GridSenseSensor(GridSenseEntity, SensorEntity):
    """Read a measurement or status from a GridSense device."""

    entity_description: GridSenseSensorDescription

    @property
    def native_value(self) -> float | str | None:
        description = self.entity_description
        if (
            description.field == "gridPowerWatts"
            and (self.data.get("decision") or {}).get("meterFresh") is False
        ):
            return None
        value = self.data.get(description.field)
        if description.native_unit_of_measurement is None:
            return value if isinstance(value, str) else None
        if isinstance(value, bool) or not isinstance(value, (int, float, str)):
            return None
        try:
            number = float(value)
        except ValueError:
            return None
        return number / description.divisor if isfinite(number) else None


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Set up GridSense sensors."""
    async_setup_entities(hass, entry, async_add_entities, GridSenseSensor, _descriptions)
