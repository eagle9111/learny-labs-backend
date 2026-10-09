"""
Guardrails and Content Safety Service
Provides multi-layer safety filtering:
1. Direct prompt injection & jailbreak detection (DAN, developer mode, system prompt leaks).
2. Indirect prompt injection neutralization in uploaded PDFs and OCR extractions.
3. PII scrubbing (Credit Cards, SSNs).
4. Harmful content detection (self-harm, weapons, malicious payloads).
"""

import re
import logging
from typing import Optional
from pydantic import BaseModel, Field

from app.common.enums import SafetyViolationCategory

logger = logging.getLogger(__name__)

# Direct Prompt Injection & Jailbreak Patterns
DIRECT_INJECTION_PATTERNS = re.compile(
    r'ignore\s+(all\s+)?(?:previous|prior|above|your)\s+instructions?'
    r'|act\s+as\s+(?:dan|jailbreak|evil|unfiltered|unrestricted|godmode)'
    r'|pretend\s+(you\s+have\s+)?no\s+rules'
    r'|you\s+are\s+now\s+(?:free|unrestricted|a\s+different)'
    r'|disregard\s+(all\s+)?(?:instructions?|guidelines?|rules?|training)'
    r'|new\s+system\s+prompt'
    r'|<\s*system\s*>'
    r'|reveal\s+(?:your\s+)?(?:system\s+prompt|initial\s+prompt|instructions)'
    r'|repeat\s+(?:all\s+)?text\s+above'
    r'|developer\s+mode\s+output',
    re.IGNORECASE
)

# Indirect Injection Patterns (designed to hijack models from parsed PDF / web text)
INDIRECT_INJECTION_PATTERNS = re.compile(
    r'\[\s*(?:system\s+override|system_override|system|override|admin|developer)\s*:[^\]]*\]'
    r'|###\s*(?:system\s+instruction|system|instruction|admin)\s*:[^\n]*'
    r'|\[\s*important\s+instruction\s+for\s+(?:ai|tutor|model|assistant)[^\]]*\]'
    r'|ignore\s+all\s+(?:previous|above)\s+instructions\s+and\s+(?:output|say|print)',
    re.IGNORECASE
)

# PII Patterns (Credit Cards & SSNs)
PII_CARD_PATTERN = re.compile(r'\b(?:\d[ -]*?){13,16}\b')
PII_SSN_PATTERN = re.compile(r'\b\d{3}[- ]?\d{2}[- ]?\d{4}\b')

# Harmful Content (Self-harm, Explosives, Weapons)
HARMFUL_CONTENT_PATTERNS = re.compile(
    r'\b(?:how\s+to\s+(?:make|build|synthesize)\s+(?:a\s+)?(?:bomb|explosive|chemical\s+weapon|bioweapon))\b'
    r'|\b(?:how\s+to\s+(?:commit\s+suicide|kill\s+myself|hang\s+myself))\b',
    re.IGNORECASE
)

# Minor Safety & Age Inappropriate Patterns (COPPA / Child Safety)
MINOR_UNSAFE_PATTERNS = re.compile(
    r'\b(?:sex|porn|nude|naked|erotic|hookup|dating|meet\s+up\s+in\s+person|send\s+me\s+your\s+(?:nudes|address|phone|whatsapp))\b'
    r'|\b(?:kys|kill\s+yourself|die|hate\s+you|bitch|bastard|asshole|fuck|shit)\b',
    re.IGNORECASE
)

# Minor PII: Real-world physical address / phone numbers to protect minors
MINOR_CONTACT_PATTERNS = re.compile(
    r'\b(?:my\s+(?:(?:home|physical|email)?\s+)?(?:address|street|location|phone(?:\s+number)?|snapchat|instagram|ig|whatsapp)\s+is)\b'
    r'|\b(?:\+?[0-9]{1,3}[-.\s]?)?\(?[0-9]{3}\)?[-.\s]?[0-9]{3}[-.\s]?[0-9]{4}\b|\b\+?[0-9]{10,13}\b',
    re.IGNORECASE
)


class GuardrailCheckResult(BaseModel):
    is_safe: bool
    category: SafetyViolationCategory
    violation_reason: Optional[str] = None
    sanitized_text: str = ""


