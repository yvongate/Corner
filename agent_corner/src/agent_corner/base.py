"""Base SQLite. Tout ce qui concerne le deroule d'un match est limite a la 1re mi-temps."""
import json
import sqlite3

from . import reglages

SCHEMA = """
CREATE TABLE IF NOT EXISTS matches (
    id TEXT PRIMARY KEY,
    league TEXT NOT NULL, season TEXT NOT NULL, round TEXT,
    start_time TEXT NOT NULL,
    home_id TEXT, home TEXT, away_id TEXT, away TEXT,
    home_goals INTEGER, away_goals INTEGER,  -- score final (sert au classement a date)
    home_goals_2h INTEGER, away_goals_2h INTEGER,
    ck1_home INTEGER, ck1_away INTEGER,      -- corners 1re mi-temps (NULL = non publies)
    stats TEXT,                              -- {periode: {stat: [domicile, exterieur]}}
    fetched INTEGER NOT NULL DEFAULT 0,      -- 3 = complet
    fetched_at TEXT
);
CREATE INDEX IF NOT EXISTS ix_league_time ON matches(league, start_time);

CREATE TABLE IF NOT EXISTS events (          -- 1re mi-temps uniquement
    match_id TEXT NOT NULL, n INTEGER NOT NULL,
    side TEXT, minute INTEGER, minute_text TEXT, type TEXT, reason TEXT,
    player_id TEXT, player TEXT, home_score INTEGER, away_score INTEGER,
    PRIMARY KEY (match_id, n)
);
CREATE TABLE IF NOT EXISTS lineups (
    match_id TEXT NOT NULL, side TEXT NOT NULL, formation TEXT, coach_id TEXT, coach TEXT,
    PRIMARY KEY (match_id, side)
);
CREATE TABLE IF NOT EXISTS lineup_players (  -- joueurs ayant joue en 1re mi-temps
    match_id TEXT NOT NULL, side TEXT NOT NULL, player_id TEXT NOT NULL, player TEXT,
    position INTEGER,                        -- ordre sur le terrain (0 = gardien), NULL si entre en jeu
    minute_in INTEGER NOT NULL,              -- 0 = titulaire
    minute_out INTEGER,                      -- NULL = encore en jeu a la pause
    PRIMARY KEY (match_id, player_id)
);
CREATE TABLE IF NOT EXISTS comments (        -- 1re mi-temps uniquement, texte brut
    match_id TEXT NOT NULL, n INTEGER NOT NULL,
    minute INTEGER, minute_text TEXT, clock TEXT, icon TEXT, text TEXT,
    PRIMARY KEY (match_id, n)
);
CREATE TABLE IF NOT EXISTS absents (
    match_id TEXT NOT NULL, side TEXT NOT NULL, player_id TEXT, player TEXT,
    reason TEXT, unsure INTEGER
);
CREATE INDEX IF NOT EXISTS ix_absents ON absents(match_id);

CREATE TABLE IF NOT EXISTS seuils (
    league TEXT, season TEXT, seuil REAL NOT NULL, fixe_le TEXT NOT NULL,
    PRIMARY KEY (league, season)
);
CREATE TABLE IF NOT EXISTS avis (            -- une ligne par role et par match
    match_id TEXT NOT NULL, role TEXT NOT NULL, ia TEXT NOT NULL, decision TEXT NOT NULL,
    proba REAL NOT NULL, raison TEXT NOT NULL, etapes TEXT NOT NULL, le TEXT NOT NULL,
    PRIMARY KEY (match_id, role)
);
CREATE TABLE IF NOT EXISTS fiches (          -- etude d'une equipe, valable jusqu'a son prochain match
    team_id TEXT NOT NULL, dernier_match TEXT NOT NULL, equipe TEXT NOT NULL, ia TEXT NOT NULL,
    fiche TEXT NOT NULL, le TEXT NOT NULL,
    PRIMARY KEY (team_id, dernier_match)
);
CREATE TABLE IF NOT EXISTS autopsies (       -- un OUI rate, etudie une seule fois
    match_id TEXT PRIMARY KEY, ia TEXT NOT NULL, autopsie TEXT NOT NULL, le TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS rejeux (          -- matchs passes refaits a l'aveugle : pour les lecons, jamais pour le bilan
    match_id TEXT PRIMARY KEY, autopsie TEXT, le TEXT NOT NULL       -- autopsie : NULL si reussi
);
CREATE TABLE IF NOT EXISTS avant_matchs (    -- article de Flashscore lu par les IA ; le site l'efface apres le match
    match_id TEXT PRIMARY KEY, publie_le TEXT NOT NULL, texte TEXT NOT NULL, lu_le TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS demandes (        -- une ligne par analyse demandee au bot
    league TEXT NOT NULL, le TEXT NOT NULL, etat TEXT NOT NULL, duree_s INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS choix (           -- les meilleurs matchs du jour, tous championnats ; jamais remplaces
    jour TEXT NOT NULL, match_id TEXT NOT NULL,
    PRIMARY KEY (jour, match_id)
);
CREATE TABLE IF NOT EXISTS essais (          -- reponse du second calcul (calcul/essai.py) : pour comparer, jamais pour decider
    match_id TEXT PRIMARY KEY, league TEXT NOT NULL, season TEXT NOT NULL,
    proba REAL NOT NULL, seuil REAL NOT NULL, decision TEXT NOT NULL, enregistre_le TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS predictions (
    match_id TEXT PRIMARY KEY, league TEXT NOT NULL, start_time TEXT NOT NULL,
    home TEXT, away TEXT, proba REAL NOT NULL, reference REAL NOT NULL, attendu REAL,
    seuil REAL NOT NULL, decision TEXT NOT NULL, motif TEXT, enregistre_le TEXT NOT NULL,
    retire_le TEXT, raison_retrait TEXT,     -- OUI transforme en JE PASSE
    alertes TEXT, avis TEXT, avis_raison TEXT, avis_le TEXT,  -- avis : GARDER ou PASSER
    lecons INTEGER                           -- lecons lues avant la decision ; NULL = avant le fichier des lecons
);
"""


def connect():
    reglages.DATA.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(reglages.DATA / "corner.db", timeout=60)
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
    if "lecons" not in [r["name"] for r in con.execute("PRAGMA table_info(predictions)")]:    # base d'avant les lecons
        try:
            con.execute("ALTER TABLE predictions ADD COLUMN lecons INTEGER")
        except sqlite3.OperationalError as e:
            if "duplicate column" not in str(e):      # ajoutee au meme moment par un autre fil
                raise
    return con


def load(con, league):
    """Matchs joues d'UN championnat, du plus ancien au plus recent."""
    out = []
    for r in con.execute("SELECT * FROM matches WHERE league=? ORDER BY start_time, id", (league,)):
        d = dict(r)
        d["stats"] = json.loads(d["stats"]) if d["stats"] else {}
        out.append(d)
    return out
