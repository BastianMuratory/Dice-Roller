"""Dés JDR (Alien et Donjons & Dragons) : serveur de la table pour jouer à plusieurs.

Lancer :   python app.py
Partager : cloudflared tunnel --url http://localhost:8000

Le serveur garde l'état partagé (détecteur de mouvement et table virtuelle)
en mémoire et dans donnees.json, pour qu'un redémarrage ne perde rien.
"""

import hashlib
import hmac
import json
import os
import random
import re
import secrets
import threading
import time
from pathlib import Path

from flask import Flask, jsonify, request, send_from_directory

ICI = Path(__file__).resolve().parent
STATIQUE = ICI / "static"
FICHIER_DONNEES = ICI / "donnees.json"
FICHIER_MDP = ICI / "mot_de_passe_mj.txt"

PORT = int(os.environ.get("PORT", "8000"))
HOTE = os.environ.get("HOST", "127.0.0.1")

MAX_JETS = 15          # jets gardés par joueur
MAX_JOUEURS = 30       # places à la table
MAX_POINTS = 12        # points sur le détecteur
TYPES_JETS = {"j", "f", "p", "d", "r", "x"}  # Alien : jet, forcé, panique, D6, ressources ; x : D&D
FACES_DND = {4, 6, 8, 10, 12, 20}

app = Flask(__name__, static_folder=None)
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024

verrou = threading.Lock()
etat = {"v": 1, "detecteur": {"n": 0, "pts": []}, "joueurs": {}}
jetons_mj = set()


# ---------------------------------------------------------------- mot de passe

def lire_mot_de_passe():
    """Variable d'environnement MJ_PASSWORD, sinon mot_de_passe_mj.txt, sinon on en crée un."""
    mdp = os.environ.get("MJ_PASSWORD", "").strip()
    if mdp:
        return mdp, "variable MJ_PASSWORD"
    if FICHIER_MDP.exists():
        mdp = FICHIER_MDP.read_text(encoding="utf-8").strip()
        if mdp:
            return mdp, FICHIER_MDP.name
    mdp = secrets.token_urlsafe(8)
    FICHIER_MDP.write_text(mdp + "\n", encoding="utf-8")
    return mdp, FICHIER_MDP.name + " (créé automatiquement)"


MOT_DE_PASSE, SOURCE_MDP = lire_mot_de_passe()


# ---------------------------------------------------------------- outils

def maintenant_ms():
    return int(time.time() * 1000)


def hacher(jeton):
    return hashlib.sha256(jeton.encode("utf-8")).hexdigest()


CARACTERES_INVISIBLES = re.compile(
    "[\u0000-\u001f\u007f\u00ad\u200b-\u200f\u202a-\u202e\u2060-\u2069\ufeff]"
)


def nettoyer_nom(valeur):
    texte = CARACTERES_INVISIBLES.sub("", str(valeur or ""))
    return re.sub(r"\s+", " ", texte).strip()[:20]


def entier(valeur, mini, maxi, defaut=0):
    if isinstance(valeur, bool):
        return defaut
    try:
        n = int(float(valeur))
    except (TypeError, ValueError):
        return defaut
    return max(mini, min(maxi, n))


def des(liste):
    if not isinstance(liste, list):
        return []
    sortie = []
    for v in liste[:30]:
        n = entier(v, 0, 7)
        if 1 <= n <= 6:
            sortie.append(n)
    return sortie


def nettoyer_jet_dnd(jet):
    """Jet D&D : d = [[faces, valeur, gardé 0/1], ...], m = modificateur, a = -1/0/1."""
    lignes = jet.get("d")
    if not isinstance(lignes, list):
        return None
    des_dnd = []
    for ligne in lignes[:40]:
        if not isinstance(ligne, list) or len(ligne) < 2:
            continue
        faces = entier(ligne[0], 0, 100)
        valeur = entier(ligne[1], 0, 100)
        garde = 1 if len(ligne) < 3 or ligne[2] else 0
        if faces in FACES_DND and 1 <= valeur <= faces:
            des_dnd.append([faces, valeur, garde])
    if not des_dnd:
        return None
    return {"k": "x", "d": des_dnd, "m": entier(jet.get("m"), -20, 50), "a": entier(jet.get("a"), -1, 1)}


