from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    mysql_host: str = "mysql"
    mysql_port: int = 3306
    mysql_database: str = "company_support"
    mysql_user: str = "support_user"
    mysql_password: str = ""

    chroma_host: str = "chromadb"
    chroma_port: int = 8000

    admin_email: str = "admin@example.com"
    admin_password: str = "change_me_admin_password"
    admin_name: str = "System Admin"

    jwt_secret: str = "change_me_random_secret_key"
    jwt_expire_minutes: int = 60
    cors_origins: str = "http://localhost:8080"
    root_path: str = "/api"

    @property
    def mysql_url(self) -> str:
        return (
            f"mysql+pymysql://{self.mysql_user}:{self.mysql_password}"
            f"@{self.mysql_host}:{self.mysql_port}/{self.mysql_database}"
        )


settings = Settings()
