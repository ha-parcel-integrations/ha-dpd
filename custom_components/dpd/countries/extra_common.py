"""The shared half of the ``extra`` field lists.

A path is dotted and looks through lists: ``statuses[].date`` is ``date`` on
every entry. Listing an object itself covers everything in it.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from datetime import datetime
import logging
from typing import Any

_LOGGER = logging.getLogger(__name__)

_NEW_ISSUE_URL = (
    "https://github.com/ha-parcel-integrations/ha-dpd/issues/new"
    "?template=unrecognised_status.yml"
)

Converter = Callable[[Any], Any]


def country_code(value: Any) -> str | None:
    """Return a two-letter country code in upper case, else ``None``."""
    if isinstance(value, str) and len(value) == 2 and value.isascii():
        return value.upper() if value.isalpha() else None
    return None


def positive_int(value: Any) -> int | None:
    """Return a positive whole number as ``int``, else ``None``."""
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except ValueError:
        return None
    return int(number) if number > 0 and number.is_integer() else None


def iso_date(value: Any) -> str | None:
    """Return a ``DD/MM/YYYY`` or ISO 8601 date as ISO 8601, else ``None``."""
    for date_format in ("%d/%m/%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(str(value)[:10], date_format).date().isoformat()
        except ValueError:
            continue
    return None


class FieldList:
    """The published and withheld fields of one kind of response."""

    def __init__(
        self,
        source: str,
        extra: dict[str, str],
        withheld: frozenset[str],
        converters: dict[str, Converter] | None = None,
    ) -> None:
        """Keep the response path -> ``extra`` name pairs and the other paths.

        ``converters`` is keyed by ``extra`` name; one returning ``None`` leaves
        the field out.
        """
        self.source = source
        self.extra = extra
        self.converters = converters or {}
        self.known = frozenset(path.replace("[]", "") for path in (*extra, *withheld))
        # Every object whose fields are listed one by one, also one that only
        # holds other objects.
        self.containers = frozenset(
            ".".join(parts[:end])
            for parts in (path.split(".") for path in self.known)
            for end in range(1, len(parts))
        )
        # Fields already reported, so each is logged once and not on every poll.
        self.logged: set[str] = set()

    def build_extra(self, raw: dict) -> dict[str, Any]:
        """Return the published fields of a response, flat, without the empty ones.

        Not every type is confirmed, so anything but a single value is left out:
        an object could hold something personal.
        """
        extra: dict[str, Any] = {}
        for path, name in self.extra.items():
            value: Any = raw
            for key in path.split("."):
                value = value.get(key) if isinstance(value, dict) else None
            if not isinstance(value, str | int | float) or value == "":
                continue
            if convert := self.converters.get(name):
                value = convert(value)
            if value is not None:
                extra[name] = value
        return extra

    def _unknown(self, value: Any, prefix: str) -> Iterator[str]:
        """Yield the path of every field we have not placed yet."""
        if isinstance(value, list):
            for item in value:
                yield from self._unknown(item, prefix)
        elif isinstance(value, dict):
            for key, item in value.items():
                path = f"{prefix}{key}"
                if path in self.containers:
                    yield from self._unknown(item, f"{path}.")
                elif path not in self.known:
                    yield path

    def warn_unknown_fields(self, raw: dict) -> None:
        """Log response fields we have not placed yet: names only, once each."""
        new = set(self._unknown(raw, "")) - self.logged
        if not new:
            return
        self.logged.update(new)
        _LOGGER.warning(
            "DPD sent fields this integration does not know yet (%s). They are "
            "left out of the extra attribute; tracking is not affected. Please open "
            "an issue and paste this line (it holds field names only): %s\n  %s",
            self.source,
            _NEW_ISSUE_URL,
            ", ".join(sorted(new)),
        )
