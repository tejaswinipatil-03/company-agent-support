"""Consistent backup script for MySQL, ChromaDB, and uploaded files.

Stops writes (stops backend and chromadb briefly) so all three stores stay
consistent. Saves backups outside the Git repository by default. Never prints
secrets from .env files.
"""

import argparse
from datetime import datetime, timezone
from pathlib import Path
import subprocess
import sys


def load_env(env_path: Path) -> dict[str, str]:
    env: dict[str, str] = {}
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip()
    return env


def run(cmd: list[str], **kwargs) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, check=True, **kwargs)


def compose_base(project: str, compose_file: str, env_file: str) -> list[str]:
    return ["docker", "compose", "-p", project, "-f", compose_file, "--env-file", env_file]


def main() -> None:
    parser = argparse.ArgumentParser(description="Backup MySQL, ChromaDB, and uploaded files.")
    parser.add_argument("--project", default="support-prod")
    parser.add_argument("--compose-file", default="docker-compose.prod.yml")
    parser.add_argument("--env-file", default=".env.prod")
    parser.add_argument(
        "--backup-dir",
        default=str(Path.home() / "company-support-backups"),
        help="Directory outside Git/Docker builds to store backups",
    )
    args = parser.parse_args()

    env_path = Path(args.env_file)
    if not env_path.exists():
        print(f"Error: env file not found: {env_path}", file=sys.stderr)
        sys.exit(1)

    env = load_env(env_path)
    root_pw = env.get("MYSQL_ROOT_PASSWORD", "")
    db_name = env.get("MYSQL_DATABASE", "company_support")
    if not root_pw:
        print("Error: MYSQL_ROOT_PASSWORD is missing in env file", file=sys.stderr)
        sys.exit(1)

    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    dest = Path(args.backup_dir).resolve() / f"{args.project}_{ts}"
    dest.mkdir(parents=True, exist_ok=True)

    base = compose_base(args.project, args.compose_file, args.env_file)
    print(f"Starting consistent backup of '{args.project}' into {dest} ...")

    try:
        # 1. Stop backend so no writes happen to MySQL, ChromaDB, or uploads
        print("Stopping backend to pause writes...")
        run([*base, "stop", "backend"])

        # 2. Dump MySQL
        print("Backing up MySQL database...")
        mysql_out = dest / "mysql.sql"
        with mysql_out.open("wb") as f:
            run(
                [
                    *base,
                    "exec",
                    "-T",
                    "-e",
                    f"MYSQL_PWD={root_pw}",
                    "mysql",
                    "mysqldump",
                    "-u",
                    "root",
                    "--single-transaction",
                    "--routines",
                    "--triggers",
                    db_name,
                ],
                stdout=f,
            )

        # 3. Stop chromadb briefly and archive its volume
        print("Stopping chromadb and archiving ChromaDB volume...")
        run([*base, "stop", "chromadb"])
        chroma_out = dest / "chromadb.tar.gz"
        with chroma_out.open("wb") as f:
            run(
                [
                    *base,
                    "run",
                    "--rm",
                    "--no-deps",
                    "-T",
                    "--entrypoint",
                    "tar",
                    "chromadb",
                    "-czf",
                    "-",
                    "-C",
                    "/chroma/chroma",
                    ".",
                ],
                stdout=f,
            )

        # 4. Archive uploaded files volume
        print("Archiving uploaded files volume...")
        uploads_out = dest / "uploads.tar.gz"
        with uploads_out.open("wb") as f:
            run(
                [
                    *base,
                    "run",
                    "--rm",
                    "--no-deps",
                    "-T",
                    "--entrypoint",
                    "tar",
                    "backend",
                    "-czf",
                    "-",
                    "-C",
                    "/app/uploads",
                    ".",
                ],
                stdout=f,
            )
    finally:
        print("Restarting chromadb and backend...")
        run([*base, "start", "chromadb"])
        run([*base, "start", "backend"])

    print(f"Backup completed successfully: {dest}")


if __name__ == "__main__":
    main()
