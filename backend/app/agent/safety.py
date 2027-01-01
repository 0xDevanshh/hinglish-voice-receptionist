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
    | (सीने|सीना|छाती|चेस्ट|chest).{0,30}(दर्द|पेन|pain|जकड़न|dard)
    | (दर्द|पेन|pain).{0,15}(सीने|छाती|चेस्ट|chest)
    | (साँस|सांस|saa?ns|breathing).{0,25}(नहीं|नही|तकलीफ|दिक्कत|दिक़्क़त|प्रॉब्लम|problem|रुक|फूल)
    | दिल\ का\ दौरा | (हार्ट|heart)\ (अटैक|attack) | बेहोश | (स्ट्रोक|लकवा)
    | आत्महत्या | ख़?ुदकुशी | ख़ुदकुशी | सुसाइड | जान\ देना
    | (ख़ून|खून|ब्लीडिंग|bleeding).{0,20}(रुक|बह|बहुत|नहीं) | ज़हर | जहर
    """,  # noqa: E501
    re.IGNORECASE | re.VERBOSE | re.DOTALL,
)


def sounds_like_emergency(text: str) -> bool:
    return _EMERGENCY.search(text) is not None
