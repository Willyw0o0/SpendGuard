"""SpendGuard API: Flask app factory.

create_app() builds the app. Dependencies (settings, database, publisher) can
be passed in, which lets tests swap the real stream for a fake one.
"""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal

from flask import Flask
from flask.json.provider import DefaultJSONProvider

from .config import Settings
from .db import Database
from .errors import register_error_handlers
from .jsonlog import setup_logging


class JSONProvider(DefaultJSONProvider):
    """Serialize types Flask does not handle the way we want.

    - datetime -> ISO 8601 (Flask's default is an HTTP date string)
    - Decimal  -> string, so money never loses cents in a float
    """

    @staticmethod
    def default(o):
        if isinstance(o, dt.datetime | dt.date):
            return o.isoformat()
        if isinstance(o, Decimal):
            return str(o)
        if isinstance(o, uuid.UUID):
            return str(o)
        return DefaultJSONProvider.default(o)


def create_app(
    settings: Settings | None = None, database: Database | None = None, publisher=None
) -> Flask:
    settings = settings or Settings()
    settings.validate()
    setup_logging("api")

    app = Flask(__name__)
    app.json = JSONProvider(app)
    app.json.sort_keys = False
    app.config["SETTINGS"] = settings
    app.config["DB"] = database or Database(settings.dsn)
    if publisher is None:
        from .events import EventPublisher

        publisher = EventPublisher(settings.brokers)
    app.config["PUBLISHER"] = publisher

    from .graphql_api import AuthGraphQLView, schema
    from .routes import bp

    app.register_blueprint(bp)
    # graphql_ide="graphiql" serves an in-browser query editor on GET /graphql.
    app.add_url_rule(
        "/graphql",
        view_func=AuthGraphQLView.as_view("graphql", schema=schema, graphql_ide="graphiql"),
    )
    register_error_handlers(app)
    from . import observability

    observability.init_app(app)
    return app
