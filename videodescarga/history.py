"""Historial de descargas terminadas, guardado en un archivo JSON."""
import json
import os
from pathlib import Path

LIMIT = 200


class History:
    def __init__(self, path):
        self.path = Path(path)
        self.items = []  # de la más nueva a la más antigua
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            self.items = [i for i in data if isinstance(i, dict) and i.get("files")
                          and i.get("title") and i.get("folder")][:LIMIT]
        except (OSError, ValueError, TypeError):
            pass  # sin historial, o dañado: se empieza de cero

    def add(self, item):
        self.items.insert(0, item)
        del self.items[LIMIT:]
        self.save()

    def remove(self, item):
        self.items = [i for i in self.items if i is not item]
        self.save()

    def clear(self):
        self.items = []
        self.save()

    def save(self):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temp = self.path.with_suffix(".tmp")
            temp.write_text(json.dumps(self.items, ensure_ascii=False, indent=1), encoding="utf-8")
            os.replace(temp, self.path)
        except OSError:
            pass  # perder el historial no debe interrumpir una descarga
