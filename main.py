import os
import sqlite3
import uuid
import mimetypes
from pathlib import Path
from datetime import datetime, timezone

from fastapi import FastAPI, UploadFile, File, Form, Header, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from starlette.concurrency import run_in_threadpool

APP_DIR = Path(__file__).resolve().parent
DATA_DIR = Path(os.getenv("DATA_DIR", str(APP_DIR / "data")))
MEDIA_DIR = DATA_DIR / "media"
DB_PATH = DATA_DIR / "kiz_media.sqlite3"
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "")
MAX_UPLOAD_MB = int(os.getenv("MAX_UPLOAD_MB", "500"))

DATA_DIR.mkdir(parents=True, exist_ok=True)
MEDIA_DIR.mkdir(parents=True, exist_ok=True)

app = FastAPI(
    title="KIZ MEDIA SERVER",
    description="API officielle pour les publications KIZ MEDIA.",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
    allow_headers=["*"],
)

ALLOWED_MIME = {
    "Vidéo": {
        "video/mp4", "video/webm", "video/quicktime"
    },
    "Audio": {
        "audio/mpeg", "audio/mp3", "audio/wav", "audio/x-wav",
        "audio/ogg", "audio/mp4", "audio/aac", "audio/flac"
    },
    "Image": {
        "image/jpeg", "image/png", "image/webp", "image/gif"
    },
}


def connect_db():
    con = sqlite3.connect(DB_PATH, timeout=30)
    con.row_factory = sqlite3.Row
    return con


def initialize_database():
    with connect_db() as con:
        con.execute("""
            CREATE TABLE IF NOT EXISTS publications (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                category TEXT NOT NULL DEFAULT 'Autres',
                media_type TEXT NOT NULL,
                stored_name TEXT NOT NULL,
                original_name TEXT NOT NULL,
                mime_type TEXT NOT NULL,
                file_size INTEGER NOT NULL,
                created_at TEXT NOT NULL,
                downloads INTEGER NOT NULL DEFAULT 0
            )
        """)
        con.commit()


initialize_database()


def require_admin(authorization: str | None):
    if not ADMIN_PASSWORD:
        raise HTTPException(
            status_code=503,
            detail="Le mot de passe administrateur ADMIN_PASSWORD n'est pas configuré sur le serveur."
        )
    expected = f"Bearer {ADMIN_PASSWORD}"
    if authorization != expected:
        raise HTTPException(status_code=401, detail="Accès administrateur refusé.")


@app.get("/")
def root():
    return {
        "service": "KIZ MEDIA SERVER",
        "status": "online",
        "version": app.version,
        "documentation": "/docs"
    }


@app.get("/api/health")
def health():
    try:
        with connect_db() as con:
            con.execute("SELECT 1").fetchone()
        return {"status": "ok", "database": "connected", "storage": str(DATA_DIR)}
    except Exception:
        raise HTTPException(status_code=503, detail="Base de données indisponible.")


@app.post("/api/admin/login")
def admin_login(password: str = Form(...)):
    if not ADMIN_PASSWORD:
        raise HTTPException(status_code=503, detail="ADMIN_PASSWORD n'est pas configuré.")
    if password != ADMIN_PASSWORD:
        raise HTTPException(status_code=401, detail="Mot de passe incorrect.")
    return {"authenticated": True, "token": ADMIN_PASSWORD}


@app.get("/api/publications")
def list_publications(
    media_type: str = Query(default="Tous"),
    category: str = Query(default="Tous"),
    search: str = Query(default="")
):
    sql = "SELECT * FROM publications WHERE 1=1"
    values = []

    if media_type != "Tous":
        sql += " AND media_type = ?"
        values.append(media_type)

    if category != "Tous":
        sql += " AND category = ?"
        values.append(category)

    if search.strip():
        sql += " AND (title LIKE ? OR description LIKE ?)"
        values.extend([f"%{search.strip()}%", f"%{search.strip()}%"])

    sql += " ORDER BY created_at DESC"

    with connect_db() as con:
        rows = con.execute(sql, values).fetchall()

    return [
        {
            "id": row["id"],
            "title": row["title"],
            "description": row["description"],
            "category": row["category"],
            "media_type": row["media_type"],
            "mime_type": row["mime_type"],
            "file_size": row["file_size"],
            "created_at": row["created_at"],
            "downloads": row["downloads"],
            "download_url": f"/api/publications/{row['id']}/download"
        }
        for row in rows
    ]


