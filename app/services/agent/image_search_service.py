import logging
import httpx
import asyncio
from typing import Dict, Any, Optional

logger = logging.getLogger(__name__)

class ImageSearchService:
    @staticmethod
    async def _fetch_with_retry(client: httpx.AsyncClient, url: str, params: dict, headers: dict, retries: int = 5, delay: float = 2.0) -> Optional[httpx.Response]:
        """
        Executes an HTTP GET request with a retry loop (up to 5 times, waiting 2 seconds between retries).
        """
        for attempt in range(retries):
            try:
                response = await client.get(url, params=params, headers=headers)
                if response.status_code == 200:
                    return response
                logger.warning(f"[ImageSearchService] Request to {url} returned status code {response.status_code}. Attempt {attempt + 1}/{retries}")
            except Exception as e:
                logger.warning(f"[ImageSearchService] Request to {url} failed with error: {e}. Attempt {attempt + 1}/{retries}")
            if attempt < retries - 1:
                await asyncio.sleep(delay)
        return None

    @staticmethod
    def _is_relevant(query: str, title: str) -> bool:
        """
        Verifies if the query matches the returned title to avoid wrong/fuzzy data fallbacks.
        """
        query_lower = query.lower()
        title_lower = title.lower()
        if query_lower in title_lower:
            return True
        query_words = {w.lower() for w in query.split() if len(w) > 2}
        title_words = {w.lower() for w in title.replace("_", " ").replace("-", " ").split()}
        if not query_words:
            return True
        return len(query_words.intersection(title_words)) > 0

    @classmethod
    async def search_image(cls, query: str, language: str = "en") -> Dict[str, Any]:
        """
        Searches for high-quality educational diagrams, scientific illustrations, and open-license
        school diagrams via Wikipedia & Wikimedia Commons API. Includes a 5x retry loop with 2s delay.
        """
        clean_query = query.strip()
        if not clean_query:
            return {
                "image_url": None,
                "thumbnail": None,
                "title": "No query specified",
                "query": "",
                "source": "Wikipedia"
            }

        from app.core.config import get_settings
        settings = get_settings()
        contact_email = settings.CONTACT_EMAIL 

        headers = {
            "User-Agent": f"LearnyLabsEducationalApp/1.0 (contact: {contact_email})"
        }

        # Map tutor language to Wikipedia subdomain
        lang_map = {
            "english": "en",
            "arabic": "ar",
            "spanish": "es",
            "french": "fr",
            "german": "de"
        }
        subdomain = lang_map.get(language.strip().lower(), "en")

        # Step 1: Try Wikipedia Article Pageimages API (highly curated diagrams/illustrations)
        wiki_url = f"https://{subdomain}.wikipedia.org/w/api.php"
        wiki_params = {
            "action": "query",
            "format": "json",
            "generator": "search",
            "gsrsearch": clean_query,
            "gsrlimit": 3,
            "prop": "pageimages",
            "piprop": "original",
            "pilimit": 3
        }

        async with httpx.AsyncClient(timeout=8.0) as client:
            logger.info(f"[ImageSearchService] Searching Wikipedia pageimages for: '{clean_query}'")
            wiki_res = await cls._fetch_with_retry(client, wiki_url, wiki_params, headers)
            
            if wiki_res:
                try:
                    data = wiki_res.json()
                    pages = data.get("query", {}).get("pages", {})
                    # Find first page with an original image source
                    for page_id, page_info in pages.items():
                        orig = page_info.get("original", {})
                        img_url = orig.get("source")
                        title = page_info.get("title", clean_query)
                        if img_url and cls._is_relevant(clean_query, title):
                            logger.info(f"[ImageSearchService] Found Wikipedia pageimage for '{clean_query}': {img_url}")
                            return {
                                "image_url": img_url,
                                "thumbnail": img_url,
                                "title": f"Illustration of {title}",
                                "query": clean_query,
                                "source": "Wikipedia Commons"
                            }
                except Exception as e:
                    logger.error(f"[ImageSearchService] Error parsing Wikipedia response: {e}")

            # Step 2: Fallback to Wikimedia Commons search targeting drawings/diagrams
            commons_url = "https://commons.wikimedia.org/w/api.php"
            commons_params = {
                "action": "query",
                "format": "json",
                "generator": "search",
                "gsrsearch": f"filetype:bitmap|drawing {clean_query}",
                "gsrnamespace": 6,
                "gsrlimit": 5,
                "prop": "imageinfo",
                "iiprop": "url|size",
                "iilimit": 1
            }

            logger.info(f"[ImageSearchService] Searching Wikimedia Commons drawings for: '{clean_query}'")
            commons_res = await cls._fetch_with_retry(client, commons_url, commons_params, headers)

            if commons_res:
                try:
                    data = commons_res.json()
                    pages = data.get("query", {}).get("pages", {})
                    for page_id, page_info in pages.items():
                        info_list = page_info.get("imageinfo", [])
                        if info_list:
                            img_url = info_list[0].get("url")
                            title = page_info.get("title", "").replace("File:", "")
                            if img_url and cls._is_relevant(clean_query, title):
                                logger.info(f"[ImageSearchService] Found Wikimedia Commons drawing for '{clean_query}': {img_url}")
                                return {
                                    "image_url": img_url,
                                    "thumbnail": img_url,
                                    "title": title or f"Diagram of {clean_query}",
                                    "query": clean_query,
                                    "source": "Wikimedia Commons"
                                }
                except Exception as e:
                    logger.error(f"[ImageSearchService] Error parsing Wikimedia Commons response: {e}")

        # No generic placeholder fallback to ensure user learns correct content
        logger.warning(f"[ImageSearchService] All searches failed for query: '{clean_query}'. Returning no image.")
        return {
            "image_url": None,
            "thumbnail": None,
            "title": f"No illustration found for {clean_query}",
            "query": clean_query,
            "source": "Wikipedia"
        }

image_search_service = ImageSearchService()
