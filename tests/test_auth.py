import os
import uuid

from httpx import AsyncClient


async def test_login_seeded_user(client: AsyncClient) -> None:
    password = os.getenv("SEED_DEFAULT_PASSWORD", "Algoworks@123")
    response = await client.post(
        "/api/auth/login",
        json={"email": "harshit.arora@algoworks.com", "password": password},
    )
    assert response.status_code == 200
    data = response.json()
    assert "access_token" in data
    assert "refresh_token" in data
    assert data["token_type"] == "bearer"
    assert data["user"]["email"] == "harshit.arora@algoworks.com"
    assert data["user"]["name"] == "Harshit Arora"
    assert "X-Process-Time" in response.headers


async def test_login_invalid_password(client: AsyncClient) -> None:
    response = await client.post(
        "/api/auth/login",
        json={"email": "harshit.arora@algoworks.com", "password": "WrongPassword123!"},
    )
    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid email or password"


async def test_signup_new_user_and_get_me(client: AsyncClient) -> None:
    unique_suffix = str(uuid.uuid4())[:8]
    email = f"test.user.{unique_suffix}@algoworks.com"
    payload = {
        "name": "Test Recruiter",
        "email": email,
        "password": "SecurePassword123!",
        "role": "hr_recruiter",
    }

    signup_res = await client.post("/api/auth/signup", json=payload)
    assert signup_res.status_code == 201
    signup_data = signup_res.json()
    assert "access_token" in signup_data
    assert "refresh_token" in signup_data
    token = signup_data["access_token"]
    assert signup_data["user"]["email"] == email

    # Test GET /api/auth/me with Bearer token
    me_res = await client.get(
        "/api/auth/me",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert me_res.status_code == 200
    me_data = me_res.json()
    assert me_data["email"] == email
    assert me_data["name"] == "Test Recruiter"
    assert me_data["role"] == "hr_recruiter"
    assert "X-Process-Time" in me_res.headers


async def test_signup_without_role_defaults_to_hr(client: AsyncClient) -> None:
    unique_suffix = str(uuid.uuid4())[:8]
    email = f"no.role.{unique_suffix}@algoworks.com"
    # Notice: role key is intentionally omitted from payload
    payload = {
        "name": "Default HR Recruiter",
        "email": email,
        "password": "SecurePassword123!",
    }

    signup_res = await client.post("/api/auth/signup", json=payload)
    assert signup_res.status_code == 201
    user = signup_res.json()["user"]
    assert user["role"] == "HR"

    # Verify /me returns role as HR
    token = signup_res.json()["access_token"]
    me_res = await client.get(
        "/api/auth/me",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert me_res.status_code == 200
    assert me_res.json()["role"] == "HR"


async def test_signup_with_null_or_empty_role_defaults_to_hr(client: AsyncClient) -> None:
    # Test with role: None
    suffix1 = str(uuid.uuid4())[:8]
    res1 = await client.post(
        "/api/auth/signup",
        json={
            "name": "Null Role User",
            "email": f"null.role.{suffix1}@algoworks.com",
            "password": "SecurePassword123!",
            "role": None,
        },
    )
    assert res1.status_code == 201
    assert res1.json()["user"]["role"] == "HR"

    # Test with role: empty whitespace string
    suffix2 = str(uuid.uuid4())[:8]
    res2 = await client.post(
        "/api/auth/signup",
        json={
            "name": "Empty Role User",
            "email": f"empty.role.{suffix2}@algoworks.com",
            "password": "SecurePassword123!",
            "role": "   ",
        },
    )
    assert res2.status_code == 201
    assert res2.json()["user"]["role"] == "HR"


async def test_signup_with_explicit_custom_role(client: AsyncClient) -> None:
    suffix = str(uuid.uuid4())[:8]
    res = await client.post(
        "/api/auth/signup",
        json={
            "name": "Admin User",
            "email": f"admin.{suffix}@algoworks.com",
            "password": "SecurePassword123!",
            "role": "admin",
        },
    )
    assert res.status_code == 201
    assert res.json()["user"]["role"] == "admin"


async def test_signup_duplicate_email(client: AsyncClient) -> None:
    payload = {
        "name": "Harshit Duplicate",
        "email": "harshit.arora@algoworks.com",
        "password": "AnotherPassword123!",
    }
    response = await client.post("/api/auth/signup", json=payload)
    assert response.status_code == 400
    assert "already exists" in response.json()["detail"]


async def test_get_me_unauthorized(client: AsyncClient) -> None:
    response = await client.get("/api/auth/me")
    assert response.status_code == 401


async def test_get_seeded_users_list(client: AsyncClient) -> None:
    password = os.getenv("SEED_DEFAULT_PASSWORD", "Algoworks@123")
    login_res = await client.post(
        "/api/auth/login",
        json={"email": "harshit.arora@algoworks.com", "password": password},
    )
    token = login_res.json()["access_token"]

    users_res = await client.get(
        "/api/auth/users",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert users_res.status_code == 200
    users = users_res.json()
    assert len(users) >= 6
    emails = {u["email"] for u in users}
    assert "harshit.arora@algoworks.com" in emails
    assert "vanshika.batra@algoworks.com" in emails
    assert "vaibhav.shukla@algoworks.com" in emails


async def test_refresh_token_flow(client: AsyncClient) -> None:
    password = os.getenv("SEED_DEFAULT_PASSWORD", "Algoworks@123")
    login_res = await client.post(
        "/api/auth/login",
        json={"email": "harshit.arora@algoworks.com", "password": password},
    )
    assert login_res.status_code == 200
    tokens = login_res.json()
    refresh_token = tokens["refresh_token"]

    # Exchange refresh token for fresh tokens
    refresh_res = await client.post(
        "/api/auth/refresh",
        json={"refresh_token": refresh_token},
    )
    assert refresh_res.status_code == 200
    new_tokens = refresh_res.json()
    assert "access_token" in new_tokens
    assert "refresh_token" in new_tokens
    assert new_tokens["token_type"] == "bearer"

    # Use the new access token to query /api/auth/me
    me_res = await client.get(
        "/api/auth/me",
        headers={"Authorization": f"Bearer {new_tokens['access_token']}"},
    )
    assert me_res.status_code == 200
    assert me_res.json()["email"] == "harshit.arora@algoworks.com"


async def test_refresh_token_invalid(client: AsyncClient) -> None:
    refresh_res = await client.post(
        "/api/auth/refresh",
        json={"refresh_token": "invalid.jwt.token"},
    )
    assert refresh_res.status_code == 401
    assert "Invalid or expired" in refresh_res.json()["detail"]


async def test_cannot_use_refresh_token_as_access_token(client: AsyncClient) -> None:
    password = os.getenv("SEED_DEFAULT_PASSWORD", "Algoworks@123")
    login_res = await client.post(
        "/api/auth/login",
        json={"email": "harshit.arora@algoworks.com", "password": password},
    )
    refresh_token = login_res.json()["refresh_token"]

    # Attempting to use a refresh token as an access token on /me must fail
    me_res = await client.get(
        "/api/auth/me",
        headers={"Authorization": f"Bearer {refresh_token}"},
    )
    assert me_res.status_code == 401
