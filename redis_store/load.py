"""Initialize Redis sessions from the shared dataset's sessions.jsonl file.

Run from the project root with ``python -m redis_store.load``.
"""

import argparse
import json
import sys
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_INPUT = PROJECT_ROOT / "data" / "redis" / "sessions.jsonl"
USER_ID_CHUNK_SIZE = 500
DELETE_CHUNK_SIZE = 500

def _load_redis_interfaces():
    """Return the project's Redis interfaces through the normal package import."""
    from . import interfaces

    return interfaces


def read_sessions(input_path: Path, valid_devices: set[str] | None = None) -> list[dict]:
    """Read and validate the JSONL session seed file before writing to Redis."""
    sessions = []
    seen_pairs = set()

    with input_path.open("r", encoding="utf-8") as source:
        for line_number, line in enumerate(source, start=1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError as error:
                raise ValueError(
                    f"Invalid JSON on line {line_number} of {input_path}: {error}"
                ) from error

            if not isinstance(row, dict) or set(row) != {"user_id", "device"}:
                raise ValueError(
                    f"Line {line_number} must contain only user_id and device."
                )

            raw_user_id = row["user_id"]
            if (
                not isinstance(raw_user_id, str)
                or not raw_user_id.isdecimal()
                or str(int(raw_user_id)) != raw_user_id
            ):
                raise ValueError(
                    f"Line {line_number} user_id must be a canonical decimal string."
                )
            user_id = int(raw_user_id)
            if not 1 <= user_id <= 2**63 - 1:
                raise ValueError(f"Line {line_number} user_id is outside the shared ID range.")

            device = row["device"]
            if not isinstance(device, str):
                raise ValueError(f"Line {line_number} device must be a string.")

            pair = (user_id, device)
            if pair in seen_pairs:
                raise ValueError(
                    f"Duplicate session seed for user_id={user_id}, device={device}."
                )
            seen_pairs.add(pair)
            sessions.append({"user_id": user_id, "device": device})

    if not sessions:
        raise ValueError(f"No session rows found in {input_path}.")

    if valid_devices is None:
        valid_devices = _load_redis_interfaces().VALID_DEVICES
    invalid_devices = sorted(
        {row["device"] for row in sessions} - valid_devices
    )
    if invalid_devices:
        raise ValueError(f"Invalid device values in session file: {invalid_devices}")

    return sessions


def validate_mysql_users(sessions: list[dict]) -> None:
    """Require every session user to exist and Sarah to have two devices."""
    from mysql.db import get_connection

    user_ids = sorted({row["user_id"] for row in sessions})
    existing_ids = set()
    with get_connection() as connection:
        with connection.cursor() as cursor:
            for start in range(0, len(user_ids), USER_ID_CHUNK_SIZE):
                chunk = user_ids[start : start + USER_ID_CHUNK_SIZE]
                placeholders = ", ".join(["%s"] * len(chunk))
                cursor.execute(
                    f"SELECT user_id FROM users WHERE user_id IN ({placeholders});",
                    tuple(chunk),
                )
                existing_ids.update(int(row["user_id"]) for row in cursor.fetchall())

            cursor.execute("SELECT user_id FROM users WHERE name = 'Sarah';")
            sarah_rows = list(cursor.fetchall())

    missing_ids = sorted(set(user_ids) - existing_ids)
    if missing_ids:
        raise ValueError(f"Session users missing from MySQL: {missing_ids[:20]}")
    if len(sarah_rows) != 1:
        raise ValueError("MySQL must contain exactly one user named Sarah.")

    sarah_user_id = int(sarah_rows[0]["user_id"])
    sarah_devices = {
        row["device"] for row in sessions if row["user_id"] == sarah_user_id
    }
    if len(sarah_devices) < 2:
        raise ValueError("Sarah must have session seeds for at least two devices.")


def _delete_keys(client, keys) -> int:
    deleted = 0
    batch = []
    for key in keys:
        batch.append(key)
        if len(batch) >= DELETE_CHUNK_SIZE:
            deleted += client.delete(*batch)
            batch.clear()
    if batch:
        deleted += client.delete(*batch)
    return deleted


def load_sessions(
    input_path: Path = DEFAULT_INPUT,
    replace_sessions: bool = False,
) -> list[dict]:
    """Create sessions, clear recent-view caches, and optionally replace old sessions.

    Existing session keys are preserved by default. With ``replace_sessions``
    enabled, old session keys are deleted only after all new sessions have been
    created successfully.
    """
    input_path = Path(input_path)
    interfaces = _load_redis_interfaces()
    sessions = read_sessions(input_path, interfaces.VALID_DEVICES)
    validate_mysql_users(sessions)

    client = interfaces.client
    client.ping()

    created = []
    try:
        for row in sessions:
            session_id = interfaces.create_session(row["user_id"], row["device"])
            created.append(
                {
                    "user_id": str(row["user_id"]),
                    "device": row["device"],
                    "session_id": session_id,
                }
            )

        cleared_views = interfaces.clear_recent_views_cache()

        if replace_sessions:
            created_keys = {f"session:{row['session_id']}" for row in created}
            old_keys = [
                key for key in client.scan_iter(match="session:*")
                if key not in created_keys
            ]
            _delete_keys(client, old_keys)
    except Exception:
        _delete_keys(
            client,
            (f"session:{row['session_id']}" for row in created),
        )
        raise

    print(
        json.dumps(
            {
                "created_sessions": len(created),
                "cleared_recent_views": cleared_views,
            }
        )
    )
    for row in created:
        print(json.dumps(row, separators=(",", ":")))
    return created


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--input",
        type=Path,
        default=DEFAULT_INPUT,
        help=f"Session seed JSONL (default: {DEFAULT_INPUT})",
    )
    parser.add_argument(
        "--replace-sessions",
        action="store_true",
        help="Delete older session keys after the new session set is created.",
    )
    args = parser.parse_args()

    try:
        load_sessions(args.input, replace_sessions=args.replace_sessions)
    except Exception as error:
        print(f"Redis session initialization failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
