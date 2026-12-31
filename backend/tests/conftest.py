import pytest

from app import rate_limit


@pytest.fixture(autouse=True)
def reset_rate_limiters():
    """Reset in-memory rate limiters before each test."""
    rate_limit.login_ip_limiter.reset()
    rate_limit.login_email_fail_limiter.reset()
    rate_limit.chat_user_limiter.reset()
    yield
