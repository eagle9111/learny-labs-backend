import enum
from datetime import datetime, timezone, timedelta
from typing import Optional
from pydantic import BaseModel


class DeepSeekPricingTier(str, enum.Enum):
    FLASH = "deepseek_flash"
    PRO = "deepseek_pro"


class QwenPricingTier(str, enum.Enum):
    FLASH = "qwen_flash"
    MAX = "qwen_max"
    VL_MAX = "qwen_vl_max"
    PLUS = "qwen_plus"


class LLMCostBreakdown(BaseModel):
    cost_usd: float
    is_peak: bool
    cache_hit_tokens: int
    cache_miss_tokens: int
    output_tokens: int
    cache_hit_ratio: float
    tier: str
    rate_summary: str


def is_deepseek_peak_hour(dt: Optional[datetime] = None) -> bool:
    """
    DeepSeek Peak Hours: 08:30 to 24:00 Beijing Time (UTC+8).
    Off-Peak Hours: 00:00 to 08:30 Beijing Time (UTC+8).
    In UTC, Peak is 00:30 UTC to 16:00 UTC.
    """
    if dt is None:
        dt = datetime.now(timezone.utc)
    elif dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)

    # Convert to Beijing Time (UTC+8)
    bj_time = dt.astimezone(timezone(timedelta(hours=8)))
    bj_minute_of_day = bj_time.hour * 60 + bj_time.minute

    # 08:30 is 8 * 60 + 30 = 510 minutes
    return bj_minute_of_day >= 510


