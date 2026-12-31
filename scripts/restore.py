"""Restore script for MySQL, ChromaDB, and uploaded files.

Asks for explicit confirmation before overwriting target project data.
Never prints secrets from .env files.
"""

import argparse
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
    parser = argparse.ArgumentParser(description="Restore MySQL, ChromaDB, and uploaded files.")
    parser.add_argument("--backup-path", required=True, help="Path to backup folder")
    parser.add_argument("--project", required=True, help="Target Docker Compose project name")
    parser.add_argument("--compose-file", default="docker-compose.prod.yml")
    parser.add_argument("--env-file", default=".env.prod")
    parser.add_argument("--yes", action="store_true", help="Skip interactive confirmation")
    args = parser.parse_args()

    backup_dir = Path(args.backup_path).resolve()
    mysql_file = backup_dir / "mysql.sql"
    chroma_file = backup_dir / "chromadb.tar.gz"
    uploads_file = backup_dir / "uploads.tar.gz"
    for f in (mysql_file, chroma_file, uploads_file):
        if not f.exists():
            print(f"Error: missing backup file: {f}", file=sys.stderr)
            sys.exit(1)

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

    if not args.yes:
        reply = input(
            f"WARNING: This will overwrite MySQL, ChromaDB, and uploads in project '{args.project}'. "
            "Type 'RESTORE' to continue: "
        )
        if reply.strip() != "RESTORE":
            print("Restore cancelled.")
            sys.exit(0)

    base = compose_base(args.project, args.compose_file, args.env_file)
    print(f"Restoring '{args.project}' from {backup_dir} ...")

    try:
        print("Stopping backend and chromadb...")
        run([*base, "stop", "backend", "chromadb"])

        # 1. Restore MySQL
        print("Restoring MySQL database...")
        with mysql_file.open("rb") as f:
            run(
                [
                    *base,
                    "exec",
                    "-T",
                    "-e",
                    f"MYSQL_PWD={root_pw}",
                    "mysql",
                    "mysql",
                    "-u",
                    "root",
                    db_name,
                ],
                stdin=f,
            )

        # 2. Restore ChromaDB volume
        print("Restoring ChromaDB volume...")
        with chroma_file.open("rb") as f:
            run(
                [
                    *base,
                    "run",
                    "--rm",
                    "--no-deps",
                    "-T",
                    "--entrypoint",
                    "sh",
                    "chromadb",
                    "-c",
                    "rm -rf /chroma/chroma/* && tar -xzf - -C /chroma/chroma",
                ],
                stdin=f,
            )

        # 3. Restore uploaded files volume
        print("Restoring uploaded files volume...")
        with uploads_file.open("rb") as f:
            run(
                [
                    *base,
                    "run",
                    "--rm",
                    "--no-deps",
                    "-T",
                    "--entrypoint",
                    "sh",
                    "backend",
                    "-c",
                    "rm -rf /app/uploads/* && tar -xzf - -C /app/uploads",
                ],
                stdin=f,
            )
    finally:
        print("Starting chromadb and backend...")
        run([*base, "start", "chromadb"])
        run([*base, "start", "backend"])

    print(f"Restore completed for '{args.project}'.")


if __name__ == "__main__":
    main()
