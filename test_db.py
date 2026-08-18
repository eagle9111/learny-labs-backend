import asyncio
from sqlalchemy.future import select
from sqlalchemy.orm import selectinload
from app.db.connection import SessionLocal
from app.models.project import Project
from app.schemas.project import ProjectResponse

async def main():
    async with SessionLocal() as db:
        result = await db.execute(
            select(Project).options(selectinload(Project.sessions)).limit(1)
        )
        project = result.scalars().first()
        if not project:
            print("No projects found.")
            return
        print(f"Loaded project: {project.id}")
        try:
            resp = ProjectResponse.model_validate(project)
            print("Validation successful!")
        except Exception as e:
            print(f"Validation failed: {e}")

asyncio.run(main())