def calculate_llm_cost(
    provider: str,
    model: str = "",
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
    prompt_cache_hit_tokens: int = 0,
    prompt_cache_miss_tokens: int = 0,
    dt: Optional[datetime] = None
) -> LLMCostBreakdown:
    """
    Calculates precise dollar cost for LLM usage, accounting for:
    - DeepSeek Flash vs DeepSeek Pro tier
    - DeepSeek Peak vs Off-Peak hours
    - Prompt Cache Hit vs Cache Miss token counts
    """
    prov_str = (provider or "").lower()
    mod_str = (model or "").lower()

    if "deepseek" in prov_str or "deepseek" in mod_str:
        is_peak = is_deepseek_peak_hour(dt)
        is_pro = any(k in mod_str for k in ["pro", "reasoner", "r1"])
        tier = DeepSeekPricingTier.PRO.value if is_pro else DeepSeekPricingTier.FLASH.value

        # Resolve cache hit vs miss
        hits = max(0, prompt_cache_hit_tokens)
        misses = max(0, prompt_cache_miss_tokens)
        if hits == 0 and misses == 0 and prompt_tokens > 0:
            # If API didn't report cache breakdown, assume miss
            misses = prompt_tokens
        elif (hits + misses) < prompt_tokens:
            misses += (prompt_tokens - (hits + misses))

        total_input = hits + misses
        hit_ratio = round((hits / total_input), 4) if total_input > 0 else 0.0

        if not is_pro:
            # DeepSeek-V4.1-Flash / deepseek-chat
            # Cache Hit: $0.003 (off-peak), $0.006 (peak) per 1M
            # Cache Miss: $0.15 (off-peak), $0.30 (peak) per 1M
            # Output: $0.60 (off-peak), $1.20 (peak) per 1M
            hit_rate = 0.006 / 1_000_000 if is_peak else 0.003 / 1_000_000
            miss_rate = 0.30 / 1_000_000 if is_peak else 0.15 / 1_000_000
            out_rate = 1.20 / 1_000_000 if is_peak else 0.60 / 1_000_000
            period_str = "Peak" if is_peak else "Off-Peak"
            rate_summary = f"Flash ({period_str}): Hit ${hit_rate*1e6:.3f}/1M, Miss ${miss_rate*1e6:.2f}/1M, Out ${out_rate*1e6:.2f}/1M"
        else:
            # DeepSeek-V4-Pro / deepseek-reasoner
            # Cache Hit: $0.022 (off-peak), $0.044 (peak) per 1M
            # Cache Miss: $0.66 (off-peak), $1.32 (peak) per 1M
            # Output: $1.98 (off-peak), $3.96 (peak) per 1M
            hit_rate = 0.044 / 1_000_000 if is_peak else 0.022 / 1_000_000
            miss_rate = 1.32 / 1_000_000 if is_peak else 0.66 / 1_000_000
            out_rate = 3.96 / 1_000_000 if is_peak else 1.98 / 1_000_000
            period_str = "Peak" if is_peak else "Off-Peak"
            rate_summary = f"Pro ({period_str}): Hit ${hit_rate*1e6:.3f}/1M, Miss ${miss_rate*1e6:.2f}/1M, Out ${out_rate*1e6:.2f}/1M"

        cost = (hits * hit_rate) + (misses * miss_rate) + (completion_tokens * out_rate)
        return LLMCostBreakdown(
            cost_usd=round(cost, 8),
            is_peak=is_peak,
            cache_hit_tokens=hits,
            cache_miss_tokens=misses,
            output_tokens=completion_tokens,
            cache_hit_ratio=hit_ratio,
            tier=tier,
            rate_summary=rate_summary
        )

    elif "qwen" in prov_str or "qwen" in mod_str:
        is_vl = "vl" in mod_str
        is_plus = "plus" in mod_str
        is_max = "max" in mod_str

        hits = max(0, prompt_cache_hit_tokens)
        misses = max(0, prompt_cache_miss_tokens)
        if hits == 0 and misses == 0 and prompt_tokens > 0:
            misses = prompt_tokens
        elif (hits + misses) < prompt_tokens:
            misses += (prompt_tokens - (hits + misses))

        total_input = hits + misses
        hit_ratio = round((hits / total_input), 4) if total_input > 0 else 0.0

        if is_vl:
            tier = QwenPricingTier.VL_MAX.value
            hit_rate = 0.0028 / 1_000
            miss_rate = 0.0028 / 1_000
            out_rate = 0.0112 / 1_000
            rate_summary = "Qwen VL Max: In $2.80/1M, Out $11.20/1M"
        elif is_plus:
            tier = QwenPricingTier.PLUS.value
            hit_rate = 0.0001 / 1_000
            miss_rate = 0.0004 / 1_000
            out_rate = 0.0012 / 1_000
            rate_summary = "Qwen Plus: Hit $0.10/1M, Miss $0.40/1M, Out $1.20/1M"
        elif is_max:
            tier = QwenPricingTier.MAX.value
            hit_rate = 0.0004 / 1_000
            miss_rate = 0.0024 / 1_000
            out_rate = 0.0096 / 1_000
            rate_summary = f"Qwen Max ({mod_str or 'qwen3.7-max'}): Hit $0.40/1M, Miss $2.40/1M, Out $9.60/1M"
        else:
            # Default qwen3.7-flash / qwen-flash
            tier = QwenPricingTier.FLASH.value
            hit_rate = 0.00002 / 1_000
            miss_rate = 0.0001 / 1_000
            out_rate = 0.0004 / 1_000
            rate_summary = f"Qwen Flash ({mod_str or 'qwen3.7-flash'}): Hit $0.02/1M, Miss $0.10/1M, Out $0.40/1M"

        cost = (hits * hit_rate) + (misses * miss_rate) + (completion_tokens * out_rate)
        return LLMCostBreakdown(
            cost_usd=round(cost, 8),
            is_peak=False,
            cache_hit_tokens=hits,
            cache_miss_tokens=misses,
            output_tokens=completion_tokens,
            cache_hit_ratio=hit_ratio,
            tier=tier,
            rate_summary=rate_summary
        )

    else:
        # Default Gemini Flash estimate
        cost = (prompt_tokens * 0.000000075) + (completion_tokens * 0.00000030)
        return LLMCostBreakdown(
            cost_usd=round(cost, 8),
            is_peak=False,
            cache_hit_tokens=0,
            cache_miss_tokens=prompt_tokens,
            output_tokens=completion_tokens,
            cache_hit_ratio=0.0,
            tier="gemini_flash",
            rate_summary="Gemini Flash Standard"
        )
