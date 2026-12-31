import importlib.machinery

from sitecustomize import UniversalAliasFinder


def test_alias_finder_does_not_shadow_real_package_submodule(monkeypatch):
    calls = []

    def find_spec(name, path=None, target=None):
        calls.append(name)
        if name == 'audio':
            spec = importlib.machinery.ModuleSpec(name, loader=None, origin='/tmp/audio/__init__.py')
            spec.has_location = True
            return spec
        return None

    monkeypatch.setattr(importlib.machinery.PathFinder, 'find_spec', staticmethod(find_spec))
    finder = UniversalAliasFinder()
    assert finder.find_spec('audio.daemon') is None
    assert calls == ['audio']
