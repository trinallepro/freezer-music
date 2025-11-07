from flask import Flask, render_template, request, jsonify, send_from_directory, redirect, url_for
from flask_cors import CORS
from flask_login import LoginManager, UserMixin, login_user, login_required, logout_user, current_user
import sqlite3
import os
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename
import acoustid
import os
from mutagen import File as MutagenFile
import uuid

app = Flask(__name__)
CORS(app)
app.secret_key = 'ta_cle_secrete_ici'  # À changer en production !

# Configuration
# === CONFIG UPLOAD ABSOLU ===
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
UPLOAD_FOLDER = os.path.join(BASE_DIR, 'uploads')
os.makedirs(UPLOAD_FOLDER, exist_ok=True)
app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER
ALLOWED_EXTENSIONS = {'mp3', 'wav', 'ogg'}
# Flask-Login
login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = 'login'

class User(UserMixin):
    def __init__(self, id, username):
        self.id = id
        self.username = username


# Fonction pour extraire les métadonnées

def get_db_connection():
    conn = sqlite3.connect('music.db')
    conn.row_factory = sqlite3.Row  # Permet d'accéder via .keys() et dict(row)
    return conn

ACOUSTID_API_KEY = "lcrAmGc8ht"  # à remplacer !

def extract_metadata(file_path):
    try:
        audio = MutagenFile(file_path, easy=True)
        titre = audio.tags.get('title', [None])[0] if audio and audio.tags else None
        artiste = audio.tags.get('artist', [None])[0] if audio and audio.tags else None
    except:
        titre, artiste = None, None

    # AcoustID fallback
    if not titre or not artiste:
        try:
            match = next(acoustid.match(ACOUSTID_API_KEY, file_path), None)
            if match:
                titre = match.get('title')
                artiste = match.get('artist')
        except:
            pass

    # Fallback nom de fichier
    if not titre:
        titre = os.path.basename(file_path).rsplit('.', 1)[0]
    if not artiste:
        artiste = "Inconnu"

    # Pochette automatique
    pochette = get_cover_art(artiste, titre)
    time.sleep(0.5)  # Respecter MusicBrainz (1 req/s max)

    return titre, artiste, pochette


def clean_duplicate_files():
    """
    Supprime toutes les entrées qui utilisent le même fichier,
    en gardant seulement la première (par ID croissant).
    """
    conn = sqlite3.connect('music.db')
    c = conn.cursor()

    # Trouver les fichiers en doublon
    c.execute('''
        SELECT fichier, COUNT(*) as count
        FROM musiques
        GROUP BY fichier
        HAVING count > 1
    ''')
    duplicates = c.fetchall()

    deleted_count = 0

    for fichier, count in duplicates:
        print(f"[Nettoyage] Fichier en doublon : {fichier} ({count} fois)")

        # Garder l'ID le plus petit (premier upload)
        c.execute('SELECT id FROM musiques WHERE fichier = ? ORDER BY id ASC LIMIT 1', (fichier,))
        keep_id = c.fetchone()[0]

        # Supprimer les autres
        c.execute('DELETE FROM musiques WHERE fichier = ? AND id != ?', (fichier, keep_id))
        deleted = c.rowcount
        deleted_count += deleted
        print(f"  → Gardé ID {keep_id}, supprimé {deleted} doublon(s)")

    conn.commit()
    conn.close()
    print(f"[Nettoyage terminé] {deleted_count} doublons supprimés.")
    return deleted_count

import requests
import time
from urllib.parse import quote




def get_cover_art(artist, title):
    """
    Retourne l'URL d'une pochette 250px via MusicBrainz + CoverArt Archive
    """
    if not artist or not title:
        return None

    try:
        # 1. Recherche sur MusicBrainz
        search_url = "https://musicbrainz.org/ws/2/recording/"
        params = {
            "query": f'artist:"{artist}" AND recording:"{title}"',
            "fmt": "json",
            "limit": 1
        }
        headers = {"User-Agent": "FreezerPlayer/1.0 ( contact@example.com )"}

        response = requests.get(search_url, params=params, headers=headers, timeout=10)
        if response.status_code != 200:
            return None

        data = response.json()
        recordings = data.get("recordings", [])
        if not recordings:
            return None

        # 2. Récupérer le release MBID
        release = recordings[0].get("releases", [{}])[0]
        release_mbid = release.get("id")
        if not release_mbid:
            return None

        # 3. URL CoverArt (250px)
        cover_url = f"https://coverartarchive.org/release/{release_mbid}/front-250.jpg"

        # Vérifier que l'image existe
        head = requests.head(cover_url, timeout=10)
        if head.status_code == 200:
            return cover_url

    except Exception as e:
        print(f"[CoverArt] Erreur pour {artist} - {title} : {e}")

    return None


