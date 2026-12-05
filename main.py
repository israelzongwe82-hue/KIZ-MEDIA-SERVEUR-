import os, json, uuid, base64, urllib.request, urllib.error
from datetime import datetime, timezone
from urllib.parse import quote
from fastapi import FastAPI, Form, Header, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse

ADMIN_PASSWORD = os.getenv('ADMIN_PASSWORD', '')
GITHUB_TOKEN = os.getenv('GITHUB_TOKEN', '')
GITHUB_REPOSITORY = os.getenv('GITHUB_REPOSITORY', '')
GITHUB_BRANCH = os.getenv('GITHUB_BRANCH', 'main')
CATALOG_PATH = os.getenv('CATALOG_PATH', 'publications.json')

app = FastAPI(title='KIZ MEDIA SERVER', description='API officielle pour les publications KIZ MEDIA.', version='2.0.0')
app.add_middleware(CORSMiddleware, allow_origins=['*'], allow_credentials=False, allow_methods=['GET','POST','DELETE','OPTIONS'], allow_headers=['*'])
ALLOWED_TYPES = {'Vidéo', 'Audio', 'Image'}


def github_request(method, url, payload=None):
    if not GITHUB_TOKEN or not GITHUB_REPOSITORY:
        raise HTTPException(status_code=503, detail='Stockage du catalogue non configuré : ajoutez GITHUB_TOKEN et GITHUB_REPOSITORY dans Render.')
    data = None if payload is None else json.dumps(payload, ensure_ascii=False).encode('utf-8')
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header('Authorization', f'Bearer {GITHUB_TOKEN}')
    req.add_header('Accept', 'application/vnd.github+json')
    req.add_header('X-GitHub-Api-Version', '2022-11-28')
    req.add_header('User-Agent', 'KIZ-MEDIA-Server')
    if data is not None: req.add_header('Content-Type', 'application/json')
    try:
        with urllib.request.urlopen(req, timeout=20) as response:
            return json.loads(response.read().decode('utf-8'))
    except urllib.error.HTTPError as exc:
        if exc.code == 404: return None
        raise HTTPException(status_code=502, detail=f'Erreur GitHub ({exc.code}). Vérifiez GITHUB_TOKEN et ses droits Contents.')
    except Exception:
        raise HTTPException(status_code=502, detail='Impossible de joindre GitHub pour accéder au catalogue.')


def catalog_url():
    repo, path, branch = quote(GITHUB_REPOSITORY, safe='/'), quote(CATALOG_PATH, safe='/'), quote(GITHUB_BRANCH, safe='')
    return f'https://api.github.com/repos/{repo}/contents/{path}?ref={branch}'


def read_catalog():
    result = github_request('GET', catalog_url())
    if result is None: return [], None
    try:
        items = json.loads(base64.b64decode(result['content']).decode('utf-8'))
        if not isinstance(items, list): raise ValueError()
        return items, result.get('sha')
    except Exception:
        raise HTTPException(status_code=500, detail='Le fichier publications.json est illisible.')


def save_catalog(items, sha):
    repo, path = quote(GITHUB_REPOSITORY, safe='/'), quote(CATALOG_PATH, safe='/')
    url = f'https://api.github.com/repos/{repo}/contents/{path}'
    encoded = base64.b64encode(json.dumps(items, ensure_ascii=False, indent=2).encode('utf-8')).decode('ascii')
    body = {'message':'Mise à jour du catalogue KIZ MEDIA', 'content':encoded, 'branch':GITHUB_BRANCH}
    if sha: body['sha'] = sha
    github_request('PUT', url, body)


def require_admin(authorization):
    if not ADMIN_PASSWORD: raise HTTPException(status_code=503, detail='ADMIN_PASSWORD n’est pas configuré.')
    if authorization != f'Bearer {ADMIN_PASSWORD}': raise HTTPException(status_code=401, detail='Accès administrateur refusé.')


def checked_url(url):
    url = url.strip()
    if not (url.startswith('https://') or url.startswith('http://')) or any(c.isspace() for c in url):
        raise HTTPException(status_code=400, detail='Entrez un lien Internet valide commençant par https:// ou http://.')
    return url


@app.get('/')
def root(): return {'service':'KIZ MEDIA SERVER', 'status':'online', 'version':app.version, 'documentation':'/docs'}

@app.get('/api/health')
def health():
    ready = bool(ADMIN_PASSWORD and GITHUB_TOKEN and GITHUB_REPOSITORY)
    return {'status':'ok' if ready else 'configuration_required', 'catalog_storage':'GitHub' if ready else 'not_configured', 'repository':GITHUB_REPOSITORY or None}

@app.post('/api/admin/login')
def admin_login(password: str = Form(...)):
    if not ADMIN_PASSWORD: raise HTTPException(status_code=503, detail='ADMIN_PASSWORD n’est pas configuré.')
    if password != ADMIN_PASSWORD: raise HTTPException(status_code=401, detail='Mot de passe incorrect.')
    return {'authenticated':True, 'token':ADMIN_PASSWORD}

@app.get('/api/publications')
def list_publications(media_type: str = Query('Tous'), category: str = Query('Tous'), search: str = Query('')):
    items, _ = read_catalog(); result=[]; term=search.strip().lower()
    for item in items:
        if media_type != 'Tous' and item.get('media_type') != media_type: continue
        if category != 'Tous' and item.get('category') != category: continue
        if term and term not in (item.get('title','')+' '+item.get('description','')).lower(): continue
        entry=dict(item); entry['stream_url']=item.get('media_url',''); entry['download_url']=item.get('media_url',''); result.append(entry)
    result.sort(key=lambda x:x.get('created_at',''), reverse=True)
    return result

@app.post('/api/admin/publications')
def create_publication(title: str = Form(...), description: str = Form(''), category: str = Form('Autres'), media_type: str = Form(...), url: str = Form(...), authorization: str | None = Header(default=None)):
    require_admin(authorization); title=title.strip()
    if not title: raise HTTPException(status_code=400, detail='Le titre est obligatoire.')
    if media_type not in ALLOWED_TYPES: raise HTTPException(status_code=400, detail='Type de média invalide.')
    media_url=checked_url(url); items, sha=read_catalog()
    item={'id':uuid.uuid4().hex,'title':title,'description':description.strip(),'category':category.strip() or 'Autres','media_type':media_type,'media_url':media_url,'created_at':datetime.now(timezone.utc).isoformat(),'downloads':0}
    items.append(item); save_catalog(items, sha)
    return {'success':True,'publication':item,'message':'Lien publié dans KIZ MEDIA.'}

@app.get('/api/publications/{publication_id}/download')
def download_publication(publication_id: str):
    items, _=read_catalog()
    for item in items:
        if item.get('id') == publication_id: return RedirectResponse(checked_url(item.get('media_url','')), status_code=302)
    raise HTTPException(status_code=404, detail='Publication introuvable.')

@app.get('/api/publications/{publication_id}/stream')
def stream_publication(publication_id: str): return download_publication(publication_id)

@app.delete('/api/admin/publications/{publication_id}')
def delete_publication(publication_id: str, authorization: str | None = Header(default=None)):
    require_admin(authorization); items, sha=read_catalog(); updated=[x for x in items if x.get('id') != publication_id]
    if len(updated)==len(items): raise HTTPException(status_code=404, detail='Publication introuvable.')
    save_catalog(updated, sha)
    return {'success':True,'message':'Publication supprimée du catalogue.'}
