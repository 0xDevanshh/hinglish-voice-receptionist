import pytest

from app.config import Settings
from tests.db_safety import UnsafeTestDatabase, get_safe_test_url

DEV = "postgresql://user:fake@ep-dev-pooler.example.com/db"
TEST = "postgresql://user:fake@ep-test.example.com/db"


def make_settings(dev: str, test: str) -> Settings:
    return Settings(_env_file=None, database_url=dev, test_database_url=test)


def test_different_hosts_are_accepted() -> None:
    assert get_safe_test_url(make_settings(DEV, TEST)).host == "ep-test.example.com"


@pytest.mark.parametrize(
    ("dev", "test"),
    [
        (DEV, ""),
        ("", TEST),
        (DEV, DEV),
        (DEV, "postgresql://user:fake@ep-dev.example.com/other_db"),
        (DEV, "postgresql://user:fake@EP-DEV.example.com/db"),
        (DEV, "not a url"),
    ],
    ids=["test-missing", "dev-missing", "same", "same-without-pooler", "same-uppercase", "invalid"],
)
def test_unsafe_settings_are_refused(dev: str, test: str) -> None:
    with pytest.raises(UnsafeTestDatabase) as error:
        get_safe_test_url(make_settings(dev, test))

    assert "fake" not in str(error.value)
    assert "example.com" not in str(error.value)
