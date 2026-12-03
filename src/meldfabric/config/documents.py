"""Read historical configuration formats without rewriting stored generations."""

from __future__ import annotations

from collections.abc import Callable
from copy import deepcopy
from typing import Any

from meldfabric.config.models import WorkspaceConfig
from meldfabric.errors import ControlDatabaseCorruptError

Document = dict[str, Any]
# Each converter maps one published format to the next. Add entries when the
# configuration format changes, independently of SQL schema revisions.
_UPGRADES: dict[int, Callable[[Document], Document]] = {}


def upgrade_document(document: Document) -> Document:
    current = int(WorkspaceConfig.model_fields["schema_version"].default)
    stored = document.get("schema_version")
    if not isinstance(stored, str) or not stored.isdecimal() or not 1 <= int(stored) <= current:
        raise ControlDatabaseCorruptError("stored configuration format is unsupported")
    result = deepcopy(document)
    for version in range(int(stored), current):
        converter = _UPGRADES.get(version)
        if converter is None:
            raise ControlDatabaseCorruptError(
                "the package has no converter for this configuration format",
                details={"schema_version": str(version), "expected_version": str(current)},
            )
        result = converter(result)
        result["schema_version"] = str(version + 1)
    return result
