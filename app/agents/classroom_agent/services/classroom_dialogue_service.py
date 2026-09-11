import random
from typing import Optional


class ClassroomDialogueService:
    """
    Dedicated dialogue localization service for Learny Labs AI Classroom.
    Provides native phrases for all supported languages:
    English, Arabic, Spanish, French, German.
    """

    SUPPORTED_LANGUAGES = ("en", "ar", "es", "fr", "de")

    # Map possible language strings / enums to two-letter language keys
    LANGUAGE_NORMALIZATION_MAP = {
        "english": "en",
        "en": "en",
        "en-us": "en",
        "en-gb": "en",
        "arabic": "ar",
        "ar": "ar",
        "ar-sa": "ar",
        "ar-xa": "ar",
        "ar-eg": "ar",
        "spanish": "es",
        "es": "es",
        "es-es": "es",
        "es-mx": "es",
        "french": "fr",
        "fr": "fr",
        "fr-fr": "fr",
        "german": "de",
        "de": "de",
        "de-de": "de",
    }

    # BCP-47 Code Mapping for Cloud / Edge TTS
    BCP47_MAP = {
        "en": "en-US",
        "ar": "ar-SA",
        "es": "es-ES",
        "fr": "fr-FR",
        "de": "de-DE",
    }

    # 1. Session Resume Greetings (when returning to a session in progress)
    RESUME_GREETINGS = {
        "en": "Welcome back! Let's pick up exactly where we left off.",
        "ar": "مرحباً بعودتك! دعنا نتابع من حيث توقفنا تماماً.",
        "es": "¡Te damos la bienvenida de nuevo! Continuemos exactamente donde lo dejamos.",
        "fr": "Bon retour ! Reprenons exactement là où nous nous sommes arrêtés.",
        "de": "Willkommen zurück! Lass uns genau dort weitermachen, wo wir aufgehört haben.",
    }

    # 2. Idle Ping Phrases (proactive check-ins when student is quiet)
    IDLE_PING_PHRASES = {
        "en": [
            "Take your time! Let me know whenever you're ready to continue.",
            "Still with me? Feel free to ask a question whenever you're ready.",
            "No rush at all. Take a moment to think it over!",
            "Whenever you're ready, tell me what you'd like to do next.",
        ],
        "ar": [
            "خذ وقتك! أخبرني عندما تكون جاهزًا للمتابعة.",
            "هل ما زلت معي؟ يمكنك طرح سؤال في أي وقت.",
            "لا داعي للعجلة، خذ وقتك بالتفكير!",
            "عندما تكون جاهزًا، أخبرني كيف تود الاستمرار.",
        ],
        "es": [
            "¡Tómate tu tiempo! Avísame cuando estés listo para continuar.",
            "¿Sigues aquí conmigo? Puedes hacer una pregunta en cualquier momento.",
            "Sin prisas. ¡Tómate un momento para pensarlo bien!",
            "Cuando estés listo, dime qué te gustaría hacer a continuación.",
        ],
        "fr": [
            "Prenez votre temps ! Faites-moi signe dès que vous êtes prêt à continuer.",
            "Toujours avec moi ? N'hésitez pas à poser une question dès que vous le souhaitez.",
            "Rien ne presse. Prenez le temps d'y réfléchir tranquillement !",
            "Dès que vous êtes prêt, dites-moi ce que vous souhaitez faire ensuite.",
        ],
        "de": [
            "Nimm dir Zeit! Sag mir Bescheid, sobald du weitermachen möchtest.",
            "Bist du noch da? Du kannst jederzeit gerne eine Frage stellen.",
            "Gar keine Eile. Nimm dir einen Moment Zeit, um darüber nachzudenken!",
            "Sobald du bereit bist, sag mir gerne, wie wir weitermachen sollen.",
        ],
    }

    # 3. Prompt Injection Deflections
    INJECTION_DEFLECTIONS = {
        "en": "Hey! Let's keep our focus on the lesson. What concept would you like to explore next?",
        "ar": "مرحباً! دعنا نركز على درسنا الحالي. ما المفهوم الذي تود استكشافه الآن؟",
        "es": "¡Hola! Mantengamos el enfoque en nuestra lección. ¿Qué concepto te gustaría explorar ahora?",
        "fr": "Bonjour ! Restons concentrés sur notre cours. Quel concept aimeriez-vous explorer maintenant ?",
        "de": "Hallo! Lass uns beim Thema unserer Lektion bleiben. Welches Konzept möchtest du als Nächstes besprechen?",
    }

    # 4. Tool Loop Fallbacks (circuit-breaker against LLM repetition loops)
    TOOL_LOOP_FALLBACKS = {
        "en": "*I seem to be caught in a loop internally. Let's step back—could you rephrase your question?*",
        "ar": "*يبدو أن هناك تكراراً داخلياً غير مقصود. دعنا نتوقف قليلاً—هل يمكنك إعادة صياغة سؤالك؟*",
        "es": "*Parece que me quedé en un bucle interno. Demos un paso atrás, ¿podrías reformular tu pregunta?*",
        "fr": "*Il semble que je tourne en boucle. Prenons un peu de recul : pourriez-vous reformuler votre question ?*",
        "de": "*Ich scheine mich im Kreis zu drehen. Lass uns kurz innehalten – könntest du deine Frage umformulieren?*",
    }

    @classmethod
    def normalize_language_key(cls, lang: Optional[str]) -> str:
        """
        Normalizes any language string or enum value to a canonical 2-letter key ('en', 'ar', 'es', 'fr', 'de').
        Defaults to 'en' if not recognized.
        """
        if not lang:
            return "en"
        raw = str(lang).strip().lower()
        if raw in cls.LANGUAGE_NORMALIZATION_MAP:
            return cls.LANGUAGE_NORMALIZATION_MAP[raw]
        # Check prefix match (e.g. 'es_es', 'arabic-standard')
        prefix = raw.split("-")[0].split("_")[0]
        return cls.LANGUAGE_NORMALIZATION_MAP.get(prefix, "en")

    @classmethod
    def resolve_tts_language_code(cls, lang: Optional[str]) -> str:
        """
        Returns standard BCP-47 code for speech synthesis ('en-US', 'ar-SA', 'es-ES', 'fr-FR', 'de-DE').
        """
        key = cls.normalize_language_key(lang)
        return cls.BCP47_MAP.get(key, "en-US")

    @classmethod
    def get_session_resume_greeting(cls, lang: Optional[str]) -> str:
        key = cls.normalize_language_key(lang)
        return cls.RESUME_GREETINGS.get(key, cls.RESUME_GREETINGS["en"])

    @classmethod
    def get_idle_ping_phrases(cls, lang: Optional[str]) -> list[str]:
        key = cls.normalize_language_key(lang)
        return cls.IDLE_PING_PHRASES.get(key, cls.IDLE_PING_PHRASES["en"])

    @classmethod
    def get_random_idle_ping_phrase(cls, lang: Optional[str]) -> str:
        phrases = cls.get_idle_ping_phrases(lang)
        return random.choice(phrases)

    @classmethod
    def get_injection_deflection(cls, lang: Optional[str]) -> str:
        key = cls.normalize_language_key(lang)
        return cls.INJECTION_DEFLECTIONS.get(key, cls.INJECTION_DEFLECTIONS["en"])

    @classmethod
    def get_tool_loop_fallback(cls, lang: Optional[str]) -> str:
        key = cls.normalize_language_key(lang)
        return cls.TOOL_LOOP_FALLBACKS.get(key, cls.TOOL_LOOP_FALLBACKS["en"])


classroom_dialogue_service = ClassroomDialogueService()
