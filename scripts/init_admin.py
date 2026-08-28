import asyncio
import sys
import os
import secrets
import string
import argparse

from pathlib import Path
from dotenv import load_dotenv

backend_dir = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(backend_dir))
load_dotenv(backend_dir / ".env")

from sqlalchemy.future import select
from app.db.connection import SessionLocal
from app.models.user import User
from app.models.user_connector import UserConnector
from app.common.enums import Provider, OrgUserRole
from app.shared.services.auth_service import get_password_hash


def generate_secure_password(length: int = 16) -> str:
    """Generates a high-entropy secure password."""
    alphabet = string.ascii_letters + string.digits + "!@#$%^&*"
    # Ensure at least one lowercase, one uppercase, one digit, one special
    password = [
        secrets.choice(string.ascii_lowercase),
        secrets.choice(string.ascii_uppercase),
        secrets.choice(string.digits),
        secrets.choice("!@#$%^&*"),
    ]
    password += [secrets.choice(alphabet) for _ in range(length - 4)]
    secrets.SystemRandom().shuffle(password)
    return "".join(password)


async def init_admin(email: str, password: str | None, full_name: str, reset: bool = False):
    normalized_email = email.strip().lower()
    auto_generated = False
    
    if not password:
        password = generate_secure_password(16)
        auto_generated = True

    async with SessionLocal() as db:
        # Check if user exists
        result = await db.execute(select(User).filter(User.email == normalized_email))
        user = result.scalars().first()

        if user:
            if not reset:
                print("=" * 60)
                print(f"[!] Admin user already exists: {normalized_email}")
                print("    Role:", user.role)
                print("    Use --reset or pass a new password to reset admin credentials.")
                print("=" * 60)
                return

            # Reset password and ensure role is super_admin
            user.role = OrgUserRole.SUPER_ADMIN
            user.is_active = True
            user.full_name = full_name
            db.add(user)

            # Update connector
            conn_result = await db.execute(
                select(UserConnector).filter(
                    UserConnector.user_id == user.id,
                    UserConnector.provider == Provider.JWT
                )
            )
            connector = conn_result.scalars().first()
            if connector:
                connector.password_hash = get_password_hash(password)
                db.add(connector)
            else:
                new_conn = UserConnector(
                    user_id=user.id,
                    provider=Provider.JWT,
                    provider_id=normalized_email,
                    password_hash=get_password_hash(password)
                )
                db.add(new_conn)

            await db.commit()
            print("=" * 60)
            print(" [✓] Admin Credentials Successfully RESET")
        else:
            # Create new superadmin user
            user = User(
                email=normalized_email,
                full_name=full_name,
                role=OrgUserRole.SUPER_ADMIN,
                is_active=True
            )
            db.add(user)
            await db.commit()
            await db.refresh(user)

            # Create connector
            connector = UserConnector(
                user_id=user.id,
                provider=Provider.JWT,
                provider_id=normalized_email,
                password_hash=get_password_hash(password)
            )
            db.add(connector)
            await db.commit()
            print("=" * 60)
            print(" [✓] Super Administrator Account Created Successfully")

        print("=" * 60)
        print(f" Portal URL  : http://localhost:3000/admin/login")
        print(f" Subdomain   : http://admin.localhost:3000")
        print(f" Email       : {normalized_email}")
        print(f" Password    : {password}")
        print(f" Role        : {OrgUserRole.SUPER_ADMIN.value}")
        if auto_generated:
            print(" Note        : This password was auto-generated. Keep it safe!")
        print("=" * 60)


def main():
    parser = argparse.ArgumentParser(description="Initialize Learny Labs Super Administrator Credentials")
    parser.add_argument("--email", default=os.getenv("ADMIN_EMAIL", "admin@learny-labs.com"), help="Admin email address")
    parser.add_argument("--password", default=os.getenv("ADMIN_PASSWORD", None), help="Admin password (optional; auto-generated if omitted)")
    parser.add_argument("--name", default="Super Administrator", help="Admin display name")
    parser.add_argument("--reset", action="store_true", help="Reset existing admin credentials")

    args = parser.parse_args()
    asyncio.run(init_admin(args.email, args.password, args.name, args.reset))


if __name__ == "__main__":
    main()