def nettoyer_jet(jet):
    if not isinstance(jet, dict) or jet.get("k") not in TYPES_JETS:
        return None
    if jet["k"] == "x":
        return nettoyer_jet_dnd(jet)
    propre = {
        "k": jet["k"],
        "b": des(jet.get("b")),
        "s": des(jet.get("s")),
        "v": entier(jet.get("v"), 0, 99),
        "w": entier(jet.get("w"), 0, 99),
    }
    if propre["k"] in ("p", "d") and not propre["b"]:
        return None
    if not propre["b"] and not propre["s"]:
        return None
    return propre


def sauver():
    """À appeler avec le verrou. Écriture atomique : fichier temporaire puis remplacement."""
    temporaire = FICHIER_DONNEES.with_suffix(".tmp")
    temporaire.write_text(json.dumps(etat, ensure_ascii=False), encoding="utf-8")
    os.replace(temporaire, FICHIER_DONNEES)


def changer():
    """À appeler avec le verrou, après chaque modification."""
    etat["v"] += 1
    sauver()


def charger():
    if not FICHIER_DONNEES.exists():
        return
    try:
        donnees = json.loads(FICHIER_DONNEES.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        print("donnees.json illisible : on repart d'une table vide.")
        return
    if isinstance(donnees, dict):
        etat["v"] = entier(donnees.get("v"), 1, 10**12, 1) + 1
        if isinstance(donnees.get("detecteur"), dict):
            etat["detecteur"] = donnees["detecteur"]
        if isinstance(donnees.get("joueurs"), dict):
            etat["joueurs"] = donnees["joueurs"]


def vue_publique():
    """Ce que voient les joueurs : jamais les jetons."""
    joueurs = [
        {"id": pid, "name": j.get("name", ""), "at": j.get("at", 0), "rolls": j.get("rolls", [])}
        for pid, j in etat["joueurs"].items()
    ]
    return {"v": etat["v"], "tracker": etat["detecteur"], "joueurs": joueurs}


def joueur_verifie(donnees):
    """Renvoie (id, joueur) si l'id et le jeton correspondent, sinon (None, None)."""
    pid = str(donnees.get("id") or "")[:40]
    jeton = str(donnees.get("tok") or "")[:100]
    joueur = etat["joueurs"].get(pid)
    if joueur and jeton and hmac.compare_digest(joueur.get("tok", ""), hacher(jeton)):
        return pid, joueur
    return None, None


def mj_verifie():
    jeton = request.headers.get("X-MJ", "")[:100]
    return bool(jeton) and hacher(jeton) in jetons_mj


def erreur(message, code):
    return jsonify({"erreur": message}), code


def corps():
    donnees = request.get_json(silent=True)
    return donnees if isinstance(donnees, dict) else {}


# ---------------------------------------------------------------- pages

@app.after_request
def entetes(reponse):
    reponse.headers["X-Content-Type-Options"] = "nosniff"
    reponse.headers["Referrer-Policy"] = "no-referrer"
    reponse.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self' 'unsafe-inline'; "
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
        "font-src https://fonts.gstatic.com; img-src 'self' data:; connect-src 'self'"
    )
    if request.path.startswith("/api/"):
        reponse.headers["Cache-Control"] = "no-store"
    return reponse


@app.get("/")
def accueil():
    reponse = send_from_directory(STATIQUE, "index.html")
    reponse.headers["Cache-Control"] = "no-cache"
    return reponse


# ---------------------------------------------------------------- API joueurs

@app.get("/api/etat")
def api_etat():
    version = entier(request.args.get("v"), 0, 10**12)
    with verrou:
        if version == etat["v"]:
            return jsonify({"v": etat["v"], "same": True})
        return jsonify(vue_publique())


