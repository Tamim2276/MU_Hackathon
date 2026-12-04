"""Imports every module in this folder so Base.metadata knows every table. Add files; never edit this one."""

import importlib
import pkgutil

for _info in pkgutil.iter_modules(__path__):
    importlib.import_module(f"{__name__}.{_info.name}")
