"""Portable SQL types used by control database tables."""

from datetime import datetime

from sqlalchemy import DateTime, event
from sqlalchemy.dialects.mysql import DATETIME
from sqlalchemy.engine import Engine
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.sql.functions import FunctionElement

ControlTimestamp = DateTime(timezone=True).with_variant(DATETIME(fsp=6), "mysql", "mariadb")


class ControlNow(FunctionElement[datetime]):
    type = ControlTimestamp
    inherit_cache = True


@compiles(ControlNow)
def _control_now(_element, _compiler, **_kwargs) -> str:
    return "CURRENT_TIMESTAMP"


@compiles(ControlNow, "mysql")
@compiles(ControlNow, "mariadb")
def _control_now_mysql(_element, _compiler, **_kwargs) -> str:
    return "CURRENT_TIMESTAMP(6)"


def configure_control_timezone(engine: Engine) -> None:
    """Keep MySQL's timezone-naive control timestamps in UTC."""
    if engine.dialect.name not in {"mysql", "mariadb"}:
        return

    @event.listens_for(engine, "connect")
    def set_utc(connection, _record) -> None:
        cursor = connection.cursor()
        try:
            cursor.execute("SET time_zone = '+00:00'")
        finally:
            cursor.close()