@app.post("/api/rejoindre")
def api_rejoindre():
    donnees = corps()
    nom = nettoyer_nom(donnees.get("name"))
    if not nom:
        return erreur("Pseudo manquant.", 400)
    with verrou:
        pid, joueur = joueur_verifie(donnees)
        jeton = None
        if not joueur:
            if len(etat["joueurs"]) >= MAX_JOUEURS:
                # Place libérée : on retire le joueur le moins récent.
                ancien = min(etat["joueurs"], key=lambda k: etat["joueurs"][k].get("at", 0))
                del etat["joueurs"][ancien]
            pid = secrets.token_hex(8)
            jeton = secrets.token_urlsafe(24)
            joueur = {"tok": hacher(jeton), "rolls": []}
            etat["joueurs"][pid] = joueur
        joueur["name"] = nom
        joueur["at"] = maintenant_ms()
        changer()
    return jsonify({"id": pid, "tok": jeton or str(donnees.get("tok")), "name": nom})


@app.post("/api/jet")
def api_jet():
    donnees = corps()
    jet = nettoyer_jet(donnees.get("jet"))
    if not jet:
        return erreur("Jet invalide.", 400)
    with verrou:
        pid, joueur = joueur_verifie(donnees)
        if not joueur:
            return erreur("Place à la table inconnue.", 403)
        jet["at"] = maintenant_ms()
        joueur["rolls"] = [jet] + list(joueur.get("rolls", []))[: MAX_JETS - 1]
        joueur["at"] = jet["at"]
        changer()
    return jsonify({"ok": True})


# ---------------------------------------------------------------- API MJ

@app.post("/api/mj/connexion")
def api_mj_connexion():
    mdp = str(corps().get("password") or "")
    if not hmac.compare_digest(mdp.encode("utf-8"), MOT_DE_PASSE.encode("utf-8")):
        time.sleep(1)  # ralentit les essais au hasard
        return erreur("Mot de passe incorrect.", 403)
    jeton = secrets.token_urlsafe(24)
    with verrou:
        jetons_mj.add(hacher(jeton))
    return jsonify({"tok": jeton})


@app.post("/api/mj/verifier")
def api_mj_verifier():
    return jsonify({"ok": mj_verifie()})


@app.post("/api/mj/deconnexion")
def api_mj_deconnexion():
    jeton = request.headers.get("X-MJ", "")[:100]
    with verrou:
        jetons_mj.discard(hacher(jeton))
    return jsonify({"ok": True})


@app.post("/api/mj/detecteur")
def api_mj_detecteur():
    if not mj_verifie():
        return erreur("Réservé au MJ.", 403)
    n = entier(corps().get("n"), 0, MAX_POINTS)
    points = [
        {"a": round(random.uniform(-58, 58), 1), "r": round(random.uniform(0.12, 0.95), 2)}
        for _ in range(n)
    ]
    with verrou:
        etat["detecteur"] = {"n": n, "pts": points}
        changer()
    return jsonify({"ok": True, "n": n})


@app.post("/api/mj/vider")
def api_mj_vider():
    if not mj_verifie():
        return erreur("Réservé au MJ.", 403)
    with verrou:
        for joueur in etat["joueurs"].values():
            joueur["rolls"] = []
        changer()
    return jsonify({"ok": True})


# ---------------------------------------------------------------- lancement

def main():
    charger()
    print()
    print("  Dés JDR (Alien / Donjons & Dragons) : serveur prêt")
    print(f"  Sur cet ordinateur : http://localhost:{PORT}")
    print(f"  Mot de passe MJ    : {MOT_DE_PASSE}   (source : {SOURCE_MDP})")
    print(f"  Pour partager      : cloudflared tunnel --url http://localhost:{PORT}")
    print("  Lien direct vers un jeu : ajoute ?jeu=alien ou ?jeu=dnd au lien")
    print("  Arrêt               : Ctrl+C")
    print()
    try:
        from waitress import serve
    except ImportError:
        app.run(host=HOTE, port=PORT, threaded=True)
    else:
        serve(app, host=HOTE, port=PORT, threads=16)


if __name__ == "__main__":
    main()