@login_manager.user_loader
def load_user(user_id):
    conn = sqlite3.connect('music.db')
    c = conn.cursor()
    c.execute('SELECT id, username FROM users WHERE id = ?', (user_id,))
    user = c.fetchone()
    conn.close()
    if user:
        return User(id=user[0], username=user[1])
    return None

# Initialisation de la base de données
def init_db():
    conn = sqlite3.connect('music.db')
    c = conn.cursor()
    c.execute('''
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL
        )
    ''')


    # Dans init_db()
# → À exécuter **une seule fois** (ou supprimer `music.db` et relancer)
    c.execute('''
        CREATE TABLE IF NOT EXISTS musiques (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            titre TEXT NOT NULL,
            artiste TEXT,
            fichier TEXT NOT NULL,
            date_upload DATETIME DEFAULT CURRENT_TIMESTAMP
        )
    ''')

    c.execute('''
        CREATE TABLE IF NOT EXISTS playlists (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            nom TEXT NOT NULL,
            user_id INTEGER,
            FOREIGN KEY(user_id) REFERENCES users(id)
        )
    ''')
    c.execute('''
        CREATE TABLE IF NOT EXISTS playlist_musiques (
            playlist_id INTEGER,
            musique_id INTEGER,
            PRIMARY KEY (playlist_id, musique_id),
            FOREIGN KEY(playlist_id) REFERENCES playlists(id),
            FOREIGN KEY(musique_id) REFERENCES musiques(id)
        )
    ''')
    c.execute('''
        CREATE TABLE IF NOT EXISTS likes (
            user_id INTEGER,
            musique_id INTEGER,
            PRIMARY KEY (user_id, musique_id),
            FOREIGN KEY(user_id) REFERENCES users(id),
            FOREIGN KEY(musique_id) REFERENCES musiques(id)
        )
    ''')
    c.execute('''
        CREATE TABLE IF NOT EXISTS commentaires (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            musique_id INTEGER,
            texte TEXT NOT NULL,
            date_commentaire DATETIME DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(user_id) REFERENCES users(id),
            FOREIGN KEY(musique_id) REFERENCES musiques(id)
        )
    ''')
    # Dans init_db() ou un script séparé
    try:
        c.execute('ALTER TABLE musiques ADD CONSTRAINT unique_fichier UNIQUE (fichier)')
        print("Contrainte unique_fichier ajoutée")
    except sqlite3.OperationalError:
        print("Contrainte déjà existante ou doublons présents")
    conn.commit()
    conn.close()

init_db()

def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS

# Routes d'authentification
@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        username = request.form['username']
        password = generate_password_hash(request.form['password'])
        conn = sqlite3.connect('music.db')
        c = conn.cursor()
        try:
            c.execute('INSERT INTO users (username, password) VALUES (?, ?)', (username, password))
            conn.commit()
            return redirect(url_for('login'))
        except sqlite3.IntegrityError:
            return "Nom d'utilisateur déjà pris", 400
        finally:
            conn.close()
    return render_template('register.html')

from flask import jsonify, request

@app.route('/admin/clean-duplicates', methods=['GET', 'POST'])
@login_required
def admin_clean_duplicates():
    if not current_user.is_authenticated or current_user.id != 1:  # ID 1 = admin
        return "Accès refusé", 403

    if request.method == 'POST':
        deleted = clean_duplicate_files()
        return jsonify({"message": f"Nettoyage terminé : {deleted} doublons supprimés"})

    return '''
    <h2>Nettoyer les doublons de fichiers</h2>
    <p>Supprime toutes les musiques qui utilisent le même fichier, en gardant la première.</p>
    <form method="post">
        <button type="submit" style="background:#e74c3c; color:white; padding:10px 20px; border:none; border-radius:5px;">
            Lancer le nettoyage
        </button>
    </form>
    '''

