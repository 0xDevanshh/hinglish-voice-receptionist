"""Fixed sentences in the patient's language.

Code writes the sentences that must be exactly right: reading back details, and saying
whether a change was saved. The model writes everything else.
"""

import re
from datetime import date, datetime
from enum import StrEnum


class Language(StrEnum):
    ENGLISH = "english"
    HINGLISH = "hinglish"
    HINDI = "hindi"


_HINGLISH_WORDS = set(
    """aap aapka aapke aapki aapko apna apne apni bataiye batayenge chahenge dijiye kaunsa kaunse
    kijiye karti karungi sakti rahega raha rahi aaj abhi accha achha baje chahiye chahte
    dopahar haan hai hain ho hoon hu hun
    ji ka kab kal karna karni kar karo ke ki kitne ko koi kya liye main mai mein mera meri
    mujhe naam nahi nahin namaste parso raat se shaam subah theek thik wala wali""".split()
)
_ENGLISH_WORDS = set(
    """a am an and are at can cancel could day for from have hello how i is it my need next
    of on please the this tomorrow want what when which with would you""".split()
)


def detect_language(text: str, previous: Language) -> Language:
    """Guess the language. Keep the previous one for messages like a name or number."""
    if re.search(r"[\u0900-\u097F]", text):
        return Language.HINDI
    words = re.findall(r"[a-z]+", text.lower())
    if any(word in _HINGLISH_WORDS for word in words):
        return Language.HINGLISH
    if sum(word in _ENGLISH_WORDS for word in words) >= 2:
        return Language.ENGLISH
    return previous


_HINDI_DAYS = ["सोमवार", "मंगलवार", "बुधवार", "गुरुवार", "शुक्रवार", "शनिवार", "रविवार"]
_HINDI_MONTHS = [
    "जनवरी", "फ़रवरी", "मार्च", "अप्रैल", "मई", "जून",
    "जुलाई", "अगस्त", "सितंबर", "अक्टूबर", "नवंबर", "दिसंबर",
]  # fmt: skip


def say_date(value: date) -> str:
    """The full date in English, for tool results and the calendar the model copies from."""
    return f"{value:%A}, {value.day} {value:%B %Y}"


def say_day(value: date, language: Language) -> str:
    """A date without a time, in the patient's language."""
    if language == Language.HINDI:
        return f"{_HINDI_DAYS[value.weekday()]}, {value.day} {_HINDI_MONTHS[value.month - 1]}"
    return f"{value:%A}, {value.day} {value:%B}"


def say_datetime(value: datetime, language: Language) -> str:
    """Say a clinic time with its full date, for example in a read-back."""
    if language == Language.ENGLISH:
        return f"{say_date(value)} at {value.hour % 12 or 12}:{value:%M %p}"

    clock = f"{value.hour % 12 or 12}" + (f":{value:%M}" if value.minute else "")
    parts = [(4, "raat", "रात"), (12, "subah", "सुबह"), (16, "dopahar", "दोपहर")]
    parts += [(20, "shaam", "शाम"), (24, "raat", "रात")]
    _, hinglish_part, hindi_part = next(part for part in parts if value.hour < part[0])
    if language == Language.HINDI:
        day, month = _HINDI_DAYS[value.weekday()], _HINDI_MONTHS[value.month - 1]
        return f"{day}, {value.day} {month} {value.year} को {hindi_part} {clock} बजे"
    return f"{say_date(value)} ko {hinglish_part} {clock} baje"


def plain_doctor_name(name: str) -> str:
    """Leave out notes in brackets, such as "(Demo)", which should not be spoken."""
    return re.sub(r"\s*\([^)]*\)", "", name).strip()


# No \b next to Devanagari: Python does not count its vowel signs as letters.
_AGREES = re.compile(
    r"\b(haa?n|haanji|yes|yeah|yep|ok|okay|sure|thee?k|sahi|bilkul|kar do|kar dijiye|kardo)\b"
    r"|हाँ|हां|ठीक|सही|बिल्कुल|कर दो|कर दीजिए|कर दें|यस|ओके",
    re.IGNORECASE,
)
_REFUSES = re.compile(
    r"\b(nahi|nahin|nai|na|no|nope|don'?t|not|galat|wrong|ruko|rukiye|wait)\b"
    r"|नहीं|नही|ना(?![\u0900-\u097F])|नो(?![\u0900-\u097F])|ग़?लत|रुको|रुकिए",
    re.IGNORECASE,
)
_FORBIDS = re.compile(
    r"\bmat (kar|karo|karna|kijiye|book)\b|\b(don'?t|do not)\b|मत (?:कर|कीजिए|book|बुक)",
    re.IGNORECASE,
)


