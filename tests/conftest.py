import os

import pytest

from wabot.business import load_business
from wabot.config import DEFAULT_BUSINESS_DIR, Settings
from wabot.db import Database
from wabot.engine import BotEngine, Inbound


@pytest.fixture(scope="session")
def business():
    return load_business(DEFAULT_BUSINESS_DIR)


@pytest.fixture
def db():
    """In-memory SQLite by default; set TEST_DATABASE_URL to run the same tests on Postgres (CI does)."""
    database = Database(os.environ.get("TEST_DATABASE_URL", "sqlite://"))
    database.reset()
    return database


@pytest.fixture
def engine(db, business):
    return BotEngine(db, business)


@pytest.fixture
def settings(tmp_path):
    return Settings(_env_file=None, database_url=f"sqlite:///{tmp_path / 'bot.db'}", leads_csv_path=tmp_path / "leads.csv",
                    whatsapp_app_secret="", anthropic_api_key="")


class Chat:
    """Drive the engine like a customer: text or '#button_id'."""

    def __init__(self, engine, wa_id="919811100001", name="Priya Sharma"):
        self.engine, self.wa_id, self.name = engine, wa_id, name

    def __call__(self, *turns):
        replies = []
        for turn in turns:
            if turn.startswith("#"):
                replies = self.engine.handle(Inbound(self.wa_id, name=self.name, button_id=turn[1:]))
            else:
                replies = self.engine.handle(Inbound(self.wa_id, text=turn, name=self.name))
        return replies

    def text(self, *turns):
        return "\n".join(r.body for r in self(*turns) if r.to is None)


@pytest.fixture
def chat(engine):
    return Chat(engine)
