import asyncio
from fastapi.testclient import TestClient
from app.main import app
from app.models.user import User
from app.models.project import Project
from app.security.dependencies import get_current_user
from app.db.connection import SessionLocal
from sqlalchemy import select

async def main():
    async with SessionLocal() as db:
        res = await db.execute(select(Project).limit(1))
        project = res.scalars().first()
        
    if not project:
        print("No project in DB")
        return

    # Mock user
    mock_user = User(id=project.user_id, email="test@example.com")
    app.dependency_overrides[get_current_user] = lambda: mock_user

    client = TestClient(app)

    try:
        response = client.get(f"/api/v1/projects/{project.id}/reports")
        print("STATUS:", response.status_code)
        if response.status_code != 200:
            print("BODY:", response.json())
        else:
            print("SUCCESS!")
    except Exception as e:
        import traceback
        traceback.print_exc()

if __name__ == "__main__":
    asyncio.run(main())
