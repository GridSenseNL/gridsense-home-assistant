"""GridSense discovery and updates against the gateway's local device contract."""

from unittest import IsolatedAsyncioTestCase
from unittest.mock import Mock, patch

from custom_components.gridsense import binary_sensor, sensor
from custom_components.gridsense.coordinator import _sanitize_payload
from custom_components.gridsense.devices import index_devices


class DeviceTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.coordinator = Mock(data={}, last_update_success=True)
        self.entities = {}
        self.entry = Mock(entry_id="gateway")
        hass = Mock(data={"gridsense": {"gateway": self.coordinator}})
        registry = patch("custom_components.gridsense.entity.dr.async_get").start()
        self.addCleanup(patch.stopall)
        self.registry = registry.return_value
        for platform in (sensor, binary_sensor):
            await platform.async_setup_entry(hass, self.entry, self.add_entities)

    def add_entities(self, entities):
        for entity in entities:
            self.assertNotIn(entity.unique_id, self.entities)
            self.entities[entity.unique_id] = entity

    def update(self, payload):
        self.coordinator.data = index_devices(_sanitize_payload(payload), "gateway")
        for call in self.coordinator.async_add_listener.call_args_list:
            call.args[0]()

    def test_missing_and_duplicate_serials(self):
        def snapshot(first, second):
            return index_devices(
                {
                    "inverters": {
                        first: {"manufacturer": "ACME", "portIdentifier": "A", "powerAc": 1},
                        second: {"manufacturer": "ACME", "portIdentifier": "B", "powerAc": 2},
                        "duplicate": {"manufacturer": "ACME", "portIdentifier": "A", "powerAc": 3},
                        "ambiguous": {"manufacturer": "ACME"},
                    },
                    "batteries": {first: [{"soe": 40}], second: [{"soe": 60}]},
                },
                "gateway",
            )

        before = snapshot("a", "b")
        after = snapshot("b", "a")
        self.assertEqual(len(before), 4)
        self.assertEqual(before.keys(), after.keys())
        for devices in (before, after):
            self.assertEqual(
                {
                    device.data["soe"]: devices[device.parent].data["powerAc"]
                    for device in devices.values()
                    if device.kind == "battery"
                },
                {40: 1, 60: 2},
            )

    def test_metadata_refresh_without_new_readings(self):
        ups = {"manufacturer": "ACME", "serialNumber": "1", "batteryCharge": 60, "version": 1}
        payload = {"upses": {"a": ups}}
        self.update(payload)
        entity = self.entities["ups_ACME_1_battery_charge"]
        ups.update(model="New model", version=2)
        self.update(payload)
        self.assertIs(entity.device_info, self.coordinator.data["ups_ACME_1"].info)
        self.assertEqual(len(self.registry.method_calls), 1)
        ups["batteryCharge"] = 65
        self.update(payload)
        self.assertEqual(entity.native_value, 65)
        self.assertEqual(len(self.registry.method_calls), 1)

    def test_existing_ids_and_independent_meters(self):
        hardware = {"manufacturer": " ACME\x00", "serialNumber": "123"}
        self.update(
            {
                "inverters": {"a": {**hardware, "powerAc": 1200}},
                "batteries": {"a": [{**hardware, "soe": 45, "bmsData": {**hardware, "soe": 44}}]},
                "energyMeters": {
                    "a": [{**hardware, "options": "Export+Import", "totalImportAc": "3456"}],
                    "b": [
                        {**hardware, "serialNumber": "456", "options": "Consumption", "powerAc": 20}
                    ],
                },
            }
        )
        self.assertEqual(self.entities["inverter_ACME_123_power_ac"].native_value, 1200)
        self.assertEqual(self.entities["battery_ACME_123_state_of_energy"].native_value, 45)
        self.assertEqual(self.entities["bms_ACME_123_state_of_energy"].native_value, 44)
        self.assertEqual(
            self.entities["energymeter_ACME_123_grid_import_total"].native_value, 3.456
        )
        self.assertEqual(self.entities["energymeter_ACME_456_grid_power"].native_value, 20)
        self.assertEqual(self.coordinator.data["energymeter_ACME_123"].parent, "inverter_ACME_123")
        self.assertIsNone(self.coordinator.data["energymeter_ACME_456"].parent)

    def test_late_parent_and_meter_role_change(self):
        meter = {
            "manufacturer": "ACME",
            "serialNumber": "M",
            "options": "Export+Import",
            "powerAc": 1,
        }
        payload = {"energyMeters": {"a": [meter]}}
        self.update(payload)
        payload["inverters"] = {"a": {"manufacturer": "ACME", "serialNumber": "I"}}
        self.update(payload)
        registered = self.registry.method_calls[-1].kwargs
        if "device_info" in registered:
            parent = self.registry.async_get_or_create_from_info.return_value
            self.assertEqual(registered["device_info"].via_device_id, parent.id)
        else:
            self.assertEqual(registered["via_device"], ("gridsense", "inverter_ACME_I"))
        meter.update(options="Consumption", powerAc=20)
        self.update(payload)
        self.assertEqual(self.entities["energymeter_ACME_M_grid_power"].native_value, 20)
        self.assertNotIn("energymeter_ACME_M_power_ac", self.entities)

    def test_stale_sg_ready_meter(self):
        snapshot = {"gridPowerWatts": 500, "decision": {"meterFresh": True}}
        self.update({"sgReady": snapshot})
        power = self.entities["sgready_gateway_grid_power"]
        self.assertEqual(power.native_value, 500)
        snapshot["decision"]["meterFresh"] = False
        self.update({"sgReady": snapshot})
        self.assertIsNone(power.native_value)

    def test_connector_identity_after_reordering_and_reconnect(self):
        charger = {
            "manufacturer": "ACME",
            "serialNumber": "C",
            "totalEnergyCharged": "12345",
            "connectors": [{"connectorIndex": 2, "status": "Charging", "charging": True}],
        }
        self.update({"evChargers": {"first": charger}})
        status = self.entities["evcharger_ACME_C_connector_2_status"]
        self.assertEqual(status.native_value, "Charging")
        self.assertTrue(self.entities["evcharger_ACME_C_connector_2_charging"].is_on)
        self.assertEqual(
            self.entities["evcharger_ACME_C_total_energy_charged"].native_value, 12.345
        )
        self.update({})
        self.assertFalse(status.available)
        charger["connectors"] = [
            {"connectorIndex": 1, "status": "Available"},
            {"connectorIndex": 2, "status": "Finishing", "charging": False},
        ]
        self.update({"evChargers": {"new": charger}})
        self.assertTrue(status.available)
        self.assertEqual(status.native_value, "Finishing")
        self.assertFalse(self.entities["evcharger_ACME_C_connector_2_charging"].is_on)
        self.assertEqual(
            self.entities["evcharger_ACME_C_connector_1_status"].native_value, "Available"
        )

    def test_readings_without_inverter(self):
        hardware = {"manufacturer": "ACME", "serialNumber": "1"}
        self.update(
            {
                "waterMeters": {"w": {**hardware, "flowRate": 0, "totalVolume": 1234}},
                "relays": {"r": {**hardware, "relayCount": 2, "currentState": [False, True]}},
                "boilers": {
                    "b": {
                        **hardware,
                        "temperature": 51,
                        "boilerMode": "FORCE_ON",
                        "relayState": True,
                    }
                },
                "upses": {"u": {**hardware, "onBattery": False, "estimatedMinutesRemaining": 20}},
                "sgReady": {"stateName": "Normal", "mode": "auto"},
            }
        )
        water = self.entities["watermeter_ACME_1_total_volume"]
        self.assertEqual((water.native_value, water.native_unit_of_measurement), (1.234, "m³"))
        self.assertEqual(water.state_class, "total_increasing")
        self.assertEqual(self.entities["watermeter_ACME_1_flow_rate"].native_value, 0)
        self.assertFalse(self.entities["relay_ACME_1_channel_1"].is_on)
        self.assertTrue(self.entities["relay_ACME_1_channel_2"].is_on)
        self.assertEqual(self.entities["boiler_ACME_1_temperature"].native_value, 51)
        self.assertEqual(self.entities["boiler_ACME_1_mode"].native_value, "FORCE_ON")
        self.assertTrue(self.entities["boiler_ACME_1_relayState"].is_on)
        self.assertFalse(self.entities["ups_ACME_1_onBattery"].is_on)
        self.assertEqual(
            self.entities["ups_ACME_1_runtime_remaining"].native_unit_of_measurement, "min"
        )
        self.assertEqual(self.entities["sgready_gateway_state"].native_value, "Normal")
        self.update({"relays": {"r": {**hardware, "currentState": [True]}}})
        self.assertTrue(self.entities["relay_ACME_1_channel_1"].is_on)
        self.assertIsNone(self.entities["relay_ACME_1_channel_2"].is_on)
