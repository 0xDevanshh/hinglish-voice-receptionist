"""A safety net for clear emergencies, which works even when the model is down.

The model is also told how to handle emergencies, because no word list is complete.
"""

import re

_EMERGENCY = re.compile(
    r"""
    (seene|sine|chhati|chaati|chest)\b.{0,30}\b(dard|pain|tightness)
    | \bpain\b.{0,15}\bchest
    | \bsaa?ns\b.{0,25}\b(nahi|nahin|takleef|dikkat|problem|ruk)
    | \b(can'?t|cannot|not|trouble|difficulty|unable\ to)\ (breathe?|breathing)\b
    | \bheart\ attack | \bbehosh | \bunconscious | \bfainted\b | \bstroke\b
    | \bsuicid | \bkhudkushi | \bkill\ (myself|himself|herself)
    | \b(heavy|severe)\ bleeding | \bkhoon\b.{0,20}\b(ruk|beh)
    | (सीने|छाती).{0,30}दर्द | साँस.{0,25}(नहीं|तकलीफ|तकलीफ़|दिक्कत) | सांस.{0,25}(नहीं|तकलीफ|तकलीफ़|दिक्कत)
    | दिल\ का\ दौरा | बेहोश | आत्महत्या | (ख़ून|खून).{0,20}(रुक|बह)
    """,  # noqa: E501
    re.IGNORECASE | re.VERBOSE | re.DOTALL,
)


def sounds_like_emergency(text: str) -> bool:
    return _EMERGENCY.search(text) is not None
