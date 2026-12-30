"""Finds plugins in installed packages and in the plugins folder."""

import importlib.util
import inspect
import logging
import re
import sys
from dataclasses import replace
from importlib.metadata import entry_points
from pathlib import Path
from typing import Any

from .base import Plugin, Tool

logger = logging.getLogger(__name__)
TOOL_NAME = re.compile(r"[a-zA-Z0-9_-]{1,64}")


def load_plugins(directory: Path, config: dict[str, dict[str, Any]]) -> list[Plugin]:
    """A plugin that fails to load stops the service, so that a broken one isn't missed."""
    classes: dict[str, type[Plugin]] = {}
    found = [entry.load() for entry in entry_points(group="hosted_agent.plugins")]
    for cls in [*found, *_from_directory(directory)]:
        if not cls.name:
            raise ValueError(f"Plugin {cls.__qualname__} has no name")
        if cls.name in classes:
            raise ValueError(f"Two plugins are named {cls.name!r}")
        classes[cls.name] = cls

    if unknown := set(config) - set(classes):
        raise ValueError(f"config.yaml has settings for plugins that aren't installed: {sorted(unknown)}")

    plugins = []
    for name, cls in sorted(classes.items()):
        options = dict(config.get(name) or {})
        if options.pop("enabled", True):
            plugins.append(cls(options))
    logger.info("Plugins: %s", ", ".join(p.name for p in plugins) or "none")
    return plugins


def collect_tools(plugins: list[Plugin]) -> dict[str, Tool]:
    tools: dict[str, Tool] = {}
    for plugin in plugins:
        for item in plugin.tools():
            if not TOOL_NAME.fullmatch(item.name) or "__" in item.name:
                raise ValueError(f"Plugin {plugin.name!r}: invalid tool name {item.name!r}")
            if item.name in tools:
                raise ValueError(f"Two plugins define the tool {item.name!r}")
            tools[item.name] = replace(item, plugin=plugin.name)
    return tools


def _from_directory(directory: Path) -> list[type[Plugin]]:
    if not directory.is_dir():
        return []
    classes = []
    for path in sorted(directory.iterdir()):
        source = path / "__init__.py" if path.is_dir() else path
        if source.suffix != ".py" or not source.is_file() or path.name.startswith(("_", ".")):
            continue
        module_name = f"hosted_agent_plugin_{path.stem}"
        spec = importlib.util.spec_from_file_location(
            module_name, source, submodule_search_locations=[str(path)] if path.is_dir() else None
        )
        module = importlib.util.module_from_spec(spec)
        sys.modules[module_name] = module
        spec.loader.exec_module(module)
        own = [
            c
            for _, c in inspect.getmembers(module, inspect.isclass)
            if issubclass(c, Plugin) and c.__module__.startswith(module_name)
        ]
        if not own:
            raise ValueError(f"{path} defines no Plugin subclass")
        classes.extend(own)
    return classes
