import pytest
from alembic import command
from alembic.config import Config

pytestmark = pytest.mark.db


def test_migrations_match_models_and_can_be_reversed(
    migrated_database: object, alembic_config: Config
) -> None:
    command.check(alembic_config)
    command.downgrade(alembic_config, "base")
    command.upgrade(alembic_config, "head")
