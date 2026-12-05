import os
import json
import uuid
import base64
import urllib.request
import urllib.error
from datetime import datetime, timezone
from urllib.parse import quote
from fastapi import FastAPI, Form, Header, HTTPException, Query, UploadFile, File
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse
import cloudinary
import cloudinary.uploader

ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "")
GITHUB_TOKEN = os.getenv("GITHUB_TOKEN", "")
GITHUB_REPOSITORY = os.getenv("GITHUB_REPOSITORY", "")
GITHUB_BRANCH = os.getenv("GITHUB_BRANCH", "main")
CATALOG_PATH = os.getenv("CATALOG_PATH", "publications.json")

CLOUDINARY_CLOUD_NAME = os.getenv("CLOUDINARY_CLOUD_NAME", "")
CLOUDINARY_API_KEY = os.getenv("CLOUDINARY_API_KEY", "")
CLOUDINARY_API_SECRET = os.getenv("CLOUDINARY_API_SECRET", "")

if CLOUDINARY_CLOUD_NAME and CLOUDINARY_API_KEY and CLOUDINARY_API_SECRET:
    cloudinary.config(
        cloud_name=CLOUDINARY_CLOUD_NAME,
        api_key=CLOUDINARY_API_KEY,
        api_secret=CLOUDINARY_API_SECRET,
        secure=True,
    )

app = FastAPI(
    title="KIZ MEDIA SERVER",
    description="API officielle pour les publications KIZ MEDIA.",
    version="3.0.0",
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
    allow_headers=["*"],
)

ALLOWED_TYPES = {"Vidéo", "Audio", "Image"}
MAX_IMAGE_BYTES = 10 * 1024 * 1024
MAX_MEDIA_BYTES = 100 * 1024 * 1024


def cloudinary_ready():
    return bool(CLOUDINARY_CLOUD_NAME and CLOUDINARY_API_KEY and CLOUDINARY_API_SECRET)


def github_request(method, url, payload=None):
    if not GITHUB_TOKEN or not GITHUB_REPOSITORY:
        raise HTTPException(
            status_code=503,
            detail="Stockage du catalogue non configuré dans Render.",
        )
    data = None if payload is None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Authorization", f"Bearer {GITHUB_TOKEN}")
    req.add_header("Accept", "application/vnd.github+json")
    req.add_header("X-GitHub-Api-Version", "2022-11-28")
    req.add_header("User-Agent", "KIZ-MEDIA-Server")
    if data is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=30) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code == 404 and method == "GET":
            return None
        raise HTTPException(
            status_code=502,
            detail=f"Erreur GitHub ({exc.code}). Vérifiez le jeton et les droits Contents.",
        )
    except Exception:
        raise HTTPException(status_code=502, detail="Impossible de joindre GitHub.")


def catalog_url():
    repo = quote(GITHUB_REPOSITORY, safe="/")
    path = quote(CATALOG_PATH, safe="/")
    branch = quote(GITHUB_BRANCH, safe="")
    return f"https://api.github.com/repos/{repo}/contents/{path}?ref={branch}"


def read_catalog():
    result = github_request("GET", catalog_url())
    if result is None:
        return [], None
    try:
        items = json.loads(base64.b64decode(result["content"]).decode("utf-8"))
        if not isinstance(items, list):
            raise ValueError()
        return items, result.get("sha")
    except Exception:
        raise HTTPException(status_code=500, detail="Le fichier publications.json est illisible.")


def save_catalog(items, sha):
    repo = quote(GITHUB_REPOSITORY, safe="/")
    path = quote(CATALOG_PATH, safe="/")
    url = f"https://api.github.com/repos/{repo}/contents/{path}"
    encoded = base64.b64encode(
        json.dumps(items, ensure_ascii=False, indent=2).encode("utf-8")
    ).decode("ascii")
    body = {
        "message": "Mise à jour du catalogue KIZ MEDIA",
        "content": encoded,
        "branch": GITHUB_BRANCH,
    }
    if sha:
        body["sha"] = sha
    github_request("PUT", url, body)


def require_admin(authorization):
    if not ADMIN_PASSWORD:
        raise HTTPException(status_code=503, detail="ADMIN_PASSWORD n’est pas configuré.")
    if authorization != f"Bearer {ADMIN_PASSWORD}":
        raise HTTPException(status_code=401, detail="Accès administrateur refusé.")


@app.get("/")
def root():
    return {
        "service": "KIZ MEDIA SERVER",
        "status": "online",
        "version": app.version,
        "documentation": "/docs",
    }


@app.get("/api/health")
def health():
    github_ok = bool(GITHUB_TOKEN and GITHUB_REPOSITORY)
    cloud_ok = cloudinary_ready()
    admin_ok = bool(ADMIN_PASSWORD)
    ready = github_ok and cloud_ok and admin_ok
    return {
        "status": "ok" if ready else "configuration_required",
        "catalog_storage": "GitHub" if github_ok else "not_configured",
        "media_storage": "Cloudinary" if cloud_ok else "not_configured",
        "admin_password": "configured" if admin_ok else "not_configured",
        "repository": GITHUB_REPOSITORY or None,
    }


@app.post("/api/admin/login")
def admin_login(password: str = Form(...)):
    if not ADMIN_PASSWORD:
        raise HTTPException(status_code=503, detail="ADMIN_PASSWORD n’est pas configuré.")
    if password != ADMIN_PASSWORD:
        raise HTTPException(status_code=401, detail="Mot de passe incorrect.")
    return {"authenticated": True, "token": ADMIN_PASSWORD}


