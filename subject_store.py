import re
import sqlite3
import unicodedata
from collections import defaultdict
from contextlib import closing
from hashlib import sha256
from pathlib import Path


MISTAKE_DETAILS = ("source", "given_data", "solution")
MISTAKE_COLUMNS = """id, subject, source, given_data, question, solution, reason,
                     knowledge_points, review_day, done"""


def connect(path: Path, *, create: bool = False, read_only: bool = False):
    mode = "ro" if read_only else "rwc" if create else "rw"
    connection = sqlite3.connect(f"{path.resolve().as_uri()}?mode={mode}", uri=True)
    connection.row_factory = sqlite3.Row
    return connection


def create_subject_database(path: Path):
    with closing(connect(path, create=True)) as connection, connection:
        connection.executescript("""
            CREATE TABLE IF NOT EXISTS study (
                id INTEGER PRIMARY KEY,
                day TEXT NOT NULL,
                subject TEXT NOT NULL,
                task TEXT NOT NULL,
                minutes INTEGER NOT NULL CHECK (minutes > 0),
                result TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS mistakes (
                id INTEGER PRIMARY KEY,
                subject TEXT NOT NULL,
                question TEXT NOT NULL,
                reason TEXT NOT NULL,
                review_day TEXT NOT NULL,
                done INTEGER NOT NULL DEFAULT 0,
                knowledge_points TEXT NOT NULL DEFAULT '',
                source TEXT NOT NULL DEFAULT '',
                given_data TEXT NOT NULL DEFAULT '',
                solution TEXT NOT NULL DEFAULT ''
            );
            CREATE TABLE IF NOT EXISTS mistake_embeddings (
                mistake_id INTEGER NOT NULL,
                model_key TEXT NOT NULL,
                content_hash TEXT NOT NULL,
                vector TEXT NOT NULL,
                PRIMARY KEY (mistake_id, model_key)
            );
        """)


