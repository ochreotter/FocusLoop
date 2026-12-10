"""Independent named snapshots of phase configuration."""

from dataclasses import asdict, dataclass, replace
import json
from uuid import UUID, uuid4

from .timer import PhaseConfig, default_phases, validate_phases


@dataclass(frozen=True)
class Preset:
    id: str
    name: str
    phases: tuple[PhaseConfig, ...]


def checked_name(name):
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 60:
        raise ValueError("preset name")
    return name.strip()


POMODORO_ID = "4a62264b-035a-40eb-aee7-90f027d536b7"


def default_presets():
    focus, rest = default_phases(25, 5)
    return [Preset(POMODORO_ID, "ポモドーロ",
                   (replace(focus, name="Focus"),
                    replace(rest, name="Break")))]


def decode_presets(raw):
    data = json.loads(raw)
    if not isinstance(data, dict) or type(data.get("schema_version")) is not int or data["schema_version"] != 1:
        raise ValueError("preset schema")
    if not isinstance(data.get("presets"), list):
        raise ValueError("preset list")
    result = []
    for row in data["presets"]:
        if not isinstance(row, dict) or not isinstance(row.get("phases"), list):
            raise ValueError("preset row")
        key = str(UUID(row["id"]))
        name = checked_name(row["name"])
        # Old 1.2.0 snapshots may include the removed display flag.
        if any(not isinstance(phase, dict) for phase in row["phases"]):
            raise ValueError("invalid phase row")
        phases = validate_phases(tuple(
            PhaseConfig(**{k: v for k, v in phase.items() if k != "show_loop"})
            for phase in row["phases"]
        ))
        if any(p.id == key or p.name.casefold() == name.casefold() for p in result):
            raise ValueError("duplicate preset")
        result.append(Preset(key, name, phases))
    return result


class PresetStore:
    """QSettings-backed store, or an isolated in-memory store for UI tests.

    Unreadable/unknown schemas are preserved, not silently replaced.
    """

    def __init__(self, settings=None):
        self.settings = settings
        self.error = False
        raw = settings.value("presets_json") if settings is not None else None
        self.active_id = None
        if raw is None:
            self.items = default_presets()
            self._save()
        else:
            try:
                self.items = decode_presets(raw)
            except (ValueError, TypeError, KeyError, AttributeError):
                self.items = []
                self.error = True
        if settings is not None and not self.error:
            stored = settings.value("active_preset_id")
            if self.get(stored) is not None:
                self.active_id = stored

    def _save(self):
        if self.error:
            raise ValueError("unreadable presets")
        if self.settings is not None:
            self.settings.setValue("presets_json", json.dumps({
                "schema_version": 1,
                "presets": [asdict(p) for p in self.items],
            }, ensure_ascii=False))
            if self.active_id is None:
                self.settings.remove("active_preset_id")
            else:
                self.settings.setValue("active_preset_id", self.active_id)
            self.settings.sync()

    def get(self, key):
        return next((p for p in self.items if p.id == key), None)

    def _name(self, name, key=None):
        if self.error:
            raise ValueError("unreadable presets")
        name = checked_name(name)
        if any(p.id != key and p.name.casefold() == name.casefold() for p in self.items):
            raise ValueError("duplicate preset name")
        return name

    def add(self, name, phases):
        item = Preset(str(uuid4()), self._name(name), validate_phases(phases))
        self.items.append(item)
        self.active_id = item.id
        self._save()
        return item

    def overwrite(self, key, phases):
        item = self.get(key)
        if item is None or self.error:
            raise ValueError("missing preset")
        updated = replace(item, phases=validate_phases(phases))
        self.items[self.items.index(item)] = updated
        self.active_id = key
        self._save()

    def rename(self, key, name):
        item = self.get(key)
        if item is None:
            raise ValueError("missing preset")
        self.items[self.items.index(item)] = replace(item, name=self._name(name, key))
        self._save()

    def delete(self, key):
        item = self.get(key)
        if item is None or self.error:
            raise ValueError("missing preset")
        self.items.remove(item)
        if self.active_id == key:
            self.active_id = None
        self._save()

    def reorder(self, ids):
        """Persist a permutation without changing active preset or phase data."""
        if self.error or len(ids) != len(self.items) or set(ids) != {p.id for p in self.items}:
            raise ValueError("invalid preset order")
        if list(ids) != [p.id for p in self.items]:
            by_id = {p.id: p for p in self.items}
            self.items = [by_id[key] for key in ids]
            self._save()

    def set_active(self, key):
        if self.error:
            return
        if key is not None and self.get(key) is None:
            raise ValueError("missing preset")
        self.active_id = key
        self._save()
