import asyncio
import os

import bcrypt
from sqlalchemy import select

from app.db import AsyncSessionLocal
from app.models import User

SEED_USERS = [
    ("Vanshika Batra", "vanshika.batra@algoworks.com", "hr_recruiter"),
    ("Harshit Arora", "harshit.arora@algoworks.com", "hr_recruiter"),
    ("Ashish Dwivedi", "ashish.dwivedi@algoworks.com", "hr_recruiter"),
    ("Kali Agarwal", "kali.agarwal@algoworks.com", "hr_recruiter"),
    ("Devesh Kumar", "devesh.kumar@algoworks.com", "hr_recruiter"),
    ("Vaibhav Shukla", "vaibhav.shukla@algoworks.com", "hr_recruiter"),
]


def hash_password(plain_password: str) -> str:
    return bcrypt.hashpw(plain_password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


async def seed_users() -> None:
    default_password = os.getenv("SEED_DEFAULT_PASSWORD")
    if not default_password:
        raise RuntimeError("SEED_DEFAULT_PASSWORD is not set in .env")

    async with AsyncSessionLocal() as session:
        existing_emails = set(await session.scalars(select(User.email)))
        created = 0
        for name, email, role in SEED_USERS:
            if email in existing_emails:
                continue
            session.add(
                User(
                    name=name,
                    email=email,
                    password_hash=hash_password(default_password),
                    role=role,
                )
            )
            created += 1
        await session.commit()
        print(f"Seed complete: {created} user(s) added, {len(existing_emails)} already existed.")


if __name__ == "__main__":
    asyncio.run(seed_users())
