import asyncio
from app.shared.services.image_search_service import image_search_service

async def main():
    res = await image_search_service.search_image("skeleton anatomy diagram")
    print(res)

asyncio.run(main())
