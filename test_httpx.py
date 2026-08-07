import asyncio
import httpx

async def main():
    headers = {"X-Requested-With": "XMLHttpRequest"}
    async with httpx.AsyncClient() as client:
        # 1. Login to get a token
        login_res = await client.post("http://localhost:8000/api/v1/auth/login", data={"username": "test@example.com", "password": "password123"}, headers=headers)
        if login_res.status_code != 200:
            print("Login failed", login_res.status_code, login_res.text)
            # Try to register
            reg_res = await client.post("http://localhost:8000/api/v1/auth/register", json={"email": "test@example.com", "password": "password123", "full_name": "Test User"}, headers=headers)
            print("Register:", reg_res.status_code)
            login_res = await client.post("http://localhost:8000/api/v1/auth/login", data={"username": "test@example.com", "password": "password123"}, headers=headers)
            
        token = login_res.json()["access_token"]
        headers["Authorization"] = f"Bearer {token}"
        
        # 2. Get projects
        proj_res = await client.get("http://localhost:8000/api/v1/projects", headers=headers)
        projects = proj_res.json()
        if not projects:
            # Create a project
            create_res = await client.post("http://localhost:8000/api/v1/projects/", json={"name": "Test Proj", "prior_knowledge": "none", "language": "english"}, headers=headers)
            projects = [create_res.json()]
            
        project_id = projects[0]["id"]
        print("Project ID:", project_id)
        
        # 3. Get reports
        rep_res = await client.get(f"http://localhost:8000/api/v1/projects/{project_id}/reports", headers=headers)
        print("Reports Status:", rep_res.status_code)
        if rep_res.status_code == 500:
            print("Server returned 500. Check uvicorn output.")
        else:
            print(rep_res.text)

if __name__ == "__main__":
    asyncio.run(main())
