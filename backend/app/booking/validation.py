import re
import unicodedata

from app.booking.errors import InvalidPatientName, InvalidPhoneNumber

MAX_NAME_LENGTH = 100
_SEPARATORS = re.compile(r"[\s().-]")
_INDIAN_MOBILE = re.compile(r"(?:\+91|0091|91|0)?([6-9][0-9]{9})")


def normalize_phone(raw_phone: str) -> str:
    """Return an Indian mobile number as +91 followed by 10 digits."""
    match = _INDIAN_MOBILE.fullmatch(_SEPARATORS.sub("", raw_phone))
    if match is None:
        raise InvalidPhoneNumber
    return f"+91{match.group(1)}"


def normalize_name(raw_name: str) -> str:
    """Trim the name and collapse repeated spaces."""
    name = " ".join(raw_name.split())
    has_control_character = any(unicodedata.category(char) == "Cc" for char in name)
    if not name or len(name) > MAX_NAME_LENGTH or has_control_character:
        raise InvalidPatientName
    return name
