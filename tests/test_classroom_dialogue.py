import pytest
from app.agents.classroom_agent.services.classroom_dialogue_service import classroom_dialogue_service


def test_language_normalization():
    assert classroom_dialogue_service.normalize_language_key("english") == "en"
    assert classroom_dialogue_service.normalize_language_key("en-US") == "en"
    assert classroom_dialogue_service.normalize_language_key("spanish") == "es"
    assert classroom_dialogue_service.normalize_language_key("es-ES") == "es"
    assert classroom_dialogue_service.normalize_language_key("french") == "fr"
    assert classroom_dialogue_service.normalize_language_key("fr-FR") == "fr"
    assert classroom_dialogue_service.normalize_language_key("german") == "de"
    assert classroom_dialogue_service.normalize_language_key("de-DE") == "de"
    assert classroom_dialogue_service.normalize_language_key("arabic") == "ar"
    assert classroom_dialogue_service.normalize_language_key("ar-SA") == "ar"
    assert classroom_dialogue_service.normalize_language_key(None) == "en"


def test_bcp47_resolution():
    assert classroom_dialogue_service.resolve_tts_language_code("english") == "en-US"
    assert classroom_dialogue_service.resolve_tts_language_code("spanish") == "es-ES"
    assert classroom_dialogue_service.resolve_tts_language_code("french") == "fr-FR"
    assert classroom_dialogue_service.resolve_tts_language_code("german") == "de-DE"
    assert classroom_dialogue_service.resolve_tts_language_code("arabic") == "ar-SA"


def test_localized_session_resume_greetings():
    # English
    assert "Welcome back" in classroom_dialogue_service.get_session_resume_greeting("english")
    # Arabic
    assert "مرحباً بعودتك" in classroom_dialogue_service.get_session_resume_greeting("arabic")
    # Spanish
    assert "bienvenida de nuevo" in classroom_dialogue_service.get_session_resume_greeting("spanish")
    # French
    assert "Bon retour" in classroom_dialogue_service.get_session_resume_greeting("french")
    # German
    assert "Willkommen zurück" in classroom_dialogue_service.get_session_resume_greeting("german")


def test_localized_idle_pings():
    langs = ["english", "arabic", "spanish", "french", "german"]
    for lang in langs:
        phrases = classroom_dialogue_service.get_idle_ping_phrases(lang)
        assert len(phrases) >= 3
        random_phrase = classroom_dialogue_service.get_random_idle_ping_phrase(lang)
        assert random_phrase in phrases

    # Spanish phrases check
    es_phrases = classroom_dialogue_service.get_idle_ping_phrases("spanish")
    assert any("Tómate tu tiempo" in p for p in es_phrases)

    # French phrases check
    fr_phrases = classroom_dialogue_service.get_idle_ping_phrases("french")
    assert any("Prenez votre temps" in p for p in fr_phrases)

    # German phrases check
    de_phrases = classroom_dialogue_service.get_idle_ping_phrases("german")
    assert any("Nimm dir Zeit" in p for p in de_phrases)

    # Arabic phrases check
    ar_phrases = classroom_dialogue_service.get_idle_ping_phrases("arabic")
    assert any("خذ وقتك" in p for p in ar_phrases)


def test_localized_deflections_and_fallbacks():
    for lang in ["english", "arabic", "spanish", "french", "german"]:
        defl = classroom_dialogue_service.get_injection_deflection(lang)
        assert len(defl) > 10
        fallback = classroom_dialogue_service.get_tool_loop_fallback(lang)
        assert len(fallback) > 10
