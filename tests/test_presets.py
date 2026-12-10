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
        self.assertEqual([p.name for p in store.items],
                         ["45 / 10 default", "45 / 10 Simple", "25 / 05 Pomodoro"])
        self.assertEqual(store.active_id, store.items[0].id)
        self.assertEqual(store.items[0].phases, default_phases())
        self.assertEqual([p.minutes for p in store.items[1].phases], [45, 10])
        self.assertTrue(all(p.simple and p.font_size == 265 and p.opacity == 10
                            and p.position == "center" and not p.gradient
                            for p in store.items[1].phases))
        self.assertEqual([p.color for p in store.items[1].phases], ["black", "mint"])
        self.assertEqual([p.gradient_end for p in store.items[1].phases], ["black", "mint"])
        self.assertEqual([p.minutes for p in store.items[2].phases], [25, 5])
        self.assertEqual([p.color for p in store.items[2].phases], ["amber", "mint"])
        self.assertEqual([p.gradient_end for p in store.items[2].phases], ["violet", "white"])
        self.assertTrue(all(p.topmost and not p.hidden and not p.notify
                            for item in store.items for p in item.phases))
        for item in list(store.items):
            store.delete(item.id)
        self.assertEqual(PresetStore(settings).items, [])

    def test_reset_restores_factory_presets_and_keeps_custom(self):
        settings = FakeSettings()
        store = PresetStore(settings)
        originals = list(store.items)
        store.delete(originals[1].id)
        store.overwrite(originals[0].id, default_phases(60, 15))
        custom = store.add("Custom", default_phases(90, 20))
        store.restore_defaults()
        self.assertEqual(store.items, originals + [custom])
        self.assertEqual(store.active_id, originals[0].id)
        self.assertEqual(PresetStore(settings).items, store.items)

    def test_legacy_preset_loop_migration_and_reorder(self):
        settings = FakeSettings()
        store = PresetStore(settings)
        custom = store.add("Custom", default_phases())
        payload = json.loads(settings["presets_json"])
        for item in payload["presets"]:
            for phase in item["phases"]:
                phase["show_loop"] = True
        settings["presets_json"] = json.dumps(payload)
        restored = PresetStore(settings)
        first = restored.items[0]
        self.assertEqual(restored.get(custom.id).phases, custom.phases)
        order = [custom.id] + [p.id for p in restored.items if p.id != custom.id]
        restored.reorder(order)
        loaded = PresetStore(settings)
        self.assertEqual([p.id for p in loaded.items], order)
        self.assertEqual(loaded.active_id, custom.id)
        self.assertNotIn("show_loop", settings["presets_json"])
        for invalid in ([custom.id], [custom.id, custom.id], [custom.id, "unknown"]):
            with self.assertRaises(ValueError):
                loaded.reorder(invalid)
        self.assertEqual(loaded.items, restored.items)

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