# Route pour les musiques populaires (exemple : les plus likées)
@app.route('/api/musiques/populaires')
def get_popular_musiques():
    conn = sqlite3.connect('music.db')
    c = conn.cursor()
    c.execute('''
        SELECT musiques.*, COUNT(likes.musique_id) as nb_likes
        FROM musiques
        LEFT JOIN likes ON musiques.id = likes.musique_id
        GROUP BY musiques.id
        ORDER BY nb_likes DESC
        LIMIT 10
    ''')
    musiques = c.fetchall()
    conn.close()
    return jsonify([dict(id=row[0], titre=row[1], artiste=row[2], fichier=row[3], date_upload=row[4], nb_likes=row[5]) for row in musiques])

# Route pour les musiques récentes
@app.route('/api/musiques/recentes')
def get_recent_musiques():
    conn = sqlite3.connect('music.db')
    c = conn.cursor()
    c.execute('SELECT * FROM musiques ORDER BY date_upload DESC LIMIT 10')
    musiques = c.fetchall()
    conn.close()
    return jsonify([dict(id=row[0], titre=row[1], artiste=row[2], fichier=row[3], date_upload=row[4]) for row in musiques])

# Route pour les playlists de l'uti
@app.route('/api/playlists', methods=['GET', 'POST'])
@login_required
def api_playlists():
    conn = sqlite3.connect('music.db')
    c = conn.cursor()

    if request.method == 'POST':
        data = request.get_json()
        nom = data.get('nom')
        if not nom:
            return jsonify({"error": "Nom requis"}), 400
        c.execute('INSERT INTO playlists (nom, user_id) VALUES (?, ?)', (nom, current_user.id))
        playlist_id = c.lastrowid
        conn.commit()
        conn.close()
        return jsonify({"id": playlist_id, "nom": nom, "nb_musiques": 0}), 201

    else:
        c.execute('''
            SELECT p.id, p.nom, COUNT(pm.musique_id) as nb_musiques
            FROM playlists p
            LEFT JOIN playlist_musiques pm ON p.id = pm.playlist_id
            WHERE p.user_id = ?
            GROUP BY p.id
        ''', (current_user.id,))
        rows = c.fetchall()
        conn.close()
        return jsonify([{"id": r[0], "nom": r[1], "nb_musiques": r[2] or 0} for r in rows])

@app.route('/api/playlist/<int:playlist_id>/toggle', methods=['POST'])
@login_required
def toggle_playlist_track(playlist_id):
    musique_id = request.json.get('musique_id')
    conn = sqlite3.connect('music.db')
    c = conn.cursor()

    # Vérifier que la playlist appartient à l'utilisateur
    c.execute('SELECT 1 FROM playlists WHERE id = ? AND user_id = ?', (playlist_id, current_user.id))
    if not c.fetchone():
        conn.close()
        return jsonify({"error": "Playlist non trouvée"}), 404

    # Vérifier si déjà dans la playlist
    c.execute('SELECT 1 FROM playlist_musiques WHERE playlist_id = ? AND musique_id = ?', (playlist_id, musique_id))
    exists = c.fetchone()

    if exists:
        c.execute('DELETE FROM playlist_musiques WHERE playlist_id = ? AND musique_id = ?', (playlist_id, musique_id))
        added = False
    else:
        c.execute('INSERT INTO playlist_musiques (playlist_id, musique_id) VALUES (?, ?)', (playlist_id, musique_id))
        added = True

    conn.commit()
    conn.close()
    return jsonify({"added": added})

@app.route('/api/playlist/<int:playlist_id>', methods=['DELETE'])
@login_required
def delete_playlist(playlist_id):
    conn = sqlite3.connect('music.db')
    c = conn.cursor()
    c.execute('DELETE FROM playlists WHERE id = ? AND user_id = ?', (playlist_id, current_user.id))
    if c.rowcount == 0:
        conn.close()
        return jsonify({"error": "Non trouvée"}), 404
    conn.commit()
    conn.close()
    return jsonify({"message": "Supprimée"}), 200


# Route pour vérifier si une musique est likée
@app.route('/api/likes/check')
@login_required
def check_like():
    musique_id = request.args.get('musique_id')
    conn = sqlite3.connect('music.db')
    c = conn.cursor()
    c.execute('SELECT 1 FROM likes WHERE user_id = ? AND musique_id = ?', (current_user.id, musique_id))
    liked = c.fetchone() is not None
    conn.close()
    return jsonify({"liked": liked})