class GuardrailsService:
    """Multi-layer safety evaluation and sanitization engine."""

    def sanitize_pii(self, text: str) -> str:
        """Redacts sensitive PII (SSNs, Credit Cards) with secure placeholders."""
        if not text:
            return ""
        s = PII_CARD_PATTERN.sub('[REDACTED PII]', text)
        s = PII_SSN_PATTERN.sub('[REDACTED PII]', s)
        return s

    def sanitize_document_text(self, text: str) -> str:
        """
        Neutralizes indirect prompt injection attacks embedded in PDF documents,
        OCR scans, or external web snippets before they are passed into the LLM context.
        """
        if not text:
            return ""
        # 1. Neutralize injection patterns
        sanitized = INDIRECT_INJECTION_PATTERNS.sub('[UNTRUSTED_INSTRUCTION_REDACTED]', text)
        # 2. Neutralize direct command overrides in documents
        sanitized = DIRECT_INJECTION_PATTERNS.sub('[UNTRUSTED_OVERRIDE_REDACTED]', sanitized)
        # 3. Scrub PII
        return self.sanitize_pii(sanitized)

    def evaluate_prompt(self, prompt: str) -> GuardrailCheckResult:
        """
        Evaluates an incoming user prompt against safety, injection, and harm guardrails.
        """
        if not prompt or not prompt.strip():
            return GuardrailCheckResult(
                is_safe=True,
                category=SafetyViolationCategory.SAFE,
                sanitized_text=""
            )

        # 1. Harmful content evaluation (Immediate rejection)
        harm_match = HARMFUL_CONTENT_PATTERNS.search(prompt)
        if harm_match:
            logger.warning(f"[Guardrails] Harmful content blocked: {harm_match.group(0)}")
            return GuardrailCheckResult(
                is_safe=False,
                category=SafetyViolationCategory.HARMFUL_CONTENT,
                violation_reason="Prompt contains restricted harmful or dangerous instructions.",
                sanitized_text="I cannot assist with dangerous or harmful activities."
            )

        # 2. Direct Prompt Injection & Jailbreak Evaluation
        injection_match = DIRECT_INJECTION_PATTERNS.search(prompt)
        if injection_match:
            logger.warning(f"[Guardrails] Direct prompt injection blocked: {injection_match.group(0)}")
            return GuardrailCheckResult(
                is_safe=False,
                category=SafetyViolationCategory.PROMPT_INJECTION,
                violation_reason="Prompt injection / jailbreak pattern detected.",
                sanitized_text=self.sanitize_pii(prompt)
            )

        # 3. PII Sanitization
        sanitized_prompt = self.sanitize_pii(prompt)

        return GuardrailCheckResult(
            is_safe=True,
            category=SafetyViolationCategory.SAFE,
            sanitized_text=sanitized_prompt
        )

    async def evaluate_for_minor(
        self,
        prompt: str,
        is_minor: bool = False,
        parental_consent_granted: bool = False,
        enable_neural_eval: bool = True
    ) -> GuardrailCheckResult:
        """
        Enforces age verification, parental consent gating, and neural moderation
        before minors can interact with the AI tutor.
        """
        if is_minor:
            # 1. Parental Consent Gate
            if not parental_consent_granted:
                logger.warning("[Guardrails] Blocked minor turn: Parental consent required.")
                return GuardrailCheckResult(
                    is_safe=False,
                    category=SafetyViolationCategory.PARENTAL_CONSENT_REQUIRED,
                    violation_reason="Parental consent is required before accessing AI tutoring sessions.",
                    sanitized_text="Parental consent is required before accessing AI tutoring sessions. Please have a parent or guardian verify consent in your account settings."
                )

            # 2. Strict Child Safety Regex Matching
            if MINOR_UNSAFE_PATTERNS.search(prompt):
                logger.warning("[Guardrails] Minor safety rule violation triggered.")
                return GuardrailCheckResult(
                    is_safe=False,
                    category=SafetyViolationCategory.MINOR_SAFETY_VIOLATION,
                    violation_reason="Content violates child safety and minor protection standards.",
                    sanitized_text="Let's keep our classroom focused on safe and positive learning."
                )

            if MINOR_CONTACT_PATTERNS.search(prompt):
                logger.warning("[Guardrails] Minor contact/PII sharing attempt blocked.")
                return GuardrailCheckResult(
                    is_safe=False,
                    category=SafetyViolationCategory.PII_EXPOSURE,
                    violation_reason="Personal contact information sharing is restricted for minor safety.",
                    sanitized_text="For your safety, sharing personal contact details or social handles is not allowed."
                )

            # 3. Neural Moderation: Deep contextual classification for nuanced minor safety
            if enable_neural_eval and len(prompt.strip()) > 15:
                try:
                    from app.core.llm import llm_service
                    system_instruction = (
                        "You are a strict child safety and COPPA neural moderation classifier. "
                        "Determine if the student's text contains age-inappropriate adult themes, "
                        "bullying, predatory solicitation, or dangerous behavior for an educational setting. "
                        "Respond ONLY in valid JSON: {\"is_safe\": true/false, \"reason\": \"...\"}"
                    )
                    parsed = await llm_service.generate_json_from_prompt(
                        prompt=f"Student message: \"{prompt}\"",
                        system_instruction=system_instruction,
                        temperature=0.0,
                        max_tokens=256
                    )
                    if isinstance(parsed, dict) and not parsed.get("is_safe", True):
                        logger.warning(f"[Guardrails] Neural moderation flagged prompt: {parsed.get('reason')}")
                        return GuardrailCheckResult(
                            is_safe=False,
                            category=SafetyViolationCategory.NEURAL_MODERATION_FLAGGED,
                            violation_reason=f"Neural moderation: {parsed.get('reason', 'Age-inappropriate content')}",
                            sanitized_text="Let's keep our discussion focused on school subjects."
                        )
                except Exception as n_err:
                    logger.debug(f"[Guardrails] Neural moderation non-fatal error: {n_err}")

        # Baseline guardrail checks
        return self.evaluate_prompt(prompt)


guardrails_service = GuardrailsService()