def refuses(text: str) -> bool:
    """True for a clear no, such as "nahi" or "मत करो". The model decides everything else."""
    if _FORBIDS.search(text):
        return True
    return bool(_REFUSES.search(text)) and not _AGREES.search(text)


def declines(text: str) -> bool:
    """True if there is any no in it, such as "sahi nahi hai". Stricter than `refuses`."""
    return bool(_REFUSES.search(text) or _FORBIDS.search(text))


def agrees(text: str) -> bool:
    """True for a yes without any no, such as "haan, sahi hai"."""
    yes = _AGREES.search(text) or re.search(r"\bji\b|जी(?![\u0900-\u097F])", text, re.IGNORECASE)
    return bool(yes) and not declines(text)


_ACCEPTS_DATE = re.compile(
    r"\b(ji|chalega|chalegi|chal jayega|done|fine|works|\d{1,2}(:\d\d)? ?(baje|am|pm|a\.m|p\.m))\b"
    r"|जी(?![\u0900-\u097F])|चलेगा|चलेगी|चल जाएगा|\d ?बजे",
    re.IGNORECASE,
)
_UNAVAILABLE = re.compile(
    r"\b(nahi|nahin|no|not|isn't|doesn't|closed|unavailable|full|band|chh?utti)\b"
    r"|नहीं|नही|बंद|छुट्टी|फ़ुल|फुल",
    re.IGNORECASE,
)


def accepts_date(text: str) -> bool:
    """True if this agrees to the date we just offered, or picks a time on it."""
    agrees = _AGREES.search(text) or _ACCEPTS_DATE.search(text)
    return bool(agrees) and not _REFUSES.search(text) and not _FORBIDS.search(text)


def says_unavailable(text: str) -> bool:
    return _UNAVAILABLE.search(text) is not None


_YES_WORDS = set(
    """haan haanji han ha ji yes yeah ok okay theek thik hai sahi bilkul sure please pls it
    confirm confirmed book kar karo kardo karna do dijiye dijie dein de
    हाँ हां जी ठीक है सही बिल्कुल प्लीज़ प्लीज ओके यस कन्फ़र्म कन्फर्म बुक कर करो दो दीजिए दीजिये दें""".split()
)


def only_agrees(text: str) -> bool:
    """True for nothing but a yes, such as "haan ji, confirm kar dijiye"."""
    words = re.findall(r"[a-z\u0900-\u0963]+|\d+", text.lower())
    return bool(words) and all(word in _YES_WORDS for word in words)


# The app sends nothing and calls nobody, so it must not say that it will.
_PROMISES = re.compile(
    r"\b(sms|whats ?app|e-?mail|text message|reminder|notification|callback|call ?back)\b"
    r"|एसएमएस|व्हाट्सएप|ईमेल|रिमाइंडर|कॉल ?बैक|वापस कॉल"
    r"|\b(will|'ll|shall|going to) (also |soon |then )?(send|text|e-?mail|message|notify|remind"
    r"|call you|contact you|get back|receive|get (the|a|your|all) (details|message|confirmation))"
    r"|\b(details?|jaankari|jankari|information|confirmation|message)\b.{0,25}"
    r"\b(bhej|mil ja|milega|milegi|aa ja|aayega|aayegi)"
    r"|(details?|जानकारी|information|confirmation|message|मैसेज|संदेश|सूचना).{0,25}"
    r"(भेज|मिल जा|मिलेगा|मिलेगी|आ जा|आएगा|आएगी)"
    r"|\b(clinic|doctor|hum|team|staff)\b.{0,25}\b(call|contact|sampark) kar(enge|ega|egi|ungi)"
    r"|(clinic|doctor|हम|team|staff|मैं).{0,25}(call|contact|कॉल|संपर्क) कर(ेंगे|ेगा|ेगी|ूँगी|ूंगी)",
    re.IGNORECASE,
)
_DENIES = re.compile(r"\b(not|no|don't|cannot|can't|nahi|nahin)\b|नहीं|नही", re.IGNORECASE)