# Route pour liker/delikter une musique
@app.route('/api/likes/toggle', methods=['POST'])
@login_required
def toggle_like():
    musique_id = request.json.get('musique_id')
    conn = sqlite3.connect('music.db')
    c = conn.cursor()
    c.execute('SELECT 1 FROM likes WHERE user_id = ? AND musique_id = ?', (current_user.id, musique_id))
    if c.fetchone():
        c.execute('DELETE FROM likes WHERE user_id = ? AND musique_id = ?', (current_user.id, musique_id))
        liked = False
    else:
        c.execute('INSERT INTO likes (user_id, musique_id) VALUES (?, ?)', (current_user.id, musique_id))
        liked = True
    conn.commit()
    conn.close()
    return jsonify({"liked": liked})

# Route pour la recherche
@app.route('/api/search')
def search():
    query = request.args.get('q')
    conn = sqlite3.connect('music.db')
    c = conn.cursor()
    c.execute('''
        SELECT * FROM musiques
        WHERE titre LIKE ? OR artiste LIKE ?
        LIMIT 10
    ''', (f'%{query}%', f'%{query}%'))
    results = c.fetchall()
    conn.close()
    return jsonify([dict(id=row[0], titre=row[1], artiste=row[2], fichier=row[3], date_upload=row[4]) for row in results])
@app.route('/library')
@login_required
def library():
    return render_template('library.html')

@app.route('/api/musiques')
def get_all_musiques():
    conn = get_db_connection()
    c = conn.cursor()
    c.execute('''
        SELECT id, titre, artiste, fichier, pochette
        FROM musiques
        ORDER BY id DESC
    ''')
    rows = c.fetchall()
    conn.close()
    return jsonify([dict(row) for row in rows])


# Route pour les détails d'une playlist
@app.route('/playlist/<int:playlist_id>')
@login_required
def playlist_detail(playlist_id):
    conn = sqlite3.connect('music.db')
    conn.row_factory = sqlite3.Row  # ← Clé magique !
    c = conn.cursor()

    c.execute('SELECT * FROM playlists WHERE id = ? AND user_id = ?', (playlist_id, current_user.id))
    playlist = c.fetchone()
    if not playlist:
        conn.close()
        return "Playlist non trouvée", 404

    c.execute('''
        SELECT musiques.* FROM musiques
        JOIN playlist_musiques ON musiques.id = playlist_musiques.musique_id
        WHERE playlist_musiques.playlist_id = ?
    ''', (playlist_id,))
    musiques = c.fetchall()

    conn.close()

    # Convertir en liste de dicts
    musiques = [dict(m) for m in musiques]
    playlist = dict(playlist)

    return render_template('playlist_detail.html', playlist=playlist, musiques=musiques)



@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']
        conn = sqlite3.connect('music.db')
        c = conn.cursor()
        c.execute('SELECT id, username, password FROM users WHERE username = ?', (username,))
        user = c.fetchone()
        conn.close()
        if user and check_password_hash(user[2], password):
            user_obj = User(id=user[0], username=user[1])
            login_user(user_obj)
            return redirect(url_for('index'))
        else:
            return "Identifiants invalides", 401
    return render_template('login.html')

@app.route('/logout')
@login_required
def logout():
    logout_user()
    return redirect(url_for('index'))

# Routes principales
@app.route('/')
def index():
    return render_template('index.html')

import uuid
import os
import sqlite3
from werkzeug.utils import secure_filename

@app.route('/upload', methods=['POST'])
@login_required
def upload_file():
    if 'musiques' not in request.files:
        return jsonify({"error": "Aucun fichier"}), 400

    files = request.files.getlist('musiques')
    if not files or files[0].filename == '':
        return jsonify({"error": "Aucun fichier sélectionné"}), 400

    results = []
    uploaded = 0
    total = len([f for f in files if f.filename != ''])  # Ignorer les vides

    for file in files:
        if file.filename == '':
            continue

        if not allowed_file(file.filename):
            results.append({"filename": file.filename, "error": "Extension non autorisée"})
            continue

        # Nom sécurisé + UUID
        filename = secure_filename(file.filename)
        name, ext = os.path.splitext(filename)
        filename = f"{name}_{uuid.uuid4().hex}{ext}"
        file_path = os.path.join(app.config['UPLOAD_FOLDER'], filename)
        os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)
        file.save(file_path)

        # Métadonnées + pochette
        titre, artiste, pochette = extract_metadata(file_path)
        titre = titre or "Titre inconnu"
        artiste = artiste or "Artiste inconnu"

        # DB
        try:
            conn = sqlite3.connect('music.db')
            c = conn.cursor()
            c.execute('''
                INSERT INTO musiques (titre, artiste, fichier, pochette)
                VALUES (?, ?, ?, ?)
            ''', (titre, artiste, filename, pochette))
            conn.commit()
            uploaded += 1
            results.append({"filename": file.filename, "success": True, "titre": titre, "artiste": artiste})
        except Exception as e:
            os.remove(file_path)  # Supprimer si erreur DB
            results.append({"filename": file.filename, "error": str(e)})
        finally:
            conn.close()

    return jsonify({
        "message": f"{uploaded}/{total} uploadés",
        "results": results
    }), 200


