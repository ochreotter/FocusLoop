import json
import unittest
from dataclasses import replace
from focusloop.presets import PresetStore
from focusloop.timer import default_phases


class FakeSettings(dict):
    def value(self, key):
        return self.get(key)
    def setValue(self, key, value):
        self[key] = value
    def remove(self, key):
        self.pop(key, None)
    def sync(self):
        pass


class PresetTests(unittest.TestCase):
    def test_default_once_and_empty_persistence(self):
        settings = FakeSettings()
        store = PresetStore(settings)
        default = store.items[0]
        self.assertEqual([p.minutes for p in default.phases], [25, 5])
        self.assertEqual([p.name for p in default.phases], ["Focus", "Break"])
        store.delete(default.id)
        self.assertEqual(PresetStore(settings).items, [])

    def test_crud_and_snapshot(self):
        settings = FakeSettings()
        store = PresetStore(settings)
        phases = default_phases()
        item = store.add("  Custom ", phases)
        self.assertEqual(item.name, "Custom")
        with self.assertRaises(ValueError):
            store.add("custom", phases)
        with self.assertRaises(ValueError):
            store.add(" ", phases)
        changed = (replace(phases[1], notify=False), phases[0])
        self.assertEqual(store.get(item.id).phases, phases)
        store.overwrite(item.id, changed)
        store.rename(item.id, "Renamed")
        loaded = PresetStore(settings)
        self.assertEqual(loaded.get(item.id).name, "Renamed")
        self.assertEqual(loaded.get(item.id).phases, changed)
        self.assertEqual(loaded.active_id, item.id)
        loaded.delete(item.id)
        self.assertIsNone(PresetStore(settings).active_id)

    def test_corrupt_and_future_schema_are_preserved(self):
        for raw in ("bad json", '{"schema_version":2,"presets":[]}',
                    '{"schema_version":1,"presets":[{}]}'):
            with self.subTest(raw=raw):
                settings = FakeSettings(presets_json=raw)
                store = PresetStore(settings)
                self.assertTrue(store.error)
                with self.assertRaises(ValueError):
                    store.add("test", default_phases())
                self.assertEqual(settings["presets_json"], raw)
