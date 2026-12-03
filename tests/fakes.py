"""Stand-ins shared by the tests."""

from contextlib import nullcontext
from types import SimpleNamespace


class FakeModels:
    """asr.Models with a final model that loads (instantly) when first used."""

    def __init__(self, loaded=True, backend="Vulkan"):
        self.is_loaded, self.backend_name = loaded, backend

    @property
    def final(self):
        self.is_loaded = True
        return SimpleNamespace(session=nullcontext, backend=self.backend_name)

    def loaded(self, role=None):
        return self.is_loaded