@app.post("/api/admin/publications")
async def create_publication(
    title: str = Form(...),
    description: str = Form(""),
    category: str = Form("Autres"),
    media_type: str = Form(...),
    file: UploadFile = File(...),
    authorization: str | None = Header(default=None)
):
    require_admin(authorization)

    title = title.strip()
    if not title:
        raise HTTPException(status_code=400, detail="Le titre est obligatoire.")

    if media_type not in ALLOWED_MIME:
        raise HTTPException(status_code=400, detail="Type de média invalide.")

    mime_type = (file.content_type or "").lower()
    if mime_type not in ALLOWED_MIME[media_type]:
        guessed, _ = mimetypes.guess_type(file.filename or "")
        if guessed not in ALLOWED_MIME[media_type]:
            raise HTTPException(
                status_code=415,
                detail=f"Format de fichier non accepté pour {media_type}."
            )
        mime_type = guessed

    publication_id = uuid.uuid4().hex
    suffix = Path(file.filename or "").suffix[:12]
    stored_name = publication_id + suffix
    destination = MEDIA_DIR / stored_name
    total_size = 0

    try:
        with destination.open("wb") as output:
            while True:
                chunk = await file.read(1024 * 1024)
                if not chunk:
                    break
                total_size += len(chunk)
                if total_size > MAX_UPLOAD_MB * 1024 * 1024:
                    raise HTTPException(
                        status_code=413,
                        detail=f"Fichier trop volumineux. Limite actuelle : {MAX_UPLOAD_MB} Mo."
                    )
                output.write(chunk)

        if total_size == 0:
            raise HTTPException(status_code=400, detail="Le fichier envoyé est vide.")

        created_at = datetime.now(timezone.utc).isoformat()
        with connect_db() as con:
            con.execute("""
                INSERT INTO publications (
                    id, title, description, category, media_type,
                    stored_name, original_name, mime_type, file_size, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                publication_id, title, description.strip(), category.strip(),
                media_type, stored_name, file.filename or stored_name,
                mime_type, total_size, created_at
            ))
            con.commit()

        return {"success": True, "id": publication_id, "message": "Publication enregistrée."}

    except Exception:
        destination.unlink(missing_ok=True)
        raise
    finally:
        await file.close()


@app.get("/api/publications/{publication_id}/download")
def download_publication(publication_id: str):
    with connect_db() as con:
        row = con.execute(
            "SELECT * FROM publications WHERE id = ?", (publication_id,)
        ).fetchone()

        if row is None:
            raise HTTPException(status_code=404, detail="Publication introuvable.")

        path = MEDIA_DIR / row["stored_name"]
        if not path.is_file():
            raise HTTPException(status_code=404, detail="Le fichier n'est plus disponible.")

        con.execute(
            "UPDATE publications SET downloads = downloads + 1 WHERE id = ?",
            (publication_id,)
        )
        con.commit()

    return FileResponse(
        path=path,
        media_type=row["mime_type"],
        filename=row["original_name"],
        content_disposition_type="attachment"
    )


@app.delete("/api/admin/publications/{publication_id}")
def delete_publication(
    publication_id: str,
    authorization: str | None = Header(default=None)
):
    require_admin(authorization)

    with connect_db() as con:
        row = con.execute(
            "SELECT stored_name FROM publications WHERE id = ?", (publication_id,)
        ).fetchone()

        if row is None:
            raise HTTPException(status_code=404, detail="Publication introuvable.")

        con.execute("DELETE FROM publications WHERE id = ?", (publication_id,))
        con.commit()

    (MEDIA_DIR / row["stored_name"]).unlink(missing_ok=True)
    return {"success": True, "message": "Publication supprimée."}
