import base64
import binascii
import json
import mimetypes
import os
import re
import secrets
from datetime import datetime, timedelta, timezone
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


class ProviderError(RuntimeError):
    pass


def decode_legacy_resume(value):
    encoded = str(value or '').strip()
    if encoded.startswith('data:'):
        header, separator, encoded = encoded.partition(',')
        if not separator or header.lower() != 'data:application/pdf;base64':
            return None
    maximum = 10 * 1024 * 1024
    if not encoded or len(encoded) > (maximum * 4 // 3) + 8:
        return None
    try:
        content = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError):
        return None
    return content if 0 < len(content) <= maximum and content.startswith(b'%PDF-') else None


CATEGORY_KEYS = ["Tech", "Content", "Media", "Operations"]
CATEGORY_POSITIONS = {
    "Content": ["content_editor", "content_writer_upsc", "upsc_strategist", "graphic_designer_canva", "uiux_designer"],
    "Media": ["video_editor_reels_yt", "social_media_manager_ig", "youtube_manager"],
    "Operations": ["hr", "marketing_outreach", "management_coordination", "collab_outreach"],
    "Tech": ["tech_roles"],
}
DEFAULT_GATE_KEYS = [
    "Tech",
    "Content",
    "Media",
    "Operations",
    "content_editor",
    "content_writer_upsc",
    "upsc_strategist",
    "graphic_designer_canva",
    "uiux_designer",
    "video_editor_reels_yt",
    "social_media_manager_ig",
    "youtube_manager",
    "hr",
    "marketing_outreach",
    "management_coordination",
    "collab_outreach",
    "tech_roles",
]