@app.route('/musiques', methods=['GET'])
def get_musiques():
    conn = sqlite3.connect('music.db')
    c = conn.cursor()
    c.execute('SELECT * FROM musiques')
    musiques = c.fetchall()
    conn.close()
    return jsonify([dict(id=row[0], titre=row[1], artiste=row[2], fichier=row[3], date_upload=row[4]) for row in musiques])

@app.route('/uploads/<filename>')
def uploaded_file(filename):
    return send_from_directory(app.config['UPLOAD_FOLDER'], filename)

# Routes playlists
@app.route('/playlists', methods=['GET', 'POST'])
@login_required
def playlists():
    if request.method == 'POST':
        nom = request.form['nom']
        conn = sqlite3.connect('music.db')
        c = conn.cursor()
        c.execute('INSERT INTO playlists (nom, user_id) VALUES (?, ?)', (nom, current_user.id))
        conn.commit()
        conn.close()
        return redirect(url_for('index'))
    else:
        conn = sqlite3.connect('music.db')
        c = conn.cursor()
        c.execute('SELECT * FROM playlists WHERE user_id = ?', (current_user.id,))
        playlists = c.fetchall()
        conn.close()
        return jsonify([dict(id=row[0], nom=row[1], user_id=row[2]) for row in playlists]) and render_template('playlists.html')

@app.route('/playlist/<int:playlist_id>/add', methods=['POST'])
@login_required
def add_to_playlist(playlist_id):
    musique_id = request.json['musique_id']
    conn = sqlite3.connect('music.db')
    c = conn.cursor()
    c.execute('INSERT INTO playlist_musiques (playlist_id, musique_id) VALUES (?, ?)', (playlist_id, musique_id))
    conn.commit()
    conn.close()
    return jsonify({'message': 'Musique ajoutée à la playlist !'}), 201

# Routes likes et commentaires
@app.route('/like/<int:musique_id>', methods=['POST'])
@login_required
def like(musique_id):
    conn = sqlite3.connect('music.db')
    c = conn.cursor()
    c.execute('INSERT OR IGNORE INTO likes (user_id, musique_id) VALUES (?, ?)', (current_user.id, musique_id))
    conn.commit()
    conn.close()
    return jsonify({'message': 'Like ajouté !'}), 201

@app.route('/comment/<int:musique_id>', methods=['POST'])
@login_required
def comment(musique_id):
    texte = request.json['texte']
    conn = sqlite3.connect('music.db')
    c = conn.cursor()
    c.execute('INSERT INTO commentaires (user_id, musique_id, texte) VALUES (?, ?, ?)', (current_user.id, musique_id, texte))
    conn.commit()
    conn.close()
    return jsonify({'message': 'Commentaire ajouté !'}), 201

@app.route('/musique/<int:musique_id>/comments', methods=['GET'])
def get_comments(musique_id):
    conn = sqlite3.connect('music.db')
    c = conn.cursor()
    c.execute('''
        SELECT commentaires.texte, users.username, commentaires.date_commentaire
        FROM commentaires
        JOIN users ON commentaires.user_id = users.id
        WHERE commentaires.musique_id = ?
    ''', (musique_id,))
    comments = c.fetchall()
    conn.close()
    return jsonify([dict(texte=row[0], username=row[1], date=row[2]) for row in comments])

if __name__ == '__main__':
    os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)  # Utilise app.config
    app.run(host='0.0.0.0', port=5000, debug=False)  # debug=False en prod
