import pytest

from app.config import Settings, validate_production_secrets


def _valid_prod_settings(**overrides) -> Settings:
    base = {
        "app_env": "production",
        "jwt_secret": "a" * 32 + "_random_prod_secret",
        "admin_password": "StrongAdminPassword!123",
        "mysql_password": "StrongDbPassword!123",
        "mysql_root_password": "StrongRootPassword!123",
        "gemini_api_key": "AIzaSyTestProdKeyValue12345",
    }
    base.update(overrides)
    return Settings(**base)


def test_validate_production_secrets_passes_with_strong_values():
    validate_production_secrets(_valid_prod_settings())


@pytest.mark.parametrize(
    "field,bad_value,expected_name",
    [
        ("jwt_secret", "change_me_random_secret_key", "JWT_SECRET"),
        ("jwt_secret", "short_secret", "JWT_SECRET"),
        ("admin_password", "change_me_admin_password", "ADMIN_PASSWORD"),
        ("admin_password", "short123", "ADMIN_PASSWORD"),
        ("mysql_password", "change_me_db_password", "MYSQL_PASSWORD"),
        ("mysql_root_password", "short", "MYSQL_ROOT_PASSWORD"),
        ("gemini_api_key", "your_gemini_api_key_here", "GEMINI_API_KEY"),
        ("gemini_api_key", "", "GEMINI_API_KEY"),
    ],
)
def test_validate_production_secrets_rejects_weak_or_placeholder(field, bad_value, expected_name):
    cfg = _valid_prod_settings(**{field: bad_value})
    with pytest.raises(RuntimeError) as exc_info:
        validate_production_secrets(cfg)
    assert expected_name in str(exc_info.value)


def test_validate_production_secrets_skipped_in_development():
    dev_cfg = Settings(
        app_env="development",
        jwt_secret="dev-secret",
        admin_password="dev",
        mysql_password="dev",
        mysql_root_password="",
        gemini_api_key="",
    )
    validate_production_secrets(dev_cfg)
