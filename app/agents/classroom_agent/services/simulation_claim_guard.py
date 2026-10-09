"""Reject common premature readiness claims before simulation transcript/TTS delivery."""
import re

_READINESS = re.compile(
    r"\b(?:(?:the |your |this )?(?:simulation|preview|model|it)\s+"
    r"(?:(?:is|looks|seems|has been)\s+)?(?:(?:now|already|fully)\s+)?(?:ready|running|mounted|working)\b|"
    r"on (?:the|your) (?:board|blackboard)|"
    r"(?:click|press|tap|drag|adjust|move) (?:the |your )?(?:start|play|button|slider|control))\b"
    r"|(?:المحاكاة|محاكاة)\s+(?:الآن\s+)?(?:جاهزة|تعمل|على اللوحة)"
    r"|(?:اضغط|انقر|حرك).{0,20}(?:زر|ابدأ|المنزلق)"
    r"|\b(?:simulation|simulaci[oó]n).{0,30}\b(?:pr[eê]te|fonctionne|lista|funcionando|bereit|l[aä]uft)\b",
    re.I,
)


def has_unverified_readiness_claim(text: str) -> bool:
    return bool(_READINESS.search(text))
