import logging
import requests
import pycountry
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy import func
from app.models.project import CurriculumOption

logger = logging.getLogger(__name__)

async def seed_curriculum_options(db: AsyncSession):
    """
    Seeds the curriculum_options table by fetching global country data from the RestCountries API.
    Falls back to pycountry database if the API is offline.
    """
    # Check if we already have records
    result = await db.execute(select(func.count(CurriculumOption.code)))
    count = result.scalar() or 0
    if count > 0:
        return

    logger.info("Seeding curriculum options...")
    countries = []

    api_success = False
    try:
        # Use a real user agent to prevent Cloudflare/WAF block
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36"
        }
        response = requests.get("https://restcountries.com/v3.1/all", headers=headers, timeout=5.0)
        if response.status_code == 200:
            api_data = response.json()
            if isinstance(api_data, list):
                api_countries = []
                for item in api_data:
                    if isinstance(item, dict):
                        name_dict = item.get("name", {})
                        common_name = name_dict.get("common", "")
                        code = item.get("cca2", "").lower()
                        if common_name and code:
                            api_countries.append((code, common_name))
                
                # Sort alphabetically by common name
                api_countries.sort(key=lambda x: x[1])

                for code, name in api_countries:
                    countries.append({
                        "code": code,
                        "name": name,
                        "label": name,
                        "is_priority": False
                    })
                api_success = True
            else:
                logger.warning("REST Countries API did not return a list. Response: %s", api_data)
    except Exception as e:
        logger.warning(f"Failed to fetch countries from REST Countries API: {e}. Falling back to pycountry.")

    if not api_success:
        try:
            sorted_countries = sorted(list(pycountry.countries), key=lambda c: c.name)
            for c in sorted_countries:
                code = getattr(c, "alpha_2", "").lower()
                name = getattr(c, "name", "")
                if code and name:
                    countries.append({
                        "code": code,
                        "name": name,
                        "label": name,
                        "is_priority": False
                    })
        except Exception as e:
            logger.error(f"Failed to load fallback pycountry data: {e}")

    # Bulk insert
    for c in countries:
        db_option = CurriculumOption(
            code=c["code"],
            name=c["name"],
            label=c["label"],
            is_priority=c["is_priority"]
        )
        db.add(db_option)
    
    try:
        await db.commit()
        logger.info(f"Successfully seeded {len(countries)} curriculum options.")
    except Exception as e:
        await db.rollback()
        logger.error(f"Failed to commit curriculum options: {e}")

async def get_db_curriculum_options(db: AsyncSession):
    """
    Retrieves all curriculum options from the database.
    Options are returned sorted by label.
    """
    # Try fetching from DB
    result = await db.execute(select(CurriculumOption))
    options = result.scalars().all()
    
    if not options:
        # If DB is empty, run seeder first
        await seed_curriculum_options(db)
        result = await db.execute(select(CurriculumOption))
        options = result.scalars().all()
    
    # Sort alphabetically by label
    options_list = list(options)
    options_list.sort(key=lambda o: o.label.lower())
    
    return options_list
