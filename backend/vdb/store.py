"""Local project, image and import-job storage."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import random
import sqlite3
import time
import uuid
import zipfile
from contextlib import contextmanager
from pathlib import Path
from PIL import Image, ImageOps

MAX_IMAGE_BYTES = 30 * 1024 * 1024
Image.MAX_IMAGE_PIXELS = 50_000_000
IMAGE_FORMATS = {"JPEG": "jpg", "PNG": "png", "WEBP": "webp"}


def uid() -> str:
    return uuid.uuid4().hex


class Store:
    def __init__(self, root: Path):
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.media = self.root / "media"
        self.media.mkdir(exist_ok=True)
        with self.db() as db:
            db.executescript("""
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS projects (
                    id TEXT PRIMARY KEY, name TEXT NOT NULL, description TEXT NOT NULL, created REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS images (
                    id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id),
                    source TEXT NOT NULL, source_id TEXT NOT NULL, source_split TEXT NOT NULL DEFAULT '',
                    filename TEXT NOT NULL, ext TEXT NOT NULL, sha256 TEXT NOT NULL,
                    width INTEGER NOT NULL, height INTEGER NOT NULL, labels TEXT NOT NULL DEFAULT '[]',
                    category TEXT NOT NULL DEFAULT '', caption TEXT NOT NULL DEFAULT '',
                    author TEXT NOT NULL DEFAULT '', license TEXT NOT NULL DEFAULT '',
                    source_uri TEXT NOT NULL DEFAULT '', rights_evidence TEXT NOT NULL DEFAULT '',
                    rights_verified INTEGER NOT NULL DEFAULT 0,
                    status TEXT NOT NULL DEFAULT 'pending', split TEXT NOT NULL DEFAULT '',
                    created REAL NOT NULL, UNIQUE(project_id, sha256), UNIQUE(project_id, source, source_id)
                );
                CREATE INDEX IF NOT EXISTS images_project_status ON images(project_id, status);
                CREATE TABLE IF NOT EXISTS jobs (
                    id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id),
                    status TEXT NOT NULL, config TEXT NOT NULL, total INTEGER NOT NULL,
                    processed INTEGER NOT NULL DEFAULT 0, imported INTEGER NOT NULL DEFAULT 0,
                    message TEXT NOT NULL DEFAULT '', created REAL NOT NULL
                );
                UPDATE jobs SET status='failed',message='Server restarted; start a new import to retry.'
                    WHERE status IN ('queued','running');
            """)

    @contextmanager
    def db(self):
        connection = sqlite3.connect(self.root / "workspace.sqlite3", timeout=30)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys=ON")
        try:
            yield connection
            connection.commit()
        except BaseException:
            connection.rollback()
            raise
        finally:
            connection.close()

    def create_project(self, name, description):
        result = {"id": uid(), "name": name, "description": description, "created": time.time()}
        with self.db() as db:
            db.execute("INSERT INTO projects VALUES (:id,:name,:description,:created)", result)
        return result

    def projects(self):
        with self.db() as db:
            return [dict(r) for r in db.execute(
                """SELECT p.*, COUNT(i.id) AS total,
                   COALESCE(SUM(i.status='accepted'),0) AS accepted,
                   COALESCE(SUM(i.status='rejected'),0) AS rejected
                   FROM projects p LEFT JOIN images i ON p.id=i.project_id
                   GROUP BY p.id ORDER BY p.created DESC""")]

    def project(self, project_id):
        with self.db() as db:
            row = db.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone()
        if not row:
            raise KeyError("Project not found")
        return dict(row)

    @staticmethod
    def image_dict(row):
        result = dict(row)
        result["labels"] = json.loads(result["labels"])
        result["rights_verified"] = bool(result["rights_verified"])
        result["preview_url"] = f"/api/images/{result['id']}/preview"
        return result

    def image(self, image_id):
        with self.db() as db:
            row = db.execute("SELECT * FROM images WHERE id=?", (image_id,)).fetchone()
        if not row:
            raise KeyError("Image not found")
        return self.image_dict(row)

    def images(self, project_id, status="all", query="", offset=0, limit=100):
        self.project(project_id)
        where, params = ["project_id=?"], [project_id]
        if status != "all":
            where.append("status=?"); params.append(status)
        if query:
            where.append("(filename LIKE ? OR caption LIKE ? OR labels LIKE ? OR category LIKE ?)")
            params += [f"%{query}%"] * 4
        clause = " AND ".join(where)
        with self.db() as db:
            total = db.execute(f"SELECT COUNT(*) FROM images WHERE {clause}", params).fetchone()[0]
            rows = db.execute(f"SELECT * FROM images WHERE {clause} ORDER BY created,id LIMIT ? OFFSET ?", (*params, limit, offset))
            return {"total": total, "items": [self.image_dict(r) for r in rows]}

    def add_image(self, project_id, content, filename, *, source="local", source_id=None,
                  source_split="", labels=None, author="", license="", source_uri=""):
        self.project(project_id)
        if not content or len(content) > MAX_IMAGE_BYTES:
            raise ValueError("Image must be between 1 byte and 30 MiB")
        sha = hashlib.sha256(content).hexdigest()
        with Image.open(io.BytesIO(content)) as image:
            ext = IMAGE_FORMATS.get(image.format)
            if not ext:
                raise ValueError("Only JPEG, PNG and WebP are supported")
            if image.width * image.height > 50_000_000:
                raise ValueError("Unsupported image dimensions")
            oriented = ImageOps.exif_transpose(image)
            width, height = oriented.size
            if min(width, height) < 64 or width * height > 50_000_000:
                raise ValueError("Unsupported image dimensions")
            oriented.thumbnail((640, 640))
            rgba = oriented.convert("RGBA")
            thumb = Image.new("RGB", rgba.size, "white")
            thumb.paste(rgba, mask=rgba.getchannel("A"))
            thumbnail = io.BytesIO()
            thumb.save(thumbnail, format="JPEG", quality=85, optimize=True)
        image_id = uid()
        source_id = source_id or sha
        filename = Path(filename).name[:240]
        labels = sorted(set(str(v)[:150] for v in (labels or []) if v))
        target = self.media / f"{image_id}.{ext}"
        preview = self.media / f"{image_id}.preview.jpg"
        try:
            with self.db() as db:
                cursor = db.execute("""INSERT OR IGNORE INTO images
                    (id,project_id,source,source_id,source_split,filename,ext,sha256,width,height,labels,
                     author,license,source_uri,created)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (image_id,project_id,source,source_id,source_split,filename,ext,sha,width,height,
                     json.dumps(labels),author,license,source_uri,time.time()))
                if cursor.rowcount == 0:
                    return None
                target.write_bytes(content)
                preview.write_bytes(thumbnail.getvalue())
        except BaseException:
            target.unlink(missing_ok=True)
            preview.unlink(missing_ok=True)
            raise
        return self.image(image_id)

    def update_image(self, image_id, changes):
        old = self.image(image_id)
        if any(key in changes and changes[key] != old[key] for key in ("source_uri","license","author","rights_evidence")) and "rights_verified" not in changes:
            changes["rights_verified"] = False
        values = {**old, **changes}
        if values["rights_verified"] and not all(values[k].strip() for k in ("license","source_uri","rights_evidence")):
            raise ValueError("Verified rights require a license, source URI and evidence")
        if changes.get("status") in ("pending", "rejected"):
            changes["split"] = ""
        if "split" in changes and changes["split"] and values["status"] != "accepted":
            raise ValueError("Only accepted images may be assigned a split")
        if changes:
            with self.db() as db:
                db.execute("UPDATE images SET " + ",".join(f"{key}=?" for key in changes) + " WHERE id=?",
                           (*changes.values(), image_id))
        return self.image(image_id)

    def assign_splits(self, project_id, train, validation, test, seed):
        self.project(project_id)
        with self.db() as db:
            ids = [r[0] for r in db.execute("SELECT id FROM images WHERE project_id=? AND status='accepted' ORDER BY id", (project_id,))]
            if train + validation + test != len(ids):
                raise ValueError(f"Split counts must equal the {len(ids)} accepted images")
            random.Random(seed).shuffle(ids)
            for split, group in (("train",ids[:train]),("validation",ids[train:train+validation]),("test",ids[train+validation:])):
                db.executemany("UPDATE images SET split=? WHERE id=?", [(split,i) for i in group])
        return {"train":train,"validation":validation,"test":test,"seed":seed}

    def new_job(self, project_id, config):
        self.project(project_id)
        job_id = uid()
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM jobs WHERE status IN ('queued','running')").fetchone():
                raise ValueError("An import is already running")
            db.execute("INSERT INTO jobs(id,project_id,status,config,total,created) VALUES (?,?,?,?,?,?)",
                       (job_id,project_id,"queued",json.dumps(config),config["max_samples"],time.time()))
        return self.job(job_id)

    def job(self, job_id):
        with self.db() as db:
            row = db.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
        if not row:
            raise KeyError("Job not found")
        result = dict(row); result["config"] = json.loads(result["config"])
        return result

    def jobs(self, project_id):
        self.project(project_id)
        with self.db() as db:
            ids = [r[0] for r in db.execute("SELECT id FROM jobs WHERE project_id=? ORDER BY created DESC LIMIT 20",(project_id,))]
        return [self.job(i) for i in ids]

    def update_job(self, job_id, **changes):
        with self.db() as db:
            db.execute("UPDATE jobs SET " + ",".join(f"{k}=?" for k in changes) + " WHERE id=?",
                       (*changes.values(),job_id))

    def export(self, project_id, path):
        project = self.project(project_id)
        with self.db() as db:
            rows = [self.image_dict(r) for r in db.execute(
                "SELECT * FROM images WHERE project_id=? AND status='accepted' ORDER BY id",(project_id,))]
        if not rows:
            raise ValueError("Accept at least one image before exporting")
        if any(not r["rights_verified"] or not r["split"] for r in rows):
            raise ValueError("Verify usage rights and assign a split to every accepted image before exporting")
        fields = ["id","category","split","filename","caption","source","source_id","source_split",
                  "source_uri","author","license","rights_evidence","rights_verified","sha256","width","height","labels"]
        manifest = io.StringIO(); writer = csv.DictWriter(manifest,fieldnames=fields); writer.writeheader()
        lines = []
        with zipfile.ZipFile(path,"w",compression=zipfile.ZIP_DEFLATED) as archive:
            for image in rows:
                filename=f'{image["id"]}.{image["ext"]}'
                relative=f'images/{image["split"]}/{filename}'
                archive.write(self.media / filename, relative)
                record={k:image[k] for k in fields}; record["filename"]=relative
                lines.append(json.dumps(record,ensure_ascii=False))
                record["labels"]=json.dumps(record["labels"],ensure_ascii=False); writer.writerow(record)
            archive.writestr("manifest.csv",manifest.getvalue())
            archive.writestr("metadata.jsonl","\n".join(lines)+"\n")
            archive.writestr("project.json",json.dumps(project,indent=2))