def normalized_name(name: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", name).split())


class SubjectStore:
    def __init__(self, directory: Path, legacy: Path):
        self.directory = directory
        self.catalog = directory / "学科目录.db"
        directory.mkdir(parents=True, exist_ok=True)
        with closing(connect(self.catalog, create=True)) as connection, connection:
            connection.executescript("""
                CREATE TABLE IF NOT EXISTS subjects (
                    name_key TEXT PRIMARY KEY, name TEXT NOT NULL, filename TEXT NOT NULL UNIQUE
                );
                CREATE TABLE IF NOT EXISTS migrations (name TEXT PRIMARY KEY);
                CREATE TABLE IF NOT EXISTS review_hours (
                    day TEXT NOT NULL,
                    hour INTEGER NOT NULL CHECK (hour BETWEEN 0 AND 23),
                    subject TEXT NOT NULL DEFAULT '',
                    agenda TEXT NOT NULL DEFAULT '',
                    PRIMARY KEY (day, hour)
                );
            """)
            connection.execute("BEGIN IMMEDIATE")
            hour_columns = {column["name"] for column in connection.execute("PRAGMA table_info(review_hours)")}
            for column in ("subject", "agenda"):
                if column not in hour_columns:
                    connection.execute(f"ALTER TABLE review_hours ADD COLUMN {column} TEXT NOT NULL DEFAULT ''")
            migrated = connection.execute(
                "SELECT 1 FROM migrations WHERE name = 'legacy_study_db'"
            ).fetchone()
            if not migrated:
                if legacy.is_file():
                    self._migrate_legacy(connection, legacy)
                connection.execute("INSERT INTO migrations VALUES ('legacy_study_db')")
            if not connection.execute(
                "SELECT 1 FROM migrations WHERE name = 'mistake_details'"
            ).fetchone():
                for row in connection.execute("SELECT filename FROM subjects"):
                    with closing(connect(directory / row["filename"])) as database, database:
                        database.execute("BEGIN IMMEDIATE")
                        columns = {column["name"] for column in database.execute("PRAGMA table_info(mistakes)")}
                        for column in MISTAKE_DETAILS:
                            if column not in columns:
                                database.execute(f"ALTER TABLE mistakes ADD COLUMN {column} TEXT NOT NULL DEFAULT ''")
                connection.execute("INSERT INTO migrations VALUES ('mistake_details')")

    def _register(self, connection, subject: str) -> tuple[str, Path]:
        name = normalized_name(subject)
        if not name:
            raise ValueError("请输入学科名称。")
        key = name.casefold()
        existing = connection.execute(
            "SELECT name, filename FROM subjects WHERE name_key = ?", (key,)
        ).fetchone()
        if existing:
            return existing["name"], self.directory / existing["filename"]
        slug = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", key).strip(" .")[:24]
        suffix = sha256(key.encode()).hexdigest()[:16]
        filename = f"学科-{slug}-{suffix}.db"
        database = self.directory / filename
        create_subject_database(database)
        connection.execute("INSERT INTO subjects VALUES (?, ?, ?)", (key, name, filename))
        return name, database

    def add(self, subject: str) -> tuple[str, Path]:
        with closing(connect(self.catalog)) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            return self._register(connection, subject)

    def databases(self, subject: str = "") -> list[tuple[str, Path]]:
        key = normalized_name(subject).casefold()
        with closing(connect(self.catalog)) as connection:
            rows = connection.execute(
                """SELECT name, filename FROM subjects
                   WHERE (? = '' OR name_key = ?) ORDER BY name""",
                (key, key),
            )
            return [(row["name"], self.directory / row["filename"]) for row in rows]

    def save_mistake(
        self, subject: str, question: str, reason: str, review_day: str, knowledge_points: str,
        *, source: str = "", given_data: str = "", solution: str = "",
    ) -> tuple[str, int]:
        name, database = self.add(subject)
        with closing(connect(database)) as connection, connection:
            record = connection.execute(
                """INSERT INTO mistakes
                   (subject, question, reason, review_day, knowledge_points, source, given_data, solution)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (name, question.strip(), reason.strip(), review_day, knowledge_points.strip(),
                 source.strip(), given_data.strip(), solution.strip()),
            )
            return name, record.lastrowid

    def get_mistake(self, subject: str, mistake_id: int):
        databases = self.databases(subject)
        if not databases:
            return None
        _, database = databases[0]
        with closing(connect(database, read_only=True)) as connection:
            return connection.execute(
                f"SELECT {MISTAKE_COLUMNS} FROM mistakes WHERE id = ?",
                (mistake_id,),
            ).fetchone()

    def review_records(self) -> dict:
        subjects = []
        mistakes = []
        sessions = []
        for name, database in self.databases():
            subjects.append(name)
            with closing(connect(database, read_only=True)) as connection:
                mistakes.extend(dict(row) for row in connection.execute(f"SELECT {MISTAKE_COLUMNS} FROM mistakes"))
                sessions.extend(dict(row) for row in connection.execute(
                    "SELECT id, day, subject, task, minutes, result FROM study"
                ))
        return {"subjects": subjects, "mistakes": mistakes, "sessions": sessions}

    def set_review_status(self, subject: str, mistake_id: int, done: bool) -> bool:
        databases = self.databases(subject)
        if not databases:
            return False
        _, database = databases[0]
        with closing(connect(database)) as connection, connection:
            result = connection.execute("UPDATE mistakes SET done = ? WHERE id = ?", (int(done), mistake_id))
            return result.rowcount > 0

    def planned_hours(self, day: str) -> list[dict]:
        with closing(connect(self.catalog, read_only=True)) as connection:
            return self._plan_rows(connection, day)

    @staticmethod
    def _plan_rows(connection, day: str) -> list[dict]:
        return [dict(row) for row in connection.execute(
            "SELECT hour, subject, agenda FROM review_hours WHERE day = ? ORDER BY hour", (day,)
        )]

    def update_planned_hours(
        self, day: str, hours: list[int], subject: str, selected: bool, clear_agenda: bool = False
    ) -> list[dict] | None:
        with closing(connect(self.catalog)) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            if not selected and not clear_agenda:
                if any(
                    slot["hour"] in hours and slot["subject"] == subject and slot["agenda"]
                    for slot in self._plan_rows(connection, day)
                ):
                    return None
            statement = (
                """INSERT INTO review_hours (day, hour, subject) VALUES (?, ?, ?)
                   ON CONFLICT(day, hour) DO UPDATE SET subject = excluded.subject"""
                if selected else "DELETE FROM review_hours WHERE day = ? AND hour = ? AND subject = ?"
            )
            connection.executemany(statement, ((day, hour, subject) for hour in hours))
            return self._plan_rows(connection, day)

    def set_plan_agenda(
        self, day: str, start: int, end: int, subject: str, previous: str, agenda: str
    ) -> list[dict] | None:
        with closing(connect(self.catalog)) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            slots = [slot for slot in self._plan_rows(connection, day) if start <= slot["hour"] < end]
            if len(slots) != end - start or any(
                slot["subject"] != subject or slot["agenda"] != previous for slot in slots
            ):
                return None
            connection.execute(
                """UPDATE review_hours SET agenda = ? WHERE day = ? AND hour >= ? AND hour < ?""",
                (agenda, day, start, end),
            )
            return self._plan_rows(connection, day)

    def _migrate_legacy(self, catalog, legacy: Path):
        study_by_subject = defaultdict(list)
        mistakes_by_subject = defaultdict(list)
        with closing(connect(legacy, read_only=True)) as source:
            source.execute("BEGIN")
            columns = {row["name"] for row in source.execute("PRAGMA table_info(mistakes)")}
            knowledge = "knowledge_points" if "knowledge_points" in columns else "''"
            for row in source.execute("SELECT id, day, subject, task, minutes, result FROM study"):
                study_by_subject[row["subject"]].append(row)
            for row in source.execute(
                f"SELECT id, subject, question, reason, review_day, done, {knowledge} AS knowledge_points FROM mistakes"
            ):
                mistakes_by_subject[row["subject"]].append(row)

        for subject in sorted(study_by_subject.keys() | mistakes_by_subject.keys()):
            name, database = self._register(catalog, subject)
            with closing(connect(database)) as target, target:
                # Keep the old IDs and allow an interrupted migration to retry safely.
                target.executemany(
                    """INSERT INTO study (id, day, subject, task, minutes, result)
                       VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(id) DO NOTHING""",
                    ((row["id"], row["day"], name, row["task"], row["minutes"], row["result"])
                     for row in study_by_subject.get(subject, [])),
                )
                target.executemany(
                    """INSERT INTO mistakes (id, subject, question, reason, review_day, done, knowledge_points)
                       VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT(id) DO NOTHING""",
                    ((row["id"], name, row["question"], row["reason"], row["review_day"],
                      row["done"], row["knowledge_points"])
                     for row in mistakes_by_subject.get(subject, [])),
                )