class CloudflareD1Provider:
    def get_candidates(self):
        return [
            self.serialize_candidate(row)
            for row in self.query_rows(
                """
                SELECT id, timestamp, department, roles, first_name, last_name, email, phone, city,
                       linkedin, portfolio, why_join, answers, resume_name, resume_key,
                       CASE WHEN COALESCE(resume_data, '') <> '' THEN 1 ELSE 0 END AS has_legacy_resume,
                       interview_status, interviewer, rating, final_decision, created_at
                FROM candidates
                ORDER BY id ASC
                """
            )
        ]

    # ---- custom openings -------------------------------------------------
    # The career backend owns the same table; this is the admin panel's read
    # and write path to it. Kept deliberately identical in behaviour — two
    # implementations that disagree about the same rows would be worse than
    # one that is duplicated.

    VALID_DEPARTMENTS = ("Content", "Media", "Operations", "Tech")

    @staticmethod
    def slugify_key(text):
        import re
        out = re.sub(r"[^a-z0-9]+", "_", str(text or "").strip().lower()).strip("_")
        return out[:60]

    def ensure_openings_table(self):
        self.query(
            """
            CREATE TABLE IF NOT EXISTS custom_openings (
                key TEXT PRIMARY KEY,
                label TEXT NOT NULL,
                department TEXT NOT NULL,
                questions TEXT NOT NULL DEFAULT '[]',
                created_at TEXT
            )
            """,
            [],
        )

    # ---- custom departments ----------------------------------------------
    # The four built-ins stay in code: 114 existing applications carry those
    # names, and moving them into the database would put live data behind a
    # table that can be edited. New ones live here.

    def ensure_departments_table(self):
        self.query(
            """
            CREATE TABLE IF NOT EXISTS custom_departments (
                name TEXT PRIMARY KEY,
                hint TEXT NOT NULL DEFAULT '',
                created_at TEXT
            )
            """,
            [],
        )

    def read_departments(self):
        """[{name, hint}] for the CUSTOM ones only. Never raises."""
        try:
            self.ensure_departments_table()
            rows = self.query_rows(
                "SELECT name, hint FROM custom_departments ORDER BY name")
        except Exception:  # noqa: BLE001 — the screen must render regardless
            return []
        return [{"name": str(r.get("name") or ""), "hint": str(r.get("hint") or "")}
                for r in rows if str(r.get("name") or "").strip()]

    def all_departments(self):
        """Built-in first, then custom — the order people already know."""
        return list(CATEGORY_KEYS) + [d["name"] for d in self.read_departments()]

    def create_department(self, payload):
        from datetime import datetime, timezone as _tz
        name = str(payload.get("name") or "").strip()
        if not name:
            return {"status": "error", "message": "A department name is required."}
        # The name IS the key here (it is what applications store), so it is
        # held to what a stored value can safely be.
        if len(name) > 40:
            return {"status": "error", "message": "Keep the name under 40 characters."}
        if not all(c.isalnum() or c in " &-/" for c in name):
            return {"status": "error",
                    "message": "Use letters, numbers, spaces, & - / only."}
        existing = {d.lower() for d in self.all_departments()}
        if name.lower() in existing:
            return {"status": "error", "message": f"'{name}' already exists."}
        self.ensure_departments_table()
        self.query(
            "INSERT INTO custom_departments (name, hint, created_at) VALUES (?, ?, ?)",
            [name, str(payload.get("hint") or "").strip()[:80],
             datetime.now(_tz.utc).isoformat()],
        )
        # Open by default, like a new opening — an invisible new department
        # reads as a bug.
        self.query(
            """
            INSERT INTO form_gates (key, is_open, updated_at) VALUES (?, 1, ?)
            ON CONFLICT(key) DO UPDATE SET is_open = 1, updated_at = excluded.updated_at
            """,
            [name, datetime.now(_tz.utc).isoformat()],
        )
        return {"status": "success", "name": name}

    def delete_department(self, name):
        name = str(name or "").strip()
        if not name:
            return {"status": "error", "message": "Which department?"}
        if name in CATEGORY_KEYS:
            return {"status": "error", "message": "Built-in departments cannot be removed."}
        # Refuse while openings still point at it, rather than silently
        # orphaning them into a department that no longer exists.
        using = [o["label"] for o in self.read_openings() if o.get("department") == name]
        if using:
            return {"status": "error",
                    "message": f"Move or delete these first: {', '.join(using[:4])}."}
        self.ensure_departments_table()
        self.query("DELETE FROM custom_departments WHERE name = ?", [name])
        return {"status": "success"}

    def read_openings(self):
        """Never raises: the gates screen must render even if this table does not."""
        import json
        try:
            self.ensure_openings_table()
            rows = self.query_rows(
                "SELECT key, label, department, questions FROM custom_openings ORDER BY label")
        except Exception:  # noqa: BLE001
            return []
        out = []
        for r in rows:
            try:
                qs = json.loads(r.get("questions") or "[]")
            except Exception:  # noqa: BLE001
                qs = []
            out.append({
                "key": str(r.get("key") or ""),
                "label": str(r.get("label") or ""),
                "department": str(r.get("department") or ""),
                "questions": [str(q) for q in qs if str(q).strip()],
            })
        return out

    def save_opening(self, payload, *, creating):
        import json
        from datetime import datetime, timezone as _tz

        label = str(payload.get("label") or "").strip()
        department = str(payload.get("department") or "").strip()
        if not label:
            return {"status": "error", "message": "A title is required."}
        if department not in self.all_departments():
            return {"status": "error",
                    "message": "Department must be one of: " + ", ".join(self.all_departments())}

        key = self.slugify_key(payload.get("key") or label)
        if not key:
            return {"status": "error", "message": "That title has no usable letters or digits."}
        questions = [str(q).strip() for q in (payload.get("questions") or []) if str(q).strip()][:12]
        existing = {o["key"] for o in self.read_openings()}
        now = datetime.now(_tz.utc).isoformat()

        if creating:
            # A built-in cannot be shadowed: one key, two roles would make the
            # gate ambiguous and show duplicates on the careers form.
            if key in DEFAULT_GATE_KEYS:
                return {"status": "error",
                        "message": f"'{key}' is a built-in role key. Pick another title."}
            if key in existing:
                return {"status": "error", "message": "An opening with that title already exists."}
            self.ensure_openings_table()
            self.query(
                """
                INSERT INTO custom_openings (key, label, department, questions, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                [key, label, department, json.dumps(questions), now],
            )
            # Open by default: an opening created and then invisible reads as a bug.
            self.query(
                """
                INSERT INTO form_gates (key, is_open, updated_at) VALUES (?, 1, ?)
                ON CONFLICT(key) DO UPDATE SET is_open = 1, updated_at = excluded.updated_at
                """,
                [key, now],
            )
        else:
            if key not in existing:
                return {"status": "error", "message": "No such opening."}
            # The KEY is never rewritten even when the title changes:
            # applications already carry it, and renaming would orphan them.
            self.query(
                "UPDATE custom_openings SET label = ?, department = ?, questions = ? WHERE key = ?",
                [label, department, json.dumps(questions), key],
            )
        return {"status": "success", "key": key}

    def delete_opening(self, key):
        key = self.slugify_key(key)
        if not key:
            return {"status": "error", "message": "Which opening?"}
        self.ensure_openings_table()
        self.query("DELETE FROM custom_openings WHERE key = ?", [key])
        # The gate row stays: harmless, and re-creating the same opening keeps
        # its previous open/closed state.
        return {"status": "success"}

    def read_form_gates(self):
        gates = {key: True for key in DEFAULT_GATE_KEYS}
        extra = {}
        for d in self.read_departments():
            gates.setdefault(d["name"], True)
            # Seed an empty list so a department with no openings YET is still
            # treated as a category rather than being dropped.
            extra.setdefault(d["name"], [])
        for o in self.read_openings():
            gates.setdefault(o["key"], True)
            extra.setdefault(o["department"], []).append(o["key"])
        for row in self.query_rows("SELECT key, is_open FROM form_gates"):
            gates[str(row.get("key"))] = bool(row.get("is_open"))
        return normalize_gate_hierarchy(gates, extra_positions=extra)

    def write_form_gates(self, gates):
        extra = {d["name"]: [] for d in self.read_departments()}
        for o in self.read_openings():
            extra.setdefault(o["department"], []).append(o["key"])
        normalized = normalize_gate_hierarchy(gates, extra_positions=extra)
        for key, is_open in normalized.items():
            self.query(
                """
                INSERT INTO form_gates (key, is_open, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET is_open = excluded.is_open, updated_at = excluded.updated_at
                """,
                [key, 1 if is_open else 0, now_iso()],
            )
        return {"status": "success"}

    def update_candidate(self, row_id, data):
        self.query(
            """
            UPDATE candidates
            SET interview_status = ?, interviewer = ?, rating = ?, final_decision = ?, updated_at = ?
            WHERE id = ?
            """,
            [
                str(data.get("interview_status") or ""),
                str(data.get("interviewer") or ""),
                int(data.get("rating") or 0),
                str(data.get("final_decision") or "Under Review"),
                now_iso(),
                int(row_id),
            ],
        )
        return {"status": "success", "message": "Updated"}

    def get_resume(self, row_id):
        rows = self.query_rows(
            "SELECT resume_name, resume_key, resume_content_type FROM candidates WHERE id = ? LIMIT 1",
            [int(row_id or 0)],
        )
        if not rows:
            return {"status": "error", "message": "Resume not found"}
        row = rows[0]
        if row.get("resume_key"):
            content = R2Storage().get_object(row["resume_key"], max_bytes=10 * 1024 * 1024)
        else:
            legacy = self.query_rows("SELECT resume_data FROM candidates WHERE id = ? LIMIT 1", [int(row_id or 0)])
            content = decode_legacy_resume(legacy[0].get("resume_data") if legacy else "")
            if content is None:
                return {"status": "error", "message": "Resume not found"}
        return {
            "status": "success",
            "resume_name": row.get("resume_name") or "resume.pdf",
            "content_type": row.get("resume_content_type") or "application/octet-stream",
            "content": content,
        }

    def serialize_candidate(self, row):
        row_id = row.get("id")
        resume_link = f"/api/career/resume/{row_id}/" if row.get("resume_key") or row.get("has_legacy_resume") else ""
        return {
            "timestamp": row.get("timestamp") or row.get("created_at") or "",
            "row_index": row_id,
            "department": row.get("department") or "",
            "roles": row.get("roles") or "",
            "first_name": row.get("first_name") or "",
            "last_name": row.get("last_name") or "",
            "email": row.get("email") or "",
            "phone": row.get("phone") or "",
            "city": row.get("city") or "",
            "linkedin": row.get("linkedin") or "",
            "portfolio": row.get("portfolio") or "",
            "why_join": row.get("why_join") or "",
            "answers": row.get("answers") or "",
            "resume_link": resume_link,
            "interview_status": row.get("interview_status") or "Pending Setup",
            "interviewer": row.get("interviewer") or "",
            "rating": row.get("rating") or 0,
            "final_decision": row.get("final_decision") or "Under Review",
        }

    def query_rows(self, sql, params=None):
        result = self.query(sql, params or [])
        return result.get("results") or []

    def query(self, sql, params=None):
        self.ensure_configured()
        account_id = os.environ.get("CLOUDFLARE_ACCOUNT_ID")
        db_id = os.environ.get("CLOUDFLARE_D1_DATABASE_ID")
        token = os.environ.get("CLOUDFLARE_API_TOKEN")

        endpoint = (
            "https://api.cloudflare.com/client/v4/accounts/"
            f"{account_id}/d1/database/{db_id}/query"
        )
        request = Request(
            endpoint,
            data=json.dumps({"sql": sql, "params": params or []}).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with urlopen(request, timeout=30) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            raise ProviderError(f"Cloudflare D1 returned HTTP {exc.code}: {detail}") from exc
        except URLError as exc:
            raise ProviderError(f"Cloudflare D1 unreachable: {exc.reason}") from exc
        except json.JSONDecodeError as exc:
            raise ProviderError("Cloudflare D1 returned a non-JSON response") from exc

        if not payload.get("success"):
            raise ProviderError(f"Cloudflare D1 query failed: {payload.get('errors') or payload}")
        results = payload.get("result") or []
        if not results:
            return {"results": [], "meta": {}}
        first = results[0]
        if not first.get("success", True):
            raise ProviderError(f"Cloudflare D1 statement failed: {first}")
        return {"results": first.get("results") or [], "meta": first.get("meta") or {}}

    def ensure_configured(self):
        missing = [
            name
            for name in [
                "CLOUDFLARE_ACCOUNT_ID",
                "CLOUDFLARE_D1_DATABASE_ID",
                "CLOUDFLARE_API_TOKEN",
            ]
            if not os.environ.get(name)
        ]
        if missing:
            raise ProviderError("Missing Cloudflare settings: " + ", ".join(missing))


class R2Storage:
    def __init__(self):
        self.ensure_configured()

    def client(self):
        import boto3
        from botocore.config import Config

        account_id = os.environ.get("CLOUDFLARE_ACCOUNT_ID")
        access_key = os.environ.get("CLOUDFLARE_R2_ACCESS_KEY_ID")
        secret_key = os.environ.get("CLOUDFLARE_R2_SECRET_ACCESS_KEY")

        return boto3.client(
            "s3",
            endpoint_url=f"https://{account_id}.r2.cloudflarestorage.com",
            aws_access_key_id=access_key,
            aws_secret_access_key=secret_key,
            region_name="auto",
            config=Config(signature_version="s3v4"),
        )

    def get_object(self, key, max_bytes=32 * 1024 * 1024):
        bucket = os.environ.get("CLOUDFLARE_R2_BUCKET")
        response = self.client().get_object(Bucket=bucket, Key=key)
        body = response["Body"]
        try:
            if response.get('ContentLength', 0) > max_bytes:
                raise ProviderError('Resume exceeds the download limit.')
            data = body.read(max_bytes + 1)
            if len(data) > max_bytes:
                raise ProviderError('Resume exceeds the download limit.')
            return data
        finally:
            body.close()

    def put_object(self, key, file_bytes, content_type="application/octet-stream"):
        """Store an object. `file_bytes` may be bytes OR an open file object.

        Passing the file object straight through is what keeps a large upload
        off the heap: Django has already spooled anything over
        FILE_UPLOAD_MAX_MEMORY_SIZE (2.5 MB) to a temp file on disk, so calling
        .read() on it would copy the whole file back into memory for no reason.
        boto3 accepts any seekable file-like object as Body and reads it in
        chunks.

        The seek(0) matters: validation upstream often reads a few bytes to
        sniff the type, and a stream handed to boto3 mid-way would upload a
        truncated object with no error raised.
        """
        bucket = os.environ.get("CLOUDFLARE_R2_BUCKET")
        if hasattr(file_bytes, "read"):
            try:
                file_bytes.seek(0)
            except (AttributeError, OSError):
                # boto3 needs to rewind to compute a checksum and to retry, so
                # an unseekable stream fails inside botocore with an error that
                # reads like an outage. Buffer it here instead: no caller does
                # this today (every Django upload is seekable), and correctness
                # matters more than the memory for that unlikely case.
                file_bytes = file_bytes.read()
        self.client().put_object(Bucket=bucket, Key=key, Body=file_bytes, ContentType=content_type)

    def put_object(self, key, content, content_type='application/octet-stream'):
        bucket = os.environ.get("CLOUDFLARE_R2_BUCKET")
        self.client().put_object(
            Bucket=bucket,
            Key=key,
            Body=content,
            ContentType=content_type,
        )
        return key

    def ensure_configured(self):
        missing = [
            name
            for name in [
                "CLOUDFLARE_ACCOUNT_ID",
                "CLOUDFLARE_R2_BUCKET",
                "CLOUDFLARE_R2_ACCESS_KEY_ID",
                "CLOUDFLARE_R2_SECRET_ACCESS_KEY",
            ]
            if not os.environ.get(name)
        ]
        if missing:
            raise ProviderError("Missing Cloudflare R2 settings: " + ", ".join(missing))


def normalize_gate_hierarchy(incoming, extra_positions=None):
    """Category closed => every position under it closed.

    `extra_positions` carries custom openings ({department: [keys]}) so a
    department switch governs them exactly as it governs the built-ins.
    """
    merged = {key: True for key in DEFAULT_GATE_KEYS}
    merged.update({str(key): value is not False for key, value in (incoming or {}).items()})

    extra_positions = extra_positions or {}
    for key in incoming or {}:
        merged.setdefault(str(key), True)

    # A CUSTOM department is a category too. Iterating CATEGORY_KEYS alone
    # meant closing one left its openings open — the switch appeared to do
    # nothing, which is worse than not offering the switch.
    categories = list(CATEGORY_KEYS) + [d for d in extra_positions if d not in CATEGORY_KEYS]
    for category in categories:
        positions = list(CATEGORY_POSITIONS.get(category, [])) + list(extra_positions.get(category, []))
        if merged.get(category) is False:
            for position in positions:
                merged[position] = False
            continue
        if any(merged.get(position) is not False for position in positions):
            merged[category] = True

    # The returned map must carry custom departments as well as their
    # openings, or the department vanishes from the gates on the next read.
    keys = (list(DEFAULT_GATE_KEYS)
            + [d for d in extra_positions if d not in DEFAULT_GATE_KEYS]
            + [k for v in extra_positions.values() for k in v])
    return {key: merged.get(key) is not False for key in dict.fromkeys(keys)}


def now_iso():
    return datetime.now(timezone.utc).isoformat()
