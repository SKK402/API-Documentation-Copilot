from app.core.security import (
    get_password_hash,
    verify_password,
    create_access_token,
    create_refresh_token,
    decode_token,
)


def test_password_hashing():
    raw_password = "SecurePassword123!"
    hashed = get_password_hash(raw_password)
    assert hashed != raw_password
    assert verify_password(raw_password, hashed) is True
    assert verify_password("WrongPassword", hashed) is False


def test_jwt_tokens():
    payload = {"sub": "user-uuid-1234", "email": "test@example.com"}
    access_token = create_access_token(payload)
    assert isinstance(access_token, str)

    decoded = decode_token(access_token)
    assert decoded["sub"] == "user-uuid-1234"
    assert decoded["email"] == "test@example.com"
    assert decoded["type"] == "access"

    refresh_token = create_refresh_token(payload)
    decoded_refresh = decode_token(refresh_token)
    assert decoded_refresh["sub"] == "user-uuid-1234"
    assert decoded_refresh["type"] == "refresh"