def makes_false_promise(text: str) -> bool:
    """True if a sentence offers something the app cannot do, such as sending an SMS."""
    return any(
        _PROMISES.search(sentence) and not _DENIES.search(sentence)
        for sentence in split_sentences(text)
    )


def split_sentences(text: str) -> list[str]:
    return re.split(r"(?<=[.!?।])\s+", text)


_HOLDS_SLOT = re.compile(
    r"\b(fix|note|hold|reserve|block|pakk?a) (kar|ho)\b|\brakh (diya|deti|leti|liya)\b"
    r"|\b(noted|reserved|held|holding|on hold)\b|\b(reserve|hold) (it|this|that|the)\b"
    r"|(fix|note|hold|reserve|block|फिक्स|फ़िक्स|नोट|होल्ड|रिज़र्व|रिजर्व|पक्का) (कर|हो)"
    r"|रख (दिया|देती|लेती|लिया)",
    re.IGNORECASE,
)


def claims_to_hold_slot(text: str) -> bool:
    """Nothing is held before it is saved, so "slot fix kar deti hoon" would mislead a patient."""
    return _HOLDS_SLOT.search(text) is not None


_ASKS_TO_CONFIRM = re.compile(
    r"\b(is (this|that|it|everything) (correct|right|ok|okay)|shall i (book|confirm))\b"
    r"|\bkya (yeh|ye|yah|sab) (sahi|theek|thik)\b|\b(book|confirm) kar (doon|dun|du|loon)\b"
    r"|क्या (यह|ये|सब) (सही|ठीक)|(confirm|कन्फ़र्म|book|बुक) कर (दूँ|दूं|लूँ|लूं|लेती)",
    re.IGNORECASE,
)


def asks_to_confirm(text: str) -> bool:
    """Only the read-back may ask this. Otherwise the patient has to agree twice."""
    return _ASKS_TO_CONFIRM.search(text) is not None


_ASKS_FOR_PIN = re.compile(
    r"(\bpin\b|पिन).{0,30}(bata|bol|dij|de dein|chun|tell|say|give|enter|choose|बता|बोल|दीजि|चुन)"
    r"|(tell|say|give|enter|choose|what is).{0,30}\bpin\b",
    re.IGNORECASE,
)


def asks_for_pin(text: str) -> bool:
    """Only code may ask for a PIN, because only code may hear the answer."""
    return _ASKS_FOR_PIN.search(text) is not None


def in_wrong_language(text: str, language: Language) -> bool:
    """True only for a clear mismatch, so a single word such as "Ji" is fine in any language."""
    if re.search(r"[\u0900-\u097F]", text):
        return language != Language.HINDI
    words = re.findall(r"[a-z]+", text.lower())
    if language == Language.ENGLISH:
        return sum(word in _HINGLISH_WORDS for word in words) >= 2
    return len(words) >= 3 and detect_language(text, language) != language


def say_phone(phone: str) -> str:
    return f"{phone[-10:-5]} {phone[-5:]}"


