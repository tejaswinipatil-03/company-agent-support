from pydantic_settings import BaseSettings
from sqlalchemy.engine import URL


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

    jwt_secret: str
    jwt_expire_minutes: int = 60
    cors_origins: str = "http://localhost:8080"
    root_path: str = "/api"

    embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2"
    similarity_threshold: float = 0.30
    search_mode: str = "vector"
    reranker_model: str = "cross-encoder/ms-marco-MiniLM-L-6-v2"
    rerank_score_threshold: float = 0.0
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"
    gemini_timeout_seconds: int = 15
    max_upload_size_mb: int = 10
    upload_dir: str = "/app/uploads"

    default_leave_balance: int = 20
    pending_action_expire_minutes: int = 15
    app_timezone: str = "Asia/Kolkata"

    login_rate_limit_per_minute: int = 10
    login_fail_limit_per_email: int = 5
    login_fail_window_seconds: int = 300
    chat_rate_limit_per_minute: int = 20

    @property
    def mysql_url(self) -> URL:
        return URL.create(
            drivername="mysql+pymysql",
            username=self.mysql_user,
            password=self.mysql_password,
            host=self.mysql_host,
            port=self.mysql_port,
            database=self.mysql_database,
        )


settings = Settings()
