import logging
import httpx
import urllib.parse
from typing import Dict, Any

logger = logging.getLogger(__name__)

_HEADERS = {
    "User-Agent": "LearnyLabsAITutor/1.0 (https://learny-labs.com; help@learny-labs.com)"
}


class WebSearchService:
    @staticmethod
    async def _fetch_wikipedia_extracts(titles: list[str]) -> dict[str, str]:
        """
        Batch-fetch full article extracts from Wikipedia for a list of page titles.
        Returns a dict of {title: extract_text}.
        """
        if not titles:
            return {}
        joined = "|".join(titles[:5])
        params = {
            "action": "query",
            "titles": joined,
            "prop": "extracts",
            "exintro": True,      # Only the intro section (concise but complete)
            "explaintext": True,  # Plain text, no HTML
            "exsectionformat": "plain",
            "exchars": 1200,      # Up to 1200 chars per article (vs. ~200 for snippets)
            "format": "json",
        }
        try:
            async with httpx.AsyncClient(timeout=8.0) as client:
                res = await client.get("https://en.wikipedia.org/w/api.php", params=params, headers=_HEADERS)
                if res.status_code != 200:
                    return {}
                pages = res.json().get("query", {}).get("pages", {})
                return {
                    page.get("title", ""): page.get("extract", "").strip()
                    for page in pages.values()
                    if page.get("extract", "").strip()
                }
        except Exception as e:
            logger.warning(f"[WebSearchService] Wikipedia extract fetch failed: {e}")
            return {}

    @staticmethod
    async def _fetch_ddg_instant_answer(query: str) -> str:
        """
        Fetch DuckDuckGo Instant Answer API — fully free, no key, no scraping.
        Best for quick factual answers (definitions, short facts).
        Returns a summary string or empty string if nothing useful.
        """
        params = {
            "q": query,
            "format": "json",
            "no_html": "1",
            "skip_disambig": "1",
        }
        try:
            async with httpx.AsyncClient(timeout=6.0) as client:
                res = await client.get("https://api.duckduckgo.com/", params=params, headers=_HEADERS)
                if res.status_code != 200:
                    return ""
                data = res.json()
                # AbstractText is the main factual answer from DDG
                abstract = (data.get("AbstractText") or "").strip()
                # Answer is used for simple facts (e.g. "What is 2+2?")
                answer = (data.get("Answer") or "").strip()
                if answer:
                    return f"Quick Answer: {answer}"
                if abstract:
                    return abstract[:800]
                return ""
        except Exception as e:
            logger.warning(f"[WebSearchService] DuckDuckGo Instant Answer failed: {e}")
            return ""

    @staticmethod
    async def search_text(query: str, limit: int = 3) -> Dict[str, Any]:
        """
        Search Wikipedia + DuckDuckGo Instant Answer (both 100% free, no API key).
        1. Wikipedia OpenSearch API  — for topic discovery
        2. Wikipedia Extract API    — for full article intros (much richer than snippets)
        3. DuckDuckGo Instant Answer — for quick facts not on Wikipedia (optional boost)
        """
        clean_query = query.strip()
        if not clean_query:
            return {"query": "", "results": [], "summary": "No query provided."}

        # Step 1: Wikipedia search to get matching page titles
        search_params = {
            "action": "query",
            "list": "search",
            "srsearch": clean_query,
            "utf8": "",
            "format": "json",
            "srlimit": limit,
        }
        try:
            async with httpx.AsyncClient(timeout=8.0) as client:
                res = await client.get("https://en.wikipedia.org/w/api.php", params=search_params, headers=_HEADERS)
                search_data = res.json() if res.status_code == 200 else {}
        except Exception as e:
            logger.error(f"[WebSearchService] Wikipedia search failed: {e}")
            search_data = {}

        search_items = search_data.get("query", {}).get("search", [])
        titles = [item.get("title", "") for item in search_items if item.get("title")]

        # Step 2: Batch-fetch full article extracts for found titles
        extracts = await WebSearchService._fetch_wikipedia_extracts(titles)

        # Step 3: DuckDuckGo Instant Answer (fires in same async context — ~6s timeout)
        ddg_answer = await WebSearchService._fetch_ddg_instant_answer(clean_query)

        # Build results list
        results = []
        summary_texts = []

        for item in search_items:
            title = item.get("title", "")
            pageid = item.get("pageid")
            # Use full extract if available, else fall back to snippet
            raw_snippet = item.get("snippet", "").replace('<span class="searchmatch">', '').replace('</span>', '')
            full_extract = extracts.get(title, "")
            body = full_extract if full_extract else raw_snippet
            page_url = f"https://en.wikipedia.org/wiki/{urllib.parse.quote(title.replace(' ', '_'))}" if title else ""
            results.append({"title": title, "page_id": pageid, "extract": body, "url": page_url})
            summary_texts.append(f"• {title}: {body[:400]}")

        if ddg_answer:
            summary_texts.insert(0, f"• Quick Fact: {ddg_answer}")
            results.insert(0, {"title": "Quick Answer", "page_id": None, "extract": ddg_answer, "url": ""})

        full_summary = "\n".join(summary_texts) if summary_texts else f"No results found for '{clean_query}'."
        logger.info(f"[WebSearchService] {len(results)} results for: '{clean_query}'")
        return {"query": clean_query, "results": results, "summary": full_summary}


web_search_service = WebSearchService()