@app.get("/api/publications")
def list_publications(
    media_type: str = Query("Tous"),
    category: str = Query("Tous"),
    search: str = Query(""),
):
    items, _ = read_catalog()
    result = []
    term = search.strip().lower()
    for item in items:
        if media_type != "Tous" and item.get("media_type") != media_type:
            continue
        if category != "Tous" and item.get("category") != category:
            continue
        if term and term not in (item.get("title", "") + " " + item.get("description", "")).lower():
            continue
        entry = dict(item)
        entry["stream_url"] = item.get("media_url", "")
        entry["download_url"] = item.get("media_url", "")
        result.append(entry)
    result.sort(key=lambda x: x.get("created_at", ""), reverse=True)
    return result


@app.post("/api/admin/publications/upload")
def upload_publication(
    title: str = Form(...),
    description: str = Form(""),
    category: str = Form("Autres"),
    media_type: str = Form(...),
    file: UploadFile = File(...),
    authorization: str | None = Header(default=None),
):
    require_admin(authorization)
    if not cloudinary_ready():
        raise HTTPException(
            status_code=503,
            detail="Stockage média non configuré. Ajoutez les trois variables Cloudinary dans Render.",
        )

    title = title.strip()
    if not title:
        raise HTTPException(status_code=400, detail="Le titre est obligatoire.")
    if media_type not in ALLOWED_TYPES:
        raise HTTPException(status_code=400, detail="Type de média invalide.")

    filename = (file.filename or "").lower()
    content_type = (file.content_type or "").lower()
    if media_type == "Image":
        if not content_type.startswith("image/"):
            raise HTTPException(status_code=400, detail="Choisissez un fichier image.")
        if file.size is not None and file.size > MAX_IMAGE_BYTES:
            raise HTTPException(status_code=413, detail="Image trop volumineuse : maximum 10 Mo.")
        resource_type = "image"
    else:
        valid_media = content_type.startswith("video/") or content_type.startswith("audio/")
        if not valid_media:
            raise HTTPException(status_code=400, detail="Choisissez un fichier audio ou vidéo.")
        if file.size is not None and file.size > MAX_MEDIA_BYTES:
            raise HTTPException(status_code=413, detail="Fichier trop volumineux : maximum 100 Mo.")
        resource_type = "video"

    try:
        file.file.seek(0)
        result = cloudinary.uploader.upload(
            file.file,
            resource_type=resource_type,
            folder="kiz-media",
            use_filename=True,
            unique_filename=True,
            overwrite=False,
            timeout=180,
        )
    except Exception:
        raise HTTPException(
            status_code=502,
            detail="Échec de l’envoi vers le stockage média. Vérifiez les paramètres Cloudinary et la taille du fichier.",
        )
    finally:
        try:
            file.file.close()
        except Exception:
            pass

    media_url = result.get("secure_url")
    public_id = result.get("public_id")
    if not media_url or not public_id:
        raise HTTPException(status_code=502, detail="Le stockage n’a pas retourné l’adresse du fichier.")

    items, sha = read_catalog()
    item = {
        "id": uuid.uuid4().hex,
        "title": title,
        "description": description.strip(),
        "category": category.strip() or "Autres",
        "media_type": media_type,
        "media_url": media_url,
        "cloudinary_public_id": public_id,
        "cloudinary_resource_type": resource_type,
        "file_name": file.filename or "",
        "file_size": result.get("bytes"),
        "created_at": datetime.now(timezone.utc).isoformat(),
        "downloads": 0,
    }
    items.append(item)
    try:
        save_catalog(items, sha)
    except Exception:
        try:
            cloudinary.uploader.destroy(public_id, resource_type=resource_type, invalidate=True)
        except Exception:
            pass
        raise
    return {
        "success": True,
        "publication": item,
        "message": "Fichier envoyé et publication enregistrée.",
    }


@app.get("/api/publications/{publication_id}/download")
def download_publication(publication_id: str):
    items, _ = read_catalog()
    for item in items:
        if item.get("id") == publication_id:
            return RedirectResponse(item.get("media_url", ""), status_code=302)
    raise HTTPException(status_code=404, detail="Publication introuvable.")


@app.get("/api/publications/{publication_id}/stream")
def stream_publication(publication_id: str):
    return download_publication(publication_id)


@app.delete("/api/admin/publications/{publication_id}")
def delete_publication(
    publication_id: str,
    authorization: str | None = Header(default=None),
):
    require_admin(authorization)
    items, sha = read_catalog()
    target = next((x for x in items if x.get("id") == publication_id), None)
    if target is None:
        raise HTTPException(status_code=404, detail="Publication introuvable.")

    public_id = target.get("cloudinary_public_id")
    resource_type = target.get("cloudinary_resource_type", "image")
    if public_id and cloudinary_ready():
        try:
            cloudinary.uploader.destroy(public_id, resource_type=resource_type, invalidate=True)
        except Exception:
            raise HTTPException(status_code=502, detail="Impossible de supprimer le fichier du stockage média.")

    updated = [x for x in items if x.get("id") != publication_id]
    save_catalog(updated, sha)
    return {"success": True, "message": "Publication et fichier supprimés."}