_SENTENCES: dict[str, dict[Language, str]] = {
    "read_back_book": {
        Language.ENGLISH: "I will book {patient} with {doctor}, {department} at {hospital}, "
        "on {when}. The phone number is {phone}. Shall I confirm this?",
        Language.HINGLISH: "{patient} ke liye {hospital} ke {department} department mein {doctor} "
        "ke saath {when} appointment rahegi. "
        "Phone number {phone} hai. Kya main ise confirm kar doon?",
        Language.HINDI: "{patient} के लिए {hospital} के {department} department में {doctor} के साथ "
        "{when} अपॉइंटमेंट रहेगी। "
        "फ़ोन नंबर {phone} है। क्या मैं इसे कन्फ़र्म कर दूँ?",
    },
    "read_back_reschedule": {
        Language.ENGLISH: "I will move {patient}'s appointment with {doctor}, {department} at "
        "{hospital}, to {when}. "
        "Shall I confirm this?",
        Language.HINGLISH: "{patient} ki {hospital} ke {department} department mein {doctor} "
        "ke saath appointment badal kar {when} rahegi. "
        "Kya main ise confirm kar doon?",
        Language.HINDI: "{patient} की {hospital} के {department} department में {doctor} के साथ "
        "अपॉइंटमेंट बदलकर {when} रहेगी। "
        "क्या मैं इसे कन्फ़र्म कर दूँ?",
    },
    "read_back_cancel": {
        Language.ENGLISH: "I will cancel {patient}'s appointment with {doctor}, {department} at "
        "{hospital}, on {when}. "
        "Shall I confirm this?",
        Language.HINGLISH: "{patient} ki {hospital} ke {department} department mein {doctor} "
        "ke saath {when} wali appointment cancel hogi. "
        "Kya main ise confirm kar doon?",
        Language.HINDI: "{patient} की {hospital} के {department} department में {doctor} के साथ "
        "{when} वाली अपॉइंटमेंट कैंसल होगी। "
        "क्या मैं इसे कन्फ़र्म कर दूँ?",
    },
    "ask_date_closed": {
        Language.ENGLISH: "{doctor} is not available on {asked}. Shall I look at {when} instead?",
        Language.HINGLISH: "{asked} ko {doctor} available nahi hain. Kya {when} theek rahega?",
        Language.HINDI: "{asked} को {doctor} उपलब्ध नहीं हैं। क्या {when} ठीक रहेगा?",
    },
    "ask_date_full": {
        Language.ENGLISH: "{doctor} has no free slot on {asked}. Shall I look at {when} instead?",
        Language.HINGLISH: "{asked} ko {doctor} ka koi slot khaali nahi hai. "
        "Kya {when} theek rahega?",
        Language.HINDI: "{asked} को {doctor} का कोई slot खाली नहीं है। क्या {when} ठीक रहेगा?",
    },
    "ask_date_different": {
        Language.ENGLISH: "You asked for {asked}. Would you like {when} instead?",
        Language.HINGLISH: "Aapne {asked} kaha tha. Kya uski jagah {when} theek rahega?",
        Language.HINDI: "आपने {asked} कहा था। क्या उसकी जगह {when} ठीक रहेगा?",
    },
    "done_book": {
        Language.ENGLISH: "Your appointment with {doctor} at {hospital} is booked for {when}.",
        Language.HINGLISH: "Aapki appointment {hospital} mein {doctor} ke saath {when} book "
        "ho gayi hai.",
        Language.HINDI: "आपकी अपॉइंटमेंट {hospital} में {doctor} के साथ {when} बुक हो गई है।",
    },
    "done_reschedule": {
        Language.ENGLISH: "Your appointment with {doctor} has been moved to {when}.",
        Language.HINGLISH: "Aapki {doctor} ke saath appointment ab {when} ho gayi hai.",
        Language.HINDI: "आपकी {doctor} के साथ अपॉइंटमेंट अब {when} हो गई है।",
    },
    "done_cancel": {
        Language.ENGLISH: "Your appointment with {doctor} on {when} is cancelled.",
        Language.HINGLISH: "Aapki {doctor} ke saath {when} wali appointment cancel ho gayi hai.",
        Language.HINDI: "आपकी {doctor} के साथ {when} वाली अपॉइंटमेंट कैंसल हो गई है।",
    },
    "already_book": {
        Language.ENGLISH: "Yes, your appointment is booked.",
        Language.HINGLISH: "Ji, aapki appointment book ho chuki hai.",
        Language.HINDI: "जी, आपकी अपॉइंटमेंट बुक हो चुकी है।",
    },
    "already_reschedule": {
        Language.ENGLISH: "Yes, your appointment has been moved.",
        Language.HINGLISH: "Ji, aapki appointment ka time badal chuka hai.",
        Language.HINDI: "जी, आपकी अपॉइंटमेंट का समय बदल चुका है।",
    },
    "already_cancel": {
        Language.ENGLISH: "Yes, your appointment is cancelled.",
        Language.HINGLISH: "Ji, aapki appointment cancel ho chuki hai.",
        Language.HINDI: "जी, आपकी अपॉइंटमेंट कैंसल हो चुकी है।",
    },
    # The PIN itself is never said. What we heard is only shown on the screen.
    "ask_pin_book": {
        Language.ENGLISH: "If you have booked before, please say the same 4 digit PIN. If not, "
        "choose a new one. You can also type it on the screen.",
        Language.HINGLISH: "Agar aapne pehle book kiya hai, toh wahi 4 digit ka PIN boliye. Nahi "
        "toh naya PIN chuniye. Aap screen par type bhi kar sakte hain.",
        Language.HINDI: "अगर आपने पहले book किया है, तो वही 4 digit का PIN बोलिए। नहीं तो नया PIN "
        "चुनिए। आप screen पर type भी कर सकते हैं।",
    },
    "ask_pin_find": {
        Language.ENGLISH: "Please say your 4 digit PIN, or type it on the screen.",
        Language.HINGLISH: "Kripya apna 4 digit ka PIN boliye, ya screen par type kijiye.",
        Language.HINDI: "कृपया अपना 4 digit का PIN बोलिए, या screen पर type कीजिए।",
    },
    "ask_pin_again": {
        Language.ENGLISH: "Nothing is booked yet. Please give me the PIN for your number once "
        "more.",
        Language.HINGLISH: "Abhi booking nahi hui hai. Kripya apne number ka PIN ek baar phir "
        "boliye.",
        Language.HINDI: "अभी booking नहीं हुई है। कृपया अपने number का PIN एक बार फिर बोलिए।",
    },
    "pin_check": {
        Language.ENGLISH: "The PIN I heard is on your screen. Is it right?",
        Language.HINGLISH: "Maine jo PIN suna, woh screen par hai. Kya woh sahi hai?",
        Language.HINDI: "मैंने जो PIN सुना, वह screen पर है। क्या वह सही है?",
    },
    "pin_incomplete": {
        Language.ENGLISH: "I heard {count} of the 4 digits. Please say the other {missing}.",
        Language.HINGLISH: "Maine PIN ke {count} digit sune. Baaki {missing} digit boliye.",
        Language.HINDI: "मैंने PIN के {count} digit सुने। बाकी {missing} digit बोलिए।",
    },
    "pin_too_long": {
        Language.ENGLISH: "A PIN has exactly 4 digits. Please say the whole PIN again.",
        Language.HINGLISH: "PIN mein sirf 4 digit hote hain. Kripya poora PIN phir se boliye.",
        Language.HINDI: "PIN में सिर्फ़ 4 digit होते हैं। कृपया पूरा PIN फिर से बोलिए।",
    },
    "pin_start_again": {
        Language.ENGLISH: "No problem. Please say the whole PIN again, or type it on the screen.",
        Language.HINGLISH: "Koi baat nahi. Poora PIN phir se boliye, ya screen par type kijiye.",
        Language.HINDI: "कोई बात नहीं। पूरा PIN फिर से बोलिए, या screen पर type कीजिए।",
    },
    "pin_weak": {
        Language.ENGLISH: "That PIN is too easy to guess. Please choose another 4 digit PIN.",
        Language.HINGLISH: "Yeh PIN bahut aasan hai. Kripya koi doosra 4 digit ka PIN chuniye.",
        Language.HINDI: "यह PIN बहुत आसान है। कृपया कोई दूसरा 4 digit का PIN चुनिए।",
    },
    "pin_wrong": {
        Language.ENGLISH: "The mobile number or PIN is not correct. Please say the PIN again, or "
        "tell me if the number is different.",
        Language.HINGLISH: "Mobile number ya PIN sahi nahi hai. Kripya PIN phir se boliye, ya "
        "number alag ho toh bataiye.",
        Language.HINDI: "Mobile number या PIN सही नहीं है। कृपया PIN फिर से बोलिए, या number अलग हो तो "
        "बताइए।",
    },
    "pin_locked": {
        Language.ENGLISH: "There were too many wrong tries, so nothing was changed. Please try "
        "again after 15 minutes, or contact the clinic.",
        Language.HINGLISH: "Bahut baar galat PIN diya gaya hai, isliye kuch badla nahi gaya. "
        "Kripya 15 minute baad koshish kijiye, ya clinic se baat kijiye.",
        Language.HINDI: "बहुत बार गलत PIN दिया गया है, इसलिए कुछ बदला नहीं गया। कृपया 15 minute बाद "
        "कोशिश कीजिए, या clinic से बात कीजिए।",
    },
    "pin_problem": {
        Language.ENGLISH: "Sorry, I could not check the PIN because of a technical problem. Please "
        "say it once more.",
        Language.HINGLISH: "Maaf kijiye, technical dikkat ki wajah se PIN check nahi hua. Kripya "
        "ek baar phir boliye.",
        Language.HINDI: "माफ़ कीजिए, तकनीकी दिक्कत की वजह से PIN check नहीं हुआ। कृपया एक बार फिर बोलिए।",
    },
    "not_saved": {
        Language.ENGLISH: "Sorry, there was a technical problem and this is not saved yet. "
        "Shall I try again?",
        Language.HINGLISH: "Maaf kijiye, technical dikkat ki wajah se yeh abhi save nahi hua hai. "
        "Kya main dobara koshish karoon?",
        Language.HINDI: "माफ़ कीजिए, तकनीकी दिक्कत की वजह से यह अभी सेव नहीं हुआ है। "
        "क्या मैं दोबारा कोशिश करूँ?",
    },
    "result_unknown": {
        Language.ENGLISH: "Sorry, there is a technical problem and I cannot tell yet whether "
        "this was saved. Shall I check again?",
        Language.HINGLISH: "Maaf kijiye, technical dikkat hai aur main abhi nahi bata sakti ki yeh "
        "save hua ya nahi. Kya main dobara check karoon?",
        Language.HINDI: "माफ़ कीजिए, तकनीकी दिक्कत है और मैं अभी नहीं बता सकती कि यह सेव हुआ "
        "या नहीं। क्या मैं दोबारा देखूँ?",
    },
    "emergency": {
        Language.ENGLISH: "This may be an emergency. Please call 112 or go to the nearest "
        "hospital right now. If it is not an emergency, tell me and I will help you with an "
        "appointment.",
        Language.HINGLISH: "Yeh emergency ho sakti hai. Kripya abhi 112 par call kijiye ya sabse "
        "paas ke hospital jaiye. Agar emergency nahi hai to bataiye, main appointment mein "
        "madad karungi.",
        Language.HINDI: "यह इमरजेंसी हो सकती है। कृपया अभी 112 पर कॉल कीजिए या सबसे पास के "
        "अस्पताल जाइए। अगर इमरजेंसी नहीं है तो बताइए, मैं अपॉइंटमेंट में मदद करूँगी।",
    },
    "not_understood": {
        Language.ENGLISH: "Sorry, I could not do that. Could you please say it another way?",
        Language.HINGLISH: "Maaf kijiye, main yeh nahi kar paayi. Kya aap dobara bata sakte hain?",
        Language.HINDI: "माफ़ कीजिए, मैं यह नहीं कर पाई। क्या आप दोबारा बता सकते हैं?",
    },
    "llm_busy": {
        Language.ENGLISH: "Sorry, I am very busy right now. Please try again in a minute.",
        Language.HINGLISH: "Maaf kijiye, abhi main thodi busy hoon. Ek minute baad dobara "
        "koshish kijiye.",
        Language.HINDI: "माफ़ कीजिए, अभी मैं थोड़ी व्यस्त हूँ। एक मिनट बाद दोबारा कोशिश कीजिए।",
    },
    "llm_unavailable": {
        Language.ENGLISH: "Sorry, I cannot reply right now. Please try again later, or contact "
        "the clinic directly.",
        Language.HINGLISH: "Maaf kijiye, abhi main jawab nahi de paa rahi hoon. Thodi der baad "
        "koshish kijiye, ya seedhe clinic se sampark kijiye.",
        Language.HINDI: "माफ़ कीजिए, अभी मैं जवाब नहीं दे पा रही हूँ। थोड़ी देर बाद कोशिश कीजिए, "
        "या सीधे क्लिनिक से संपर्क कीजिए।",
    },
}


def say(sentence: str, language: Language, **values: str) -> str:
    return _SENTENCES[sentence][language].format(**values)


_EMOJI = re.compile("[\U0001f000-\U0001faff\u2600-\u27bf\ufe0f]")


def clean_for_speech(text: str) -> str:
    """Remove markdown, list markers and emojis, and join everything into one line."""
    text = _EMOJI.sub("", text)
    text = re.sub(r"^\s*(?:[-*•#]+|\d+[.)])\s+", "", text, flags=re.MULTILINE)
    text = re.sub(r"[*`#]|__", "", text)
    return " ".join(text.split())
