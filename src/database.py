"""
database.py — Couche d'accès SQLite (aiosqlite, async)

Responsabilités :
- Initialisation du schéma (CREATE TABLE IF NOT EXISTS)
- Fonctions d'insertion : relevés, alertes, rapports
- Fonctions de lecture : dashboard, historique, alertes en cours
- Purge automatique selon la politique de rétention
"""

import hashlib
import json
import logging
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

import sqlite3

import aiosqlite

logger = logging.getLogger(__name__)

DB_PATH = Path(__file__).parent.parent / "haccp.db"

# DLC (en jours) appliquée aux produits transformés sur place :
# cuisson, refroidissement, fabrication HACCP. Règle métier non modifiable.
DLC_JOURS_TRANSFORMATION = 3

# ---------------------------------------------------------------------------
# Schéma
# ---------------------------------------------------------------------------

SCHEMA_SQL = """
PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

-- ===========================================================================
-- PHASE 1 — Tables existantes
-- ===========================================================================

CREATE TABLE IF NOT EXISTS boutiques (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    nom        TEXT NOT NULL,
    adresse    TEXT,
    siret      TEXT,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS enceintes (
    id                    INTEGER PRIMARY KEY AUTOINCREMENT,
    boutique_id           INTEGER NOT NULL,
    nom                   TEXT NOT NULL,
    type                  TEXT NOT NULL,
    sonde_zigbee_id       TEXT,
    seuil_temp_min        REAL    DEFAULT 0.0,
    seuil_temp_max        REAL    DEFAULT 4.0,
    seuil_hum_max         REAL    DEFAULT 90.0,
    delai_alerte_minutes         INTEGER DEFAULT 30,
    delai_perte_signal_minutes   INTEGER DEFAULT 720,
    actif                 BOOLEAN DEFAULT 1,
    created_at            DATETIME DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(boutique_id, nom),
    FOREIGN KEY (boutique_id) REFERENCES boutiques(id)
);

CREATE TABLE IF NOT EXISTS releves (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    enceinte_id    INTEGER NOT NULL,
    temperature    REAL    NOT NULL,
    humidite       REAL,
    batterie       INTEGER,
    qualite_signal INTEGER,
    horodatage     DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (enceinte_id) REFERENCES enceintes(id)
);

CREATE INDEX IF NOT EXISTS idx_releves_enceinte_date
    ON releves(enceinte_id, horodatage);

CREATE TABLE IF NOT EXISTS alertes (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    enceinte_id INTEGER NOT NULL,
    type        TEXT    NOT NULL,
    valeur      REAL,
    seuil       REAL,
    debut       DATETIME NOT NULL,
    fin         DATETIME,
    notifie     BOOLEAN  DEFAULT 0,
    created_at  DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (enceinte_id) REFERENCES enceintes(id)
);

CREATE TABLE IF NOT EXISTS destinataires (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    nom       TEXT NOT NULL,
    email     TEXT,
    telephone TEXT,
    actif     BOOLEAN DEFAULT 1
);

CREATE TABLE IF NOT EXISTS rapports (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    boutique_id INTEGER NOT NULL,
    type        TEXT    NOT NULL,
    date_debut  DATE    NOT NULL,
    date_fin    DATE    NOT NULL,
    conforme    BOOLEAN,
    fichier_path TEXT,
    sha256      TEXT,
    created_at  DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (boutique_id) REFERENCES boutiques(id)
);

-- ===========================================================================
-- PHASE 2 — Module DLC / Étiquettes
-- ===========================================================================

CREATE TABLE IF NOT EXISTS produits (
    id                       INTEGER PRIMARY KEY AUTOINCREMENT,
    boutique_id              INTEGER NOT NULL DEFAULT 1,
    nom                      TEXT    NOT NULL,
    code_unique              TEXT    UNIQUE,
    espece                   TEXT,
    etape                    INTEGER,
    coupe_niveau             TEXT,
    conditionnement          TEXT    DEFAULT 'SOUS_VIDE',
    categorie                TEXT    NOT NULL DEFAULT 'matiere_premiere',
    dlc_jours                INTEGER NOT NULL DEFAULT 0,
    temperature_conservation TEXT    NOT NULL DEFAULT '0°C à +4°C',
    format_etiquette         TEXT    DEFAULT 'standard_60x40',
    type_produit             TEXT    NOT NULL DEFAULT 'brut',
    actif                    BOOLEAN DEFAULT 1,
    created_at               DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (boutique_id) REFERENCES boutiques(id)
);

CREATE TABLE IF NOT EXISTS regles_dlc (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    boutique_id INTEGER NOT NULL,
    categorie   TEXT    NOT NULL,
    dlc_jours   INTEGER NOT NULL,
    note        TEXT,
    UNIQUE(boutique_id, categorie),
    FOREIGN KEY (boutique_id) REFERENCES boutiques(id)
);

CREATE TABLE IF NOT EXISTS etiquettes_generees (
    id                       INTEGER PRIMARY KEY AUTOINCREMENT,
    boutique_id              INTEGER NOT NULL,
    produit_id               INTEGER,
    produit_nom              TEXT    NOT NULL,
    type_date                TEXT    NOT NULL,
    date_etiquette           DATE    NOT NULL,
    dlc                      DATE    NOT NULL,
    temperature_conservation TEXT,
    operateur                TEXT    NOT NULL,
    numero_lot               TEXT    NOT NULL,
    lot_type                 TEXT    NOT NULL,
    info_complementaire      TEXT,
    mode_impression          TEXT    NOT NULL DEFAULT 'manuel',
    source_type              TEXT,
    source_id                INTEGER,
    imprime_at               DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (boutique_id) REFERENCES boutiques(id),
    FOREIGN KEY (produit_id)  REFERENCES produits(id)
);

CREATE INDEX IF NOT EXISTS idx_etiquettes_boutique_date
    ON etiquettes_generees(boutique_id, imprime_at);

CREATE INDEX IF NOT EXISTS idx_etiquettes_dlc
    ON etiquettes_generees(boutique_id, dlc);

-- ===========================================================================
-- PHASE 2 — Module Réception
-- ===========================================================================

CREATE TABLE IF NOT EXISTS fournisseurs (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    boutique_id          INTEGER NOT NULL,
    nom                  TEXT    NOT NULL,
    email_commercial     TEXT,
    telephone            TEXT,
    adresse              TEXT,
    conditions_paiement  TEXT,
    nom_commercial        TEXT,
    delai_paiement_jours  INTEGER,
    jours_livraison       TEXT,    -- JSON array ["lundi","mercredi",...]
    rythme_livraison      TEXT,    -- 'A-B' | 'A-C' | 'A-D'
    heure_limite_commande TEXT,    -- "12:00"
    heure_livraison       TEXT,    -- "08:00"
    commentaire           TEXT,
    actif                 BOOLEAN DEFAULT 1,
    FOREIGN KEY (boutique_id) REFERENCES boutiques(id)
);

CREATE TABLE IF NOT EXISTS receptions (
    id                       INTEGER PRIMARY KEY AUTOINCREMENT,
    personnel_id             INTEGER NOT NULL,
    date_reception           DATE    DEFAULT CURRENT_DATE,
    heure_reception          TEXT    NOT NULL,
    temperature_camion       REAL,
    proprete_camion          TEXT    DEFAULT 'satisfaisant',
    proprete_photo_filename  TEXT,
    camion_conforme          INTEGER DEFAULT 1,
    fournisseur_principal_id INTEGER,
    photo_bl_filename        TEXT,
    numero_bon_livraison     TEXT,
    commentaire              TEXT,
    conformite_globale       TEXT    DEFAULT 'conforme',
    livraison_refusee        INTEGER DEFAULT 0,
    information_ddpp         INTEGER DEFAULT 0,
    commentaire_nc           TEXT,
    statut                   TEXT    DEFAULT 'en_cours',
    created_at               DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (personnel_id)             REFERENCES personnel(id),
    FOREIGN KEY (fournisseur_principal_id) REFERENCES fournisseurs(id)
);

CREATE INDEX IF NOT EXISTS idx_receptions_date
    ON receptions(date_reception);

CREATE TABLE IF NOT EXISTS reception_lignes (
    id                        INTEGER PRIMARY KEY AUTOINCREMENT,
    reception_id              INTEGER NOT NULL,
    produit_id                INTEGER,
    catalogue_fournisseur_id  INTEGER,
    fournisseur_id            INTEGER,
    fournisseur_nom           TEXT,
    numero_lot                TEXT,
    dlc                       DATE,
    dluo                      DATE,
    date_abattage             DATE,
    origine                   TEXT    DEFAULT 'France',
    poids_kg                  REAL,
    -- Prix lu sur le BL à la réception. RÔLE INDICATIF (aide saisie / contrôle visuel
    -- de l'écart vs catalogue), PAS la vérité comptable : celle-ci reste la facture.
    -- prix_unitaire_ht = tel qu'écrit (unité = celle du catalogue/BL) ; montant_ht non calculé d'office.
    prix_unitaire_ht          REAL,
    montant_ht                REAL,
    temperature_reception     REAL,
    temperature_conforme      INTEGER,
    temperature_coeur         REAL,
    couleur_conforme          INTEGER DEFAULT 1,
    couleur_observation       TEXT,
    consistance_conforme      INTEGER DEFAULT 1,
    consistance_observation   TEXT,
    exsudat_conforme          INTEGER DEFAULT 1,
    exsudat_observation       TEXT,
    odeur_conforme            INTEGER DEFAULT 1,
    odeur_observation         TEXT,
    ph_valeur                 REAL,
    ph_conforme               INTEGER,
    conforme                  INTEGER DEFAULT 1,
    lot_interne               INTEGER DEFAULT 0,
    -- v7.6 — exclusion manuelle de la liste "À cuire" (Hub), sans toucher au
    -- catalogue ni au stock. Cf. migration v7.6 pour les bases existantes.
    exclu_cuisson_auto        INTEGER NOT NULL DEFAULT 0,
    exclu_cuisson_auto_motif  TEXT,
    created_at                DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (reception_id)             REFERENCES receptions(id),
    FOREIGN KEY (produit_id)               REFERENCES produits(id),
    FOREIGN KEY (catalogue_fournisseur_id) REFERENCES catalogue_fournisseur(id),
    FOREIGN KEY (fournisseur_id)           REFERENCES fournisseurs(id)
);

CREATE TABLE IF NOT EXISTS fiches_incident (
    id                         INTEGER PRIMARY KEY AUTOINCREMENT,
    reception_id               INTEGER NOT NULL,
    reception_ligne_id         INTEGER,
    date_incident              DATE    DEFAULT CURRENT_DATE,
    heure_incident             TEXT    NOT NULL,
    fournisseur_id             INTEGER,
    produit_id                 INTEGER,
    numero_lot                 TEXT,
    nature_probleme            TEXT    NOT NULL,
    description                TEXT,
    action_immediate           TEXT    NOT NULL,
    livreur_present            INTEGER NOT NULL DEFAULT 0,
    signature_livreur_filename TEXT,
    etiquette_reprise_imprimee INTEGER DEFAULT 0,
    action_corrective          TEXT,
    suivi                      TEXT,
    statut                     TEXT    DEFAULT 'ouverte',
    cloturee_par               INTEGER,
    cloturee_le                DATETIME,
    created_at                 DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (reception_id)       REFERENCES receptions(id),
    FOREIGN KEY (reception_ligne_id) REFERENCES reception_lignes(id),
    FOREIGN KEY (fournisseur_id)     REFERENCES fournisseurs(id),
    FOREIGN KEY (produit_id)         REFERENCES produits(id),
    FOREIGN KEY (cloturee_par)       REFERENCES personnel(id)
);

CREATE TABLE IF NOT EXISTS non_conformites_fournisseur (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    boutique_id         INTEGER NOT NULL,
    reception_id        INTEGER,
    reception_ligne_id  INTEGER,
    operateur           TEXT    NOT NULL,
    date_livraison      DATE,
    fournisseur_nom     TEXT,
    produits            TEXT,
    date_fabrication    DATE,
    dlc                 DATE,
    nombre_barquettes   INTEGER,
    nature_nc           TEXT,
    commentaires        TEXT,
    refuse_livraison    BOOLEAN DEFAULT 0,
    nc_apres_livraison  BOOLEAN DEFAULT 0,
    info_ddpp           BOOLEAN DEFAULT 0,
    created_at          DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (boutique_id)        REFERENCES boutiques(id),
    FOREIGN KEY (reception_id)       REFERENCES receptions(id),
    FOREIGN KEY (reception_ligne_id) REFERENCES reception_lignes(id)
);

-- ===========================================================================
-- PHASE 2 — Module Tâches HACCP
-- ===========================================================================

CREATE TABLE IF NOT EXISTS personnel (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    boutique_id INTEGER NOT NULL,
    prenom      TEXT    NOT NULL,
    nom         TEXT,
    actif       BOOLEAN DEFAULT 1,
    UNIQUE(boutique_id, prenom),
    FOREIGN KEY (boutique_id) REFERENCES boutiques(id)
);

CREATE TABLE IF NOT EXISTS tache_types (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    boutique_id  INTEGER NOT NULL,
    code         TEXT    NOT NULL,
    libelle      TEXT    NOT NULL,
    frequence    TEXT    NOT NULL,
    heure_cible  TEXT,
    photo_requise BOOLEAN DEFAULT 0,
    actif        BOOLEAN DEFAULT 1,
    UNIQUE(boutique_id, code),
    FOREIGN KEY (boutique_id) REFERENCES boutiques(id)
);

CREATE TABLE IF NOT EXISTS tache_validations (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    boutique_id         INTEGER NOT NULL,
    tache_type_id       INTEGER NOT NULL,
    operateur           TEXT    NOT NULL,
    personnel_id        INTEGER,
    date_tache          DATE    NOT NULL,
    heure_validation    DATETIME DEFAULT CURRENT_TIMESTAMP,
    conforme            BOOLEAN,
    photo_path          TEXT,
    commentaire         TEXT,
    donnees_specifiques TEXT,
    FOREIGN KEY (boutique_id)   REFERENCES boutiques(id),
    FOREIGN KEY (tache_type_id) REFERENCES tache_types(id),
    FOREIGN KEY (personnel_id)  REFERENCES personnel(id)
);

CREATE INDEX IF NOT EXISTS idx_validations_boutique_date
    ON tache_validations(boutique_id, date_tache);

CREATE INDEX IF NOT EXISTS idx_validations_type_date
    ON tache_validations(tache_type_id, date_tache);

CREATE TABLE IF NOT EXISTS pieges (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    boutique_id INTEGER NOT NULL,
    type        TEXT    NOT NULL,
    identifiant TEXT    NOT NULL,
    localisation TEXT,
    actif       BOOLEAN DEFAULT 1,
    UNIQUE(boutique_id, type, identifiant),
    FOREIGN KEY (boutique_id) REFERENCES boutiques(id)
);

-- ===========================================================================
-- PHASE 2 — Module Ouvertures
-- ===========================================================================

CREATE TABLE IF NOT EXISTS ouvertures (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    produit_id         INTEGER NOT NULL,
    personnel_id       INTEGER NOT NULL,
    photo_filename     TEXT    NOT NULL,
    timestamp          DATETIME DEFAULT CURRENT_TIMESTAMP,
    source             TEXT    DEFAULT 'catalogue',
    reception_ligne_id INTEGER,
    FOREIGN KEY (produit_id)         REFERENCES produits(id),
    FOREIGN KEY (personnel_id)       REFERENCES personnel(id),
    FOREIGN KEY (reception_ligne_id) REFERENCES reception_lignes(id)
);

CREATE INDEX IF NOT EXISTS idx_ouvertures_produit
    ON ouvertures(produit_id);

CREATE INDEX IF NOT EXISTS idx_ouvertures_timestamp
    ON ouvertures(timestamp);

-- ===========================================================================
-- PHASE 3 — Module Fabrication (Recettes & Traçabilité)
-- ===========================================================================

-- Catalogue de VENTE : produits finis fabriqués (sortie de production, étiquette).
-- Source du « produit fini » des recettes, indépendant du catalogue interne (produits).
CREATE TABLE IF NOT EXISTS catalogue_vente (
    id                       INTEGER PRIMARY KEY AUTOINCREMENT,
    boutique_id              INTEGER NOT NULL DEFAULT 1,
    nom                      TEXT    NOT NULL,
    code_vente               TEXT,
    prix_vente_ttc           REAL,
    tva_percent              REAL    DEFAULT 5.5,
    dlc_jours                INTEGER NOT NULL DEFAULT 3,
    temperature_conservation TEXT    NOT NULL DEFAULT '0°C à +4°C',
    format_etiquette         TEXT    DEFAULT 'standard_60x40',
    famille                  TEXT,
    sous_famille             TEXT,
    actif                    BOOLEAN DEFAULT 1,
    created_at               DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (boutique_id) REFERENCES boutiques(id)
);

CREATE INDEX IF NOT EXISTS idx_catalogue_vente_actif
    ON catalogue_vente(actif, nom);

-- Recettes : le produit fini vient du catalogue de VENTE,
-- les ingrédients du catalogue d'ACHATS (catalogue_fournisseur).
CREATE TABLE IF NOT EXISTS recettes (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    nom                TEXT    NOT NULL,
    catalogue_vente_id INTEGER,
    dlc_jours          INTEGER NOT NULL,
    instructions       TEXT,
    created_at         DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (catalogue_vente_id) REFERENCES catalogue_vente(id)
);

CREATE TABLE IF NOT EXISTS recette_ingredients (
    id                       INTEGER PRIMARY KEY AUTOINCREMENT,
    recette_id               INTEGER NOT NULL,
    catalogue_fournisseur_id INTEGER,     -- article d'achat (ingrédient) ; NULL = à raccorder
    designation              TEXT,         -- libellé autonome de l'ingrédient
    quantite                 REAL,
    unite                    TEXT,
    FOREIGN KEY (recette_id) REFERENCES recettes(id) ON DELETE CASCADE,
    FOREIGN KEY (catalogue_fournisseur_id) REFERENCES catalogue_fournisseur(id)
);

CREATE TABLE IF NOT EXISTS fabrications (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    recette_id           INTEGER NOT NULL,
    date                 TEXT    NOT NULL,
    lot_interne          TEXT    NOT NULL UNIQUE,
    personnel_id         INTEGER NOT NULL,
    info_complementaire  TEXT,
    poids_fabrique       REAL,
    dlc_finale           TEXT,
    created_at           DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (recette_id)   REFERENCES recettes(id),
    FOREIGN KEY (personnel_id) REFERENCES personnel(id)
);

CREATE INDEX IF NOT EXISTS idx_fabrications_date
    ON fabrications(date);

CREATE INDEX IF NOT EXISTS idx_fabrications_lot
    ON fabrications(lot_interne);

-- ===========================================================================
-- Module Étalonnage Thermomètres (EET01)
-- ===========================================================================

CREATE TABLE IF NOT EXISTS thermometres_ref (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    boutique_id  INTEGER NOT NULL DEFAULT 1,
    nom          TEXT    NOT NULL,
    numero_serie TEXT,
    actif        BOOLEAN DEFAULT 1,
    created_at   DATETIME DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(boutique_id, nom)
);

CREATE TABLE IF NOT EXISTS etalonnages (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    reference           TEXT    NOT NULL DEFAULT 'EET01',
    date_etalonnage     DATE    NOT NULL,
    thermometre_ref_id  INTEGER NOT NULL,
    temperature_mesuree REAL    NOT NULL,
    conforme            INTEGER NOT NULL,
    action_corrective   TEXT    NOT NULL,
    operateur           TEXT    NOT NULL,
    personnel_id        INTEGER,
    commentaire         TEXT,
    created_at          DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (thermometre_ref_id) REFERENCES thermometres_ref(id),
    FOREIGN KEY (personnel_id)       REFERENCES personnel(id)
);

CREATE INDEX IF NOT EXISTS idx_etalonnages_date
    ON etalonnages(date_etalonnage);

CREATE TABLE IF NOT EXISTS etalonnage_comparaisons (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    etalonnage_id   INTEGER NOT NULL,
    enceinte_id     INTEGER NOT NULL,
    enceinte_nom    TEXT    NOT NULL,
    temp_zigbee     REAL    NOT NULL,
    temp_reference  REAL    NOT NULL,
    ecart           REAL    NOT NULL,
    conforme        INTEGER NOT NULL,
    created_at      DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (etalonnage_id) REFERENCES etalonnages(id),
    FOREIGN KEY (enceinte_id)   REFERENCES enceintes(id)
);

CREATE TABLE IF NOT EXISTS fabrication_lots (
    id                     INTEGER PRIMARY KEY AUTOINCREMENT,
    fabrication_id         INTEGER NOT NULL,
    recette_ingredient_id  INTEGER NOT NULL,
    reception_ligne_id     INTEGER NOT NULL,
    FOREIGN KEY (fabrication_id)        REFERENCES fabrications(id) ON DELETE CASCADE,
    FOREIGN KEY (recette_ingredient_id) REFERENCES recette_ingredients(id),
    FOREIGN KEY (reception_ligne_id)    REFERENCES reception_lignes(id)
);

-- ===========================================================================
-- Paramètres génériques (key/value par boutique)
-- ===========================================================================

CREATE TABLE IF NOT EXISTS parametres (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    boutique_id INTEGER NOT NULL,
    cle         TEXT    NOT NULL,
    valeur      TEXT    NOT NULL,
    UNIQUE(boutique_id, cle),
    FOREIGN KEY (boutique_id) REFERENCES boutiques(id)
);

-- ===========================================================================
-- PHASE 2 — Module Cuisson (rôtissoire / cuissons HACCP, ≥ 75 °C à cœur)
-- ===========================================================================

CREATE TABLE IF NOT EXISTS cuissons (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    boutique_id         INTEGER NOT NULL DEFAULT 1,
    type_cuisson        TEXT    NOT NULL,           -- 'rotissoire', ...
    date_cuisson        DATE    NOT NULL,
    personnel_id        INTEGER NOT NULL,
    -- produit_id : ancien modèle `produits`, nullable depuis la v7.4. Le stock réel
    -- vient désormais du catalogue d'ACHATS ; ce que l'on produit est identifié par
    -- le catalogue de VENTE. Le lien entre les deux passe par le comparatif achats.
    produit_id               INTEGER,
    catalogue_fournisseur_id INTEGER,                -- article d'achat réellement cuit
    catalogue_vente_id       INTEGER,                -- ce que l'on produit (ex. Rosbeef cuit)
    reception_ligne_id  INTEGER,                     -- source = lot de réception (brut)
    fabrication_id      INTEGER,                     -- source = lot de fabrication (produit fini cru)
    quantite            REAL,
    unite               TEXT    DEFAULT 'kg',
    -- v8.7 — heures, T° et conformité nullables : une fiche peut être ouverte dans la
    -- journée (produit + lot) et complétée le soir. Cuisson terminée = les trois remplis.
    heure_debut         TEXT,
    heure_fin           TEXT,
    temperature_sortie  REAL,
    temperature_cible   REAL    NOT NULL DEFAULT 75.0,
    degre_cuisson       TEXT,                        -- v7.5 : 'saignant'|'a_point'|'bien_cuit'|'generale'
    conforme            INTEGER,
    action_corrective   TEXT,
    dlc_finale          DATE,                        -- date_cuisson + DLC_JOURS_TRANSFORMATION
    suite               TEXT,                        -- v8.7 : 'refroidi'|'vendu_chaud'|NULL (à décider)
    created_at          DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (boutique_id)              REFERENCES boutiques(id),
    FOREIGN KEY (personnel_id)             REFERENCES personnel(id),
    FOREIGN KEY (produit_id)               REFERENCES produits(id),
    FOREIGN KEY (catalogue_fournisseur_id) REFERENCES catalogue_fournisseur(id),
    FOREIGN KEY (catalogue_vente_id)       REFERENCES catalogue_vente(id),
    FOREIGN KEY (reception_ligne_id)       REFERENCES reception_lignes(id),
    FOREIGN KEY (fabrication_id)           REFERENCES fabrications(id)
);

CREATE INDEX IF NOT EXISTS idx_cuissons_type_date
    ON cuissons(type_cuisson, date_cuisson);

-- ===========================================================================
-- PHASE 2 — Module Refroidissement (≤ 10 °C à cœur en ≤ 2 h)
-- ===========================================================================

CREATE TABLE IF NOT EXISTS refroidissements (
    id                    INTEGER PRIMARY KEY AUTOINCREMENT,
    boutique_id           INTEGER NOT NULL DEFAULT 1,
    date_refroidissement  DATE    NOT NULL,
    personnel_id          INTEGER NOT NULL,
    produit_id               INTEGER,          -- nullable depuis v7.4 (cf. cuissons)
    catalogue_fournisseur_id INTEGER,
    catalogue_vente_id       INTEGER,
    cuisson_id            INTEGER,
    numero_lot            TEXT,
    reception_ligne_id    INTEGER,
    heure_debut           TEXT    NOT NULL,
    heure_fin             TEXT    NOT NULL,
    duree_minutes         INTEGER NOT NULL,
    temperature_initiale  REAL    DEFAULT 75.0,
    temperature_finale    REAL    NOT NULL,
    temperature_cible     REAL    NOT NULL DEFAULT 10.0,
    duree_max_minutes     INTEGER NOT NULL DEFAULT 120,
    conforme              INTEGER NOT NULL,
    jeter                 INTEGER NOT NULL DEFAULT 0,
    action_corrective     TEXT,
    dlc_finale            DATE,                       -- date_refroidissement + DLC_JOURS_TRANSFORMATION
    created_at            DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (boutique_id)              REFERENCES boutiques(id),
    FOREIGN KEY (personnel_id)             REFERENCES personnel(id),
    FOREIGN KEY (produit_id)               REFERENCES produits(id),
    FOREIGN KEY (catalogue_fournisseur_id) REFERENCES catalogue_fournisseur(id),
    FOREIGN KEY (catalogue_vente_id)       REFERENCES catalogue_vente(id),
    FOREIGN KEY (cuisson_id)               REFERENCES cuissons(id),
    FOREIGN KEY (reception_ligne_id)       REFERENCES reception_lignes(id)
);

CREATE INDEX IF NOT EXISTS idx_refroidissements_date
    ON refroidissements(date_refroidissement);

-- ===========================================================================
-- PHASE 2 — Module Plan de nettoyage & désinfection
-- ===========================================================================

CREATE TABLE IF NOT EXISTS taches_nettoyage (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    boutique_id     INTEGER NOT NULL DEFAULT 1,
    zone            TEXT    NOT NULL,
    nom_tache       TEXT    NOT NULL,
    frequence       TEXT    NOT NULL,
    methode_produit TEXT    NOT NULL,
    FOREIGN KEY (boutique_id) REFERENCES boutiques(id)
);

CREATE TABLE IF NOT EXISTS registre_nettoyage (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    boutique_id  INTEGER NOT NULL DEFAULT 1,
    tache_id     INTEGER NOT NULL,
    operateur    TEXT    NOT NULL,
    personnel_id INTEGER,
    date_val     TEXT    NOT NULL,
    signature    TEXT    NOT NULL DEFAULT 'OK',
    FOREIGN KEY (boutique_id)  REFERENCES boutiques(id),
    FOREIGN KEY (tache_id)     REFERENCES taches_nettoyage(id),
    FOREIGN KEY (personnel_id) REFERENCES personnel(id)
);

CREATE INDEX IF NOT EXISTS idx_registre_nettoyage_date
    ON registre_nettoyage(date_val);

-- ===========================================================================
-- PHASE 2 — Module Nuisibles (lutte IPM hebdomadaire)
-- ===========================================================================

CREATE TABLE IF NOT EXISTS nuisibles_controles (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    boutique_id  INTEGER NOT NULL DEFAULT 1,
    type_id      INTEGER NOT NULL,    -- 1=rongeurs 2=ins.vol 3=ins.ramp 4=oiseaux
    annee        INTEGER NOT NULL,
    semaine      INTEGER NOT NULL,
    resultats    TEXT    NOT NULL DEFAULT '{}',
    visa         TEXT    NOT NULL DEFAULT '',
    personnel_id INTEGER,
    date_saisie  TEXT    NOT NULL,
    UNIQUE(type_id, annee, semaine),
    FOREIGN KEY (boutique_id)  REFERENCES boutiques(id),
    FOREIGN KEY (personnel_id) REFERENCES personnel(id)
);

-- Position des pièges sur le plan de la boutique (un point par piège & par type).
-- pos_x / pos_y sont des pourcentages (0..100) relatifs à l'image → responsive.
CREATE TABLE IF NOT EXISTS nuisibles_pieges_carte (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    boutique_id INTEGER NOT NULL DEFAULT 1,
    type_id     INTEGER NOT NULL,    -- 1=rongeurs 2=ins.vol 3=ins.ramp 4=oiseaux
    piege_num   INTEGER NOT NULL,    -- 1..N (correspond à P1..Pn du tableau)
    pos_x       REAL    NOT NULL,    -- pourcentage horizontal 0..100
    pos_y       REAL    NOT NULL,    -- pourcentage vertical 0..100
    UNIQUE(boutique_id, type_id, piege_num),
    FOREIGN KEY (boutique_id) REFERENCES boutiques(id)
);

-- ===========================================================================
-- Module DLC — devenir des produits expirés
-- ===========================================================================

CREATE TABLE IF NOT EXISTS dlc_devenir (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    source_type  TEXT    NOT NULL,    -- 'reception_ligne' | 'fabrication'
    source_id    INTEGER NOT NULL,
    statut       TEXT    NOT NULL,    -- 'jete' | 'vendu' | 'consomme' | 'autre'
    personnel_id INTEGER,
    commentaire  TEXT,
    created_at   DATETIME DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(source_type, source_id),
    FOREIGN KEY (personnel_id) REFERENCES personnel(id)
);

CREATE INDEX IF NOT EXISTS idx_dlc_devenir_source
    ON dlc_devenir(source_type, source_id);

-- ===========================================================================
-- Module E-Learning — traçabilité des formations suivies
-- ===========================================================================

CREATE TABLE IF NOT EXISTS elearning_completions (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    boutique_id     INTEGER NOT NULL DEFAULT 1,
    module          TEXT    NOT NULL,    -- 'hygiene-pdf' | 'decoupe-pdf' | 'hygiene-module' ...
    personnel_id    INTEGER NOT NULL,
    date_completion DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (boutique_id)  REFERENCES boutiques(id),
    FOREIGN KEY (personnel_id) REFERENCES personnel(id)
);

CREATE INDEX IF NOT EXISTS idx_elearning_module
    ON elearning_completions(module, date_completion);

CREATE INDEX IF NOT EXISTS idx_elearning_personnel
    ON elearning_completions(personnel_id, date_completion);

-- ===========================================================================
-- Module Quiz E-Learning — résultats des quiz (attestation de formation)
-- ===========================================================================

CREATE TABLE IF NOT EXISTS quiz_resultats (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    boutique_id       INTEGER NOT NULL DEFAULT 1,
    quiz_id           INTEGER NOT NULL,            -- 1..10 (numéro du quiz hygiène)
    personnel_id      INTEGER NOT NULL,
    score             INTEGER NOT NULL,            -- nb de bonnes réponses
    total             INTEGER NOT NULL,            -- nb total de questions
    pourcentage       INTEGER NOT NULL,            -- 0..100
    reussi            INTEGER NOT NULL DEFAULT 0,  -- 1 si pourcentage >= seuil (80)
    signature         TEXT,                        -- signature opérateur (PNG base64 data-URL)
    date_completion   DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (boutique_id)  REFERENCES boutiques(id),
    FOREIGN KEY (personnel_id) REFERENCES personnel(id)
);

CREATE INDEX IF NOT EXISTS idx_quiz_resultats_quiz
    ON quiz_resultats(quiz_id, date_completion);

CREATE INDEX IF NOT EXISTS idx_quiz_resultats_personnel
    ON quiz_resultats(personnel_id, quiz_id, date_completion);

-- Progression d'un quiz en cours (reprise plus tard si non terminé).
-- Une seule ligne par (boutique, quiz, personnel) : écrasée à chaque avancée,
-- supprimée quand le quiz est terminé (résultat enregistré dans quiz_resultats).
CREATE TABLE IF NOT EXISTS quiz_progression (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    boutique_id       INTEGER NOT NULL DEFAULT 1,
    quiz_id           INTEGER NOT NULL,            -- 1..10 (numéro du quiz hygiène)
    personnel_id      INTEGER NOT NULL,
    q_index           INTEGER NOT NULL,            -- index de la question en cours (0-based)
    score             INTEGER NOT NULL,            -- bonnes réponses cumulées
    total             INTEGER NOT NULL,            -- nb total de questions du quiz
    reponses          TEXT,                        -- JSON : {"0":"A","1":"C",...} réponses données
    date_maj          DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (boutique_id)  REFERENCES boutiques(id),
    FOREIGN KEY (personnel_id) REFERENCES personnel(id),
    UNIQUE (boutique_id, quiz_id, personnel_id)
);

CREATE INDEX IF NOT EXISTS idx_quiz_progression_personnel
    ON quiz_progression(personnel_id, quiz_id);

-- ===========================================================================
-- MODULE ACHATS — Fournisseurs, Catalogue, Commandes, Maturation carcasses
-- ===========================================================================

CREATE TABLE IF NOT EXISTS catalogue_fournisseur (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    fournisseur_id   INTEGER NOT NULL,
    code_article     TEXT    NOT NULL,
    designation      TEXT    NOT NULL,
    prix_achat_ht    REAL    NOT NULL DEFAULT 0.0,
    tva_percent      REAL    DEFAULT 5.5,
    conditionnement  TEXT,
    famille          TEXT,                    -- Viande | Charcuterie | Traiteur | Aide culinaire | Hygiène et emballage
    sous_famille     TEXT,                    -- sous-catégorie dépendante de la famille
    dlc_type         TEXT    DEFAULT 'dlc',   -- 'dlc' | 'date_abattage' | 'no_dlc'
    dlc_jours        INTEGER,
    actif            INTEGER DEFAULT 1,
    date_maj         DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (fournisseur_id) REFERENCES fournisseurs(id),
    UNIQUE(fournisseur_id, code_article)
);

CREATE INDEX IF NOT EXISTS idx_catalogue_fournisseur_fournisseur
    ON catalogue_fournisseur(fournisseur_id);

CREATE TABLE IF NOT EXISTS commandes (
    id                    INTEGER PRIMARY KEY AUTOINCREMENT,
    boutique_id           INTEGER NOT NULL DEFAULT 1,
    fournisseur_id        INTEGER NOT NULL,
    numero_commande       TEXT    UNIQUE,
    date_commande         DATE    NOT NULL DEFAULT CURRENT_DATE,
    date_livraison_prevue DATE,
    statut                TEXT    NOT NULL DEFAULT 'brouillon',  -- brouillon|confirmee|livree|annulee
    montant_total_ht      REAL    DEFAULT 0.0,
    commentaire           TEXT,
    personnel_id          INTEGER,
    date_envoi_mail       DATETIME,
    created_at            DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (boutique_id)    REFERENCES boutiques(id),
    FOREIGN KEY (fournisseur_id) REFERENCES fournisseurs(id),
    FOREIGN KEY (personnel_id)   REFERENCES personnel(id)
);

CREATE INDEX IF NOT EXISTS idx_commandes_fournisseur
    ON commandes(fournisseur_id, date_commande DESC);
CREATE INDEX IF NOT EXISTS idx_commandes_statut
    ON commandes(statut, date_commande DESC);

CREATE TABLE IF NOT EXISTS commande_lignes (
    id                     INTEGER PRIMARY KEY AUTOINCREMENT,
    commande_id            INTEGER NOT NULL,
    catalogue_fournisseur_id INTEGER,
    code_article           TEXT    NOT NULL,
    designation            TEXT    NOT NULL,
    prix_unitaire_ht       REAL    NOT NULL DEFAULT 0.0,
    quantite_commandee     REAL    NOT NULL,
    unite                  TEXT    NOT NULL DEFAULT 'kg',
    montant_ht             REAL    DEFAULT 0.0,
    commentaire_ligne      TEXT,
    created_at             DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (commande_id)              REFERENCES commandes(id) ON DELETE CASCADE,
    FOREIGN KEY (catalogue_fournisseur_id) REFERENCES catalogue_fournisseur(id)
);

CREATE INDEX IF NOT EXISTS idx_commande_lignes_commande
    ON commande_lignes(commande_id);

CREATE TABLE IF NOT EXISTS commande_receptions_mapping (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    commande_id  INTEGER NOT NULL,
    reception_id INTEGER NOT NULL,
    date_liaison DATETIME DEFAULT CURRENT_TIMESTAMP,
    personnel_id INTEGER,
    FOREIGN KEY (commande_id)  REFERENCES commandes(id),
    FOREIGN KEY (reception_id) REFERENCES receptions(id),
    FOREIGN KEY (personnel_id) REFERENCES personnel(id),
    UNIQUE(commande_id, reception_id)
);

CREATE INDEX IF NOT EXISTS idx_mapping_commande
    ON commande_receptions_mapping(commande_id);

CREATE TABLE IF NOT EXISTS panier_lignes (
    id                       INTEGER PRIMARY KEY AUTOINCREMENT,
    boutique_id              INTEGER NOT NULL DEFAULT 1,
    catalogue_fournisseur_id INTEGER,
    fournisseur_id           INTEGER NOT NULL,
    fournisseur_nom          TEXT    NOT NULL,
    code_article             TEXT    NOT NULL,
    designation              TEXT    NOT NULL,
    quantite                 REAL    NOT NULL DEFAULT 1.0,
    unite                    TEXT    NOT NULL DEFAULT 'kg',
    prix_ht                  REAL    NOT NULL DEFAULT 0.0,
    created_at               DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (fournisseur_id)           REFERENCES fournisseurs(id),
    FOREIGN KEY (catalogue_fournisseur_id) REFERENCES catalogue_fournisseur(id)
);
CREATE INDEX IF NOT EXISTS idx_mapping_reception
    ON commande_receptions_mapping(reception_id);

-- Sous-module FACTURE : rapprochement commande ↔ réception ↔ facture fournisseur.
-- Voir le bloc de migration v6.6 pour le détail des règles (poids HACCP figé, écarts).
CREATE TABLE IF NOT EXISTS factures (
    id                        INTEGER PRIMARY KEY AUTOINCREMENT,
    boutique_id               INTEGER NOT NULL DEFAULT 1,
    fournisseur_id            INTEGER NOT NULL,
    reception_id              INTEGER,
    commande_id               INTEGER,
    numero_facture            TEXT,
    date_facture              DATE    NOT NULL DEFAULT CURRENT_DATE,
    statut                    TEXT    NOT NULL DEFAULT 'brouillon',  -- brouillon|validee|litige
    -- v7.3 — un avoir est un DOCUMENT SÉPARÉ (jamais une facture modifiée) rattaché
    -- à sa facture d'origine : type='avoir' + facture_liee_id. Lignes saisies en
    -- positif ; le type inverse le signe dans les agrégations de période.
    type                      TEXT    NOT NULL DEFAULT 'facture',    -- facture|avoir
    facture_liee_id           INTEGER,
    -- v7.3 — totaux LUS SUR LE PAPIER (saisis ou OCR) pour le bouclage :
    -- « reste à expliquer » = papier − calculé. NULL = non renseigné.
    total_ht_papier           REAL,
    total_ttc_papier          REAL,
    montant_total_ht_facture  REAL    DEFAULT 0.0,
    montant_total_ht_attendu  REAL    DEFAULT 0.0,
    ecart_total_ht            REAL    DEFAULT 0.0,
    commentaire               TEXT,
    personnel_id              INTEGER,
    created_at                DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (boutique_id)    REFERENCES boutiques(id),
    FOREIGN KEY (fournisseur_id) REFERENCES fournisseurs(id),
    FOREIGN KEY (reception_id)   REFERENCES receptions(id),
    FOREIGN KEY (commande_id)    REFERENCES commandes(id),
    FOREIGN KEY (facture_liee_id) REFERENCES factures(id),
    FOREIGN KEY (personnel_id)   REFERENCES personnel(id)
);

CREATE INDEX IF NOT EXISTS idx_factures_fournisseur
    ON factures(fournisseur_id, date_facture DESC);
CREATE INDEX IF NOT EXISTS idx_factures_reception
    ON factures(reception_id);

-- Anti-doublon comptable (v7.2) : un même fournisseur ne peut pas avoir deux
-- factures portant le même numéro (risque de double comptabilisation/paiement).
-- Index PARTIEL : les factures sans numéro (brouillons) ne sont pas contraintes.
CREATE UNIQUE INDEX IF NOT EXISTS idx_factures_fournisseur_numero
    ON factures(fournisseur_id, numero_facture)
    WHERE numero_facture IS NOT NULL AND TRIM(numero_facture) <> '';

CREATE TABLE IF NOT EXISTS facture_lignes (
    id                       INTEGER PRIMARY KEY AUTOINCREMENT,
    facture_id               INTEGER NOT NULL,
    catalogue_fournisseur_id INTEGER,
    reception_ligne_id       INTEGER,
    code_article             TEXT,
    designation              TEXT    NOT NULL,
    unite                    TEXT    NOT NULL DEFAULT 'kg',
    -- v7.2 — unité du PRIX facturé ('kg'|'colis'|'piece') : pilote le calcul du
    -- montant (kg → poids × prix ; colis/pièce → quantité facturée × prix).
    -- quantite_facturee = nb de colis/pièces facturés (NULL pour les lignes au kg).
    unite_prix               TEXT    DEFAULT 'kg',
    quantite_facturee        REAL,
    -- v7.3 — nature de la ligne : 'marchandise' participe au rapprochement
    -- poids/prix ; les ANNEXES (transport|taxe|consigne|remise|ajustement) comptent
    -- dans le total facture (bouclage) mais PAS dans les écarts ni le prix de
    -- revient. Remise = montant négatif. TVA portée par ligne (récap par taux).
    type_ligne               TEXT    NOT NULL DEFAULT 'marchandise',
    tva_pct                  REAL,
    poids_recu_kg            REAL,
    prix_commande_ht         REAL,
    quantite_commandee       REAL,
    poids_facture_kg         REAL,
    prix_facture_ht          REAL,
    montant_facture_ht       REAL    DEFAULT 0.0,
    ecart_poids_kg           REAL    DEFAULT 0.0,
    ecart_prix_ht            REAL    DEFAULT 0.0,
    ecart_montant_ht         REAL    DEFAULT 0.0,
    statut_ligne             TEXT    DEFAULT 'ok',   -- ok|litige
    commentaire_litige       TEXT,
    created_at               DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (facture_id)               REFERENCES factures(id) ON DELETE CASCADE,
    FOREIGN KEY (catalogue_fournisseur_id) REFERENCES catalogue_fournisseur(id),
    FOREIGN KEY (reception_ligne_id)       REFERENCES reception_lignes(id)
);

CREATE INDEX IF NOT EXISTS idx_facture_lignes_facture
    ON facture_lignes(facture_id);

-- v7.4 — Documents rattachés à une facture (le PDF/l'image de la facture
-- fournisseur, distinct du BL de réception). Conservés à valeur de pièce
-- (obligation légale 10 ans) : jamais supprimés avec les lignes. Un document
-- Factur-X (has_facturx=1) porte un XML structuré → import fiable sans OCR.
CREATE TABLE IF NOT EXISTS facture_documents (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    facture_id     INTEGER NOT NULL,
    filename       TEXT    NOT NULL,          -- nom du fichier stocké (PDF ou JPEG)
    type_mime      TEXT,                      -- application/pdf | image/jpeg
    origine        TEXT    DEFAULT 'facture', -- 'facture' (doc importé) | 'bl_reception'
    has_facturx    INTEGER DEFAULT 0,         -- 1 si XML Factur-X détecté
    importe_le     DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (facture_id) REFERENCES factures(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_facture_documents_facture
    ON facture_documents(facture_id);

-- Historique des prix d'achat constatés par article du catalogue fournisseur.
-- Chaque réception y AJOUTE une ligne (jamais d'écrasement). Sert (1) à tracer
-- l'évolution du prix dans le temps et (2) à journaliser la décision de mettre à
-- jour — ou non — le prix de référence catalogue (MAJ semi-auto sur validation).
--   prix_ht / format_prix : prix constaté tel quel + son format ('kg'|'colis'), pour
--                           pouvoir le renormaliser en €/kg comme le catalogue.
--   prix_kg               : prix ramené au €/kg (comparable au prix de référence).
--   source                : 'bl' | 'facture' | 'manuel' (d'où vient le prix constaté).
--   applique_au_catalogue : 1 si l'utilisateur a accepté de mettre à jour le prix de
--                           référence à partir de cette observation, 0 sinon.
CREATE TABLE IF NOT EXISTS historique_prix_achat (
    id                       INTEGER PRIMARY KEY AUTOINCREMENT,
    catalogue_fournisseur_id INTEGER NOT NULL,
    reception_id             INTEGER,
    reception_ligne_id       INTEGER,
    prix_ht                  REAL    NOT NULL,
    format_prix              TEXT    DEFAULT 'kg',
    prix_kg                  REAL,
    prix_kg_precedent        REAL,
    source                   TEXT    DEFAULT 'bl',
    applique_au_catalogue    INTEGER DEFAULT 0,
    date_constat             DATE    NOT NULL DEFAULT CURRENT_DATE,
    created_at               DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (catalogue_fournisseur_id) REFERENCES catalogue_fournisseur(id),
    FOREIGN KEY (reception_id)             REFERENCES receptions(id),
    FOREIGN KEY (reception_ligne_id)       REFERENCES reception_lignes(id)
);

CREATE INDEX IF NOT EXISTS idx_historique_prix_catalogue
    ON historique_prix_achat(catalogue_fournisseur_id, date_constat DESC);

CREATE TABLE IF NOT EXISTS maturation_carcasses (
    id                     INTEGER PRIMARY KEY AUTOINCREMENT,
    reception_ligne_id     INTEGER NOT NULL,
    numero_lot             TEXT    NOT NULL,
    date_abattage          DATE    NOT NULL,
    date_dernier_controle  DATE,
    etat_controle          TEXT,   -- 'OK' | 'A_SURVEILLER' | 'NON_CONFORME'
    aspect                 TEXT,
    odeur                  TEXT,
    dessiccation           TEXT,
    poissage               TEXT,
    parage_effectue        INTEGER DEFAULT 0,
    commentaire_controle   TEXT,
    decision_humaine       TEXT,   -- 'Maturation' | 'Decoupe' | 'Declassement' | 'Destruction'
    date_prochain_controle DATE,
    personnel_id           INTEGER,
    created_at             DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (reception_ligne_id) REFERENCES reception_lignes(id),
    FOREIGN KEY (personnel_id)       REFERENCES personnel(id)
);

CREATE INDEX IF NOT EXISTS idx_maturation_reception_ligne
    ON maturation_carcasses(reception_ligne_id);
CREATE INDEX IF NOT EXISTS idx_maturation_etat
    ON maturation_carcasses(etat_controle, date_prochain_controle);

-- ─── PILOTAGE : Chiffre d'affaires journalier ───────────────────────────
-- Une ligne par jour (date_ca UNIQUE par boutique). Le CA est ventilé en deux
-- sections (boutique ouverte 9-13h et 16-19h30) : matin + soir.
-- Le total du jour (montant_ttc / nb_tickets) = somme des deux sections,
-- stocké en dur pour rester rétro-compatible avec les agrégats existants.
-- Panier moyen calculé à la volée (global et par section).
CREATE TABLE IF NOT EXISTS ca_journalier (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    boutique_id       INTEGER NOT NULL DEFAULT 1,
    date_ca           DATE    NOT NULL,
    montant_ttc       REAL    NOT NULL DEFAULT 0,   -- total = matin + soir
    nb_tickets        INTEGER,                      -- total = matin + soir
    montant_ttc_matin REAL    DEFAULT 0,
    nb_tickets_matin  INTEGER,
    montant_ttc_soir  REAL    DEFAULT 0,
    nb_tickets_soir   INTEGER,
    meteo             TEXT,   -- 'soleil' | 'pluie' | NULL (non renseigné)
    commentaire       TEXT,
    ferme             INTEGER NOT NULL DEFAULT 0,   -- v8.4 : boutique fermée (hors moyennes)
    personnel_id      INTEGER,
    created_at        DATETIME DEFAULT CURRENT_TIMESTAMP,
    updated_at        DATETIME DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (boutique_id, date_ca),
    FOREIGN KEY (personnel_id) REFERENCES personnel(id)
);

CREATE INDEX IF NOT EXISTS idx_ca_journalier_date
    ON ca_journalier(boutique_id, date_ca DESC);

-- v8.5 — Ajustements caisse/banque du CA (module Marge / inventaire).
-- Un écart de rapprochement n'est PAS une journée de vente : il vit ici, hors
-- ca_journalier, pour ne fausser ni le suivi quotidien (moyennes, paniers,
-- jours saisis) ni être écrasé par une saisie du jour. Daté au dernier jour de
-- la période calée ; compté dans le CA de la marge uniquement.
CREATE TABLE IF NOT EXISTS ca_ajustements (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    boutique_id  INTEGER NOT NULL DEFAULT 1,
    date_ca      DATE    NOT NULL,
    montant_ttc  REAL    NOT NULL,
    personnel_id INTEGER,
    created_at   DATETIME DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (boutique_id, date_ca)
);

-- v8.6 — Objectif de CA mensuel (TTC, comme la saisie du CA) : base du
-- « réel vs objectif » et de la projection de fin de mois (Pilotage CA).
CREATE TABLE IF NOT EXISTS ca_objectifs (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    boutique_id  INTEGER NOT NULL DEFAULT 1,
    mois         TEXT    NOT NULL,              -- 'AAAA-MM'
    objectif_ttc REAL    NOT NULL,
    updated_at   DATETIME DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (boutique_id, mois)
);

-- Inventaire VALORISÉ (stock comptable en €) — voir migration v7.0 pour le détail.
CREATE TABLE IF NOT EXISTS inventaires (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    boutique_id      INTEGER NOT NULL DEFAULT 1,
    date_inventaire  DATE    NOT NULL DEFAULT CURRENT_DATE,
    libelle          TEXT,
    statut           TEXT    NOT NULL DEFAULT 'en_cours',
    valeur_totale_ht REAL    DEFAULT 0.0,
    personnel_id     INTEGER,
    created_at       DATETIME DEFAULT CURRENT_TIMESTAMP,
    cloture_at       DATETIME,
    FOREIGN KEY (boutique_id)  REFERENCES boutiques(id),
    FOREIGN KEY (personnel_id) REFERENCES personnel(id)
);

CREATE TABLE IF NOT EXISTS inventaire_lignes (
    id                       INTEGER PRIMARY KEY AUTOINCREMENT,
    inventaire_id            INTEGER NOT NULL,
    catalogue_fournisseur_id INTEGER,
    designation_libre        TEXT,
    quantite                 REAL    NOT NULL,
    unite_saisie             TEXT    NOT NULL DEFAULT 'kg',
    prix_kg_fige             REAL,
    poids_kg_calcule         REAL,
    valeur_ht                REAL,
    created_at               DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (inventaire_id)            REFERENCES inventaires(id) ON DELETE CASCADE,
    FOREIGN KEY (catalogue_fournisseur_id) REFERENCES catalogue_fournisseur(id)
);

CREATE INDEX IF NOT EXISTS idx_inventaire_lignes_inv
    ON inventaire_lignes(inventaire_id);

-- Achats HT réels saisis par période (vérité comptable) — voir migration v7.1.
CREATE TABLE IF NOT EXISTS achats_reels_periode (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    boutique_id  INTEGER NOT NULL DEFAULT 1,
    date_debut   TEXT    NOT NULL,
    date_fin     TEXT    NOT NULL,
    montant_ht   REAL    NOT NULL,
    commentaire  TEXT,
    personnel_id INTEGER,
    created_at   DATETIME DEFAULT CURRENT_TIMESTAMP,
    updated_at   DATETIME DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (boutique_id, date_debut, date_fin),
    FOREIGN KEY (boutique_id)  REFERENCES boutiques(id),
    FOREIGN KEY (personnel_id) REFERENCES personnel(id)
);

-- ===========================================================================
-- v7.7 — Prix de vente : historique + propositions « marge maintenue »
-- (voir src/prix_vente.py et la migration v7.7 pour les bases existantes)
-- ===========================================================================

-- Historique des prix de vente : une ligne à CHAQUE changement de
-- catalogue_vente.prix_vente_ttc, d'où qu'il vienne (fiche vente, comparateur, import
-- Excel, création, proposition validée…). Le catalogue garde la seule valeur vivante ;
-- cette table garde la trace : qui, quand, pourquoi, et la marge avant/après.
--   cout_matiere           : coût matière HT d'UNE unité de vente (kg ou pièce) au moment
--                            du changement, via l'achat de référence. NULL si incalculable.
--   taux_marge_avant/apres : taux de marque (0..1) avec l'ancien / le nouveau prix.
--   motif                  : creation | manuel | comparateur | import | proposition | calculateur
CREATE TABLE IF NOT EXISTS historique_prix_vente (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    catalogue_vente_id INTEGER NOT NULL,
    prix_ancien_ttc    REAL,
    prix_nouveau_ttc   REAL,
    cout_matiere       REAL,
    taux_marge_avant   REAL,
    taux_marge_apres   REAL,
    motif              TEXT    NOT NULL DEFAULT 'manuel',
    proposition_id     INTEGER,
    reception_id       INTEGER,
    role               TEXT,
    created_at         DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (catalogue_vente_id) REFERENCES catalogue_vente(id) ON DELETE CASCADE,
    FOREIGN KEY (proposition_id)     REFERENCES propositions_prix_vente(id) ON DELETE SET NULL,
    FOREIGN KEY (reception_id)       REFERENCES receptions(id) ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS idx_historique_prix_vente_produit
    ON historique_prix_vente(catalogue_vente_id, created_at DESC);

-- Propositions de nouveau prix de vente, nées d'une variation du coût de référence
-- (prix d'achat appliqué à la réception, édition du catalogue achats, inventaire,
-- import de tarif, changement d'achat de référence dans le comparateur).
-- UNE seule proposition 'en_attente' par produit (index unique partiel) : une nouvelle
-- variation avant décision met à jour cout_nouveau mais GARDE la marge de référence —
-- on revient toujours à la dernière marge validée, jamais à un état intermédiaire.
--   prix_vente_reference_ttc / cout_reference : état au moment de la marge de référence
--   taux_reference / marge_reference_ht       : cette marge, figée (taux de marque, € HT)
--   statut : en_attente | appliquee | gardee | remplacee (prix changé ailleurs) |
--            annulee (le coût est revenu à celui de la référence)
CREATE TABLE IF NOT EXISTS propositions_prix_vente (
    id                       INTEGER PRIMARY KEY AUTOINCREMENT,
    catalogue_vente_id       INTEGER NOT NULL,
    catalogue_fournisseur_id INTEGER,
    reception_id             INTEGER,
    origine                  TEXT    NOT NULL DEFAULT 'reception',
    prix_vente_reference_ttc REAL    NOT NULL,
    cout_reference           REAL    NOT NULL,
    taux_reference           REAL,
    marge_reference_ht       REAL,
    cout_nouveau             REAL    NOT NULL,
    statut                   TEXT    NOT NULL DEFAULT 'en_attente',
    prix_decide_ttc          REAL,
    decided_at               DATETIME,
    decided_role             TEXT,
    created_at               DATETIME DEFAULT CURRENT_TIMESTAMP,
    updated_at               DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (catalogue_vente_id)       REFERENCES catalogue_vente(id) ON DELETE CASCADE,
    FOREIGN KEY (catalogue_fournisseur_id) REFERENCES catalogue_fournisseur(id) ON DELETE SET NULL,
    FOREIGN KEY (reception_id)             REFERENCES receptions(id) ON DELETE SET NULL
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_propositions_prix_vente_attente
    ON propositions_prix_vente(catalogue_vente_id) WHERE statut = 'en_attente';
CREATE INDEX IF NOT EXISTS idx_propositions_prix_vente_reception
    ON propositions_prix_vente(reception_id, statut);

-- ===========================================================================
-- v7.8 — Étiquettes prix à réimprimer (voir src/file_etiquettes_prix.py)
-- ===========================================================================
-- Chaque changement de prix de vente (quelle qu'en soit l'origine) met le produit
-- dans la file ; l'impression (serveur ou navigateur) le sort de la file. UNE seule
-- ligne 'en_attente' par produit : un 2e changement avant impression met à jour
-- prix_nouveau_ttc mais garde prix_ancien_ttc (= prix de l'étiquette en rayon).
-- L'étiquette imprimée porte toujours le prix ACTUEL du catalogue, jamais un prix figé.
--   statut : en_attente | imprimee | retiree (retirée à la main, ou prix revenu à
--            celui de l'étiquette en rayon)
--   mode   : serveur (bouton Imprimer) | navigateur | manuel
CREATE TABLE IF NOT EXISTS etiquettes_a_reimprimer (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    catalogue_vente_id INTEGER NOT NULL,
    prix_ancien_ttc    REAL,
    prix_nouveau_ttc   REAL,
    motif              TEXT,
    statut             TEXT    NOT NULL DEFAULT 'en_attente',
    mode               TEXT,
    created_at         DATETIME DEFAULT CURRENT_TIMESTAMP,
    updated_at         DATETIME DEFAULT CURRENT_TIMESTAMP,
    traite_at          DATETIME,
    FOREIGN KEY (catalogue_vente_id) REFERENCES catalogue_vente(id) ON DELETE CASCADE
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_etiquettes_a_reimprimer_attente
    ON etiquettes_a_reimprimer(catalogue_vente_id) WHERE statut = 'en_attente';

-- ===========================================================================
-- v8.0 — Promotions sur étiquette (voir src/promos_etiquettes.py)
-- ===========================================================================
-- Une promo est SEULEMENT une étiquette : le prix du catalogue de vente ne change
-- pas (marges, inventaire intacts). Le prix barré (prix_reference_ttc) est figé à la
-- création : prix le plus bas pratiqué dans les 30 jours précédents (Code de la
-- consommation, art. L112-1-1). À la date de fin, la promo se termine d'elle-même
-- et l'étiquette normale repart dans la file « À réimprimer ».
--   statut : active | terminee
CREATE TABLE IF NOT EXISTS promotions_etiquettes (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    catalogue_vente_id INTEGER NOT NULL,
    prix_reference_ttc REAL    NOT NULL,
    prix_promo_ttc     REAL    NOT NULL,
    date_debut         DATE    NOT NULL,
    date_fin           DATE    NOT NULL,
    statut             TEXT    NOT NULL DEFAULT 'active',
    created_at         DATETIME DEFAULT CURRENT_TIMESTAMP,
    terminee_at        DATETIME,
    FOREIGN KEY (catalogue_vente_id) REFERENCES catalogue_vente(id) ON DELETE CASCADE
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_promotions_etiquettes_active
    ON promotions_etiquettes(catalogue_vente_id) WHERE statut = 'active';

-- ===========================================================================
-- v8.1 — Historique des impressions d'étiquettes prix (journal, jamais modifié)
-- ===========================================================================
-- Une ligne par produit et par impression ; `lot` regroupe les lignes d'un même
-- clic « Imprimer ». prix_ttc = prix IMPRIMÉ (prix promo pour une étiquette promo).
--   type : normal | promo | libre      mode : serveur | navigateur
CREATE TABLE IF NOT EXISTS impressions_etiquettes (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    lot                TEXT    NOT NULL,
    imprime_at         DATETIME NOT NULL,
    catalogue_vente_id INTEGER,
    libelle            TEXT,
    quantite           INTEGER NOT NULL DEFAULT 1,
    type               TEXT    NOT NULL DEFAULT 'normal',
    prix_ttc           REAL,
    mode               TEXT    NOT NULL DEFAULT 'serveur',
    role               TEXT,
    FOREIGN KEY (catalogue_vente_id) REFERENCES catalogue_vente(id) ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS idx_impressions_etiquettes_date
    ON impressions_etiquettes(imprime_at DESC);

-- ===========================================================================
-- v8.2 — Produits étiquetés hors catalogue, à créer (voir src/produits_a_creer.py)
-- ===========================================================================
-- Étiquette prix imprimée pour un article absent du catalogue de vente = nouveau
-- produit en rayon → tâche du Hub jusqu'à sa création au catalogue de vente.
-- Une seule demande en attente par nom normalisé (sans accents ni majuscules).
--   statut : en_attente | cree | ignore
-- impressions_etiquettes.unite_vente : unité d'une étiquette hors catalogue
-- (type 'hors_catalogue'), pour la réimprimer depuis l'historique.
CREATE TABLE IF NOT EXISTS produits_a_creer (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    nom                TEXT    NOT NULL,
    nom_normalise      TEXT    NOT NULL,
    prix_vente_ttc     REAL,
    unite_vente        TEXT    NOT NULL DEFAULT 'kg',
    nb_etiquettes      INTEGER NOT NULL DEFAULT 1,
    premiere_at        DATETIME NOT NULL,
    derniere_at        DATETIME NOT NULL,
    statut             TEXT    NOT NULL DEFAULT 'en_attente',
    catalogue_vente_id INTEGER,
    traite_at          DATETIME,
    FOREIGN KEY (catalogue_vente_id) REFERENCES catalogue_vente(id) ON DELETE SET NULL
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_produits_a_creer_attente
    ON produits_a_creer(nom_normalise) WHERE statut = 'en_attente';
"""

SEED_SQL = """
INSERT OR IGNORE INTO boutiques (id, nom, adresse, siret)
VALUES (1, 'Au Comptoir des Lilas', '122 rue de Paris, Les Lilas, 93260', '');

INSERT OR IGNORE INTO enceintes (id, boutique_id, nom, type, sonde_zigbee_id, seuil_temp_min, seuil_temp_max, seuil_hum_max, delai_alerte_minutes)
VALUES
(1, 1, 'Chambre froide 1', 'chambre_froide', 'chambre_froide_1',  0.0,  4.0, 90.0, 30),
(2, 1, 'Chambre froide 2', 'chambre_froide', 'chambre_froide_2',  0.0,  4.0, 90.0, 30),
(3, 1, 'vitrine',          'vitrine',        'vitrine',            0.0,  4.0, 90.0, 30),
(4, 1, 'laboratoire',      'laboratoire',    'laboratoire',       10.0, 15.0, 80.0, 30);
"""

SEED_SQL_PHASE2 = """
-- Règles DLC par défaut (boutique 1)
INSERT OR IGNORE INTO regles_dlc (boutique_id, categorie, dlc_jours, note) VALUES
(1, 'viande_hachee',    1, 'Viande hachée fraîche'),
(1, 'viande_pieces',    3, 'Pièces de viande entières'),
(1, 'preparation_crue', 2, 'Préparations crues : merguez, saucisses...'),
(1, 'charcuterie',      5, 'Charcuterie'),
(1, 'traiteur',         3, 'Traiteur');

-- Types de tâches HACCP par défaut (boutique 1)
-- Quotidien : géré par module Nettoyage (nettoyage.html, table dédiée)
-- Hebdomadaire : géré par module Nuisibles (nuisibles.html)
-- Trimestriel : géré par module Étalonnage (etalonnage.html)
INSERT OR IGNORE INTO tache_types (boutique_id, code, libelle, frequence, heure_cible, photo_requise) VALUES
(1, 'etalonnage_thermometres',    'Étalonnage thermomètres',                    'trimestriel',   NULL,    0),
(1, 'action_corrective_temp',     'Action corrective température',               'evenementiel',  NULL,    0),
(1, 'pieges_rongeurs',            'Présence rongeurs sur pièges',                'hebdomadaire',  NULL,    0),
(1, 'nettoyage_pieges_oiseaux',   'Nettoyage pièges oiseaux',                    'hebdomadaire',  NULL,    0),
(1, 'controle_huile_friture',     'Contrôle huile de friture',                   'evenementiel',  NULL,    0),
(1, 'suivi_decongélation',        'Suivi décongélation',                         'evenementiel',  NULL,    0),
(1, 'suivi_congelation',          'Suivi congélation',                           'evenementiel',  NULL,    0),
(1, 'tiac',                       'TIAC — Toxi-infection alimentaire collective', 'exceptionnel',  NULL,    1);

-- Pièges rongeurs par défaut (boutique 1)
INSERT OR IGNORE INTO pieges (boutique_id, type, identifiant, localisation) VALUES
(1, 'rongeur', 'P1', 'Entrée laboratoire'),
(1, 'rongeur', 'P2', 'Fond laboratoire'),
(1, 'oiseau',  'P3', 'Entrée boutique');

-- Paramètres DLC par défaut (boutique 1) — seuils en jours
INSERT OR IGNORE INTO parametres (boutique_id, cle, valeur) VALUES
(1, 'dlc_alerte_rouge_jours',  '1'),
(1, 'dlc_alerte_orange_jours', '3'),
(1, 'dlc_alerte_jaune_jours',  '7');

"""

# ---------------------------------------------------------------------------
# Connexion
# ---------------------------------------------------------------------------

@asynccontextmanager
async def get_db():
    """Context manager : ouvre et ferme proprement la connexion SQLite."""
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        await db.execute("PRAGMA foreign_keys = ON")
        yield db


async def init_db() -> None:
    """Crée le schéma et insère les données initiales si la base est vide."""
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        await db.executescript(SCHEMA_SQL)
        await db.executescript(SEED_SQL)

        # SEED_SQL_PHASE2 (pièges, types de tâches, règles/paramètres DLC) :
        # données de configuration modifiables par l'admin. On ne les insère
        # qu'UNE SEULE FOIS, à la création de la base, sinon un INSERT OR IGNORE
        # à chaque démarrage ressusciterait les éléments supprimés via l'admin.
        # Drapeau idempotent stocké dans `parametres`.
        cur = await db.execute(
            "SELECT 1 FROM parametres WHERE boutique_id = 1 AND cle = 'seed_phase2_done'"
        )
        seed_deja_fait = await cur.fetchone() is not None
        if not seed_deja_fait:
            # La base est-elle réellement neuve, ou déjà exploitée ?
            # (bases d'avant ce drapeau : on ne doit PAS relancer le seed, sinon
            #  on ressusciterait les pièges / tâches déjà supprimés par l'admin.)
            cur = await db.execute(
                "SELECT "
                "(SELECT COUNT(*) FROM pieges) + "
                "(SELECT COUNT(*) FROM tache_types) + "
                "(SELECT COUNT(*) FROM personnel)"
            )
            base_deja_exploitee = (await cur.fetchone())[0] > 0
            if not base_deja_exploitee:
                await db.executescript(SEED_SQL_PHASE2)
                logger.info("Seed initial Phase 2 inséré (première création de la base)")
            else:
                logger.info("Base existante : seed Phase 2 ignoré, drapeau posé")
            await db.execute(
                "INSERT OR IGNORE INTO parametres (boutique_id, cle, valeur) "
                "VALUES (1, 'seed_phase2_done', '1')"
            )
            await db.commit()
        # Migration : ajout colonne nom dans personnel (nullable, rétrocompatible)
        cur = await db.execute("PRAGMA table_info(personnel)")
        cols_pers = {row[1] for row in await cur.fetchall()}
        if "nom" not in cols_pers:
            logger.info("Migration : ajout colonne nom dans personnel")
            await db.execute("ALTER TABLE personnel ADD COLUMN nom TEXT")
            await db.commit()

        # Migration : refonte schéma réception (tables vides en prod, recréation si ancien schéma)
        cur = await db.execute("PRAGMA table_info(receptions)")
        cols_rec = {row[1] for row in await cur.fetchall()}
        if "personnel_id" not in cols_rec:
            logger.info("Migration : refonte tables receptions / reception_lignes")
            await db.execute("DROP TABLE IF EXISTS reception_lignes")
            await db.execute("DROP TABLE IF EXISTS receptions")
            await db.executescript("""
CREATE TABLE IF NOT EXISTS receptions (
    id                       INTEGER PRIMARY KEY AUTOINCREMENT,
    personnel_id             INTEGER NOT NULL,
    date_reception           DATE    DEFAULT CURRENT_DATE,
    heure_reception          TEXT    NOT NULL,
    temperature_camion       REAL,
    proprete_camion          TEXT    DEFAULT 'satisfaisant',
    proprete_photo_filename  TEXT,
    camion_conforme          INTEGER DEFAULT 1,
    fournisseur_principal_id INTEGER,
    photo_bl_filename        TEXT,
    numero_bon_livraison     TEXT,
    commentaire              TEXT,
    conformite_globale       TEXT    DEFAULT 'conforme',
    livraison_refusee        INTEGER DEFAULT 0,
    information_ddpp         INTEGER DEFAULT 0,
    commentaire_nc           TEXT,
    statut                   TEXT    DEFAULT 'en_cours',
    created_at               DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (personnel_id)             REFERENCES personnel(id),
    FOREIGN KEY (fournisseur_principal_id) REFERENCES fournisseurs(id)
);
CREATE TABLE IF NOT EXISTS reception_lignes (
    id                        INTEGER PRIMARY KEY AUTOINCREMENT,
    reception_id              INTEGER NOT NULL,
    produit_id                INTEGER,
    fournisseur_id            INTEGER,
    numero_lot                TEXT,
    dlc                       DATE,
    dluo                      DATE,
    origine                   TEXT    DEFAULT 'France',
    poids_kg                  REAL,
    temperature_reception     REAL,
    temperature_conforme      INTEGER,
    couleur_conforme          INTEGER DEFAULT 1,
    couleur_observation       TEXT,
    consistance_conforme      INTEGER DEFAULT 1,
    consistance_observation   TEXT,
    exsudat_conforme          INTEGER DEFAULT 1,
    exsudat_observation       TEXT,
    odeur_conforme            INTEGER DEFAULT 1,
    odeur_observation         TEXT,
    ph_valeur                 REAL,
    ph_conforme               INTEGER,
    conforme                  INTEGER DEFAULT 1,
    created_at                DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (reception_id)   REFERENCES receptions(id),
    FOREIGN KEY (produit_id)     REFERENCES produits(id),
    FOREIGN KEY (fournisseur_id) REFERENCES fournisseurs(id)
);
""")

        # Migration : table fiches_incident (ajout v2.1)
        cur_fi = await db.execute("PRAGMA table_info(fiches_incident)")
        if not await cur_fi.fetchone():
            await db.execute("""
CREATE TABLE IF NOT EXISTS fiches_incident (
    id                         INTEGER PRIMARY KEY AUTOINCREMENT,
    reception_id               INTEGER NOT NULL,
    reception_ligne_id         INTEGER,
    date_incident              DATE    DEFAULT CURRENT_DATE,
    heure_incident             TEXT    NOT NULL,
    fournisseur_id             INTEGER,
    produit_id                 INTEGER,
    numero_lot                 TEXT,
    nature_probleme            TEXT    NOT NULL,
    description                TEXT,
    action_immediate           TEXT    NOT NULL,
    livreur_present            INTEGER NOT NULL DEFAULT 0,
    signature_livreur_filename TEXT,
    etiquette_reprise_imprimee INTEGER DEFAULT 0,
    action_corrective          TEXT,
    suivi                      TEXT,
    statut                     TEXT    DEFAULT 'ouverte',
    cloturee_par               INTEGER,
    cloturee_le                DATETIME,
    created_at                 DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (reception_id)       REFERENCES receptions(id),
    FOREIGN KEY (reception_ligne_id) REFERENCES reception_lignes(id),
    FOREIGN KEY (fournisseur_id)     REFERENCES fournisseurs(id),
    FOREIGN KEY (produit_id)         REFERENCES produits(id),
    FOREIGN KEY (cloturee_par)       REFERENCES personnel(id)
)
""")

        # Autres migrations incrémentales
        migrations = [
            # reception_lignes : nouveaux champs v2.2
            "ALTER TABLE reception_lignes ADD COLUMN temperature_coeur REAL",
            "ALTER TABLE reception_lignes ADD COLUMN lot_interne INTEGER DEFAULT 0",
            # fiches_incident : temperature_coeur + commentaire (remplace suivi)
            "ALTER TABLE fiches_incident ADD COLUMN temperature_coeur REAL",
            "ALTER TABLE fiches_incident ADD COLUMN commentaire TEXT",
            # Table compteur lots internes
            """CREATE TABLE IF NOT EXISTS lot_interne_counters (
                code_unique TEXT NOT NULL,
                date_jjmmyy TEXT NOT NULL,
                counter     INTEGER DEFAULT 0,
                PRIMARY KEY (code_unique, date_jjmmyy)
            )""",
            # produits : tolerance temperature (v2.3)
            "ALTER TABLE produits ADD COLUMN temperature_tolerance REAL DEFAULT 2.0",
            # fiches_incident : fournisseur_nom pour fournisseurs sans ID (v2.4)
            "ALTER TABLE fiches_incident ADD COLUMN fournisseur_nom TEXT",
            # produits : type_produit pour distinguer brut / fini (v2.6)
            "ALTER TABLE produits ADD COLUMN type_produit TEXT NOT NULL DEFAULT 'brut'",
            # fabrications : dlc_finale calculée selon HACCP (v2.7)
            "ALTER TABLE fabrications ADD COLUMN dlc_finale TEXT",
            # fabrications : poids fabriqué en kg pour traçabilité légale (v2.9)
            "ALTER TABLE fabrications ADD COLUMN poids_fabrique REAL",
            # receptions : fournisseur_nom pour saisies manuelles sans ID (v2.8)
            "ALTER TABLE receptions ADD COLUMN fournisseur_nom TEXT",
            # reception_lignes : fournisseur_nom pour saisies manuelles sans ID (v2.8)
            "ALTER TABLE reception_lignes ADD COLUMN fournisseur_nom TEXT",
            # EET01 — Thermomètres de référence (v3.0)
            """CREATE TABLE IF NOT EXISTS thermometres_ref (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                boutique_id  INTEGER NOT NULL DEFAULT 1,
                nom          TEXT    NOT NULL,
                numero_serie TEXT,
                actif        BOOLEAN DEFAULT 1,
                created_at   DATETIME DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(boutique_id, nom)
            )""",
            # EET01 — Étalonnages (v3.0)
            """CREATE TABLE IF NOT EXISTS etalonnages (
                id                  INTEGER PRIMARY KEY AUTOINCREMENT,
                reference           TEXT    NOT NULL DEFAULT 'EET01',
                date_etalonnage     DATE    NOT NULL,
                thermometre_ref_id  INTEGER NOT NULL,
                temperature_mesuree REAL    NOT NULL,
                conforme            INTEGER NOT NULL,
                action_corrective   TEXT    NOT NULL,
                operateur           TEXT    NOT NULL,
                commentaire         TEXT,
                created_at          DATETIME DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (thermometre_ref_id) REFERENCES thermometres_ref(id)
            )""",
            "CREATE INDEX IF NOT EXISTS idx_etalonnages_date ON etalonnages(date_etalonnage)",
            # EET01 — Comparaisons sondes (v3.0)
            """CREATE TABLE IF NOT EXISTS etalonnage_comparaisons (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                etalonnage_id   INTEGER NOT NULL,
                enceinte_id     INTEGER NOT NULL,
                enceinte_nom    TEXT    NOT NULL,
                temp_zigbee     REAL    NOT NULL,
                temp_reference  REAL    NOT NULL,
                ecart           REAL    NOT NULL,
                conforme        INTEGER NOT NULL,
                created_at      DATETIME DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (etalonnage_id) REFERENCES etalonnages(id),
                FOREIGN KEY (enceinte_id)   REFERENCES enceintes(id)
            )""",
            # v3.1 — Rapatriement dans SCHEMA_SQL des tables auparavant créées
            # à la volée par les routes (cuissons, refroidissements, nettoyage,
            # nuisibles). Pour les bases déjà déployées, on ajoute boutique_id.
            "ALTER TABLE cuissons            ADD COLUMN boutique_id INTEGER NOT NULL DEFAULT 1",
            "ALTER TABLE refroidissements    ADD COLUMN boutique_id INTEGER NOT NULL DEFAULT 1",
            "ALTER TABLE refroidissements    ADD COLUMN temperature_initiale REAL DEFAULT 75.0",
            "ALTER TABLE taches_nettoyage    ADD COLUMN boutique_id INTEGER NOT NULL DEFAULT 1",
            "ALTER TABLE registre_nettoyage  ADD COLUMN boutique_id INTEGER NOT NULL DEFAULT 1",
            "ALTER TABLE nuisibles_controles ADD COLUMN boutique_id INTEGER NOT NULL DEFAULT 1",
            # v3.2 — DLC = J+3 sur cuisson / refroidissement (règle HACCP transformation)
            "ALTER TABLE cuissons         ADD COLUMN dlc_finale DATE",
            "ALTER TABLE refroidissements ADD COLUMN dlc_finale DATE",
            # Rétro-remplissage des lignes existantes
            f"UPDATE cuissons         SET dlc_finale = date(date_cuisson,         '+{DLC_JOURS_TRANSFORMATION} days') WHERE dlc_finale IS NULL",
            f"UPDATE refroidissements SET dlc_finale = date(date_refroidissement, '+{DLC_JOURS_TRANSFORMATION} days') WHERE dlc_finale IS NULL",
            # v3.3 — Traçabilité refroidissement : numerotet reception_ligne_id pour retrouver le lot
            "ALTER TABLE refroidissements ADD COLUMN numero_lot TEXT",
            "ALTER TABLE refroidissements ADD COLUMN reception_ligne_id INTEGER",
            # v3.4 — Étiquettes des produits transformés (cuisson / refroidissement / fabrication)
            "ALTER TABLE etiquettes_generees ADD COLUMN source_type TEXT",
            "ALTER TABLE etiquettes_generees ADD COLUMN source_id INTEGER",
            # v3.5 — Statut réception : produits visibles en stock uniquement après clôture
            "ALTER TABLE receptions ADD COLUMN statut TEXT DEFAULT 'en_cours'",
            # v3.6 — Refus livraison multi-BL : 1 BL par fournisseur (au-delà du fournisseur principal)
            """CREATE TABLE IF NOT EXISTS reception_bls_supplementaires (
                id                INTEGER PRIMARY KEY AUTOINCREMENT,
                reception_id      INTEGER NOT NULL,
                fournisseur_id    INTEGER,
                fournisseur_nom   TEXT,
                photo_bl_filename TEXT,
                ordre             INTEGER DEFAULT 0,
                created_at        DATETIME DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (reception_id)   REFERENCES receptions(id),
                FOREIGN KEY (fournisseur_id) REFERENCES fournisseurs(id)
            )""",
            "CREATE INDEX IF NOT EXISTS idx_reception_bls_reception ON reception_bls_supplementaires(reception_id)",
            # v3.7 — Photo du problème de propreté camion (NC propreté)
            "ALTER TABLE receptions ADD COLUMN proprete_photo_filename TEXT",
            # v3.8 — Cuisson depuis une fabrication (produit fini cru → cuisson)
            "ALTER TABLE cuissons ADD COLUMN fabrication_id INTEGER",
            # v4.0 — Signature opérateur sur les résultats de quiz (attestation)
            "ALTER TABLE quiz_resultats ADD COLUMN signature TEXT",
            # v4.1 — Carte des pièges (positions sur le plan de la boutique)
            """CREATE TABLE IF NOT EXISTS nuisibles_pieges_carte (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                boutique_id INTEGER NOT NULL DEFAULT 1,
                type_id     INTEGER NOT NULL,
                piege_num   INTEGER NOT NULL,
                pos_x       REAL    NOT NULL,
                pos_y       REAL    NOT NULL,
                UNIQUE(boutique_id, type_id, piege_num),
                FOREIGN KEY (boutique_id) REFERENCES boutiques(id)
            )""",
            # v4.3 — Délai notification perte de signal indépendant du délai température
            "ALTER TABLE enceintes ADD COLUMN delai_perte_signal_minutes INTEGER DEFAULT 720",
            # v4.2 — Opérateur en FK personnel (au lieu de prénom TEXT) sur 4 modules
            "ALTER TABLE registre_nettoyage ADD COLUMN personnel_id INTEGER REFERENCES personnel(id)",
            "ALTER TABLE etalonnages        ADD COLUMN personnel_id INTEGER REFERENCES personnel(id)",
            "ALTER TABLE tache_validations  ADD COLUMN personnel_id INTEGER REFERENCES personnel(id)",
            "ALTER TABLE nuisibles_controles ADD COLUMN personnel_id INTEGER REFERENCES personnel(id)",
            # v5.0 — Module Achats : enrichissement fournisseurs
            "ALTER TABLE fournisseurs ADD COLUMN email_commercial TEXT",
            "ALTER TABLE fournisseurs ADD COLUMN telephone TEXT",
            "ALTER TABLE fournisseurs ADD COLUMN adresse TEXT",
            "ALTER TABLE fournisseurs ADD COLUMN conditions_paiement TEXT",
            # v5.1 — Fournisseurs : délai paiement, jours livraison, commentaire, rythme, heures
            "ALTER TABLE fournisseurs ADD COLUMN delai_paiement_jours INTEGER",
            "ALTER TABLE fournisseurs ADD COLUMN jours_livraison TEXT",
            "ALTER TABLE fournisseurs ADD COLUMN commentaire TEXT",
            "ALTER TABLE fournisseurs ADD COLUMN rythme_livraison TEXT",
            "ALTER TABLE fournisseurs ADD COLUMN heure_limite_commande TEXT",
            "ALTER TABLE fournisseurs ADD COLUMN heure_livraison TEXT",
            "ALTER TABLE fournisseurs ADD COLUMN nom_commercial TEXT",
            # v5.2 — Catalogue fournisseur : format prix + unité colis
            "ALTER TABLE catalogue_fournisseur ADD COLUMN format_prix TEXT DEFAULT 'kg'",
            "ALTER TABLE catalogue_fournisseur ADD COLUMN unite_colis TEXT",
            # v5.3 — Catalogue fournisseur : conditionnement chiffré pour calcul du coût
            # qte_par_colis et poids_unitaire_kg = données brutes saisies.
            # poids_colis_kg = calculé (qte_par_colis × poids_unitaire_kg) côté code.
            "ALTER TABLE catalogue_fournisseur ADD COLUMN qte_par_colis REAL",
            "ALTER TABLE catalogue_fournisseur ADD COLUMN poids_unitaire_kg REAL",
            "ALTER TABLE catalogue_fournisseur ADD COLUMN poids_colis_kg REAL",
            # v5.7 — Catalogue fournisseur : classification famille / sous-famille
            "ALTER TABLE catalogue_fournisseur ADD COLUMN famille TEXT",
            "ALTER TABLE catalogue_fournisseur ADD COLUMN sous_famille TEXT",
            # v5.8 — Catalogue fournisseur : unités de commande autorisées par le
            # fournisseur (remplace le champ libre conditionnement). Liste CSV
            # parmi kg / piece / colis. Défaut = tout autorisé (rien de cassé).
            "ALTER TABLE catalogue_fournisseur ADD COLUMN unites_autorisees TEXT DEFAULT 'kg,piece,colis'",
            # v5.0 — reception_lignes : lien vers catalogue fournisseur + date abattage carcasses
            "ALTER TABLE reception_lignes ADD COLUMN catalogue_fournisseur_id INTEGER REFERENCES catalogue_fournisseur(id)",
            "ALTER TABLE reception_lignes ADD COLUMN date_abattage DATE",
            # v5.0 — nouvelles tables module Achats (idempotent via SCHEMA_SQL)
            """CREATE TABLE IF NOT EXISTS catalogue_fournisseur (
                id               INTEGER PRIMARY KEY AUTOINCREMENT,
                fournisseur_id   INTEGER NOT NULL,
                code_article     TEXT    NOT NULL,
                designation      TEXT    NOT NULL,
                prix_achat_ht    REAL    NOT NULL DEFAULT 0.0,
                tva_percent      REAL    DEFAULT 5.5,
                conditionnement  TEXT,
                famille          TEXT,
                sous_famille     TEXT,
                dlc_type         TEXT    DEFAULT 'dlc',
                dlc_jours        INTEGER,
                actif            INTEGER DEFAULT 1,
                date_maj         DATETIME DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (fournisseur_id) REFERENCES fournisseurs(id),
                UNIQUE(fournisseur_id, code_article)
            )""",
            """CREATE TABLE IF NOT EXISTS commandes (
                id                    INTEGER PRIMARY KEY AUTOINCREMENT,
                boutique_id           INTEGER NOT NULL DEFAULT 1,
                fournisseur_id        INTEGER NOT NULL,
                numero_commande       TEXT    UNIQUE,
                date_commande         DATE    NOT NULL DEFAULT CURRENT_DATE,
                date_livraison_prevue DATE,
                statut                TEXT    NOT NULL DEFAULT 'brouillon',
                montant_total_ht      REAL    DEFAULT 0.0,
                commentaire           TEXT,
                personnel_id          INTEGER,
                date_envoi_mail       DATETIME,
                created_at            DATETIME DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (boutique_id)    REFERENCES boutiques(id),
                FOREIGN KEY (fournisseur_id) REFERENCES fournisseurs(id),
                FOREIGN KEY (personnel_id)   REFERENCES personnel(id)
            )""",
            """CREATE TABLE IF NOT EXISTS commande_lignes (
                id                       INTEGER PRIMARY KEY AUTOINCREMENT,
                commande_id              INTEGER NOT NULL,
                catalogue_fournisseur_id INTEGER,
                code_article             TEXT    NOT NULL,
                designation              TEXT    NOT NULL,
                prix_unitaire_ht         REAL    NOT NULL DEFAULT 0.0,
                quantite_commandee       REAL    NOT NULL,
                unite                    TEXT    NOT NULL DEFAULT 'kg',
                montant_ht               REAL    DEFAULT 0.0,
                commentaire_ligne        TEXT,
                created_at               DATETIME DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (commande_id)              REFERENCES commandes(id) ON DELETE CASCADE,
                FOREIGN KEY (catalogue_fournisseur_id) REFERENCES catalogue_fournisseur(id)
            )""",
            """CREATE TABLE IF NOT EXISTS commande_receptions_mapping (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                commande_id  INTEGER NOT NULL,
                reception_id INTEGER NOT NULL,
                date_liaison DATETIME DEFAULT CURRENT_TIMESTAMP,
                personnel_id INTEGER,
                FOREIGN KEY (commande_id)  REFERENCES commandes(id),
                FOREIGN KEY (reception_id) REFERENCES receptions(id),
                FOREIGN KEY (personnel_id) REFERENCES personnel(id),
                UNIQUE(commande_id, reception_id)
            )""",
            """CREATE TABLE IF NOT EXISTS panier_lignes (
                id                       INTEGER PRIMARY KEY AUTOINCREMENT,
                boutique_id              INTEGER NOT NULL DEFAULT 1,
                catalogue_fournisseur_id INTEGER,
                fournisseur_id           INTEGER NOT NULL,
                fournisseur_nom          TEXT    NOT NULL,
                code_article             TEXT    NOT NULL,
                designation              TEXT    NOT NULL,
                quantite                 REAL    NOT NULL DEFAULT 1.0,
                unite                    TEXT    NOT NULL DEFAULT 'kg',
                prix_ht                  REAL    NOT NULL DEFAULT 0.0,
                created_at               DATETIME DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (fournisseur_id)           REFERENCES fournisseurs(id),
                FOREIGN KEY (catalogue_fournisseur_id) REFERENCES catalogue_fournisseur(id)
            )""",
            """CREATE TABLE IF NOT EXISTS maturation_carcasses (
                id                     INTEGER PRIMARY KEY AUTOINCREMENT,
                reception_ligne_id     INTEGER NOT NULL,
                numero_lot             TEXT    NOT NULL,
                date_abattage          DATE    NOT NULL,
                date_dernier_controle  DATE,
                etat_controle          TEXT,
                aspect                 TEXT,
                odeur                  TEXT,
                dessiccation           TEXT,
                poissage               TEXT,
                parage_effectue        INTEGER DEFAULT 0,
                commentaire_controle   TEXT,
                decision_humaine       TEXT,
                date_prochain_controle DATE,
                personnel_id           INTEGER,
                created_at             DATETIME DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (reception_ligne_id) REFERENCES reception_lignes(id),
                FOREIGN KEY (personnel_id)       REFERENCES personnel(id)
            )""",
            # v5.4 — Produits en attente de complétion (lot/DLC manquant à la réception).
            # statut='en_attente' → le produit n'entre PAS en stock tant que lot/DLC non saisis.
            "ALTER TABLE reception_lignes ADD COLUMN statut TEXT DEFAULT 'complet'",
            "ALTER TABLE reception_lignes ADD COLUMN dlc_type TEXT",        # 'dlc' | 'date_abattage' | 'no_dlc'
            "ALTER TABLE reception_lignes ADD COLUMN attente_motif TEXT",   # 'lot' | 'dlc' | 'lot_dlc' | 'produit'
            "CREATE INDEX IF NOT EXISTS idx_reception_lignes_statut ON reception_lignes(statut)",
            # v5.5 — Réception basée sur le catalogue achats : produit interne facultatif.
            # designation_libre = libellé de l'article catalogue fournisseur quand aucun
            # produit interne (table produits) n'est rattaché (produit_id NULL).
            "ALTER TABLE reception_lignes ADD COLUMN designation_libre TEXT",
            # v6.1 — Catalogue vente : classification famille / sous-famille (même référentiel qu'achats)
            "ALTER TABLE catalogue_vente ADD COLUMN sous_famille TEXT",
            # v6.2 — Comparateur fournisseurs : groupes de comparaison (paniers d'articles
            # catalogue désignant le même produit physique) pour arbitrer au prix €/kg.
            # Le prix €/kg est calculé à la volée depuis catalogue_fournisseur (format_prix,
            # prix_achat_ht, poids_colis_kg) — aucune colonne ajoutée au catalogue.
            """CREATE TABLE IF NOT EXISTS comparatif_groupe (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                boutique_id   INTEGER NOT NULL DEFAULT 1,
                nom           TEXT    NOT NULL,
                sous_famille  TEXT,
                date_creation DATETIME DEFAULT CURRENT_TIMESTAMP
            )""",
            """CREATE TABLE IF NOT EXISTS comparatif_groupe_ligne (
                groupe_id                INTEGER NOT NULL,
                catalogue_fournisseur_id INTEGER NOT NULL,
                PRIMARY KEY (groupe_id, catalogue_fournisseur_id),
                FOREIGN KEY (groupe_id) REFERENCES comparatif_groupe(id) ON DELETE CASCADE,
                FOREIGN KEY (catalogue_fournisseur_id) REFERENCES catalogue_fournisseur(id)
            )""",
            # v6.3 — Pilotage marge / sous-rayon : un groupe de comparaison peut être relié à
            # un produit du catalogue de VENTE (1↔1) et désigner UNE ligne fournisseur de
            # référence (l'arbitrage manuel de l'utilisateur, pas un « moins cher » auto).
            # La marge se calcule à la volée (prix_vente_HT − €/kg de la ligne choisie) ;
            # rien n'est stocké en dur. NULL partout = pas encore associé → pas de marge.
            "ALTER TABLE comparatif_groupe ADD COLUMN catalogue_vente_id INTEGER",  # FK catalogue_vente
            "ALTER TABLE comparatif_groupe ADD COLUMN ligne_choisie_id INTEGER",    # FK catalogue_fournisseur (∈ groupe)
            # v6.4 — Un même achat sert PLUSIEURS produits de vente (cuisse → steak haché, rôti,
            # bourguignon…). On casse le 1↔1 (colonne catalogue_vente_id ci-dessus) au profit d'une
            # table de liaison 1 groupe → N produits de vente. Unicité côté vente garantie par PK :
            # un produit de vente n'appartient qu'à un seul groupe (sinon marge ambiguë).
            """CREATE TABLE IF NOT EXISTS comparatif_groupe_vente (
                groupe_id          INTEGER NOT NULL,
                catalogue_vente_id INTEGER NOT NULL,
                PRIMARY KEY (catalogue_vente_id),
                FOREIGN KEY (groupe_id) REFERENCES comparatif_groupe(id) ON DELETE CASCADE,
                FOREIGN KEY (catalogue_vente_id) REFERENCES catalogue_vente(id)
            )""",
            # Reprise des associations 1↔1 déjà saisies vers la table de liaison (idempotent).
            """INSERT OR IGNORE INTO comparatif_groupe_vente (groupe_id, catalogue_vente_id)
               SELECT id, catalogue_vente_id FROM comparatif_groupe
               WHERE catalogue_vente_id IS NOT NULL""",
            # v6.4 — Vente au kg OU à la pièce. Pour une pièce, poids_piece_kg permet de ramener
            # le prix/pièce en €/kg équivalent (ou l'achat €/kg en coût/pièce) pour la marge.
            "ALTER TABLE catalogue_vente ADD COLUMN unite_vente TEXT DEFAULT 'kg'",  # 'kg' | 'piece'
            "ALTER TABLE catalogue_vente ADD COLUMN poids_piece_kg REAL",
            # v6.5 — La ligne d'achat de RÉFÉRENCE est désormais propre à CHAQUE produit de vente
            # (3 variétés de cordon bleu vendues = 3 achats différents). On la porte sur la liaison,
            # plus sur le groupe. NULL = pas encore choisie → marge indisponible pour ce produit.
            # La colonne globale comparatif_groupe.ligne_choisie_id (v6.3) devient inutilisée.
            "ALTER TABLE comparatif_groupe_vente ADD COLUMN ligne_choisie_id INTEGER",  # FK catalogue_fournisseur ∈ groupe
            # Reprise : les produits déjà associés héritent une fois de l'ancienne réf globale du groupe.
            """UPDATE comparatif_groupe_vente
               SET ligne_choisie_id = (
                   SELECT g.ligne_choisie_id FROM comparatif_groupe g WHERE g.id = comparatif_groupe_vente.groupe_id
               )
               WHERE ligne_choisie_id IS NULL""",
            # v6.6 — Sous-module FACTURE (module Achat). Une facture fournisseur rapproche
            # la COMMANDE (prix négocié, quantité demandée) et la RÉCEPTION (poids HACCP
            # réellement pesé à quai) avec ce que le fournisseur FACTURE. La facture ne
            # modifie JAMAIS la réception : poids_recu_kg est une copie figée au moment de
            # la création, reception_ligne_id garde le lien de traçabilité. Les écarts
            # (poids/prix/montant) sont calculés et stockés pour l'affichage + le suivi litige.
            """CREATE TABLE IF NOT EXISTS factures (
                id                        INTEGER PRIMARY KEY AUTOINCREMENT,
                boutique_id               INTEGER NOT NULL DEFAULT 1,
                fournisseur_id            INTEGER NOT NULL,
                reception_id              INTEGER,            -- livraison rapprochée
                commande_id               INTEGER,            -- déduite du mapping (référence)
                numero_facture            TEXT,               -- n° de la facture fournisseur (saisi)
                date_facture              DATE    NOT NULL DEFAULT CURRENT_DATE,
                statut                    TEXT    NOT NULL DEFAULT 'brouillon',  -- brouillon|validee|litige
                type                      TEXT    NOT NULL DEFAULT 'facture',    -- v7.3 facture|avoir
                facture_liee_id           INTEGER,            -- v7.3 avoir → facture d'origine
                total_ht_papier           REAL,               -- v7.3 total lu sur le papier (bouclage)
                total_ttc_papier          REAL,               -- v7.3
                montant_total_ht_facture  REAL    DEFAULT 0.0,   -- somme facturée
                montant_total_ht_attendu  REAL    DEFAULT 0.0,   -- somme commande (théorique)
                ecart_total_ht            REAL    DEFAULT 0.0,    -- facturé - attendu
                commentaire               TEXT,
                personnel_id              INTEGER,
                created_at                DATETIME DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (boutique_id)    REFERENCES boutiques(id),
                FOREIGN KEY (fournisseur_id) REFERENCES fournisseurs(id),
                FOREIGN KEY (reception_id)   REFERENCES receptions(id),
                FOREIGN KEY (commande_id)    REFERENCES commandes(id),
                FOREIGN KEY (personnel_id)   REFERENCES personnel(id)
            )""",
            """CREATE TABLE IF NOT EXISTS facture_lignes (
                id                       INTEGER PRIMARY KEY AUTOINCREMENT,
                facture_id               INTEGER NOT NULL,
                catalogue_fournisseur_id INTEGER,
                reception_ligne_id       INTEGER,        -- lien vers le poids HACCP (jamais modifié)
                code_article             TEXT,
                designation              TEXT    NOT NULL,
                unite                    TEXT    NOT NULL DEFAULT 'kg',
                -- v7.2 — unité du PRIX facturé + quantité facturée (colis/pièce) :
                unite_prix               TEXT    DEFAULT 'kg',
                quantite_facturee        REAL,
                -- v7.3 — nature de la ligne (marchandise|transport|taxe|consigne|remise|ajustement) + TVA :
                type_ligne               TEXT    NOT NULL DEFAULT 'marchandise',
                tva_pct                  REAL,
                -- REÇU (copie figée de la réception, lecture seule) :
                poids_recu_kg            REAL,
                -- COMMANDÉ (référence prix négocié) :
                prix_commande_ht         REAL,
                quantite_commandee       REAL,
                -- FACTURÉ (saisi par le gérant) :
                poids_facture_kg         REAL,
                prix_facture_ht          REAL,
                montant_facture_ht       REAL    DEFAULT 0.0,
                -- ÉCARTS (calculés) :
                ecart_poids_kg           REAL    DEFAULT 0.0,
                ecart_prix_ht            REAL    DEFAULT 0.0,
                ecart_montant_ht         REAL    DEFAULT 0.0,
                -- LITIGE :
                statut_ligne             TEXT    DEFAULT 'ok',   -- ok|litige
                commentaire_litige       TEXT,
                created_at               DATETIME DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (facture_id)               REFERENCES factures(id) ON DELETE CASCADE,
                FOREIGN KEY (catalogue_fournisseur_id) REFERENCES catalogue_fournisseur(id),
                FOREIGN KEY (reception_ligne_id)       REFERENCES reception_lignes(id)
            )""",
            "CREATE INDEX IF NOT EXISTS idx_factures_fournisseur ON factures(fournisseur_id, date_facture DESC)",
            "CREATE INDEX IF NOT EXISTS idx_factures_reception ON factures(reception_id)",
            "CREATE INDEX IF NOT EXISTS idx_facture_lignes_facture ON facture_lignes(facture_id)",
            # v7.4 — documents rattachés à une facture (PDF/image, conservation 10 ans)
            """CREATE TABLE IF NOT EXISTS facture_documents (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                facture_id  INTEGER NOT NULL,
                filename    TEXT    NOT NULL,
                type_mime   TEXT,
                origine     TEXT    DEFAULT 'facture',
                has_facturx INTEGER DEFAULT 0,
                importe_le  DATETIME DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (facture_id) REFERENCES factures(id) ON DELETE CASCADE
            )""",
            "CREATE INDEX IF NOT EXISTS idx_facture_documents_facture ON facture_documents(facture_id)",
            # v6.7 — Pages multiples par BL (un BL peut avoir plusieurs pages scannées).
            # La page 0 reste dans receptions.photo_bl_filename (rétrocompat).
            # Les pages 1+ sont stockées ici. Même structure pour les BLs supplémentaires
            # (bl_supplementaire_id non null) et le BL principal (bl_supplementaire_id null).
            """CREATE TABLE IF NOT EXISTS reception_bl_pages (
                id                       INTEGER PRIMARY KEY AUTOINCREMENT,
                reception_id             INTEGER NOT NULL,
                bl_supplementaire_id     INTEGER,
                page_num                 INTEGER NOT NULL DEFAULT 1,
                photo_filename           TEXT    NOT NULL,
                created_at               DATETIME DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (reception_id)         REFERENCES receptions(id),
                FOREIGN KEY (bl_supplementaire_id) REFERENCES reception_bls_supplementaires(id)
            )""",
            "CREATE INDEX IF NOT EXISTS idx_bl_pages_reception ON reception_bl_pages(reception_id)",
            # v5.9 — Fournisseurs : emails supplémentaires en copie (liste JSON)
            "ALTER TABLE fournisseurs ADD COLUMN emails_copie TEXT",
            # v6.8 — Module étiquettes prix (éditeur visuel, Brother QL-820NWBc)
            """CREATE TABLE IF NOT EXISTS modeles_etiquettes_prix (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                nom         TEXT    NOT NULL,
                config_json TEXT    NOT NULL,
                created_at  DATETIME DEFAULT CURRENT_TIMESTAMP
            )""",
            # v6.9 — Prix d'achat en réception (chaîne réception → facture → catalogue).
            # reception_lignes : prix lu sur le BL (rôle INDICATIF, pas la vérité comptable).
            "ALTER TABLE reception_lignes ADD COLUMN prix_unitaire_ht REAL",
            "ALTER TABLE reception_lignes ADD COLUMN montant_ht REAL",
            # Historique des prix d'achat constatés (1 ligne par réception, jamais d'écrasement)
            # + journal de la décision de MAJ du prix de référence catalogue (semi-auto).
            """CREATE TABLE IF NOT EXISTS historique_prix_achat (
                id                       INTEGER PRIMARY KEY AUTOINCREMENT,
                catalogue_fournisseur_id INTEGER NOT NULL,
                reception_id             INTEGER,
                reception_ligne_id       INTEGER,
                prix_ht                  REAL    NOT NULL,
                format_prix              TEXT    DEFAULT 'kg',
                prix_kg                  REAL,
                prix_kg_precedent        REAL,
                source                   TEXT    DEFAULT 'bl',
                applique_au_catalogue    INTEGER DEFAULT 0,
                date_constat             DATE    NOT NULL DEFAULT CURRENT_DATE,
                created_at               DATETIME DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (catalogue_fournisseur_id) REFERENCES catalogue_fournisseur(id),
                FOREIGN KEY (reception_id)             REFERENCES receptions(id),
                FOREIGN KEY (reception_ligne_id)       REFERENCES reception_lignes(id)
            )""",
            "CREATE INDEX IF NOT EXISTS idx_historique_prix_catalogue ON historique_prix_achat(catalogue_fournisseur_id, date_constat DESC)",
            # Pilotage CA — ventilation matin/soir + météo (ajoutées après la v1
            # de la table qui ne stockait que le total + commentaire).
            "ALTER TABLE ca_journalier ADD COLUMN montant_ttc_matin REAL DEFAULT 0",
            "ALTER TABLE ca_journalier ADD COLUMN nb_tickets_matin  INTEGER",
            "ALTER TABLE ca_journalier ADD COLUMN montant_ttc_soir  REAL DEFAULT 0",
            "ALTER TABLE ca_journalier ADD COLUMN nb_tickets_soir   INTEGER",
            "ALTER TABLE ca_journalier ADD COLUMN meteo             TEXT",
            # v7.0 — Inventaire VALORISÉ (stock comptable en €). Brique distincte du
            # stock FIFO traçabilité (qui suit les lots/DLC). Ici : une « photo » datée
            # du stock physique, chaque ligne valorisée au prix d'achat €/kg figé à la
            # saisie (via _calc_prix_kg). La somme des lignes = stock comptable à l'instant T.
            # Sert au calcul de marge : CA HT − (Achats HT + Stock Initial − Stock Final).
            """CREATE TABLE IF NOT EXISTS inventaires (
                id               INTEGER PRIMARY KEY AUTOINCREMENT,
                boutique_id      INTEGER NOT NULL DEFAULT 1,
                date_inventaire  DATE    NOT NULL DEFAULT CURRENT_DATE,
                libelle          TEXT,
                statut           TEXT    NOT NULL DEFAULT 'en_cours',  -- en_cours | cloture
                valeur_totale_ht REAL    DEFAULT 0.0,   -- figée à la clôture
                personnel_id     INTEGER,
                created_at       DATETIME DEFAULT CURRENT_TIMESTAMP,
                cloture_at       DATETIME,
                FOREIGN KEY (boutique_id)  REFERENCES boutiques(id),
                FOREIGN KEY (personnel_id) REFERENCES personnel(id)
            )""",
            # Une ligne = un article compté. prix_kg_fige + poids_kg_calcule + valeur_ht
            # sont figés au moment de la saisie : la photo reste juste même si le prix
            # catalogue évolue ensuite. catalogue_fournisseur_id = article de référence
            # (NULL toléré pour un article hors catalogue, identifié par designation_libre).
            """CREATE TABLE IF NOT EXISTS inventaire_lignes (
                id                       INTEGER PRIMARY KEY AUTOINCREMENT,
                inventaire_id            INTEGER NOT NULL,
                catalogue_fournisseur_id INTEGER,
                designation_libre        TEXT,
                quantite                 REAL    NOT NULL,
                unite_saisie             TEXT    NOT NULL DEFAULT 'kg',  -- kg | piece | colis
                prix_kg_fige             REAL,           -- €/kg figé (NULL si non valorisable)
                poids_kg_calcule         REAL,           -- quantité ramenée en kg
                valeur_ht                REAL,           -- poids_kg_calcule × prix_kg_fige
                created_at               DATETIME DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (inventaire_id)            REFERENCES inventaires(id) ON DELETE CASCADE,
                FOREIGN KEY (catalogue_fournisseur_id) REFERENCES catalogue_fournisseur(id)
            )""",
            "CREATE INDEX IF NOT EXISTS idx_inventaire_lignes_inv ON inventaire_lignes(inventaire_id)",
            # v7.1 — Achats HT RÉELS saisis (vérité comptable, rapprochée aux factures
            # fournisseurs sur leur DATE DE FACTURE = compta d'engagement). Sert au tableau
            # de bord marge : quand un montant réel est saisi pour une PÉRIODE, il PRIME sur
            # les achats calculés (réceptions valorisées), qui restent en référence.
            # Rattaché à la période EXACTE analysée (date_debut, date_fin) → éditable quelle
            # que soit la période, jamais bloqué. Une valeur par paire de dates (UPSERT).
            """CREATE TABLE IF NOT EXISTS achats_reels_periode (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                boutique_id  INTEGER NOT NULL DEFAULT 1,
                date_debut   TEXT    NOT NULL,          -- 'YYYY-MM-DD'
                date_fin     TEXT    NOT NULL,          -- 'YYYY-MM-DD'
                montant_ht   REAL    NOT NULL,
                commentaire  TEXT,
                personnel_id INTEGER,
                created_at   DATETIME DEFAULT CURRENT_TIMESTAMP,
                updated_at   DATETIME DEFAULT CURRENT_TIMESTAMP,
                UNIQUE (boutique_id, date_debut, date_fin),
                FOREIGN KEY (boutique_id)  REFERENCES boutiques(id),
                FOREIGN KEY (personnel_id) REFERENCES personnel(id)
            )""",
            # v7.2 — Suivi cuisson automatique : produits reçus déjà préparés (ex.
            # Lasagne, Gratin dauphinois, Parmentier de canard) dont chaque lot reçu
            # doit déclencher une tâche "à cuire" sur le Hub (cf. GET /api/cuisson/a-traiter).
            # NB : porté sur catalogue_vente en v7.4 — la colonne ci-dessous n'est plus
            # utilisée (99 % du stock réel n'a pas de produit interne). Conservée pour
            # ne pas casser les bases déjà migrées.
            "ALTER TABLE produits ADD COLUMN suivi_cuisson_auto INTEGER NOT NULL DEFAULT 0",
            # ===================================================================
            # v7.4 — Cuisson/Refroidissement rejoignent les catalogues Achats/Vente.
            # La v6.0 avait basculé Réception et Production, mais pas ces deux modules,
            # restés sur `produits` : 99 % des lignes de réception n'ayant pas de
            # produit interne, 100 % du stock réel était devenu non cuisinable.
            #   • catalogue_fournisseur_id = le lot d'ACHAT réellement cuit (source)
            #   • catalogue_vente_id       = ce que l'on produit (Lasagnes, Rosbeef cuit)
            # Le lien entre les deux est porté par le comparatif achats
            # (comparatif_groupe_vente → comparatif_groupe → comparatif_groupe_ligne).
            # `produit_id` devient nullable plus bas (rebuild de table).
            # ===================================================================
            "ALTER TABLE cuissons         ADD COLUMN catalogue_fournisseur_id INTEGER REFERENCES catalogue_fournisseur(id)",
            "ALTER TABLE cuissons         ADD COLUMN catalogue_vente_id       INTEGER REFERENCES catalogue_vente(id)",
            "ALTER TABLE refroidissements ADD COLUMN catalogue_fournisseur_id INTEGER REFERENCES catalogue_fournisseur(id)",
            "ALTER TABLE refroidissements ADD COLUMN catalogue_vente_id       INTEGER REFERENCES catalogue_vente(id)",
            # Suivi automatique du cycle cuisson→refroidissement, porté par le produit
            # de VENTE (ce qu'on produit), pas par l'article d'achat : un même achat
            # peut alimenter plusieurs produits de vente (cf. comparatif v6.4).
            "ALTER TABLE catalogue_vente  ADD COLUMN suivi_cuisson_auto INTEGER NOT NULL DEFAULT 0",
            # v7.5 — Exception "viande rouge en pièce entière" de la procédure de
            # cuisson (28/08/2026) : Bœuf/Agneau non haché/non injecté peut être
            # cuit à 55 °C (saignant) ou 63 °C (à point) au lieu du minimum général
            # de 75 °C, conformément à l'affiche interne (plus exigeante que le GBPH
            # 70°C/10min). `degre_cuisson` trace le choix fait par l'opérateur
            # ('saignant'|'a_point'|'bien_cuit'|'generale') — temperature_cible
            # (déjà existante) porte la valeur numérique correspondante.
            "ALTER TABLE cuissons ADD COLUMN degre_cuisson TEXT",
            # v7.7 — Prix de vente « marge maintenue » : historique de chaque changement de
            # prix de vente + propositions de nouveau prix quand le coût de référence bouge
            # (cf. SCHEMA_SQL et src/prix_vente.py). Nouvelles tables : rejouées ici pour les
            # bases existantes, sans effet si elles sont déjà là.
            """CREATE TABLE IF NOT EXISTS historique_prix_vente (
                id                 INTEGER PRIMARY KEY AUTOINCREMENT,
                catalogue_vente_id INTEGER NOT NULL,
                prix_ancien_ttc    REAL,
                prix_nouveau_ttc   REAL,
                cout_matiere       REAL,
                taux_marge_avant   REAL,
                taux_marge_apres   REAL,
                motif              TEXT    NOT NULL DEFAULT 'manuel',
                proposition_id     INTEGER,
                reception_id       INTEGER,
                role               TEXT,
                created_at         DATETIME DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (catalogue_vente_id) REFERENCES catalogue_vente(id) ON DELETE CASCADE,
                FOREIGN KEY (proposition_id)     REFERENCES propositions_prix_vente(id) ON DELETE SET NULL,
                FOREIGN KEY (reception_id)       REFERENCES receptions(id) ON DELETE SET NULL
            )""",
            "CREATE INDEX IF NOT EXISTS idx_historique_prix_vente_produit ON historique_prix_vente(catalogue_vente_id, created_at DESC)",
            """CREATE TABLE IF NOT EXISTS propositions_prix_vente (
                id                       INTEGER PRIMARY KEY AUTOINCREMENT,
                catalogue_vente_id       INTEGER NOT NULL,
                catalogue_fournisseur_id INTEGER,
                reception_id             INTEGER,
                origine                  TEXT    NOT NULL DEFAULT 'reception',
                prix_vente_reference_ttc REAL    NOT NULL,
                cout_reference           REAL    NOT NULL,
                taux_reference           REAL,
                marge_reference_ht       REAL,
                cout_nouveau             REAL    NOT NULL,
                statut                   TEXT    NOT NULL DEFAULT 'en_attente',
                prix_decide_ttc          REAL,
                decided_at               DATETIME,
                decided_role             TEXT,
                created_at               DATETIME DEFAULT CURRENT_TIMESTAMP,
                updated_at               DATETIME DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (catalogue_vente_id)       REFERENCES catalogue_vente(id) ON DELETE CASCADE,
                FOREIGN KEY (catalogue_fournisseur_id) REFERENCES catalogue_fournisseur(id) ON DELETE SET NULL,
                FOREIGN KEY (reception_id)             REFERENCES receptions(id) ON DELETE SET NULL
            )""",
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_propositions_prix_vente_attente ON propositions_prix_vente(catalogue_vente_id) WHERE statut = 'en_attente'",
            "CREATE INDEX IF NOT EXISTS idx_propositions_prix_vente_reception ON propositions_prix_vente(reception_id, statut)",
            # v7.8 — File des étiquettes prix à réimprimer (cf. SCHEMA_SQL et
            # src/file_etiquettes_prix.py). Nouvelle table, rejouée pour les bases existantes.
            """CREATE TABLE IF NOT EXISTS etiquettes_a_reimprimer (
                id                 INTEGER PRIMARY KEY AUTOINCREMENT,
                catalogue_vente_id INTEGER NOT NULL,
                prix_ancien_ttc    REAL,
                prix_nouveau_ttc   REAL,
                motif              TEXT,
                statut             TEXT    NOT NULL DEFAULT 'en_attente',
                mode               TEXT,
                created_at         DATETIME DEFAULT CURRENT_TIMESTAMP,
                updated_at         DATETIME DEFAULT CURRENT_TIMESTAMP,
                traite_at          DATETIME,
                FOREIGN KEY (catalogue_vente_id) REFERENCES catalogue_vente(id) ON DELETE CASCADE
            )""",
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_etiquettes_a_reimprimer_attente ON etiquettes_a_reimprimer(catalogue_vente_id) WHERE statut = 'en_attente'",
            # v7.9 — Unité du prix lu sur le BL ('kg' | 'piece' | 'colis') : sans elle,
            # un prix à la pièce/au colis était multiplié par le poids (montant faux).
            # NULL (lignes historiques) = repli sur le format du catalogue.
            "ALTER TABLE reception_lignes ADD COLUMN unite_prix TEXT",
            # v8.0 — Promotions sur étiquette (cf. SCHEMA_SQL et src/promos_etiquettes.py).
            # Nouvelle table, rejouée pour les bases existantes.
            """CREATE TABLE IF NOT EXISTS promotions_etiquettes (
                id                 INTEGER PRIMARY KEY AUTOINCREMENT,
                catalogue_vente_id INTEGER NOT NULL,
                prix_reference_ttc REAL    NOT NULL,
                prix_promo_ttc     REAL    NOT NULL,
                date_debut         DATE    NOT NULL,
                date_fin           DATE    NOT NULL,
                statut             TEXT    NOT NULL DEFAULT 'active',
                created_at         DATETIME DEFAULT CURRENT_TIMESTAMP,
                terminee_at        DATETIME,
                FOREIGN KEY (catalogue_vente_id) REFERENCES catalogue_vente(id) ON DELETE CASCADE
            )""",
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_promotions_etiquettes_active ON promotions_etiquettes(catalogue_vente_id) WHERE statut = 'active'",
            # v8.1 — Historique des impressions d'étiquettes prix (cf. SCHEMA_SQL).
            """CREATE TABLE IF NOT EXISTS impressions_etiquettes (
                id                 INTEGER PRIMARY KEY AUTOINCREMENT,
                lot                TEXT    NOT NULL,
                imprime_at         DATETIME NOT NULL,
                catalogue_vente_id INTEGER,
                libelle            TEXT,
                quantite           INTEGER NOT NULL DEFAULT 1,
                type               TEXT    NOT NULL DEFAULT 'normal',
                prix_ttc           REAL,
                mode               TEXT    NOT NULL DEFAULT 'serveur',
                role               TEXT,
                FOREIGN KEY (catalogue_vente_id) REFERENCES catalogue_vente(id) ON DELETE SET NULL
            )""",
            "CREATE INDEX IF NOT EXISTS idx_impressions_etiquettes_date ON impressions_etiquettes(imprime_at DESC)",
            # v8.2 — Produits étiquetés hors catalogue, à créer (cf. SCHEMA_SQL et
            # src/produits_a_creer.py) + unité des étiquettes hors catalogue dans l'historique.
            """CREATE TABLE IF NOT EXISTS produits_a_creer (
                id                 INTEGER PRIMARY KEY AUTOINCREMENT,
                nom                TEXT    NOT NULL,
                nom_normalise      TEXT    NOT NULL,
                prix_vente_ttc     REAL,
                unite_vente        TEXT    NOT NULL DEFAULT 'kg',
                nb_etiquettes      INTEGER NOT NULL DEFAULT 1,
                premiere_at        DATETIME NOT NULL,
                derniere_at        DATETIME NOT NULL,
                statut             TEXT    NOT NULL DEFAULT 'en_attente',
                catalogue_vente_id INTEGER,
                traite_at          DATETIME,
                FOREIGN KEY (catalogue_vente_id) REFERENCES catalogue_vente(id) ON DELETE SET NULL
            )""",
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_produits_a_creer_attente ON produits_a_creer(nom_normalise) WHERE statut = 'en_attente'",
            "ALTER TABLE impressions_etiquettes ADD COLUMN unite_vente TEXT",
            # v8.3 — Logo « Fait maison » sur les étiquettes prix : case de la fiche du
            # produit (catalogue de vente) ; gardé aussi pour les étiquettes libres / hors
            # catalogue (historique → réimpression à l'identique, produit à créer).
            "ALTER TABLE catalogue_vente ADD COLUMN fait_maison INTEGER NOT NULL DEFAULT 0",
            "ALTER TABLE impressions_etiquettes ADD COLUMN fait_maison INTEGER NOT NULL DEFAULT 0",
            "ALTER TABLE produits_a_creer ADD COLUMN fait_maison INTEGER NOT NULL DEFAULT 0",
            # v8.8 — Mentions des étiquettes prix (AOP, IGP, Label Rouge, Artisanal, Sans
            # nitrite ajouté, Local, Race à viande ; 2 au maximum) : liste JSON des clés
            # (brother_ql_prix.MENTIONS_ORDRE). Même trio que « Fait maison » (v8.3).
            "ALTER TABLE catalogue_vente ADD COLUMN mentions TEXT",
            "ALTER TABLE impressions_etiquettes ADD COLUMN mentions TEXT",
            "ALTER TABLE produits_a_creer ADD COLUMN mentions TEXT",
            # v9.0 — Mentions aussi sur l'article d'ACHAT (Label Rouge, AOP… ne sont plus
            # écrits dans la désignation) : reprises à la création du produit de vente.
            "ALTER TABLE catalogue_fournisseur ADD COLUMN mentions TEXT",
            # v8.4 — Pilotage CA : jour de fermeture enregistrable (CA 0, éteint le
            # rappel du Hub) et exclu des moyennes / paniers / profils.
            "ALTER TABLE ca_journalier ADD COLUMN ferme INTEGER NOT NULL DEFAULT 0",
            # v8.5 — Ajustements caisse/banque sortis de ca_journalier (cf. SCHEMA_SQL).
            # On ne déplace que les lignes d'ajustement PURES (aucun montant matin/soir) :
            # une ligne déjà ressaisie à l'écran CA est une vraie journée, on la laisse.
            """CREATE TABLE IF NOT EXISTS ca_ajustements (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                boutique_id  INTEGER NOT NULL DEFAULT 1,
                date_ca      DATE    NOT NULL,
                montant_ttc  REAL    NOT NULL,
                personnel_id INTEGER,
                created_at   DATETIME DEFAULT CURRENT_TIMESTAMP,
                UNIQUE (boutique_id, date_ca)
            )""",
            """INSERT OR IGNORE INTO ca_ajustements (boutique_id, date_ca, montant_ttc, personnel_id)
               SELECT boutique_id, date_ca, montant_ttc, personnel_id FROM ca_journalier
               WHERE commentaire = 'Ajustement caisse/banque' AND ferme = 0
                 AND COALESCE(montant_ttc_matin, 0) = 0 AND COALESCE(montant_ttc_soir, 0) = 0""",
            """DELETE FROM ca_journalier
               WHERE commentaire = 'Ajustement caisse/banque' AND ferme = 0
                 AND COALESCE(montant_ttc_matin, 0) = 0 AND COALESCE(montant_ttc_soir, 0) = 0
                 AND date_ca IN (SELECT date_ca FROM ca_ajustements)""",
            # v8.6 — Objectif de CA mensuel (cf. SCHEMA_SQL).
            """CREATE TABLE IF NOT EXISTS ca_objectifs (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                boutique_id  INTEGER NOT NULL DEFAULT 1,
                mois         TEXT    NOT NULL,
                objectif_ttc REAL    NOT NULL,
                updated_at   DATETIME DEFAULT CURRENT_TIMESTAMP,
                UNIQUE (boutique_id, mois)
            )""",
            # v8.7 — Fiche cuisson unique (cuisson + refroidissement, saisie après coup) :
            # ce que devient le produit cuit. Le passage des heures/T° en nullable exige
            # un rebuild de table → _migrer_cuissons_fiche_v87(), en fin de init_db().
            "ALTER TABLE cuissons ADD COLUMN suite TEXT",
            # v8.9 — Brouillon de saisie d'une réception non clôturée (JSON des cartes
            # « liste commande » : lot, DLC, poids, prix…). Ce n'est PAS du stock : il
            # sert seulement à retrouver la saisie après un rafraîchissement de page.
            # Vidé à la clôture.
            "ALTER TABLE receptions ADD COLUMN brouillon_saisie TEXT",
            # v9.1 — Étoile ⭐ « référence » cachée dans la page Commandes seulement.
            # La ligne choisie du comparatif (comparatif_groupe_vente.ligne_choisie_id)
            # n'est PAS touchée : elle sert aux calculs de marge.
            "ALTER TABLE catalogue_fournisseur ADD COLUMN ref_masquee_commande INTEGER NOT NULL DEFAULT 0",
            # v9.2 — Unité du BL ≠ configuration du catalogue (audit 04/12/2026).
            # montant_bl_ht : montant de l'article IMPRIMÉ sur le BL (lu par l'OCR),
            # porté par la 1re ligne de l'article ; sert de PREUVE de l'unité du prix
            # (prix × nb pièces = montant). Différent de montant_ht (prix × base recalculé).
            "ALTER TABLE reception_lignes ADD COLUMN montant_bl_ht REAL",
            # unite_bl_ignoree : « ne plus me demander » de passer cet article dans
            # l'unité lue sur le BL ('kg' | 'piece' | 'colis').
            "ALTER TABLE catalogue_fournisseur ADD COLUMN unite_bl_ignoree TEXT",
        ]
        for sql in migrations:
            try:
                await db.execute(sql)
            except Exception:
                pass

        # v5.6 — produit_id devient nullable dans reception_lignes.
        # La migration d'origine (refonte v2.2) créait la table avec NOT NULL,
        # ce qui bloque les réceptions sans produit interne (catalogue achats).
        # SQLite ne supporte pas ALTER COLUMN → recréation complète de la table.
        # IDEMPOTENT : on ne recrée la table QUE si produit_id est encore NOT NULL,
        # sinon on ne touche à rien (évite recréations inutiles + tables orphelines).
        try:
            cur_rl = await db.execute("PRAGMA table_info(reception_lignes)")
            cols_rl = await cur_rl.fetchall()
            # PRAGMA table_info : (cid, name, type, notnull, dflt_value, pk)
            produit_id_notnull = any(
                row[1] == "produit_id" and row[3] == 1 for row in cols_rl
            )
            if produit_id_notnull:
                logger.info("Migration v5.6 : produit_id → nullable dans reception_lignes")
                await db.executescript("""
PRAGMA foreign_keys=OFF;
DROP TABLE IF EXISTS reception_lignes_v56;
CREATE TABLE reception_lignes_v56 (
    id                        INTEGER PRIMARY KEY AUTOINCREMENT,
    reception_id              INTEGER NOT NULL,
    produit_id                INTEGER,
    catalogue_fournisseur_id  INTEGER,
    fournisseur_id            INTEGER,
    fournisseur_nom           TEXT,
    numero_lot                TEXT,
    lot_interne               INTEGER DEFAULT 0,
    dlc                       DATE,
    dluo                      DATE,
    date_abattage             DATE,
    dlc_type                  TEXT,
    statut                    TEXT    DEFAULT 'complet',
    attente_motif             TEXT,
    designation_libre         TEXT,
    origine                   TEXT    DEFAULT 'France',
    poids_kg                  REAL,
    prix_unitaire_ht          REAL,
    montant_ht                REAL,
    temperature_reception     REAL,
    temperature_conforme      INTEGER,
    temperature_coeur         REAL,
    couleur_conforme          INTEGER DEFAULT 1,
    couleur_observation       TEXT,
    consistance_conforme      INTEGER DEFAULT 1,
    consistance_observation   TEXT,
    exsudat_conforme          INTEGER DEFAULT 1,
    exsudat_observation       TEXT,
    odeur_conforme            INTEGER DEFAULT 1,
    odeur_observation         TEXT,
    ph_valeur                 REAL,
    ph_conforme               INTEGER,
    conforme                  INTEGER DEFAULT 1,
    created_at                DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (reception_id)             REFERENCES receptions(id),
    FOREIGN KEY (produit_id)               REFERENCES produits(id),
    FOREIGN KEY (catalogue_fournisseur_id) REFERENCES catalogue_fournisseur(id),
    FOREIGN KEY (fournisseur_id)           REFERENCES fournisseurs(id)
);
INSERT INTO reception_lignes_v56
    (id, reception_id, produit_id, catalogue_fournisseur_id,
     fournisseur_id, fournisseur_nom, numero_lot, lot_interne,
     dlc, dluo, date_abattage, dlc_type, statut, attente_motif,
     designation_libre, origine, poids_kg, prix_unitaire_ht, montant_ht,
     temperature_reception, temperature_conforme, temperature_coeur,
     couleur_conforme, couleur_observation,
     consistance_conforme, consistance_observation,
     exsudat_conforme, exsudat_observation,
     odeur_conforme, odeur_observation,
     ph_valeur, ph_conforme, conforme, created_at)
    SELECT id, reception_id, produit_id, catalogue_fournisseur_id,
           fournisseur_id, fournisseur_nom, numero_lot, lot_interne,
           dlc, dluo, date_abattage, dlc_type, statut, attente_motif,
           designation_libre, origine, poids_kg, prix_unitaire_ht, montant_ht,
           temperature_reception, temperature_conforme, temperature_coeur,
           couleur_conforme, couleur_observation,
           consistance_conforme, consistance_observation,
           exsudat_conforme, exsudat_observation,
           odeur_conforme, odeur_observation,
           ph_valeur, ph_conforme, conforme, created_at
    FROM reception_lignes;
DROP TABLE reception_lignes;
ALTER TABLE reception_lignes_v56 RENAME TO reception_lignes;
CREATE INDEX IF NOT EXISTS idx_reception_lignes_statut ON reception_lignes(statut);
PRAGMA foreign_keys=ON;
""")
                await db.commit()
        except Exception as e:
            logger.warning("Migration v5.6 produit_id nullable : %s", e)

        # NB : le passage de cuissons/refroidissements.produit_id en nullable (v7.4)
        # exige un rebuild de table (DROP/CREATE). Il ne peut pas se faire ici : la
        # connexion d'init garde des curseurs ouverts et le DROP la laisserait dans un
        # état verrouillé, faisant échouer toutes les migrations suivantes (v4.2, v5.8,
        # v5.9…). Il tourne donc sur une connexion dédiée, APRÈS l'init — voir
        # _migrer_cuisson_catalogues_v74(), appelée en fin de init_db().

        # Migration v3.5 — baseline historique du statut réception
        # ALTER TABLE remplit les lignes existantes avec 'en_cours' (default),
        # mais ces réceptions sont historiques et doivent être considérées clôturées.
        # Heuristique idempotente : si aucune réception n'a encore le statut 'cloturee',
        # on suppose qu'on vient d'ajouter la colonne → on marque tout le baseline.
        # Une fois exécutée, la condition est fausse et la migration ne tourne plus.
        try:
            cur_check = await db.execute("PRAGMA table_info(receptions)")
            cols_check = {row[1] for row in await cur_check.fetchall()}
            if 'statut' in cols_check:
                cur_count = await db.execute(
                    "SELECT "
                    "  (SELECT COUNT(*) FROM receptions) AS total, "
                    "  (SELECT COUNT(*) FROM receptions WHERE statut = 'cloturee') AS cloturee"
                )
                counts = await cur_count.fetchone()
                if counts and counts[0] > 0 and counts[1] == 0:
                    await db.execute("UPDATE receptions SET statut = 'cloturee'")
                    await db.commit()
                    logger.info(
                        "Migration v3.5 : %d réception(s) historique(s) "
                        "marquée(s) comme clôturée(s)",
                        counts[0],
                    )
        except Exception as e:
            logger.warning("Migration v3.5 statut réception : %s", e)

        # Migration v4.2 : backfill personnel_id depuis l'ancien prénom TEXT.
        # Idempotent : ne remplit que les lignes où personnel_id est encore NULL.
        # Le match se fait sur personnel.prenom (insensible à la casse / espaces).
        try:
            backfills = [
                ("registre_nettoyage", "operateur", True),
                ("etalonnages",        "operateur", False),  # pas de boutique_id
                ("tache_validations",  "operateur", True),
                ("nuisibles_controles", "visa",     True),
            ]
            for table, col_texte, a_boutique in backfills:
                # Vérifier que la colonne personnel_id existe bien (ALTER a pu déjà passer)
                cur_cols = await db.execute(f"PRAGMA table_info({table})")
                cols_t = {row[1] for row in await cur_cols.fetchall()}
                if "personnel_id" not in cols_t or col_texte not in cols_t:
                    continue
                if a_boutique:
                    await db.execute(
                        f"""
                        UPDATE {table}
                        SET personnel_id = (
                            SELECT p.id FROM personnel p
                            WHERE p.boutique_id = {table}.boutique_id
                              AND LOWER(TRIM(p.prenom)) = LOWER(TRIM({table}.{col_texte}))
                            LIMIT 1
                        )
                        WHERE personnel_id IS NULL
                          AND {col_texte} IS NOT NULL AND TRIM({col_texte}) <> ''
                        """
                    )
                else:
                    await db.execute(
                        f"""
                        UPDATE {table}
                        SET personnel_id = (
                            SELECT p.id FROM personnel p
                            WHERE LOWER(TRIM(p.prenom)) = LOWER(TRIM({table}.{col_texte}))
                            LIMIT 1
                        )
                        WHERE personnel_id IS NULL
                          AND {col_texte} IS NOT NULL AND TRIM({col_texte}) <> ''
                        """
                    )
            await db.commit()
            logger.info("Migration v4.2 : backfill personnel_id terminé")
        except Exception as e:
            logger.warning("Migration v4.2 backfill personnel_id : %s", e)

        # Migration v2.4 : rendre fournisseur_id nullable dans fiches_incident
        # (nécessaire quand le fournisseur est saisi manuellement sans ID BDD)
        try:
            cur_col = await db.execute("PRAGMA table_info(fiches_incident)")
            cols = await cur_col.fetchall()
            fourn_col = next((c for c in cols if c[1] == 'fournisseur_id'), None)
            # col[3] = notnull flag (1 = NOT NULL)
            if fourn_col and fourn_col[3] == 1:
                await db.execute("PRAGMA foreign_keys = OFF")
                await db.execute("DROP TABLE IF EXISTS fiches_incident_new")
                await db.execute("""
                    CREATE TABLE fiches_incident_new (
                        id                         INTEGER PRIMARY KEY AUTOINCREMENT,
                        reception_id               INTEGER NOT NULL,
                        reception_ligne_id         INTEGER,
                        date_incident              DATE    DEFAULT CURRENT_DATE,
                        heure_incident             TEXT    NOT NULL,
                        fournisseur_id             INTEGER,
                        fournisseur_nom            TEXT,
                        produit_id                 INTEGER,
                        numero_lot                 TEXT,
                        nature_probleme            TEXT    NOT NULL,
                        description                TEXT,
                        action_immediate           TEXT    NOT NULL,
                        livreur_present            INTEGER NOT NULL DEFAULT 0,
                        signature_livreur_filename TEXT,
                        etiquette_reprise_imprimee INTEGER DEFAULT 0,
                        action_corrective          TEXT,
                        suivi                      TEXT,
                        commentaire                TEXT,
                        temperature_coeur          REAL,
                        statut                     TEXT    DEFAULT 'ouverte',
                        cloturee_par               INTEGER,
                        cloturee_le                DATETIME,
                        created_at                 DATETIME DEFAULT CURRENT_TIMESTAMP
                    )
                """)
                # Déterminer les colonnes existantes pour le SELECT
                has_fourn_nom = any(c[1] == 'fournisseur_nom' for c in cols)
                has_commentaire = any(c[1] == 'commentaire' for c in cols)
                has_temp_coeur = any(c[1] == 'temperature_coeur' for c in cols)
                fourn_nom_sel = "fournisseur_nom" if has_fourn_nom else "NULL"
                commentaire_sel = "commentaire" if has_commentaire else "NULL"
                temp_coeur_sel = "temperature_coeur" if has_temp_coeur else "NULL"
                await db.execute(f"""
                    INSERT INTO fiches_incident_new
                        SELECT id, reception_id, reception_ligne_id, date_incident,
                               heure_incident, fournisseur_id,
                               {fourn_nom_sel},
                               produit_id, numero_lot, nature_probleme, description,
                               action_immediate, livreur_present,
                               signature_livreur_filename, etiquette_reprise_imprimee,
                               action_corrective, suivi, {commentaire_sel}, {temp_coeur_sel},
                               statut, cloturee_par, cloturee_le, created_at
                        FROM fiches_incident
                """)
                await db.execute("DROP TABLE fiches_incident")
                await db.execute("ALTER TABLE fiches_incident_new RENAME TO fiches_incident")
                await db.execute("PRAGMA foreign_keys = ON")
                logger.info("Migration v2.4 : fournisseur_id rendu nullable dans fiches_incident")
        except Exception as e:
            logger.warning("Migration v2.4 fiches_incident : %s", e)
            await db.execute("PRAGMA foreign_keys = ON")

        # Migration v5.7 : champ substitution dans reception_lignes
        # Trace l'article commandé initialement quand le fournisseur livre un substitut.
        try:
            cur_sub = await db.execute("PRAGMA table_info(reception_lignes)")
            cols_sub = {row[1] for row in await cur_sub.fetchall()}
            if "substitution_article" not in cols_sub:
                await db.execute(
                    "ALTER TABLE reception_lignes ADD COLUMN substitution_article TEXT"
                )
                logger.info("Migration v5.7 : substitution_article ajouté à reception_lignes")
        except Exception as e:
            logger.warning("Migration v5.7 substitution_article : %s", e)

        # Migration v6.8 : nombre de colis reçus dans reception_lignes
        # Saisi à la réception (rec-batch-nb-colis) mais jusqu'ici jeté à l'écriture.
        try:
            cur_col = await db.execute("PRAGMA table_info(reception_lignes)")
            cols_col = {row[1] for row in await cur_col.fetchall()}
            if "nb_colis" not in cols_col:
                await db.execute(
                    "ALTER TABLE reception_lignes ADD COLUMN nb_colis INTEGER"
                )
                logger.info("Migration v6.8 : nb_colis ajouté à reception_lignes")
        except Exception as e:
            logger.warning("Migration v6.8 nb_colis : %s", e)

        # Migration v7.2 : refonte facture étape 1 — unité du prix facturé + quantité
        # facturée sur facture_lignes (montant colis/pièce = quantité × prix, plus
        # poids × prix) + index unique anti-doublon (fournisseur, numéro de facture).
        try:
            cur_fl = await db.execute("PRAGMA table_info(facture_lignes)")
            cols_fl = {row[1] for row in await cur_fl.fetchall()}
            if cols_fl and "unite_prix" not in cols_fl:
                await db.execute(
                    "ALTER TABLE facture_lignes ADD COLUMN unite_prix TEXT DEFAULT 'kg'"
                )
                await db.execute(
                    "ALTER TABLE facture_lignes ADD COLUMN quantite_facturee REAL"
                )
                # Backfill : l'unité VRAIE vient du catalogue (format_prix). Les montants
                # historiques ne sont PAS recalculés (quantité facturée inconnue → le
                # calcul replie sur poids × prix, inchangé) : ils se corrigeront à la
                # réédition de la ligne, facture papier en main.
                await db.execute(
                    """UPDATE facture_lignes SET unite_prix = COALESCE(
                           (SELECT cf.format_prix FROM catalogue_fournisseur cf
                             WHERE cf.id = facture_lignes.catalogue_fournisseur_id), 'kg')"""
                )
                logger.info(
                    "Migration v7.2 : unite_prix + quantite_facturee ajoutés à facture_lignes"
                )
        except Exception as e:
            logger.warning("Migration v7.2 facture_lignes : %s", e)
        try:
            await db.execute(
                """CREATE UNIQUE INDEX IF NOT EXISTS idx_factures_fournisseur_numero
                       ON factures(fournisseur_id, numero_facture)
                       WHERE numero_facture IS NOT NULL AND TRIM(numero_facture) <> ''"""
            )
        except Exception as e:
            logger.warning("Migration v7.2 index anti-doublon factures : %s", e)

        # Migration v7.3 : refonte facture étape 2 — lignes annexes + TVA + bouclage
        # + avoir. factures : type (facture|avoir), facture_liee_id, totaux papier.
        # facture_lignes : type_ligne (marchandise|transport|taxe|consigne|remise|
        # ajustement), tva_pct. Backfill tva_pct=5.5 sur l'existant (taux alimentaire
        # boucherie, éditable ligne à ligne — récap TVA indicatif sur l'historique).
        try:
            cur_f = await db.execute("PRAGMA table_info(factures)")
            cols_f = {row[1] for row in await cur_f.fetchall()}
            if cols_f and "type" not in cols_f:
                await db.execute(
                    "ALTER TABLE factures ADD COLUMN type TEXT NOT NULL DEFAULT 'facture'"
                )
                await db.execute("ALTER TABLE factures ADD COLUMN facture_liee_id INTEGER")
                await db.execute("ALTER TABLE factures ADD COLUMN total_ht_papier REAL")
                await db.execute("ALTER TABLE factures ADD COLUMN total_ttc_papier REAL")
                logger.info("Migration v7.3 : type/facture_liee_id/totaux papier ajoutés à factures")
        except Exception as e:
            logger.warning("Migration v7.3 factures : %s", e)
        try:
            cur_fl = await db.execute("PRAGMA table_info(facture_lignes)")
            cols_fl = {row[1] for row in await cur_fl.fetchall()}
            if cols_fl and "type_ligne" not in cols_fl:
                await db.execute(
                    "ALTER TABLE facture_lignes ADD COLUMN type_ligne TEXT NOT NULL DEFAULT 'marchandise'"
                )
                await db.execute("ALTER TABLE facture_lignes ADD COLUMN tva_pct REAL")
                await db.execute(
                    "UPDATE facture_lignes SET tva_pct = 5.5 WHERE tva_pct IS NULL"
                )
                logger.info("Migration v7.3 : type_ligne + tva_pct ajoutés à facture_lignes")
        except Exception as e:
            logger.warning("Migration v7.3 facture_lignes : %s", e)

        # Migration v7.6 : exclusion manuelle de la liste "À cuire" (Hub).
        # Un lot reçu peut matcher `suivi_cuisson_auto=1` par erreur de rattachement
        # catalogue (mauvais groupe comparatif) ou ne pas devoir être cuit pour une
        # raison ponctuelle : on l'exclut sans toucher au catalogue ni au stock.
        # Reste visible dans une liste d'exclusion dédiée pour être réintégré.
        try:
            cur_rl = await db.execute("PRAGMA table_info(reception_lignes)")
            cols_rl = {row[1] for row in await cur_rl.fetchall()}
            if cols_rl and "exclu_cuisson_auto" not in cols_rl:
                await db.execute(
                    "ALTER TABLE reception_lignes ADD COLUMN exclu_cuisson_auto INTEGER NOT NULL DEFAULT 0"
                )
                await db.execute(
                    "ALTER TABLE reception_lignes ADD COLUMN exclu_cuisson_auto_motif TEXT"
                )
                logger.info(
                    "Migration v7.6 : exclu_cuisson_auto(_motif) ajoutés à reception_lignes"
                )
        except Exception as e:
            logger.warning("Migration v7.6 reception_lignes : %s", e)

        # Migration v5.8 : recalculer statut des lignes en_attente mal classées
        # - lot_interne=1 compte comme lot présent (numéro auto-généré)
        # - dlc_type='no_dlc' → aucune exigence de traçabilité
        try:
            await db.execute(
                """
                UPDATE reception_lignes
                SET statut = 'complet', attente_motif = NULL
                WHERE statut = 'en_attente'
                  AND dlc_type = 'no_dlc'
                """
            )
            await db.execute(
                """
                UPDATE reception_lignes
                SET statut = 'complet', attente_motif = NULL
                WHERE statut = 'en_attente'
                  AND attente_motif IN ('lot', 'lot_dlc')
                  AND lot_interne = 1
                  AND (dlc IS NOT NULL OR dluo IS NOT NULL OR dlc_type = 'no_dlc')
                """
            )
            await db.commit()
            logger.info("Migration v5.8 : statuts en_attente recalculés (lot_interne + no_dlc)")
        except Exception as e:
            logger.warning("Migration v5.8 statuts : %s", e)

        # Migration v5.9 : sortir d'« en attente » les lignes dont le dlc_type est resté
        # NULL/'dlc' sur la ligne mais dont l'ARTICLE CATALOGUE est marqué 'no_dlc'.
        # Cas typique : réception saisie avant que l'article soit passé en no_dlc, ou
        # ligne de commande sans catalogue_fournisseur_id au moment du calcul du statut.
        # On aligne aussi le dlc_type de la ligne sur le catalogue pour la cohérence.
        try:
            await db.execute(
                """
                UPDATE reception_lignes
                SET statut = 'complet', attente_motif = NULL, dlc_type = 'no_dlc'
                WHERE statut = 'en_attente'
                  AND (numero_lot IS NOT NULL AND TRIM(numero_lot) != '' OR lot_interne = 1)
                  AND catalogue_fournisseur_id IN (
                      SELECT id FROM catalogue_fournisseur WHERE dlc_type = 'no_dlc'
                  )
                """
            )
            # Aligner dlc_type='no_dlc' sur les lignes qui manquent encore le lot
            # (elles restent en_attente mais avec le bon motif 'lot')
            await db.execute(
                """
                UPDATE reception_lignes
                SET dlc_type = 'no_dlc', attente_motif = 'lot'
                WHERE statut = 'en_attente'
                  AND (numero_lot IS NULL OR TRIM(numero_lot) = '')
                  AND lot_interne = 0
                  AND catalogue_fournisseur_id IN (
                      SELECT id FROM catalogue_fournisseur WHERE dlc_type = 'no_dlc'
                  )
                """
            )
            await db.commit()
            logger.info("Migration v5.9 : lignes en_attente alignées sur le catalogue no_dlc")
        except Exception as e:
            logger.warning("Migration v5.9 statuts no_dlc catalogue : %s", e)

        # Migration v6.0 : n° de bon de livraison sur la réception.
        # Sert de préfixe au nouveau format de lot interne {BL}-{code_article}-{JJMMAA}.
        try:
            cur_bl = await db.execute("PRAGMA table_info(receptions)")
            cols_bl = {row[1] for row in await cur_bl.fetchall()}
            if "numero_bon_livraison" not in cols_bl:
                await db.execute(
                    "ALTER TABLE receptions ADD COLUMN numero_bon_livraison TEXT"
                )
                await db.commit()
                logger.info("Migration v6.0 : numero_bon_livraison ajouté à receptions")
        except Exception as e:
            logger.warning("Migration v6.0 numero_bon_livraison : %s", e)

        # Migration v2.5 : rendre produit_id nullable dans fiches_incident
        # (nécessaire pour les fiches de refus livraison camion, sans produit spécifique)
        try:
            cur_col2 = await db.execute("PRAGMA table_info(fiches_incident)")
            cols2 = await cur_col2.fetchall()
            prod_col = next((c for c in cols2 if c[1] == 'produit_id'), None)
            if prod_col and prod_col[3] == 1:  # notnull == 1
                await db.execute("PRAGMA foreign_keys = OFF")
                await db.execute("DROP TABLE IF EXISTS fiches_incident_new")
                await db.execute("""
                    CREATE TABLE fiches_incident_new (
                        id                         INTEGER PRIMARY KEY AUTOINCREMENT,
                        reception_id               INTEGER NOT NULL,
                        reception_ligne_id         INTEGER,
                        date_incident              DATE    DEFAULT CURRENT_DATE,
                        heure_incident             TEXT    NOT NULL,
                        fournisseur_id             INTEGER,
                        fournisseur_nom            TEXT,
                        produit_id                 INTEGER,
                        numero_lot                 TEXT,
                        nature_probleme            TEXT    NOT NULL,
                        description                TEXT,
                        action_immediate           TEXT    NOT NULL,
                        livreur_present            INTEGER NOT NULL DEFAULT 0,
                        signature_livreur_filename TEXT,
                        etiquette_reprise_imprimee INTEGER DEFAULT 0,
                        action_corrective          TEXT,
                        suivi                      TEXT,
                        commentaire                TEXT,
                        temperature_coeur          REAL,
                        statut                     TEXT    DEFAULT 'ouverte',
                        cloturee_par               INTEGER,
                        cloturee_le                DATETIME,
                        created_at                 DATETIME DEFAULT CURRENT_TIMESTAMP
                    )
                """)
                has_fourn_nom2  = any(c[1] == 'fournisseur_nom'   for c in cols2)
                has_commentaire2 = any(c[1] == 'commentaire'      for c in cols2)
                has_temp_coeur2  = any(c[1] == 'temperature_coeur' for c in cols2)
                fourn_nom_sel2  = "fournisseur_nom"   if has_fourn_nom2  else "NULL"
                commentaire_sel2 = "commentaire"      if has_commentaire2 else "NULL"
                temp_coeur_sel2  = "temperature_coeur" if has_temp_coeur2  else "NULL"
                await db.execute(f"""
                    INSERT INTO fiches_incident_new
                        SELECT id, reception_id, reception_ligne_id, date_incident,
                               heure_incident, fournisseur_id,
                               {fourn_nom_sel2},
                               produit_id, numero_lot, nature_probleme, description,
                               action_immediate, livreur_present,
                               signature_livreur_filename, etiquette_reprise_imprimee,
                               action_corrective, suivi, {commentaire_sel2}, {temp_coeur_sel2},
                               statut, cloturee_par, cloturee_le, created_at
                        FROM fiches_incident
                """)
                await db.execute("DROP TABLE fiches_incident")
                await db.execute("ALTER TABLE fiches_incident_new RENAME TO fiches_incident")
                await db.execute("PRAGMA foreign_keys = ON")
                logger.info("Migration v2.5 : produit_id rendu nullable dans fiches_incident")
        except Exception as e:
            logger.warning("Migration v2.5 fiches_incident : %s", e)
            await db.execute("PRAGMA foreign_keys = ON")

        # Appliquer les tolérances correctes via CASE WHEN (robuste, toujours exécuté)
        try:
            await db.execute("""
                UPDATE produits SET temperature_tolerance = CASE
                    WHEN temperature_conservation LIKE '%+4°C%' OR temperature_conservation LIKE '% 4°C%' THEN 5.0
                    WHEN temperature_conservation LIKE '%+3°C%' OR temperature_conservation LIKE '% 3°C%' THEN 4.0
                    WHEN temperature_conservation LIKE '%+7°C%' OR temperature_conservation LIKE '% 7°C%' THEN 8.0
                    ELSE COALESCE(temperature_tolerance, 2.0)
                END
            """)
            logger.info("Tolérances temperature mises à jour")
        except Exception as e:
            logger.warning("Erreur lors de l'application des tolérances: %s", e)

        # Migration v5.0 : rendre produit_id nullable dans reception_lignes
        # Nécessaire pour que la réception puisse être liée au catalogue fournisseur
        # sans produit interne obligatoire.
        try:
            cur_rl = await db.execute("PRAGMA table_info(reception_lignes)")
            cols_rl = await cur_rl.fetchall()
            produit_col = next((c for c in cols_rl if c[1] == 'produit_id'), None)
            if produit_col and produit_col[3] == 1:  # notnull == 1 → on doit migrer
                logger.info("Migration v5.0 : produit_id rendu nullable dans reception_lignes")
                await db.execute("PRAGMA foreign_keys = OFF")
                await db.execute("DROP TABLE IF EXISTS reception_lignes_new")
                await db.execute("""
                    CREATE TABLE reception_lignes_new (
                        id                        INTEGER PRIMARY KEY AUTOINCREMENT,
                        reception_id              INTEGER NOT NULL,
                        produit_id                INTEGER,
                        catalogue_fournisseur_id  INTEGER,
                        fournisseur_id            INTEGER,
                        fournisseur_nom           TEXT,
                        numero_lot                TEXT,
                        dlc                       DATE,
                        dluo                      DATE,
                        date_abattage             DATE,
                        origine                   TEXT    DEFAULT 'France',
                        poids_kg                  REAL,
                        temperature_reception     REAL,
                        temperature_conforme      INTEGER,
                        temperature_coeur         REAL,
                        couleur_conforme          INTEGER DEFAULT 1,
                        couleur_observation       TEXT,
                        consistance_conforme      INTEGER DEFAULT 1,
                        consistance_observation   TEXT,
                        exsudat_conforme          INTEGER DEFAULT 1,
                        exsudat_observation       TEXT,
                        odeur_conforme            INTEGER DEFAULT 1,
                        odeur_observation         TEXT,
                        ph_valeur                 REAL,
                        ph_conforme               INTEGER,
                        conforme                  INTEGER DEFAULT 1,
                        lot_interne               INTEGER DEFAULT 0,
                        created_at                DATETIME DEFAULT CURRENT_TIMESTAMP,
                        FOREIGN KEY (reception_id)             REFERENCES receptions(id),
                        FOREIGN KEY (produit_id)               REFERENCES produits(id),
                        FOREIGN KEY (catalogue_fournisseur_id) REFERENCES catalogue_fournisseur(id),
                        FOREIGN KEY (fournisseur_id)           REFERENCES fournisseurs(id)
                    )
                """)
                # Déterminer les colonnes existantes pour le SELECT
                existing_cols = {c[1] for c in cols_rl}
                fournisseur_nom_sel  = "fournisseur_nom"  if "fournisseur_nom"  in existing_cols else "NULL"
                temperature_coeur_sel = "temperature_coeur" if "temperature_coeur" in existing_cols else "NULL"
                lot_interne_sel      = "lot_interne"      if "lot_interne"      in existing_cols else "0"
                date_abattage_sel    = "date_abattage"    if "date_abattage"    in existing_cols else "NULL"
                cat_fourn_sel        = "catalogue_fournisseur_id" if "catalogue_fournisseur_id" in existing_cols else "NULL"
                await db.execute(f"""
                    INSERT INTO reception_lignes_new
                        SELECT id, reception_id, produit_id,
                               {cat_fourn_sel},
                               fournisseur_id, {fournisseur_nom_sel},
                               numero_lot, dlc, dluo, {date_abattage_sel},
                               origine, poids_kg,
                               temperature_reception, temperature_conforme, {temperature_coeur_sel},
                               couleur_conforme, couleur_observation,
                               consistance_conforme, consistance_observation,
                               exsudat_conforme, exsudat_observation,
                               odeur_conforme, odeur_observation,
                               ph_valeur, ph_conforme, conforme, {lot_interne_sel},
                               created_at
                        FROM reception_lignes
                """)
                await db.execute("DROP TABLE reception_lignes")
                await db.execute("ALTER TABLE reception_lignes_new RENAME TO reception_lignes")
                await db.execute("PRAGMA foreign_keys = ON")
                logger.info("Migration v5.0 : reception_lignes migrée avec produit_id nullable")
        except Exception as e:
            logger.warning("Migration v5.0 reception_lignes : %s", e)
            await db.execute("PRAGMA foreign_keys = ON")

        # Migration v3.0 : refonte table etalonnages
        # (thermometre_id TEXT → thermometre_ref_id INTEGER FK vers thermometres_ref)
        try:
            cur_et = await db.execute("PRAGMA table_info(etalonnages)")
            cols_et = {row[1] for row in await cur_et.fetchall()}
            if "thermometre_id" in cols_et and "thermometre_ref_id" not in cols_et:
                logger.info("Migration v3.0 : refonte table etalonnages")
                await db.execute("DROP TABLE IF EXISTS etalonnages")
                await db.execute("""
                    CREATE TABLE etalonnages (
                        id                  INTEGER PRIMARY KEY AUTOINCREMENT,
                        reference           TEXT    NOT NULL DEFAULT 'EET01',
                        date_etalonnage     DATE    NOT NULL,
                        thermometre_ref_id  INTEGER NOT NULL,
                        temperature_mesuree REAL    NOT NULL,
                        conforme            INTEGER NOT NULL,
                        action_corrective   TEXT    NOT NULL,
                        operateur           TEXT    NOT NULL,
                        commentaire         TEXT,
                        created_at          DATETIME DEFAULT CURRENT_TIMESTAMP,
                        FOREIGN KEY (thermometre_ref_id) REFERENCES thermometres_ref(id)
                    )
                """)
                await db.execute(
                    "CREATE INDEX IF NOT EXISTS idx_etalonnages_date ON etalonnages(date_etalonnage)"
                )
                logger.info("Migration v3.0 : table etalonnages recrée avec thermometre_ref_id")
        except Exception as e:
            logger.warning("Migration v3.0 etalonnages : %s", e)

        # ------------------------------------------------------------------
        # Auto-réparation : clés étrangères « fantômes » vers des tables
        # « *_old » disparues.
        #
        # Cause : d'anciennes migrations recréaient une table via
        #   ALTER TABLE x RENAME TO x_old ; CREATE TABLE x ... ; DROP TABLE x_old
        # Avec PRAGMA legacy_alter_table = OFF (défaut SQLite ≥ 3.25), le RENAME
        # réécrit AUTOMATIQUEMENT les FK des tables dépendantes pour pointer vers
        # « x_old ». Une fois « x_old » supprimée, ces FK pendouillent.
        # Symptôme : « no such table: main.reception_lignes_old » au moindre
        # INSERT dans fabrication_lots / cuissons / … dès que foreign_keys=ON.
        #
        # Idempotent : ne corrige QUE les références à des tables _old absentes.
        try:
            import re
            cur_tbl = await db.execute("SELECT name FROM sqlite_master WHERE type='table'")
            existing = {r[0] for r in await cur_tbl.fetchall()}
            cur_sql = await db.execute(
                "SELECT name, sql FROM sqlite_master WHERE type='table' AND sql LIKE '%\\_old%' ESCAPE '\\'"
            )
            to_fix = []
            for name, sql in await cur_sql.fetchall():
                if not sql:
                    continue
                dangling = {
                    ref for ref in re.findall(r'REFERENCES\s+"?([A-Za-z0-9_]+_old)"?', sql)
                    if ref not in existing
                }
                if dangling:
                    to_fix.append((name, sql, dangling))
            if to_fix:
                await db.execute("PRAGMA foreign_keys = OFF")
                await db.execute("PRAGMA writable_schema = ON")
                for name, sql, dangling in to_fix:
                    new_sql = sql
                    for ref in dangling:
                        new_sql = new_sql.replace(ref, ref[:-4])  # retire le suffixe « _old »
                    await db.execute(
                        "UPDATE sqlite_master SET sql = ? WHERE type='table' AND name = ?",
                        (new_sql, name),
                    )
                    logger.warning(
                        "Auto-réparation : FK fantôme corrigée dans « %s » (%s)",
                        name, ", ".join(sorted(dangling)),
                    )
                await db.execute("PRAGMA writable_schema = OFF")
                await db.commit()
                await db.execute("PRAGMA foreign_keys = ON")
        except Exception as e:
            logger.warning("Auto-réparation FK _old : %s", e)

        await db.commit()
    logger.info("Base de données initialisée : %s", DB_PATH)

    # ===================================================================
    # Migration v6.0 — Production basée sur les catalogues Achats & Vente
    #   • Produit fini d'une recette → catalogue_vente (au lieu de produits)
    #   • Ingrédients d'une recette  → catalogue_fournisseur (au lieu de produits)
    #   • Rapprochement automatique des ingrédients par nom ; les non-résolus
    #     gardent leur libellé (designation) et catalogue_fournisseur_id NULL.
    # Idempotent : ne s'exécute que si recettes possède encore produit_fini_id.
    # Exécutée sur une connexion DÉDIÉE (post-init) : le rebuild de table par
    # DROP/CREATE exige qu'aucun autre curseur ne soit ouvert sur la connexion.
    # ===================================================================
    try:
        async with get_db() as db:
            cur_rec = await db.execute("PRAGMA table_info(recettes)")
            cols_rec = {row[1] for row in await cur_rec.fetchall()}
            if "produit_fini_id" in cols_rec and "catalogue_vente_id" not in cols_rec:
                logger.info("Migration v6.0 : bascule Production vers catalogues Achats/Vente")
                await _migrer_production_v6(db)
                await db.commit()
                logger.info("Migration v6.0 : terminée")
    except Exception as e:
        logger.warning("Migration v6.0 production catalogues : %s", e)

    # ===================================================================
    # Migration v7.4 — Cuisson/Refroidissement rejoignent les catalogues.
    # La v6.0 avait migré Réception et Production, mais pas ces deux modules :
    # `produit_id` y était NOT NULL alors que 99 % des lignes de réception n'ont
    # plus de produit interne → tout le stock réel était devenu non cuisinable.
    # Idempotent : ne recrée la table que si produit_id est encore NOT NULL.
    # Connexion DÉDIÉE post-init, pour la même raison que la v6.0.
    # ===================================================================
    await _migrer_cuisson_catalogues_v74()
    await _migrer_cuissons_fiche_v87()


async def _migrer_cuissons_fiche_v87() -> None:
    """v8.7 — heure_debut / heure_fin / temperature_sortie / conforme deviennent
    nullables dans `cuissons` : une fiche peut être ouverte dans la journée (produit +
    lot) et complétée le soir, en rattrapage.

    Rebuild de table (SQLite ne sait pas retirer un NOT NULL), sur connexion dédiée
    comme la v7.4. La copie porte sur TOUTES les colonnes présentes (lues par PRAGMA),
    pas sur une liste figée : la liste figée de la v7.4 ignorait degre_cuisson.
    Les id sont conservés (dlc_devenir / refroidissements y sont rattachés).
    Idempotent : ne fait rien si heure_debut est déjà nullable.
    """
    try:
        async with get_db() as db:
            async with db.execute("PRAGMA table_info(cuissons)") as cur_t:
                cols = await cur_t.fetchall()
            if any(r[1] == "heure_debut" and r[3] == 1 for r in cols):
                logger.info("Migration v8.7 : heures/T° de cuisson → nullables")
                noms_schema = {
                    "id", "boutique_id", "type_cuisson", "date_cuisson", "personnel_id",
                    "produit_id", "catalogue_fournisseur_id", "catalogue_vente_id",
                    "reception_ligne_id", "fabrication_id", "quantite", "unite",
                    "heure_debut", "heure_fin", "temperature_sortie", "temperature_cible",
                    "degre_cuisson", "conforme", "action_corrective", "dlc_finale",
                    "suite", "created_at",
                }
                communes = ", ".join(r[1] for r in cols if r[1] in noms_schema)
                await db.executescript(
                    "PRAGMA foreign_keys=OFF;\n"
                    "DROP TABLE IF EXISTS cuissons_v87;\n"
                    + _DDL_CUISSONS_V87 +
                    f"INSERT INTO cuissons_v87 ({communes}) SELECT {communes} FROM cuissons;\n"
                    "DROP TABLE cuissons;\n"
                    "ALTER TABLE cuissons_v87 RENAME TO cuissons;\n"
                    "PRAGMA foreign_keys=ON;\n"
                )
                await db.commit()
                logger.info("Migration v8.7 : cuissons migrée")
    except Exception as e:
        logger.warning("Migration v8.7 cuissons : %s", e)

    try:
        async with get_db() as db:
            for idx_sql in (
                "CREATE INDEX IF NOT EXISTS idx_cuissons_type_date ON cuissons(type_cuisson, date_cuisson)",
                "CREATE INDEX IF NOT EXISTS idx_cuissons_cat_fourn ON cuissons(catalogue_fournisseur_id)",
            ):
                await db.execute(idx_sql)
            # Les cuissons déjà refroidies ont tranché leur suite : sans ça, tout
            # l'historique remonterait dans « À compléter ».
            await db.execute(
                "UPDATE cuissons SET suite = 'refroidi' WHERE suite IS NULL "
                "AND EXISTS (SELECT 1 FROM refroidissements r WHERE r.cuisson_id = cuissons.id)"
            )
            await db.commit()
    except Exception as e:
        logger.warning("Migration v8.7 index/suite cuissons : %s", e)


_DDL_CUISSONS_V87 = """
CREATE TABLE cuissons_v87 (
    id                       INTEGER PRIMARY KEY AUTOINCREMENT,
    boutique_id              INTEGER NOT NULL DEFAULT 1,
    type_cuisson             TEXT    NOT NULL,
    date_cuisson             DATE    NOT NULL,
    personnel_id             INTEGER NOT NULL,
    produit_id               INTEGER,
    catalogue_fournisseur_id INTEGER,
    catalogue_vente_id       INTEGER,
    reception_ligne_id       INTEGER,
    fabrication_id           INTEGER,
    quantite                 REAL,
    unite                    TEXT    DEFAULT 'kg',
    heure_debut              TEXT,
    heure_fin                TEXT,
    temperature_sortie       REAL,
    temperature_cible        REAL    NOT NULL DEFAULT 75.0,
    degre_cuisson            TEXT,
    conforme                 INTEGER,
    action_corrective        TEXT,
    dlc_finale               DATE,
    suite                    TEXT,
    created_at               DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (boutique_id)              REFERENCES boutiques(id),
    FOREIGN KEY (personnel_id)             REFERENCES personnel(id),
    FOREIGN KEY (produit_id)               REFERENCES produits(id),
    FOREIGN KEY (catalogue_fournisseur_id) REFERENCES catalogue_fournisseur(id),
    FOREIGN KEY (catalogue_vente_id)       REFERENCES catalogue_vente(id),
    FOREIGN KEY (reception_ligne_id)       REFERENCES reception_lignes(id),
    FOREIGN KEY (fabrication_id)           REFERENCES fabrications(id)
);
"""


_V74_TABLES = (
    (
        "cuissons",
        """
CREATE TABLE cuissons_v74 (
    id                       INTEGER PRIMARY KEY AUTOINCREMENT,
    boutique_id              INTEGER NOT NULL DEFAULT 1,
    type_cuisson             TEXT    NOT NULL,
    date_cuisson             DATE    NOT NULL,
    personnel_id             INTEGER NOT NULL,
    produit_id               INTEGER,
    catalogue_fournisseur_id INTEGER,
    catalogue_vente_id       INTEGER,
    reception_ligne_id       INTEGER,
    fabrication_id           INTEGER,
    quantite                 REAL,
    unite                    TEXT    DEFAULT 'kg',
    heure_debut              TEXT    NOT NULL,
    heure_fin                TEXT    NOT NULL,
    temperature_sortie       REAL    NOT NULL,
    temperature_cible        REAL    NOT NULL DEFAULT 75.0,
    conforme                 INTEGER NOT NULL,
    action_corrective        TEXT,
    dlc_finale               DATE,
    created_at               DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (boutique_id)              REFERENCES boutiques(id),
    FOREIGN KEY (personnel_id)             REFERENCES personnel(id),
    FOREIGN KEY (produit_id)               REFERENCES produits(id),
    FOREIGN KEY (catalogue_fournisseur_id) REFERENCES catalogue_fournisseur(id),
    FOREIGN KEY (catalogue_vente_id)       REFERENCES catalogue_vente(id),
    FOREIGN KEY (reception_ligne_id)       REFERENCES reception_lignes(id),
    FOREIGN KEY (fabrication_id)           REFERENCES fabrications(id)
);
""",
        "id, boutique_id, type_cuisson, date_cuisson, personnel_id, produit_id, "
        "catalogue_fournisseur_id, catalogue_vente_id, reception_ligne_id, fabrication_id, "
        "quantite, unite, heure_debut, heure_fin, temperature_sortie, temperature_cible, "
        "conforme, action_corrective, dlc_finale, created_at",
    ),
    (
        "refroidissements",
        """
CREATE TABLE refroidissements_v74 (
    id                       INTEGER PRIMARY KEY AUTOINCREMENT,
    boutique_id              INTEGER NOT NULL DEFAULT 1,
    date_refroidissement     DATE    NOT NULL,
    personnel_id             INTEGER NOT NULL,
    produit_id               INTEGER,
    catalogue_fournisseur_id INTEGER,
    catalogue_vente_id       INTEGER,
    cuisson_id               INTEGER,
    numero_lot               TEXT,
    reception_ligne_id       INTEGER,
    heure_debut              TEXT    NOT NULL,
    heure_fin                TEXT    NOT NULL,
    duree_minutes            INTEGER NOT NULL,
    temperature_initiale     REAL    DEFAULT 75.0,
    temperature_finale       REAL    NOT NULL,
    temperature_cible        REAL    NOT NULL DEFAULT 10.0,
    duree_max_minutes        INTEGER NOT NULL DEFAULT 120,
    conforme                 INTEGER NOT NULL,
    jeter                    INTEGER NOT NULL DEFAULT 0,
    action_corrective        TEXT,
    dlc_finale               DATE,
    created_at               DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (boutique_id)              REFERENCES boutiques(id),
    FOREIGN KEY (personnel_id)             REFERENCES personnel(id),
    FOREIGN KEY (produit_id)               REFERENCES produits(id),
    FOREIGN KEY (catalogue_fournisseur_id) REFERENCES catalogue_fournisseur(id),
    FOREIGN KEY (catalogue_vente_id)       REFERENCES catalogue_vente(id),
    FOREIGN KEY (cuisson_id)               REFERENCES cuissons(id),
    FOREIGN KEY (reception_ligne_id)       REFERENCES reception_lignes(id)
);
""",
        "id, boutique_id, date_refroidissement, personnel_id, produit_id, "
        "catalogue_fournisseur_id, catalogue_vente_id, cuisson_id, numero_lot, "
        "reception_ligne_id, heure_debut, heure_fin, duree_minutes, "
        "temperature_initiale, temperature_finale, temperature_cible, "
        "duree_max_minutes, conforme, jeter, action_corrective, dlc_finale, created_at",
    ),
)


async def _migrer_cuisson_catalogues_v74() -> None:
    """Rend `produit_id` nullable dans cuissons/refroidissements (rebuild de table).

    SQLite ne sait pas retirer un NOT NULL → recréation complète, comme la v5.6 pour
    reception_lignes. Tourne sur une connexion dédiée, hors de l'init : un DROP/CREATE
    laisserait la connexion d'init verrouillée et ferait échouer les migrations suivantes.
    Idempotent : ne fait rien si produit_id est déjà nullable.
    """
    for table, ddl, colonnes in _V74_TABLES:
        try:
            async with get_db() as db:
                async with db.execute(f"PRAGMA table_info({table})") as cur_t:
                    cols_t = await cur_t.fetchall()
                # PRAGMA table_info : (cid, name, type, notnull, dflt_value, pk)
                if not any(r[1] == "produit_id" and r[3] == 1 for r in cols_t):
                    continue
                logger.info("Migration v7.4 : produit_id → nullable dans %s", table)
                await db.executescript(
                    "PRAGMA foreign_keys=OFF;\n"
                    f"DROP TABLE IF EXISTS {table}_v74;\n"
                    f"{ddl}"
                    f"INSERT INTO {table}_v74 ({colonnes}) SELECT {colonnes} FROM {table};\n"
                    f"DROP TABLE {table};\n"
                    f"ALTER TABLE {table}_v74 RENAME TO {table};\n"
                    "PRAGMA foreign_keys=ON;\n"
                )
                await db.commit()
                logger.info("Migration v7.4 : %s migrée", table)
        except Exception as e:
            logger.warning("Migration v7.4 %s : %s", table, e)

    # Les index sont perdus par le RENAME : on les recrée systématiquement.
    try:
        async with get_db() as db:
            for idx_sql in (
                "CREATE INDEX IF NOT EXISTS idx_cuissons_type_date ON cuissons(type_cuisson, date_cuisson)",
                "CREATE INDEX IF NOT EXISTS idx_refroidissements_date ON refroidissements(date_refroidissement)",
                "CREATE INDEX IF NOT EXISTS idx_cuissons_cat_fourn ON cuissons(catalogue_fournisseur_id)",
            ):
                await db.execute(idx_sql)
            await db.commit()
    except Exception as e:
        logger.warning("Migration v7.4 index : %s", e)


def _normaliser_nom(s: str) -> str:
    """Normalise un libellé pour le rapprochement (minuscule, sans accents, espaces compactés)."""
    import unicodedata
    s = (s or "").strip().lower()
    s = "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn")
    return " ".join(s.split())


async def _migrer_production_v6(db: aiosqlite.Connection) -> None:
    """Bascule recettes/recette_ingredients vers les catalogues Vente & Achats.

    - Crée une entrée catalogue_vente par produit fini référencé par une recette.
    - Rapproche chaque ingrédient (ancien produit interne) d'un article du catalogue
      achats par nom ; sinon catalogue_fournisseur_id reste NULL (à raccorder à la main).
    - Préserve les id de recettes et recette_ingredients (intégrité fabrication_lots).
    """
    # Solde toute transaction héritée d'init_db : sans ça, le DROP plus bas peut
    # échouer en « database table is locked » à cause d'un état de transaction ouvert.
    await db.commit()

    # NB : on lit tout d'abord (curseurs fermés via `async with`), PUIS on écrit.
    # Un curseur de lecture encore ouvert sur recettes/recette_ingredients
    # ferait échouer le DROP suivant (« database table is locked »).

    # 1) Produits finis distincts (champs d'étiquette à reporter dans catalogue_vente)
    async with db.execute(
        """
        SELECT DISTINCT p.id, p.nom, p.dlc_jours,
               p.temperature_conservation, p.format_etiquette
        FROM recettes r
        JOIN produits p ON p.id = r.produit_fini_id
        """
    ) as cur:
        produits_finis = [dict(r) for r in await cur.fetchall()]

    # 2) Index designation (normalisée) → catalogue_fournisseur_id
    async with db.execute("SELECT id, designation FROM catalogue_fournisseur") as cur:
        cf_rows = [dict(r) for r in await cur.fetchall()]
    cf_map: dict[str, int] = {}
    for row in cf_rows:
        key = _normaliser_nom(row["designation"])
        if key and key not in cf_map:
            cf_map[key] = row["id"]

    # 3) Snapshot de l'ancien contenu avant rebuild
    async with db.execute(
        "SELECT id, nom, produit_fini_id, dlc_jours, instructions, created_at FROM recettes"
    ) as cur:
        anciennes_recettes = [dict(r) for r in await cur.fetchall()]

    async with db.execute(
        """
        SELECT ri.id, ri.recette_id, ri.produit_id, ri.quantite, ri.unite,
               p.nom AS produit_nom
        FROM recette_ingredients ri
        LEFT JOIN produits p ON p.id = ri.produit_id
        """
    ) as cur:
        anciens_ingredients = [dict(r) for r in await cur.fetchall()]

    # 4) Création des produits finis dans catalogue_vente (après les lectures)
    vente_map: dict[int, int] = {}
    for row in produits_finis:
        async with db.execute(
            """INSERT INTO catalogue_vente
                   (nom, dlc_jours, temperature_conservation, format_etiquette)
               VALUES (?, ?, ?, ?)""",
            (row["nom"], row["dlc_jours"] or 3,
             row["temperature_conservation"] or "0°C à +4°C",
             row["format_etiquette"] or "standard_60x40"),
        ) as cur_ins:
            vente_map[row["id"]] = cur_ins.lastrowid

    # 5) Rebuild des tables sous le nouveau modèle.
    # Le DDL est exécuté en un seul executescript (autocommit, FK off le temps du
    # remplacement) : on évite ainsi les verrous liés à l'entrelacement
    # execute/executescript. On recrée recettes/recette_ingredients sous le MÊME nom
    # (drop puis create) → les FK des tables enfants (fabrications, fabrication_lots)
    # restent valides par référence de nom.
    await db.commit()  # libère les curseurs de lecture avant le DDL
    await db.executescript("""
PRAGMA foreign_keys=OFF;
DROP TABLE IF EXISTS recette_ingredients;
DROP TABLE IF EXISTS recettes;
CREATE TABLE recettes (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    nom                TEXT    NOT NULL,
    catalogue_vente_id INTEGER,
    dlc_jours          INTEGER NOT NULL,
    instructions       TEXT,
    created_at         DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (catalogue_vente_id) REFERENCES catalogue_vente(id)
);
CREATE TABLE recette_ingredients (
    id                       INTEGER PRIMARY KEY AUTOINCREMENT,
    recette_id               INTEGER NOT NULL,
    catalogue_fournisseur_id INTEGER,
    designation              TEXT,
    quantite                 REAL,
    unite                    TEXT,
    FOREIGN KEY (recette_id) REFERENCES recettes(id) ON DELETE CASCADE,
    FOREIGN KEY (catalogue_fournisseur_id) REFERENCES catalogue_fournisseur(id)
);
PRAGMA foreign_keys=ON;
""")

    for r in anciennes_recettes:
        await db.execute(
            """INSERT INTO recettes
                   (id, nom, catalogue_vente_id, dlc_jours, instructions, created_at)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (r["id"], r["nom"], vente_map.get(r["produit_fini_id"]),
             r["dlc_jours"], r["instructions"], r["created_at"]),
        )

    non_resolus: list[str] = []
    for ing in anciens_ingredients:
        nom = ing["produit_nom"] or ""
        cf_id = cf_map.get(_normaliser_nom(nom)) if nom else None
        if cf_id is None and nom:
            non_resolus.append(nom)
        await db.execute(
            """INSERT INTO recette_ingredients
                   (id, recette_id, catalogue_fournisseur_id, designation, quantite, unite)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (ing["id"], ing["recette_id"], cf_id, nom or None,
             ing["quantite"], ing["unite"]),
        )

    if non_resolus:
        logger.warning(
            "Migration v6.0 : %d ingrédient(s) non rapproché(s) au catalogue achats "
            "(à raccorder à la main) : %s",
            len(set(non_resolus)), ", ".join(sorted(set(non_resolus))),
        )


# ---------------------------------------------------------------------------
# Relevés
# ---------------------------------------------------------------------------

async def insert_releve(
    db: aiosqlite.Connection,
    enceinte_id: int,
    temperature: float,
    humidite: Optional[float],
    batterie: Optional[int],
    qualite_signal: Optional[int],
    horodatage: Optional[datetime] = None,
) -> int:
    ts = (horodatage or datetime.now(timezone.utc)).isoformat()
    cursor = await db.execute(
        """
        INSERT INTO releves (enceinte_id, temperature, humidite, batterie, qualite_signal, horodatage)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (enceinte_id, temperature, humidite, batterie, qualite_signal, ts),
    )
    await db.commit()
    return cursor.lastrowid


async def get_latest_releve(db: aiosqlite.Connection, enceinte_id: int) -> Optional[dict]:
    cursor = await db.execute(
        """
        SELECT * FROM releves
        WHERE enceinte_id = ?
        ORDER BY horodatage DESC
        LIMIT 1
        """,
        (enceinte_id,),
    )
    row = await cursor.fetchone()
    return dict(row) if row else None


async def get_releves(
    db: aiosqlite.Connection,
    enceinte_id: int,
    depuis: datetime,
    jusqu_a: Optional[datetime] = None,
) -> list[dict]:
    jusqu_a = jusqu_a or datetime.now(timezone.utc)
    cursor = await db.execute(
        """
        SELECT * FROM releves
        WHERE enceinte_id = ?
          AND horodatage >= ?
          AND horodatage <= ?
        ORDER BY horodatage ASC
        """,
        (enceinte_id, depuis.isoformat(), jusqu_a.isoformat()),
    )
    rows = await cursor.fetchall()
    return [dict(r) for r in rows]


async def get_stats_releves(
    db: aiosqlite.Connection,
    enceinte_id: int,
    depuis: datetime,
    jusqu_a: Optional[datetime] = None,
) -> dict:
    """Min / max / moyenne sur une période."""
    jusqu_a = jusqu_a or datetime.now(timezone.utc)
    cursor = await db.execute(
        """
        SELECT
            MIN(temperature) AS temp_min,
            MAX(temperature) AS temp_max,
            AVG(temperature) AS temp_moy,
            MIN(humidite)    AS hum_min,
            MAX(humidite)    AS hum_max,
            AVG(humidite)    AS hum_moy,
            COUNT(*)         AS nb_releves
        FROM releves
        WHERE enceinte_id = ?
          AND horodatage >= ?
          AND horodatage <= ?
        """,
        (enceinte_id, depuis.isoformat(), jusqu_a.isoformat()),
    )
    row = await cursor.fetchone()
    return dict(row) if row else {}


# ---------------------------------------------------------------------------
# Enceintes
# ---------------------------------------------------------------------------

async def get_enceintes(db: aiosqlite.Connection, boutique_id: int) -> list[dict]:
    cursor = await db.execute(
        "SELECT * FROM enceintes WHERE boutique_id = ? AND actif = 1",
        (boutique_id,),
    )
    rows = await cursor.fetchall()
    return [dict(r) for r in rows]


async def get_enceinte(db: aiosqlite.Connection, enceinte_id: int) -> Optional[dict]:
    cursor = await db.execute(
        "SELECT * FROM enceintes WHERE id = ?", (enceinte_id,)
    )
    row = await cursor.fetchone()
    return dict(row) if row else None


async def get_enceinte_by_zigbee_id(
    db: aiosqlite.Connection, zigbee_id: str
) -> Optional[dict]:
    cursor = await db.execute(
        "SELECT * FROM enceintes WHERE sonde_zigbee_id = ? AND actif = 1",
        (zigbee_id,),
    )
    row = await cursor.fetchone()
    return dict(row) if row else None


async def create_enceinte(db: aiosqlite.Connection, data: dict) -> int:
    cursor = await db.execute(
        """
        INSERT INTO enceintes
            (boutique_id, nom, type, sonde_zigbee_id,
             seuil_temp_min, seuil_temp_max, seuil_hum_max,
             delai_alerte_minutes, delai_perte_signal_minutes)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            data["boutique_id"],
            data["nom"],
            data["type"],
            data.get("sonde_zigbee_id"),
            data.get("seuil_temp_min", 0.0),
            data.get("seuil_temp_max", 4.0),
            data.get("seuil_hum_max", 90.0),
            data.get("delai_alerte_minutes", 30),
            data.get("delai_perte_signal_minutes", 720),
        ),
    )
    await db.commit()
    return cursor.lastrowid


async def update_enceinte(
    db: aiosqlite.Connection, enceinte_id: int, data: dict
) -> bool:
    fields = {
        k: v
        for k, v in data.items()
        if k in (
            "nom", "type", "sonde_zigbee_id",
            "seuil_temp_min", "seuil_temp_max", "seuil_hum_max",
            "delai_alerte_minutes", "delai_perte_signal_minutes", "actif",
        )
    }
    if not fields:
        return False
    set_clause = ", ".join(f"{k} = ?" for k in fields)
    values = list(fields.values()) + [enceinte_id]
    await db.execute(f"UPDATE enceintes SET {set_clause} WHERE id = ?", values)
    await db.commit()
    return True


async def delete_enceinte(db: aiosqlite.Connection, enceinte_id: int) -> bool:
    """Supprime une enceinte et toutes ses données associées."""
    cur = await db.execute("SELECT id FROM enceintes WHERE id = ?", (enceinte_id,))
    if not await cur.fetchone():
        return False
    await db.execute("DELETE FROM releves WHERE enceinte_id = ?", (enceinte_id,))
    await db.execute("DELETE FROM alertes WHERE enceinte_id = ?", (enceinte_id,))
    await db.execute("DELETE FROM enceintes WHERE id = ?", (enceinte_id,))
    await db.commit()
    return True


# ---------------------------------------------------------------------------
# Boutiques
# ---------------------------------------------------------------------------

async def get_boutiques(db: aiosqlite.Connection) -> list[dict]:
    cursor = await db.execute("SELECT * FROM boutiques")
    rows = await cursor.fetchall()
    return [dict(r) for r in rows]


async def get_boutique(db: aiosqlite.Connection, boutique_id: int) -> Optional[dict]:
    cursor = await db.execute(
        "SELECT * FROM boutiques WHERE id = ?", (boutique_id,)
    )
    row = await cursor.fetchone()
    return dict(row) if row else None


# ---------------------------------------------------------------------------
# Alertes
# ---------------------------------------------------------------------------

async def get_alerte_en_cours(
    db: aiosqlite.Connection, enceinte_id: int, type_alerte: str
) -> Optional[dict]:
    """Retourne l'alerte ouverte (fin IS NULL) d'un type donné pour une enceinte."""
    cursor = await db.execute(
        """
        SELECT * FROM alertes
        WHERE enceinte_id = ? AND type = ? AND fin IS NULL
        ORDER BY debut DESC
        LIMIT 1
        """,
        (enceinte_id, type_alerte),
    )
    row = await cursor.fetchone()
    return dict(row) if row else None


async def ouvrir_alerte(
    db: aiosqlite.Connection,
    enceinte_id: int,
    type_alerte: str,
    valeur: float,
    seuil: float,
    debut: Optional[datetime] = None,
) -> int:
    ts = (debut or datetime.now(timezone.utc)).isoformat()
    cursor = await db.execute(
        """
        INSERT INTO alertes (enceinte_id, type, valeur, seuil, debut)
        VALUES (?, ?, ?, ?, ?)
        """,
        (enceinte_id, type_alerte, valeur, seuil, ts),
    )
    await db.commit()
    return cursor.lastrowid


async def fermer_alerte(
    db: aiosqlite.Connection, alerte_id: int, fin: Optional[datetime] = None
) -> None:
    ts = (fin or datetime.now(timezone.utc)).isoformat()
    await db.execute(
        "UPDATE alertes SET fin = ? WHERE id = ?", (ts, alerte_id)
    )
    await db.commit()


async def marquer_alerte_notifiee(
    db: aiosqlite.Connection, alerte_id: int
) -> None:
    await db.execute(
        "UPDATE alertes SET notifie = 1 WHERE id = ?", (alerte_id,)
    )
    await db.commit()


async def get_alertes_en_cours(db: aiosqlite.Connection) -> list[dict]:
    cursor = await db.execute(
        """
        SELECT a.*, e.nom AS enceinte_nom, b.nom AS boutique_nom
        FROM alertes a
        JOIN enceintes e ON e.id = a.enceinte_id
        JOIN boutiques b ON b.id = e.boutique_id
        WHERE a.fin IS NULL
        ORDER BY a.debut DESC
        """
    )
    rows = await cursor.fetchall()
    return [dict(r) for r in rows]


async def get_alertes_enceinte(
    db: aiosqlite.Connection,
    enceinte_id: int,
    depuis: Optional[datetime] = None,
) -> list[dict]:
    depuis = depuis or (datetime.now(timezone.utc) - timedelta(days=30))
    cursor = await db.execute(
        """
        SELECT * FROM alertes
        WHERE enceinte_id = ? AND debut >= ?
        ORDER BY debut DESC
        """,
        (enceinte_id, depuis.isoformat()),
    )
    rows = await cursor.fetchall()
    return [dict(r) for r in rows]


async def get_duree_depassements(
    db: aiosqlite.Connection,
    enceinte_id: int,
    depuis: datetime,
    jusqu_a: Optional[datetime] = None,
) -> int:
    """Retourne la durée cumulée des dépassements en secondes sur une période."""
    jusqu_a = jusqu_a or datetime.now(timezone.utc)
    cursor = await db.execute(
        """
        SELECT
            SUM(
                CAST(
                    (julianday(COALESCE(fin, ?)) - julianday(debut)) * 86400
                AS INTEGER)
            ) AS duree_secondes
        FROM alertes
        WHERE enceinte_id = ?
          AND type IN ('temperature_haute', 'temperature_basse')
          AND debut <= ?
          AND (fin IS NULL OR fin >= ?)
        """,
        (jusqu_a.isoformat(), enceinte_id, jusqu_a.isoformat(), depuis.isoformat()),
    )
    row = await cursor.fetchone()
    return int(row["duree_secondes"] or 0)


# ---------------------------------------------------------------------------
# Destinataires
# ---------------------------------------------------------------------------

async def get_destinataires(db: aiosqlite.Connection) -> list[dict]:
    cursor = await db.execute(
        "SELECT * FROM destinataires WHERE actif = 1"
    )
    rows = await cursor.fetchall()
    return [dict(r) for r in rows]


async def create_destinataire(db: aiosqlite.Connection, data: dict) -> int:
    cursor = await db.execute(
        "INSERT INTO destinataires (nom, email, telephone) VALUES (?, ?, ?)",
        (data["nom"], data.get("email"), data.get("telephone")),
    )
    await db.commit()
    return cursor.lastrowid


async def update_destinataire(db: aiosqlite.Connection, dest_id: int, data: dict) -> bool:
    cursor = await db.execute(
        "UPDATE destinataires SET nom=?, email=?, telephone=? WHERE id=? AND actif=1",
        (data["nom"], data.get("email"), data.get("telephone"), dest_id),
    )
    await db.commit()
    return cursor.rowcount > 0


async def delete_destinataire(db: aiosqlite.Connection, dest_id: int) -> bool:
    cursor = await db.execute(
        "UPDATE destinataires SET actif=0 WHERE id=?",
        (dest_id,),
    )
    await db.commit()
    return cursor.rowcount > 0


# ---------------------------------------------------------------------------
# Rapports
# ---------------------------------------------------------------------------

async def create_rapport(db: aiosqlite.Connection, data: dict) -> int:
    cursor = await db.execute(
        """
        INSERT INTO rapports (boutique_id, type, date_debut, date_fin, conforme, fichier_path, sha256)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            data["boutique_id"],
            data["type"],
            data["date_debut"],
            data["date_fin"],
            data.get("conforme"),
            data.get("fichier_path"),
            data.get("sha256"),
        ),
    )
    await db.commit()
    return cursor.lastrowid


async def get_rapport(db: aiosqlite.Connection, rapport_id: int) -> Optional[dict]:
    cursor = await db.execute(
        "SELECT * FROM rapports WHERE id = ?", (rapport_id,)
    )
    row = await cursor.fetchone()
    return dict(row) if row else None


# ---------------------------------------------------------------------------
# Dashboard — données agrégées
# ---------------------------------------------------------------------------

async def get_dashboard_boutique(db: aiosqlite.Connection, boutique_id: int) -> dict:
    """
    Retourne en une seule passe toutes les données nécessaires au dashboard :
    dernière mesure + statut + alerte en cours pour chaque enceinte.
    """
    boutique = await get_boutique(db, boutique_id)
    if not boutique:
        return {}

    enceintes = await get_enceintes(db, boutique_id)
    result_enceintes = []

    for enc in enceintes:
        eid = enc["id"]
        dernier = await get_latest_releve(db, eid)

        # Statut de l'enceinte
        statut = "inconnu"
        if dernier:
            t = dernier["temperature"]
            if t < enc["seuil_temp_min"] or t > enc["seuil_temp_max"]:
                statut = "alerte"
            elif t < enc["seuil_temp_min"] + 0.5 or t > enc["seuil_temp_max"] - 0.5:
                statut = "attention"
            else:
                statut = "ok"

            # Vérifier si la dernière mesure est trop ancienne (> 15 min)
            try:
                last_ts = datetime.fromisoformat(dernier["horodatage"].replace("Z", "+00:00"))
                age = (datetime.now(timezone.utc) - last_ts).total_seconds()
                if age > 900:
                    statut = "hors_ligne"
            except Exception:
                pass

        # Alerte en cours
        alerte = None
        for type_alerte in ("temperature_haute", "temperature_basse", "perte_signal", "batterie_faible"):
            a = await get_alerte_en_cours(db, eid, type_alerte)
            if a:
                alerte = {
                    "type": a["type"],
                    "debut": a["debut"],
                    "valeur": a["valeur"],
                    "seuil": a["seuil"],
                }
                break

        result_enceintes.append(
            {
                "id": eid,
                "nom": enc["nom"],
                "type": enc["type"],
                "temperature_actuelle": dernier["temperature"] if dernier else None,
                "humidite_actuelle": dernier["humidite"] if dernier else None,
                "batterie_sonde": dernier["batterie"] if dernier else None,
                "derniere_mesure": dernier["horodatage"] if dernier else None,
                "seuil_min": enc["seuil_temp_min"],
                "seuil_max": enc["seuil_temp_max"],
                "statut": statut,
                "alerte_en_cours": alerte,
            }
        )

    statut_global = "ok"
    if any(e["statut"] == "alerte" for e in result_enceintes):
        statut_global = "alerte"
    elif any(e["statut"] in ("attention", "hors_ligne") for e in result_enceintes):
        statut_global = "attention"

    return {
        "boutique": {"id": boutique_id, "nom": boutique["nom"], "statut": statut_global},
        "enceintes": result_enceintes,
    }


# ---------------------------------------------------------------------------
# Export CSV + Purge (rétention)
# ---------------------------------------------------------------------------

CSV_EXPORT_DIR = Path(__file__).parent.parent / "data" / "exports"

# Relevés bruts gardés en base (le reste est exporté en CSV)
RETENTION_RELEVES_JOURS = 30
# Alertes gardées en base
RETENTION_ALERTES_JOURS = 365 * 3


async def exporter_jour_csv(
    db: aiosqlite.Connection,
    enceinte_id: int,
    nom_enceinte: str,
    jour: datetime,
) -> Optional[Path]:
    """
    Exporte les relevés d'une enceinte pour un jour donné dans un fichier CSV.
    Retourne le chemin du fichier créé, ou None si aucun relevé.
    Nom du fichier : {nom_enceinte}_{YYYY-MM-DD}.csv
    """
    import csv

    debut = jour.replace(hour=0, minute=0, second=0, microsecond=0)
    fin   = debut + timedelta(days=1)

    cursor = await db.execute(
        """
        SELECT horodatage, temperature, humidite, batterie, qualite_signal
        FROM releves
        WHERE enceinte_id = ? AND horodatage >= ? AND horodatage < ?
        ORDER BY horodatage ASC
        """,
        (enceinte_id, debut.isoformat(), fin.isoformat()),
    )
    rows = await cursor.fetchall()
    if not rows:
        return None

    # Sanitize nom pour le filesystem (retire les caractères interdits)
    nom_safe = "".join(c if c.isalnum() or c in ("-", "_") else "_" for c in nom_enceinte)
    dossier = CSV_EXPORT_DIR / nom_safe
    dossier.mkdir(parents=True, exist_ok=True)

    fichier = dossier / f"{nom_safe}_{debut.strftime('%Y-%m-%d')}.csv"

    # Ne pas réécrire si le fichier existe déjà (idempotent)
    if fichier.exists():
        return fichier

    with fichier.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["horodatage", "temperature", "humidite", "batterie", "qualite_signal"])
        for row in rows:
            writer.writerow([row[0], row[1], row[2], row[3], row[4]])

    logger.info("📄 CSV exporté : %s (%d relevés)", fichier, len(rows))
    return fichier


async def purger_anciens_releves(db: aiosqlite.Connection) -> dict:
    """
    Applique la politique de rétention :
    - Relevés bruts > 30 jours : supprimés (après export CSV)
    - Alertes > 3 ans : supprimées
    Lance aussi VACUUM pour libérer l'espace sur la SD card.
    """
    now = datetime.now(timezone.utc)
    limite_releves = (now - timedelta(days=RETENTION_RELEVES_JOURS)).isoformat()
    limite_alertes = (now - timedelta(days=RETENTION_ALERTES_JOURS)).isoformat()

    cur_r = await db.execute(
        "DELETE FROM releves WHERE horodatage < ?", (limite_releves,)
    )
    cur_a = await db.execute(
        "DELETE FROM alertes WHERE created_at < ?", (limite_alertes,)
    )
    await db.commit()

    # VACUUM libère l'espace disque sur la SD (important sur Pi Zero)
    await db.execute("VACUUM")

    return {
        "releves_supprimes": cur_r.rowcount,
        "alertes_supprimees": cur_a.rowcount,
    }


# ===========================================================================
# PHASE 2 — Module DLC / Étiquettes
# ===========================================================================

# ---------------------------------------------------------------------------
# Produits
# ---------------------------------------------------------------------------

async def get_produits(
    db: aiosqlite.Connection,
    boutique_id: int,
    type_produit: Optional[str] = None,
    inclure_inactifs: bool = False,
) -> list[dict]:
    where = ["boutique_id = ?"]
    params: list = [boutique_id]
    if not inclure_inactifs:
        where.append("actif = 1")
    if type_produit:
        where.append("type_produit = ?")
        params.append(type_produit)
    sql = f"SELECT * FROM produits WHERE {' AND '.join(where)} ORDER BY nom"
    cursor = await db.execute(sql, params)
    rows = await cursor.fetchall()
    return [dict(r) for r in rows]


async def get_produit(db: aiosqlite.Connection, produit_id: int) -> Optional[dict]:
    cursor = await db.execute("SELECT * FROM produits WHERE id = ?", (produit_id,))
    row = await cursor.fetchone()
    return dict(row) if row else None


PRODUIT_COLONNES_EDITABLES = (
    "nom", "code_unique", "espece", "etape", "coupe_niveau",
    "conditionnement", "categorie", "dlc_jours", "temperature_conservation",
    "format_etiquette", "type_produit", "actif", "suivi_cuisson_auto",
)


async def create_produit(db: aiosqlite.Connection, data: dict) -> int:
    colonnes = ["boutique_id"] + [c for c in PRODUIT_COLONNES_EDITABLES if c in data]
    valeurs = [data["boutique_id"]] + [data[c] for c in colonnes if c != "boutique_id"]
    placeholders = ", ".join("?" for _ in colonnes)
    cursor = await db.execute(
        f"INSERT INTO produits ({', '.join(colonnes)}) VALUES ({placeholders})",
        valeurs,
    )
    await db.commit()
    return cursor.lastrowid


async def update_produit(db: aiosqlite.Connection, produit_id: int, data: dict) -> bool:
    fields = {k: v for k, v in data.items() if k in PRODUIT_COLONNES_EDITABLES}
    if not fields:
        return False
    set_clause = ", ".join(f"{k} = ?" for k in fields)
    values = list(fields.values()) + [produit_id]
    await db.execute(f"UPDATE produits SET {set_clause} WHERE id = ?", values)
    await db.commit()
    return True


# ---------------------------------------------------------------------------
# Règles DLC
# ---------------------------------------------------------------------------

async def get_regles_dlc(db: aiosqlite.Connection, boutique_id: int) -> list[dict]:
    cursor = await db.execute(
        "SELECT * FROM regles_dlc WHERE boutique_id = ? ORDER BY categorie",
        (boutique_id,),
    )
    rows = await cursor.fetchall()
    return [dict(r) for r in rows]


async def update_regle_dlc(
    db: aiosqlite.Connection, boutique_id: int, categorie: str, dlc_jours: int, note: Optional[str] = None
) -> None:
    await db.execute(
        """
        INSERT INTO regles_dlc (boutique_id, categorie, dlc_jours, note)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(boutique_id, categorie) DO UPDATE SET dlc_jours = excluded.dlc_jours, note = excluded.note
        """,
        (boutique_id, categorie, dlc_jours, note),
    )
    await db.commit()


def calculer_dlc(categorie: str, date_ref: "date", dlc_jours: int) -> "date":
    """
    Calcule la DLC à partir d'une date de référence et du nombre de jours.
    Pour 'produit_deconge', la règle J+3 est fixe et non modifiable.
    """
    from datetime import date as date_type, timedelta as td
    return date_ref + td(days=dlc_jours)


# ---------------------------------------------------------------------------
# Numérotation des lots internes
# ---------------------------------------------------------------------------

async def get_next_numero_lot(db: aiosqlite.Connection, boutique_id: int, jour: "date") -> str:
    """Génère le prochain numéro de lot MC-YYYYMMDD-XXXX pour le jour donné."""
    jour_str = jour.strftime("%Y%m%d")
    cursor = await db.execute(
        """
        SELECT COUNT(*) AS nb FROM etiquettes_generees
        WHERE boutique_id = ? AND lot_type = 'interne'
          AND date(imprime_at) = date(?)
        """,
        (boutique_id, jour.isoformat()),
    )
    row = await cursor.fetchone()
    nb = (row["nb"] if row else 0) + 1
    return f"MC-{jour_str}-{nb:04d}"


# ---------------------------------------------------------------------------
# Étiquettes générées
# ---------------------------------------------------------------------------

async def create_etiquette(db: aiosqlite.Connection, data: dict) -> int:
    cursor = await db.execute(
        """
        INSERT INTO etiquettes_generees
            (boutique_id, produit_id, produit_nom, type_date, date_etiquette,
             dlc, temperature_conservation, operateur, numero_lot, lot_type,
             info_complementaire, mode_impression, source_type, source_id)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            data["boutique_id"],
            data.get("produit_id"),
            data["produit_nom"],
            data["type_date"],
            data["date_etiquette"],
            data["dlc"],
            data.get("temperature_conservation"),
            data["operateur"],
            data["numero_lot"],
            data["lot_type"],
            data.get("info_complementaire"),
            data.get("mode_impression", "manuel"),
            data.get("source_type"),
            data.get("source_id"),
        ),
    )
    await db.commit()
    return cursor.lastrowid


async def get_etiquettes(
    db: aiosqlite.Connection,
    boutique_id: int,
    depuis: Optional[datetime] = None,
    limit: int = 100,
) -> list[dict]:
    depuis = depuis or (datetime.now(timezone.utc) - timedelta(days=30))
    cursor = await db.execute(
        """
        SELECT * FROM etiquettes_generees
        WHERE boutique_id = ? AND imprime_at >= ?
        ORDER BY imprime_at DESC
        LIMIT ?
        """,
        (boutique_id, depuis.isoformat(), limit),
    )
    rows = await cursor.fetchall()
    return [dict(r) for r in rows]


async def get_alertes_dlc(
    db: aiosqlite.Connection, boutique_id: int, jours_seuil: int = 2
) -> list[dict]:
    """Retourne les étiquettes dont la DLC est dans les prochains `jours_seuil` jours."""
    from datetime import date
    aujourd_hui = date.today().isoformat()
    limite = (datetime.now(timezone.utc) + timedelta(days=jours_seuil)).date().isoformat()
    cursor = await db.execute(
        """
        SELECT * FROM etiquettes_generees
        WHERE boutique_id = ? AND dlc >= ? AND dlc <= ?
        ORDER BY dlc ASC
        """,
        (boutique_id, aujourd_hui, limite),
    )
    rows = await cursor.fetchall()
    return [dict(r) for r in rows]


# ===========================================================================
# PHASE 2 — Module Réception
# ===========================================================================

# ---------------------------------------------------------------------------
# Fournisseurs
# ---------------------------------------------------------------------------

async def get_fournisseurs(db: aiosqlite.Connection, boutique_id: int) -> list[dict]:
    cursor = await db.execute(
        "SELECT * FROM fournisseurs WHERE boutique_id = ? AND actif = 1 ORDER BY nom",
        (boutique_id,),
    )
    rows = await cursor.fetchall()
    return [dict(r) for r in rows]


async def create_fournisseur(db: aiosqlite.Connection, data: dict) -> int:
    cursor = await db.execute(
        "INSERT INTO fournisseurs (boutique_id, nom) VALUES (?, ?)",
        (data["boutique_id"], data["nom"]),
    )
    await db.commit()
    return cursor.lastrowid


async def update_fournisseur(db: aiosqlite.Connection, fournisseur_id: int, data: dict) -> bool:
    fields = {k: v for k, v in data.items() if k in ("nom", "actif")}
    if not fields:
        return False
    set_clause = ", ".join(f"{k} = ?" for k in fields)
    values = list(fields.values()) + [fournisseur_id]
    await db.execute(f"UPDATE fournisseurs SET {set_clause} WHERE id = ?", values)
    await db.commit()
    return True


# ---------------------------------------------------------------------------
# Réceptions
# ---------------------------------------------------------------------------

async def create_reception(db: aiosqlite.Connection, data: dict) -> int:
    """Crée une réception. data doit contenir personnel_id et heure_reception."""
    temp = data.get("temperature_camion")
    proprete = data.get("proprete_camion", "satisfaisant")
    # La température camion >= 2°C est un signal d'alerte, pas une NC en soi.
    # Seule la propreté non satisfaisante rend le camion non-conforme.
    camion_conforme = 0 if proprete == "non_satisfaisant" else 1
    date_reception = data.get("date_reception")  # format YYYY-MM-DD ou None → DEFAULT CURRENT_DATE

    if date_reception:
        cursor = await db.execute(
            """
            INSERT INTO receptions
                (personnel_id, date_reception, heure_reception, temperature_camion, proprete_camion,
                 camion_conforme, fournisseur_principal_id, fournisseur_nom, photo_bl_filename,
                 numero_bon_livraison, commentaire)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                data["personnel_id"],
                date_reception,
                data["heure_reception"],
                temp,
                proprete,
                camion_conforme,
                data.get("fournisseur_principal_id"),
                data.get("fournisseur_nom"),
                data.get("photo_bl_filename"),
                data.get("numero_bon_livraison"),
                data.get("commentaire"),
            ),
        )
    else:
        cursor = await db.execute(
            """
            INSERT INTO receptions
                (personnel_id, heure_reception, temperature_camion, proprete_camion,
                 camion_conforme, fournisseur_principal_id, fournisseur_nom, photo_bl_filename,
                 numero_bon_livraison, commentaire)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                data["personnel_id"],
                data["heure_reception"],
                temp,
                proprete,
                camion_conforme,
                data.get("fournisseur_principal_id"),
                data.get("fournisseur_nom"),
                data.get("photo_bl_filename"),
                data.get("numero_bon_livraison"),
                data.get("commentaire"),
            ),
        )
    await db.commit()
    return cursor.lastrowid


def parse_temperature_range(temp_str: Optional[str]) -> Optional[tuple]:
    """Parse '0°C à +4°C' → (0.0, 4.0). Retourne None si non parsable."""
    import re
    if not temp_str:
        return None
    nums = re.findall(r'[+\-]?\d+(?:\.\d+)?', temp_str)
    if len(nums) < 2:
        return None
    vals = [float(n) for n in nums]
    return (min(vals), max(vals))


def _calc_temperature_conforme(temp_recep: Optional[float], temp_conservation: Optional[str]) -> Optional[int]:
    """
    Calcule la conformité température selon les plages HACCP.
    Retourne : 1=Conforme, 0=NON CONFORME (trop chaud), 2=Attention température basse, None=non évalué
    Tolérance : borne_min - 1°C à borne_max + 1°C
    """
    if temp_recep is None:
        return None
    rng = parse_temperature_range(temp_conservation)
    if rng is None:
        return None
    borne_min, borne_max = rng
    tol_min = borne_min - 1.0
    tol_max = borne_max + 1.0
    if temp_recep >= tol_max:
        return 0   # NON CONFORME — trop chaud
    if temp_recep < tol_min:
        return 2   # Attention — température basse
    return 1       # Conforme


# Température cible des articles du catalogue achats, qui n'ont pas de fiche
# « produit interne » (donc pas de temperature_conservation) : dérivée de la
# famille. Les carcasses (article suivi en date d'abattage) tolèrent +7 °C ;
# l'épicerie sèche et les emballages ne sont pas soumis au contrôle thermique.
TEMP_CIBLE_DEFAUT   = "0°C à +4°C"
TEMP_CIBLE_CARCASSE = "0°C à +7°C"
FAMILLES_SANS_TEMP  = ("Aide culinaire", "Hygiène et emballage")


def temperature_cible_catalogue(famille: Optional[str], dlc_type: Optional[str]) -> Optional[str]:
    if famille in FAMILLES_SANS_TEMP:
        return None
    if dlc_type == "date_abattage":
        return TEMP_CIBLE_CARCASSE
    return TEMP_CIBLE_DEFAUT


async def temperature_cible_ligne(
    db: aiosqlite.Connection,
    produit_id: Optional[int],
    catalogue_fournisseur_id: Optional[int],
) -> Optional[str]:
    """Plage de température cible d'une ligne de réception : celle du produit
    interne s'il existe, sinon celle déduite de l'article catalogue, sinon la
    plage par défaut (prudence HACCP : une ligne non identifiée est contrôlée)."""
    if produit_id:
        cur = await db.execute(
            "SELECT temperature_conservation FROM produits WHERE id = ?", (produit_id,)
        )
        row = await cur.fetchone()
        if row and row["temperature_conservation"]:
            return row["temperature_conservation"]
    if catalogue_fournisseur_id:
        cur = await db.execute(
            "SELECT famille, dlc_type FROM catalogue_fournisseur WHERE id = ?",
            (catalogue_fournisseur_id,),
        )
        row = await cur.fetchone()
        if row:
            return temperature_cible_catalogue(row["famille"], row["dlc_type"])
    return TEMP_CIBLE_DEFAUT


async def _ajouter_temperature_cible(db: aiosqlite.Connection, lignes: list[dict]) -> list[dict]:
    """Ajoute `temperature_cible` à chaque ligne (affichage + contrôle à cœur côté écran)."""
    for l in lignes:
        l["temperature_cible"] = await temperature_cible_ligne(
            db, l.get("produit_id"), l.get("catalogue_fournisseur_id")
        )
    return lignes


async def _lot_interne_disponible(
    db: aiosqlite.Connection,
    reception_id: int,
    lot: str,
    exclure_ligne_id: Optional[int] = None,
    reserves: Optional[set] = None,
) -> str:
    """Rend un n° de lot interne unique dans la réception.

    Le format {BL}-{code article}-{JJMMAA} est identique pour deux lignes du même
    article (ou deux articles sans code) : en cas de collision on suffixe -B, -C…
    pour qu'un rappel produit désigne toujours une seule ligne.
    """
    cur = await db.execute(
        "SELECT numero_lot FROM reception_lignes "
        "WHERE reception_id = ? AND id != ? AND numero_lot IS NOT NULL",
        (reception_id, exclure_ligne_id or 0),
    )
    pris = {r[0] for r in await cur.fetchall()} | set(reserves or ())
    if lot not in pris:
        return lot
    for i in range(1, 26):
        candidat = f"{lot}-{chr(65 + i)}"
        if candidat not in pris:
            return candidat
    n = 27
    while f"{lot}-{n}" in pris:
        n += 1
    return f"{lot}-{n}"


def normaliser_unite_prix(unite: Optional[str]) -> Optional[str]:
    """Unité du prix d'une ligne de réception : 'kg' | 'piece' | 'colis', sinon None."""
    u = (unite or "").strip().lower()
    return u if u in ("kg", "piece", "colis") else None


def _calc_statut_attente(data: dict) -> tuple[str, Optional[str]]:
    """Détermine si une ligne de réception est complète ou en attente de traçabilité.

    Un produit est mis « en_attente » s'il manque le N° de lot et/ou la date selon
    son dlc_type. Tant qu'il est en attente, il n'entre pas au stock (filtré dans
    get_stock_unifie). Renvoie (statut, attente_motif).

    dlc_type :
        'no_dlc'        → lot requis, mais aucune date (épices, emballages, etc.)
        'date_abattage' → lot + date d'abattage requis (carcasses en maturation)
        'dlc' / None    → lot + DLC ou DLUO requis
    lot_interne=1 compte comme lot présent (numéro généré automatiquement).
    """
    dlc_type = data.get("dlc_type")

    if dlc_type == "no_dlc":
        # Pas de date requise, mais le numéro de lot reste obligatoire
        a_lot = bool((data.get("numero_lot") or "").strip()) or bool(data.get("lot_interne"))
        if not a_lot:
            return "en_attente", "lot"
        return "complet", None

    # lot_interne=1 signifie qu'un numéro a été généré automatiquement
    a_lot = bool((data.get("numero_lot") or "").strip()) or bool(data.get("lot_interne"))
    manque_lot = not a_lot

    if dlc_type == "date_abattage":
        manque_date = not data.get("date_abattage")
    else:  # 'dlc' ou inconnu
        manque_date = not (data.get("dlc") or data.get("dluo"))

    if manque_lot and manque_date:
        return "en_attente", "lot_dlc"
    if manque_lot:
        return "en_attente", "lot"
    if manque_date:
        return "en_attente", "dlc"
    return "complet", None


async def add_reception_ligne(db: aiosqlite.Connection, reception_id: int, data: dict) -> int:
    """Ajoute une ligne produit à une réception avec calcul automatique de conformité."""
    # Récupérer la réception pour savoir si le camion était conforme
    cur = await db.execute(
        "SELECT temperature_camion FROM receptions WHERE id = ?", (reception_id,)
    )
    rec_row = await cur.fetchone()
    temp_camion = rec_row["temperature_camion"] if rec_row else None

    # Température cible : produit interne (facultatif) sinon article catalogue.
    # En réception basée sur le catalogue achats, produit_id peut être NULL :
    # la ligne reste valable, identifiée par designation_libre + catalogue_fournisseur_id.
    produit_id = data.get("produit_id")
    temp_conservation = await temperature_cible_ligne(
        db, produit_id, data.get("catalogue_fournisseur_id")
    )

    # Calculer temperature_conforme selon la logique de tolérance HACCP
    temp_recep = data.get("temperature_reception")
    temperature_conforme = _calc_temperature_conforme(temp_recep, temp_conservation)

    # Calculer ph_conforme
    ph_valeur = data.get("ph_valeur")
    ph_conforme: Optional[int] = None
    if ph_valeur is not None:
        ph_conforme = 1 if 5.5 <= ph_valeur <= 5.7 else 0

    # Conformité globale ligne
    couleur_conforme     = int(data.get("couleur_conforme",     1))
    consistance_conforme = int(data.get("consistance_conforme", 1))
    exsudat_conforme     = int(data.get("exsudat_conforme",     1))
    odeur_conforme       = int(data.get("odeur_conforme",       1))

    conforme = 1
    for flag in (temperature_conforme, ph_conforme,
                 couleur_conforme, consistance_conforme,
                 exsudat_conforme, odeur_conforme):
        if flag is not None and flag == 0:
            conforme = 0
            break

    # Le dlc_type fait foi via l'article catalogue : si le front ne l'a pas transmis
    # (ligne de commande sans dlc_type joint, etc.), on le relit depuis le catalogue
    # pour éviter de mettre en attente un article marqué 'no_dlc'.
    if not data.get("dlc_type") and data.get("catalogue_fournisseur_id"):
        cur_dlc = await db.execute(
            "SELECT dlc_type FROM catalogue_fournisseur WHERE id = ?",
            (data["catalogue_fournisseur_id"],),
        )
        cat_row = await cur_dlc.fetchone()
        if cat_row and cat_row["dlc_type"]:
            data["dlc_type"] = cat_row["dlc_type"]

    # Lot interne : jamais deux lignes de la même réception avec le même n°.
    if data.get("lot_interne") and (data.get("numero_lot") or "").strip():
        data["numero_lot"] = await _lot_interne_disponible(
            db, reception_id, data["numero_lot"].strip()
        )

    # Statut traçabilité : en_attente si lot/DLC manquant → exclu du stock
    statut, attente_motif = _calc_statut_attente(data)

    cursor = await db.execute(
        """
        INSERT INTO reception_lignes
            (reception_id, produit_id, catalogue_fournisseur_id, fournisseur_id, fournisseur_nom, numero_lot, lot_interne, dlc, dluo,
             date_abattage, dlc_type, statut, attente_motif, designation_libre,
             origine, poids_kg, prix_unitaire_ht, unite_prix, montant_ht, nb_colis,
             temperature_reception, temperature_conforme,
             temperature_coeur,
             couleur_conforme, couleur_observation,
             consistance_conforme, consistance_observation,
             exsudat_conforme, exsudat_observation,
             odeur_conforme, odeur_observation,
             ph_valeur, ph_conforme, conforme, substitution_article)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            reception_id,
            produit_id,
            data.get("catalogue_fournisseur_id"),
            data.get("fournisseur_id"),
            data.get("fournisseur_nom"),
            data.get("numero_lot"),
            int(data.get("lot_interne", 0)),
            data.get("dlc"),
            data.get("dluo"),
            data.get("date_abattage"),
            data.get("dlc_type"),
            statut,
            attente_motif,
            data.get("designation_libre"),
            data.get("origine", "France"),
            data.get("poids_kg"),
            data.get("prix_unitaire_ht"),
            normaliser_unite_prix(data.get("unite_prix")),
            data.get("montant_ht"),
            data.get("nb_colis"),
            temp_recep,
            temperature_conforme,
            data.get("temperature_coeur"),
            couleur_conforme,
            data.get("couleur_observation"),
            consistance_conforme,
            data.get("consistance_observation"),
            exsudat_conforme,
            data.get("exsudat_observation"),
            odeur_conforme,
            data.get("odeur_observation"),
            ph_valeur,
            ph_conforme,
            conforme,
            data.get("substitution_article"),
        ),
    )
    if data.get("montant_bl_ht") is not None:
        await db.execute("UPDATE reception_lignes SET montant_bl_ht = ? WHERE id = ?",
                         (data["montant_bl_ht"], cursor.lastrowid))
    await db.commit()
    return cursor.lastrowid


async def cloturer_reception(
    db: aiosqlite.Connection,
    reception_id: int,
    livraison_refusee: bool = False,
    information_ddpp: bool = False,
    commentaire_nc: Optional[str] = None,
    coeur_conformes: list = None,
    coeur_temperatures: dict = None,
) -> Optional[dict]:
    """Clôture une réception : calcule conformite_globale depuis les lignes."""
    # Persister les températures à cœur mesurées
    if coeur_temperatures:
        for ligne_id, temp in coeur_temperatures.items():
            await db.execute(
                "UPDATE reception_lignes SET temperature_coeur = ? WHERE id = ? AND reception_id = ?",
                (float(temp), int(ligne_id), reception_id),
            )

    # Lignes déclarées conformes après contrôle à cœur : le serveur re-vérifie.
    # Une ligne ne repasse conforme que si (1) la T° à cœur mesurée est dans la
    # tolérance de sa température cible et (2) la température était son SEUL motif
    # de NC — une T° à cœur correcte ne corrige ni une odeur ni une couleur.
    for ligne_id in set(coeur_conformes or []):
        cur = await db.execute(
            "SELECT produit_id, catalogue_fournisseur_id, temperature_coeur, ph_conforme, "
            "couleur_conforme, consistance_conforme, exsudat_conforme, odeur_conforme "
            "FROM reception_lignes WHERE id = ? AND reception_id = ?",
            (int(ligne_id), reception_id),
        )
        l = await cur.fetchone()
        if not l or l["temperature_coeur"] is None:
            continue
        cible = await temperature_cible_ligne(db, l["produit_id"], l["catalogue_fournisseur_id"])
        verdict = _calc_temperature_conforme(l["temperature_coeur"], cible)
        if verdict is None or verdict == 0:
            continue
        autres = (l["ph_conforme"], l["couleur_conforme"], l["consistance_conforme"],
                  l["exsudat_conforme"], l["odeur_conforme"])
        if any(f == 0 for f in autres):
            continue
        await db.execute(
            "UPDATE reception_lignes SET conforme = 1 WHERE id = ? AND reception_id = ?",
            (int(ligne_id), reception_id),
        )

    # Vérifier s'il y a des lignes non conformes
    cur = await db.execute(
        "SELECT COUNT(*) FROM reception_lignes WHERE reception_id = ? AND conforme = 0",
        (reception_id,),
    )
    row = await cur.fetchone()
    nb_nc = row[0] if row else 0

    # Une NC propreté camion rend la réception non conforme même sans NC produit
    cur_cam = await db.execute(
        "SELECT camion_conforme, proprete_camion FROM receptions WHERE id = ?",
        (reception_id,),
    )
    row_cam = await cur_cam.fetchone()
    camion_nc = bool(row_cam) and (
        row_cam[0] == 0 or (row_cam[1] and row_cam[1] != "satisfaisant")
    )

    conformite_globale = "non_conforme" if (nb_nc > 0 or camion_nc) else "conforme"

    await db.execute(
        """
        UPDATE receptions
        SET conformite_globale = ?, livraison_refusee = ?,
            information_ddpp = ?, commentaire_nc = ?,
            statut = 'cloturee', brouillon_saisie = NULL
        WHERE id = ?
        """,
        (conformite_globale, int(livraison_refusee),
         int(information_ddpp), commentaire_nc, reception_id),
    )

    # Marquer « livrée » les commandes liées à cette réception — uniquement à la
    # clôture (et pas si la livraison a été refusée). Le simple lien créé à
    # l'étape « Créer la fiche » ne suffit plus à passer la commande en livrée.
    if not livraison_refusee:
        await db.execute(
            """
            UPDATE commandes
            SET statut = 'livree'
            WHERE id IN (
                SELECT commande_id FROM commande_receptions_mapping
                WHERE reception_id = ?
            )
            AND statut != 'annulee'
            """,
            (reception_id,),
        )

    await db.commit()
    return await get_reception(db, reception_id)


# Dépendances « aval » qui interdisent la suppression d'une réception : si une de
# ces tables référence la réception (ou une de ses lignes), la traçabilité est
# engagée et l'annulation doit être bloquée. (label affiché, table, colonne)
_RECEPTION_DEPENDANCES = [
    ("Facture saisie",          "factures",                    "reception_id"),
    ("Facture saisie",          "factures",                    "reception_ligne_id",     True),
    ("Lot de fabrication",      "fabrication_lots",            "reception_ligne_id",     True),
    ("Cuisson",                 "cuissons",                    "reception_ligne_id",     True),
    ("Refroidissement",         "refroidissements",            "reception_ligne_id",     True),
    ("Produit ouvert",          "ouvertures",                  "reception_ligne_id",     True),
    ("Carcasse en maturation",  "maturation_carcasses",        "reception_ligne_id",     True),
    ("Fiche incident (PCR01)",  "fiches_incident",             "reception_id"),
    ("Non-conformité fournisseur", "non_conformites_fournisseur", "reception_id"),
]


# Tables aval reliées à une réception (directement ou via ses lignes) à purger
# AVANT de supprimer la réception elle-même, dans le cas d'une suppression forcée
# d'une réception en_cours (qui peut traîner une facture brouillon auto, des
# historiques de prix, etc.). (table, colonne, par_ligne)
_RECEPTION_PURGE = [
    ("facture_lignes",          "reception_ligne_id", True),
    ("historique_prix_achat",   "reception_ligne_id", True),
    ("historique_prix_achat",   "reception_id",       False),
    ("fabrication_lots",        "reception_ligne_id", True),
    ("cuissons",                "reception_ligne_id", True),
    ("refroidissements",        "reception_ligne_id", True),
    ("ouvertures",              "reception_ligne_id", True),
    ("maturation_carcasses",    "reception_ligne_id", True),
    ("fiches_incident",         "reception_ligne_id", True),
    ("fiches_incident",         "reception_id",       False),
    ("non_conformites_fournisseur", "reception_ligne_id", True),
    ("non_conformites_fournisseur", "reception_id",       False),
    ("factures",                "reception_id",       False),
]


async def _nettoyer_dependances_aval(db: aiosqlite.Connection, reception_id: int) -> None:
    """Purge en force toutes les données aval rattachées à une réception ou à ses
    lignes. Utilisé uniquement pour la suppression forcée d'une réception en_cours.
    Les tables/colonnes absentes (migrations partielles) sont ignorées."""
    cur = await db.execute(
        "SELECT id FROM reception_lignes WHERE reception_id = ?", (reception_id,)
    )
    ligne_ids = [r[0] for r in await cur.fetchall()]

    for table, col, par_ligne in _RECEPTION_PURGE:
        if par_ligne:
            if not ligne_ids:
                continue
            placeholders = ",".join("?" * len(ligne_ids))
            sql = f"DELETE FROM {table} WHERE {col} IN ({placeholders})"
            params = ligne_ids
        else:
            sql = f"DELETE FROM {table} WHERE {col} = ?"
            params = [reception_id]
        try:
            await db.execute(sql, params)
        except sqlite3.OperationalError:
            # Table ou colonne absente sur cette base : rien à purger de ce côté.
            continue


async def _dependances_reception(db: aiosqlite.Connection, reception_id: int) -> list:
    """Retourne la liste des libellés de dépendances aval bloquant la suppression."""
    # IDs des lignes de cette réception (pour les tables liées par reception_ligne_id)
    cur = await db.execute(
        "SELECT id FROM reception_lignes WHERE reception_id = ?", (reception_id,)
    )
    ligne_ids = [r[0] for r in await cur.fetchall()]

    bloquants = []
    for label, table, col, *par_ligne in _RECEPTION_DEPENDANCES:
        if par_ligne and par_ligne[0]:
            if not ligne_ids:
                continue
            placeholders = ",".join("?" * len(ligne_ids))
            sql = f"SELECT 1 FROM {table} WHERE {col} IN ({placeholders}) LIMIT 1"
            params = ligne_ids
        else:
            sql = f"SELECT 1 FROM {table} WHERE {col} = ? LIMIT 1"
            params = [reception_id]
        try:
            cur = await db.execute(sql, params)
        except sqlite3.OperationalError:
            # Table/colonne absente sur cette base (ex. migration non appliquée) :
            # pas de dépendance possible de ce côté.
            continue
        if await cur.fetchone() and label not in bloquants:
            bloquants.append(label)
    return bloquants


async def supprimer_reception(db: aiosqlite.Connection, reception_id: int) -> dict:
    """
    Annule (supprime) une réception et tout ce qui en dépend directement, à
    condition qu'AUCUNE donnée aval n'y soit rattachée (facture, lot de
    fabrication, cuisson, refroidissement, ouverture, maturation, incident, NC).

    Le stock étant DÉRIVÉ des `reception_lignes` (cf. get_stock_unifie), supprimer
    les lignes retire automatiquement les produits du stock. Le lien commande est
    retiré ; si la commande était passée « livrée » par cette réception, elle
    repasse « confirmee » pour redevenir sélectionnable dans le module réception.

    Retourne :
      - {"deleted": True, "commande_ids": [...]} en cas de succès
      - {"deleted": False, "raison": "introuvable"} si la réception n'existe pas
      - {"deleted": False, "blocages": [...]} si des dépendances aval existent
    """
    cur = await db.execute("SELECT id, statut FROM receptions WHERE id = ?", (reception_id,))
    row = await cur.fetchone()
    if not row:
        return {"deleted": False, "raison": "introuvable"}

    # Les réceptions en_cours n'ont jamais été clôturées : aucune donnée aval
    # ne peut légitimement exister ; on saute la vérification des blocages et on
    # nettoie en force les tables aval qui pourraient retenir une FK (ex. facture
    # brouillon auto, historique prix) avant de supprimer les lignes.
    forcer = row["statut"] == "en_cours"
    if not forcer:
        blocages = await _dependances_reception(db, reception_id)
        if blocages:
            return {"deleted": False, "blocages": blocages}

    # Commandes liées (pour les libérer) avant de casser le mapping
    cur = await db.execute(
        "SELECT commande_id FROM commande_receptions_mapping WHERE reception_id = ?",
        (reception_id,),
    )
    commande_ids = [r[0] for r in await cur.fetchall()]

    if forcer:
        # Purge ciblée des tables aval connues, puis suppression FK désactivées :
        # une réception en_cours est une fiche de test/incomplète, on garantit
        # l'abandon quelles que soient les références aval résiduelles.
        await _nettoyer_dependances_aval(db, reception_id)
        # PRAGMA foreign_keys ne peut changer dans une transaction → on s'assure
        # qu'aucune n'est ouverte avant de le basculer.
        await db.commit()
        await db.execute("PRAGMA foreign_keys = OFF")

    try:
        # Suppression en cascade des tables filles directes
        await db.execute("DELETE FROM commande_receptions_mapping WHERE reception_id = ?", (reception_id,))
        await db.execute("DELETE FROM reception_bls_supplementaires WHERE reception_id = ?", (reception_id,))
        await db.execute("DELETE FROM reception_bl_pages WHERE reception_id = ?", (reception_id,))
        await db.execute("DELETE FROM reception_lignes WHERE reception_id = ?", (reception_id,))
        await db.execute("DELETE FROM receptions WHERE id = ?", (reception_id,))

        # La commande redevient « confirmee » (sélectionnable) si elle avait été
        # passée « livree » par cette réception et n'est pas annulée.
        for cid in commande_ids:
            await db.execute(
                "UPDATE commandes SET statut = 'confirmee' WHERE id = ? AND statut = 'livree'",
                (cid,),
            )

        await db.commit()
    finally:
        if forcer:
            # Réactive les FK pour le reste de la durée de vie de la connexion.
            await db.execute("PRAGMA foreign_keys = ON")

    return {"deleted": True, "commande_ids": commande_ids}


async def generer_lot_interne(db: aiosqlite.Connection, code_unique: str) -> str:
    """Génère et retourne un numéro de lot interne unique : {code_unique}-{JJMMYY}-{XXX}."""
    from datetime import date
    today = date.today()
    date_jjmmyy = today.strftime("%d%m%y")

    # Incrémenter le compteur atomiquement
    await db.execute(
        """
        INSERT INTO lot_interne_counters (code_unique, date_jjmmyy, counter)
        VALUES (?, ?, 1)
        ON CONFLICT(code_unique, date_jjmmyy) DO UPDATE SET counter = counter + 1
        """,
        (code_unique, date_jjmmyy),
    )
    await db.commit()

    cur = await db.execute(
        "SELECT counter FROM lot_interne_counters WHERE code_unique = ? AND date_jjmmyy = ?",
        (code_unique, date_jjmmyy),
    )
    row = await cur.fetchone()
    counter = row[0] if row else 1
    return f"{code_unique}-{date_jjmmyy}-{counter:03d}"


def format_lot_interne_bl(numero_bl: str, code_article: str, date_reception: Optional[str]) -> str:
    """Construit un lot interne au format {BL}-{code_article}-{JJMMAA}.

    - numero_bl : n° du bon de livraison de la réception (saisi/OCR, 1 par réception).
    - code_article : code article catalogue de la ligne (visible sur le BL/commande).
    - date_reception : 'YYYY-MM-DD' ou None (→ date du jour). Rendue en JJMMAA.

    Le triplet est unique par ligne de commande, donc pas de compteur nécessaire.
    Les espaces du n° BL sont retirés (nettoyage minimal), le reste est conservé tel quel.
    """
    from datetime import date as _date
    bl = "".join((numero_bl or "").split())  # retire tous les espaces
    art = (code_article or "").strip()
    if date_reception:
        try:
            d = _date.fromisoformat(date_reception)
        except ValueError:
            d = _date.today()
    else:
        d = _date.today()
    return f"{bl}-{art}-{d.strftime('%d%m%y')}"


async def update_reception_ligne(
    db: aiosqlite.Connection,
    ligne_id: int,
    data: dict,
) -> Optional[dict]:
    """Met à jour une ligne de réception et recalcule la conformité.

    Mise à jour PARTIELLE : seuls les champs présents dans `data` sont modifiés,
    les autres gardent leur valeur en base (corriger un n° de lot ne doit effacer
    ni le poids, ni le fournisseur, ni une non-conformité visuelle constatée).
    """
    cur = await db.execute("SELECT * FROM reception_lignes WHERE id = ?", (ligne_id,))
    row = await cur.fetchone()
    if not row:
        return None
    row = dict(row)
    reception_id = row["reception_id"]

    def _val(key: str):
        return data[key] if key in data else row.get(key)

    produit_id               = _val("produit_id")
    catalogue_fournisseur_id = _val("catalogue_fournisseur_id")
    temp_conservation = await temperature_cible_ligne(db, produit_id, catalogue_fournisseur_id)

    # Recalculer temperature_conforme selon la logique de tolérance HACCP
    temp_recep = _val("temperature_reception")
    temperature_conforme = _calc_temperature_conforme(temp_recep, temp_conservation)

    # pH
    ph_valeur = _val("ph_valeur")
    ph_conforme: Optional[int] = None
    if ph_valeur is not None:
        ph_conforme = 1 if 5.5 <= ph_valeur <= 5.7 else 0

    def _flag(key: str) -> int:
        v = _val(key)
        return 1 if v is None else int(v)

    couleur_conforme     = _flag("couleur_conforme")
    consistance_conforme = _flag("consistance_conforme")
    exsudat_conforme     = _flag("exsudat_conforme")
    odeur_conforme       = _flag("odeur_conforme")

    conforme = 1
    for flag in (temperature_conforme, ph_conforme,
                 couleur_conforme, consistance_conforme,
                 exsudat_conforme, odeur_conforme):
        if flag is not None and flag == 0:
            conforme = 0
            break

    # Traçabilité : fusionner avec l'existant (une complétion partielle ne doit pas
    # écraser une valeur déjà saisie), puis recalculer le statut en_attente/complet.
    def _merge(key: str):
        v = data.get(key)
        if v is None or (isinstance(v, str) and not v.strip()):
            return row[key]
        return v

    numero_lot    = _merge("numero_lot")
    dlc           = _merge("dlc")
    dluo          = _merge("dluo")
    date_abattage = _merge("date_abattage")
    dlc_type      = _merge("dlc_type")
    designation_libre = _merge("designation_libre")
    fournisseur_id    = _merge("fournisseur_id")
    fournisseur_nom   = _merge("fournisseur_nom")

    # Prix (indicatif) : conserver l'existant si l'appel ne fournit pas de nouvelle valeur,
    # pour qu'une complétion partielle (ex. saisie d'un lot manquant) n'efface pas le prix.
    prix_unitaire_ht = data.get("prix_unitaire_ht")
    if prix_unitaire_ht is None:
        prix_unitaire_ht = row["prix_unitaire_ht"]
    montant_ht = data.get("montant_ht")
    if montant_ht is None:
        montant_ht = row["montant_ht"]

    # Poids / colis : une valeur vide ne remplace jamais une pesée déjà saisie.
    poids_kg = data.get("poids_kg")
    if poids_kg is None:
        poids_kg = row["poids_kg"]
    nb_colis = data.get("nb_colis")
    if nb_colis is None:
        nb_colis = row["nb_colis"]

    # dlc_type toujours dérivé du catalogue si la ligne ne le porte pas : un article
    # 'no_dlc' ne doit jamais rester en attente faute de dlc_type sur la ligne.
    if not dlc_type and catalogue_fournisseur_id:
        cur_dlc = await db.execute(
            "SELECT dlc_type FROM catalogue_fournisseur WHERE id = ?",
            (catalogue_fournisseur_id,),
        )
        cat_row = await cur_dlc.fetchone()
        if cat_row and cat_row["dlc_type"]:
            dlc_type = cat_row["dlc_type"]

    lot_interne = int(_val("lot_interne") or 0)
    if lot_interne and (numero_lot or "").strip() and numero_lot != row["numero_lot"]:
        numero_lot = await _lot_interne_disponible(
            db, reception_id, numero_lot.strip(), exclure_ligne_id=ligne_id
        )

    statut, attente_motif = _calc_statut_attente({
        "numero_lot":    numero_lot,
        "lot_interne":   lot_interne,
        "dlc":           dlc,
        "dluo":          dluo,
        "date_abattage": date_abattage,
        "dlc_type":      dlc_type,
    })
    # Une ligne marquée « non reçue » le reste (elle n'entre pas au stock).
    if row.get("statut") == "non_recu":
        statut, attente_motif = "non_recu", row.get("attente_motif")

    await db.execute(
        """
        UPDATE reception_lignes SET
            produit_id = ?, catalogue_fournisseur_id = ?, designation_libre = ?,
            fournisseur_id = ?, fournisseur_nom = ?, numero_lot = ?, lot_interne = ?,
            dlc = ?, dluo = ?, date_abattage = ?, dlc_type = ?,
            statut = ?, attente_motif = ?,
            origine = ?, poids_kg = ?, prix_unitaire_ht = ?, unite_prix = ?, montant_ht = ?, nb_colis = ?,
            temperature_reception = ?, temperature_conforme = ?,
            temperature_coeur = ?,
            couleur_conforme = ?, couleur_observation = ?,
            consistance_conforme = ?, consistance_observation = ?,
            exsudat_conforme = ?, exsudat_observation = ?,
            odeur_conforme = ?, odeur_observation = ?,
            ph_valeur = ?, ph_conforme = ?, conforme = ?,
            substitution_article = ?
        WHERE id = ?
        """,
        (
            produit_id,
            catalogue_fournisseur_id,
            designation_libre,
            fournisseur_id,
            fournisseur_nom,
            numero_lot,
            lot_interne,
            dlc,
            dluo,
            date_abattage,
            dlc_type,
            statut,
            attente_motif,
            _val("origine") or row.get("origine") or "France",
            poids_kg,
            prix_unitaire_ht,
            normaliser_unite_prix(_val("unite_prix")),
            montant_ht,
            nb_colis,
            temp_recep,
            temperature_conforme,
            _val("temperature_coeur"),
            couleur_conforme,
            _val("couleur_observation"),
            consistance_conforme,
            _val("consistance_observation"),
            exsudat_conforme,
            _val("exsudat_observation"),
            odeur_conforme,
            _val("odeur_observation"),
            ph_valeur,
            ph_conforme,
            conforme,
            _val("substitution_article"),
            ligne_id,
        ),
    )
    if data.get("montant_bl_ht") is not None:
        await db.execute("UPDATE reception_lignes SET montant_bl_ht = ? WHERE id = ?",
                         (data["montant_bl_ht"], ligne_id))
    await db.commit()

    cur4 = await db.execute(
        "SELECT * FROM reception_lignes WHERE id = ?", (ligne_id,)
    )
    updated = await cur4.fetchone()
    if not updated:
        return None
    return (await _ajouter_temperature_cible(db, [dict(updated)]))[0]


async def get_lignes_en_attente(db: aiosqlite.Connection) -> list[dict]:
    """Liste les lignes de réception en attente de complétion (lot/DLC manquant).

    Ces produits ne sont PAS encore en stock. Renvoie de quoi les afficher et les
    compléter : produit, fournisseur, réception (date/heure/n°), motif manquant.
    """
    cur = await db.execute(
        """
        SELECT
            rl.id              AS ligne_id,
            rl.reception_id    AS reception_id,
            rl.numero_lot      AS numero_lot,
            rl.dlc             AS dlc,
            rl.dluo            AS dluo,
            rl.date_abattage   AS date_abattage,
            rl.dlc_type        AS dlc_type,
            rl.attente_motif   AS attente_motif,
            rl.poids_kg        AS poids_kg,
            rl.origine         AS origine,
            p.id               AS produit_id,
            COALESCE(p.nom, cf.designation, rl.designation_libre) AS produit_nom,
            p.code_unique      AS code_unique,
            COALESCE(cf.code_article, p.code_unique) AS code_article,
            COALESCE(f.nom, rl.fournisseur_nom) AS fournisseur_nom,
            COALESCE(f.id, rl.fournisseur_id)  AS fournisseur_id,
            r.date_reception   AS date_reception,
            r.heure_reception  AS heure_reception,
            r.numero_bon_livraison AS numero_bon_livraison,
            r.statut           AS reception_statut
        FROM reception_lignes rl
        JOIN receptions   r ON r.id = rl.reception_id
        LEFT JOIN produits     p ON p.id = rl.produit_id
        LEFT JOIN catalogue_fournisseur cf ON cf.id = rl.catalogue_fournisseur_id
        LEFT JOIN fournisseurs f ON f.id = rl.fournisseur_id
        WHERE COALESCE(rl.statut, 'complet') = 'en_attente'
        ORDER BY r.date_reception DESC, r.heure_reception DESC, rl.id DESC
        """
    )
    return [dict(r) for r in await cur.fetchall()]


async def count_lignes_en_attente(db: aiosqlite.Connection) -> int:
    """Nombre de lignes de réception en attente de complétion (pour le Hub)."""
    cur = await db.execute(
        "SELECT COUNT(*) FROM reception_lignes "
        "WHERE COALESCE(statut, 'complet') = 'en_attente'"
    )
    row = await cur.fetchone()
    return row[0] if row else 0


async def completer_ligne_attente(
    db: aiosqlite.Connection,
    ligne_id: int,
    numero_lot: Optional[str] = None,
    dlc: Optional[str] = None,
    dluo: Optional[str] = None,
    date_abattage: Optional[str] = None,
    lot_interne: int = 0,
) -> Optional[dict]:
    """Complète les infos de traçabilité d'une ligne en attente et recalcule le statut.

    Ne touche qu'aux champs lot/DLC/DLUO/date_abattage (préserve conformité et
    observations). Si lot + date sont désormais présents, statut repasse à 'complet'
    et le produit entre en stock. Renvoie la ligne mise à jour, ou None si introuvable.
    lot_interne=1 marque le numéro de lot comme auto-généré (sans date requise hors no_dlc).
    """
    cur = await db.execute(
        "SELECT numero_lot, lot_interne, dlc, dluo, date_abattage, dlc_type "
        "FROM reception_lignes WHERE id = ?", (ligne_id,)
    )
    row = await cur.fetchone()
    if not row:
        return None

    def _pick(new, old):
        if new is None or (isinstance(new, str) and not new.strip()):
            return old
        return new

    numero_lot    = _pick(numero_lot, row["numero_lot"])
    dlc           = _pick(dlc, row["dlc"])
    dluo          = _pick(dluo, row["dluo"])
    date_abattage = _pick(date_abattage, row["date_abattage"])
    dlc_type      = row["dlc_type"]
    lot_interne   = 1 if lot_interne else (row["lot_interne"] or 0)

    statut, attente_motif = _calc_statut_attente({
        "numero_lot":    numero_lot,
        "lot_interne":   lot_interne,
        "dlc":           dlc,
        "dluo":          dluo,
        "date_abattage": date_abattage,
        "dlc_type":      dlc_type,
    })

    await db.execute(
        """
        UPDATE reception_lignes SET
            numero_lot = ?, lot_interne = ?, dlc = ?, dluo = ?, date_abattage = ?,
            statut = ?, attente_motif = ?
        WHERE id = ?
        """,
        (numero_lot, lot_interne, dlc, dluo, date_abattage, statut, attente_motif, ligne_id),
    )
    await db.commit()

    cur2 = await db.execute("SELECT * FROM reception_lignes WHERE id = ?", (ligne_id,))
    updated = await cur2.fetchone()
    return dict(updated) if updated else None


async def completer_ligne_attente_multi(
    db: aiosqlite.Connection,
    ligne_id: int,
    sections: list[dict],
) -> Optional[dict]:
    """Complète une ligne en attente avec PLUSIEURS lots (1 lot par section).

    Un même produit reçu peut être livré en plusieurs lots, chacun avec son propre
    N° de lot, sa DLC/date d'abattage et son poids pesé. La ligne d'origine ne peut
    représenter qu'un seul lot : on met donc à jour la ligne existante avec la 1re
    section, puis on CLONE une nouvelle ligne de réception par section suivante (en
    recopiant tout le contrôle HACCP : produit, fournisseur, critères, température…).

    `sections` : liste de dicts {numero_lot, dlc, dluo, date_abattage, poids_kg,
    lot_interne}. Chaque champ vide → ignoré (la 1re section conserve l'existant).

    Renvoie un récap {ligne_id, total, complets, en_attente, lignes_ids} ou None si
    la ligne d'origine est introuvable.
    """
    if not sections:
        return None

    cur = await db.execute("SELECT * FROM reception_lignes WHERE id = ?", (ligne_id,))
    base = await cur.fetchone()
    if not base:
        return None
    base = dict(base)

    def _pick(new, old):
        if new is None or (isinstance(new, str) and not new.strip()):
            return old
        return new

    lignes_ids: list[int] = []
    complets = 0

    for idx, sect in enumerate(sections):
        numero_lot    = _pick(sect.get("numero_lot"),    base["numero_lot"] if idx == 0 else None)
        dlc           = _pick(sect.get("dlc"),           base["dlc"] if idx == 0 else None)
        dluo          = _pick(sect.get("dluo"),          base["dluo"] if idx == 0 else None)
        date_abattage = _pick(sect.get("date_abattage"), base["date_abattage"] if idx == 0 else None)
        poids_kg      = _pick(sect.get("poids_kg"),      base["poids_kg"])
        lot_interne   = 1 if sect.get("lot_interne") else (base["lot_interne"] if idx == 0 else 0) or 0

        statut, attente_motif = _calc_statut_attente({
            "numero_lot":    numero_lot,
            "lot_interne":   lot_interne,
            "dlc":           dlc,
            "dluo":          dluo,
            "date_abattage": date_abattage,
            "dlc_type":      base["dlc_type"],
        })
        if statut == "complet":
            complets += 1

        if idx == 0:
            # 1re section : on met à jour la ligne d'origine (préserve conformité/obs).
            await db.execute(
                """
                UPDATE reception_lignes SET
                    numero_lot = ?, lot_interne = ?, dlc = ?, dluo = ?, date_abattage = ?,
                    poids_kg = ?, statut = ?, attente_motif = ?
                WHERE id = ?
                """,
                (numero_lot, lot_interne, dlc, dluo, date_abattage, poids_kg,
                 statut, attente_motif, ligne_id),
            )
            lignes_ids.append(ligne_id)
        else:
            # Sections suivantes : clone d'une nouvelle ligne (mêmes contrôles HACCP).
            cursor = await db.execute(
                """
                INSERT INTO reception_lignes
                    (reception_id, produit_id, catalogue_fournisseur_id, fournisseur_id,
                     fournisseur_nom, numero_lot, lot_interne, dlc, dluo, date_abattage,
                     dlc_type, statut, attente_motif, designation_libre, origine, poids_kg,
                     temperature_reception, temperature_conforme, temperature_coeur,
                     couleur_conforme, couleur_observation,
                     consistance_conforme, consistance_observation,
                     exsudat_conforme, exsudat_observation,
                     odeur_conforme, odeur_observation,
                     ph_valeur, ph_conforme, conforme, substitution_article)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    base["reception_id"], base["produit_id"], base["catalogue_fournisseur_id"],
                    base["fournisseur_id"], base["fournisseur_nom"],
                    numero_lot, lot_interne, dlc, dluo, date_abattage,
                    base["dlc_type"], statut, attente_motif, base["designation_libre"],
                    base["origine"], poids_kg,
                    base["temperature_reception"], base["temperature_conforme"], base["temperature_coeur"],
                    base["couleur_conforme"], base["couleur_observation"],
                    base["consistance_conforme"], base["consistance_observation"],
                    base["exsudat_conforme"], base["exsudat_observation"],
                    base["odeur_conforme"], base["odeur_observation"],
                    base["ph_valeur"], base["ph_conforme"], base["conforme"],
                    base.get("substitution_article"),
                ),
            )
            lignes_ids.append(cursor.lastrowid)

    await db.commit()

    return {
        "ligne_id":   ligne_id,
        "total":      len(sections),
        "complets":   complets,
        "en_attente": len(sections) - complets,
        "lignes_ids": lignes_ids,
    }


async def generer_lots_internes_reception(
    db: aiosqlite.Connection, reception_id: int
) -> Optional[dict]:
    """Génère un lot interne {BL}-{code_article}-{JJMMAA} pour toutes les lignes
    d'une réception qui n'ont pas encore de N° de lot.

    Pratique quand un fournisseur ne fournit aucun N° de lot sur son BL : un seul
    geste applique la règle de lot interne à toute la commande. Les lignes ayant
    déjà un N° de lot (fournisseur ou interne) ne sont pas touchées.

    Le statut de chaque ligne est recalculé via _calc_statut_attente : une ligne
    qui attendait seulement le lot repasse 'complet' (entre en stock) ; une ligne
    à qui il manque aussi la DLC / date d'abattage (selon son dlc_type) reste
    'en_attente' jusqu'à saisie de la date.

    Renvoie {bl, total, generes, deja_lot, restant_attente}, None si réception
    introuvable. Lève ValueError si le n° de BL n'est pas encore saisi (préfixe
    obligatoire du lot interne).
    """
    cur = await db.execute(
        "SELECT numero_bon_livraison AS bl, date_reception FROM receptions WHERE id = ?",
        (reception_id,),
    )
    rec = await cur.fetchone()
    if not rec:
        return None
    bl = (rec["bl"] or "").strip()
    if not bl:
        raise ValueError(
            "Saisir le n° de bon de livraison de la réception avant de générer "
            "les lots internes."
        )
    date_reception = rec["date_reception"]

    # Lignes de la réception + code article (catalogue ou produit interne).
    cur2 = await db.execute(
        """
        SELECT rl.id, rl.numero_lot, rl.lot_interne, rl.dlc, rl.dluo,
               rl.date_abattage, rl.dlc_type,
               COALESCE(cf.code_article, p.code_unique) AS code_article
        FROM reception_lignes rl
        LEFT JOIN catalogue_fournisseur cf ON cf.id = rl.catalogue_fournisseur_id
        LEFT JOIN produits p ON p.id = rl.produit_id
        WHERE rl.reception_id = ?
        """,
        (reception_id,),
    )
    lignes = await cur2.fetchall()

    total = len(lignes)
    generes = 0
    deja_lot = 0
    restant_attente = 0
    lots_attribues: set = set()   # lots générés dans cette boucle (pas encore lus en base)

    for l in lignes:
        a_lot = bool((l["numero_lot"] or "").strip()) or bool(l["lot_interne"])
        if a_lot:
            deja_lot += 1
            continue

        code = (l["code_article"] or "").strip()
        if not code:
            # Pas de code article exploitable : impossible de construire le lot.
            restant_attente += 1
            continue

        lot = await _lot_interne_disponible(
            db, reception_id, format_lot_interne_bl(bl, code, date_reception),
            exclure_ligne_id=l["id"], reserves=lots_attribues,
        )
        lots_attribues.add(lot)
        statut, attente_motif = _calc_statut_attente({
            "numero_lot":    lot,
            "lot_interne":   1,
            "dlc":           l["dlc"],
            "dluo":          l["dluo"],
            "date_abattage": l["date_abattage"],
            "dlc_type":      l["dlc_type"],
        })
        await db.execute(
            """
            UPDATE reception_lignes
               SET numero_lot = ?, lot_interne = 1,
                   statut = ?, attente_motif = ?
             WHERE id = ?
            """,
            (lot, statut, attente_motif, l["id"]),
        )
        generes += 1
        if statut == "en_attente":
            restant_attente += 1

    if generes:
        await db.commit()

    return {
        "bl":              bl,
        "total":           total,
        "generes":         generes,
        "deja_lot":        deja_lot,
        "restant_attente": restant_attente,
    }


async def changer_produit_ligne_attente(
    db: aiosqlite.Connection,
    ligne_id: int,
    catalogue_fournisseur_id: int,
) -> Optional[dict]:
    """Remplace l'article catalogue d'une ligne en_attente.

    Met à jour catalogue_fournisseur_id et dlc_type depuis le catalogue,
    recalcule attente_motif (lot/DLC) en tenant compte des valeurs déjà saisies.
    Renvoie la ligne mise à jour, ou None si introuvable.
    """
    cur = await db.execute(
        "SELECT id, numero_lot, lot_interne, dlc, dluo, date_abattage FROM reception_lignes WHERE id = ?",
        (ligne_id,),
    )
    row = await cur.fetchone()
    if not row:
        return None

    cur2 = await db.execute(
        "SELECT id, designation, dlc_type FROM catalogue_fournisseur WHERE id = ?",
        (catalogue_fournisseur_id,),
    )
    cat = await cur2.fetchone()
    if not cat:
        return None

    dlc_type = cat["dlc_type"] or "dlc"
    _, attente_motif = _calc_statut_attente({
        "numero_lot":    row["numero_lot"],
        "lot_interne":   row["lot_interne"],
        "dlc":           row["dlc"],
        "dluo":          row["dluo"],
        "date_abattage": row["date_abattage"],
        "dlc_type":      dlc_type,
    })

    await db.execute(
        """
        UPDATE reception_lignes SET
            catalogue_fournisseur_id = ?,
            dlc_type = ?,
            attente_motif = ?
        WHERE id = ?
        """,
        (catalogue_fournisseur_id, dlc_type, attente_motif, ligne_id),
    )
    await db.commit()

    cur3 = await db.execute(
        """
        SELECT rl.*, COALESCE(cf.designation, rl.designation_libre) AS produit_nom,
               cf.code_article
        FROM reception_lignes rl
        LEFT JOIN catalogue_fournisseur cf ON cf.id = rl.catalogue_fournisseur_id
        WHERE rl.id = ?
        """,
        (ligne_id,),
    )
    updated = await cur3.fetchone()
    return dict(updated) if updated else None


async def marquer_non_recu(
    db: aiosqlite.Connection,
    ligne_id: int,
) -> Optional[dict]:
    """Marque une ligne en_attente comme non reçue (statut 'non_recu').

    Le produit quitte la file d'attente sans entrer en stock.
    Renvoie la ligne mise à jour, ou None si introuvable.
    """
    cur = await db.execute(
        "SELECT id, statut FROM reception_lignes WHERE id = ?", (ligne_id,)
    )
    row = await cur.fetchone()
    if not row:
        return None
    await db.execute(
        "UPDATE reception_lignes SET statut = 'non_recu' WHERE id = ?",
        (ligne_id,),
    )
    await db.commit()
    cur2 = await db.execute("SELECT * FROM reception_lignes WHERE id = ?", (ligne_id,))
    updated = await cur2.fetchone()
    return dict(updated) if updated else None


async def update_reception_temperature_camion(
    db: aiosqlite.Connection,
    reception_id: int,
    new_temp: Optional[float],
) -> Optional[list[dict]]:
    """Met à jour la temp camion ET propage aux lignes (recalcule conformité).

    Renvoie la liste des lignes mises à jour, ou None si la réception n'existe pas.
    """
    cur = await db.execute("SELECT id FROM receptions WHERE id = ?", (reception_id,))
    if not await cur.fetchone():
        return None

    await db.execute(
        "UPDATE receptions SET temperature_camion = ? WHERE id = ?",
        (new_temp, reception_id),
    )

    cur2 = await db.execute(
        """
        SELECT rl.id, rl.produit_id, rl.catalogue_fournisseur_id, rl.ph_conforme,
               rl.couleur_conforme, rl.consistance_conforme,
               rl.exsudat_conforme, rl.odeur_conforme
        FROM reception_lignes rl
        WHERE rl.reception_id = ?
        """,
        (reception_id,),
    )
    rows = await cur2.fetchall()

    for r in rows:
        cible = await temperature_cible_ligne(db, r["produit_id"], r["catalogue_fournisseur_id"])
        temp_conforme = _calc_temperature_conforme(new_temp, cible)
        conforme = 1
        for flag in (temp_conforme, r["ph_conforme"],
                     r["couleur_conforme"], r["consistance_conforme"],
                     r["exsudat_conforme"], r["odeur_conforme"]):
            if flag is not None and flag == 0:
                conforme = 0
                break
        await db.execute(
            """
            UPDATE reception_lignes
               SET temperature_reception = ?,
                   temperature_conforme  = ?,
                   conforme              = ?
             WHERE id = ?
            """,
            (new_temp, temp_conforme, conforme, r["id"]),
        )

    await db.commit()

    cur3 = await db.execute(
        "SELECT * FROM reception_lignes WHERE reception_id = ? ORDER BY id",
        (reception_id,),
    )
    updated = await cur3.fetchall()
    return await _ajouter_temperature_cible(db, [dict(row) for row in updated])


async def get_receptions(
    db: aiosqlite.Connection,
    date_debut: Optional[str] = None,
    date_fin: Optional[str] = None,
    fournisseur_id: Optional[int] = None,
    fournisseur_nom: Optional[str] = None,
    q: Optional[str] = None,
    statut: Optional[str] = None,
    limit: int = 50,
    offset: int = 0,
) -> list[dict]:
    # Statut passé en paramètre SQL (jamais concaténé dans la requête).
    conditions = ["r.statut = ?"]
    params: list = [statut or "cloturee"]

    if date_debut:
        conditions.append("r.date_reception >= ?")
        params.append(date_debut)
    if date_fin:
        conditions.append("r.date_reception <= ?")
        params.append(date_fin)
    if fournisseur_id is not None:
        conditions.append("r.fournisseur_principal_id = ?")
        params.append(fournisseur_id)
    if fournisseur_nom and fournisseur_nom.strip():
        # Match les réceptions liées à ce fournisseur via id ou champs texte libre,
        # côté en-tête (receptions) ou côté lignes (reception_lignes).
        nom = fournisseur_nom.strip()
        conditions.append(
            "("
            "  COALESCE("
            "    (SELECT f1.nom FROM fournisseurs f1 WHERE f1.id = r.fournisseur_principal_id),"
            "    r.fournisseur_nom"
            "  ) LIKE ? COLLATE NOCASE"
            "  OR EXISTS ("
            "    SELECT 1 FROM reception_lignes rl3"
            "    LEFT JOIN fournisseurs f3 ON f3.id = rl3.fournisseur_id"
            "    WHERE rl3.reception_id = r.id"
            "      AND COALESCE(f3.nom, rl3.fournisseur_nom) LIKE ? COLLATE NOCASE"
            "  )"
            ")"
        )
        params.extend([nom, nom])
    if q:
        # Filtre les réceptions dont au moins une ligne contient un produit
        # ou un N° de lot correspondant (recherche insensible à la casse, sous-chaîne).
        like = f"%{q.strip()}%"
        conditions.append(
            "EXISTS ("
            "  SELECT 1 FROM reception_lignes rl2 "
            "  LEFT JOIN produits pr2 ON pr2.id = rl2.produit_id "
            "  LEFT JOIN catalogue_fournisseur cf2 ON cf2.id = rl2.catalogue_fournisseur_id "
            "  WHERE rl2.reception_id = r.id "
            "    AND (pr2.nom LIKE ? COLLATE NOCASE "
            "         OR cf2.designation LIKE ? COLLATE NOCASE "
            "         OR rl2.designation_libre LIKE ? COLLATE NOCASE "
            "         OR rl2.numero_lot LIKE ? COLLATE NOCASE)"
            ")"
        )
        params.extend([like, like, like, like])

    where = ("WHERE " + " AND ".join(conditions)) if conditions else ""

    cursor = await db.execute(
        f"""
        SELECT
            r.*,
            TRIM(p.prenom || ' ' || COALESCE(p.nom, '')) AS personnel_prenom,
            COALESCE(f.nom, r.fournisseur_nom) AS fournisseur_nom_resolu,
            COUNT(rl.id)        AS nb_lignes,
            SUM(CASE WHEN rl.conforme = 0 THEN 1 ELSE 0 END) AS nb_nc,
            (
                SELECT GROUP_CONCAT(COALESCE(fs.nom, rb.fournisseur_nom), '||')
                FROM reception_bls_supplementaires rb
                LEFT JOIN fournisseurs fs ON fs.id = rb.fournisseur_id
                WHERE rb.reception_id = r.id
            ) AS bls_supp_noms_concat,
            (
                SELECT COUNT(*) FROM reception_bls_supplementaires rb2
                WHERE rb2.reception_id = r.id
            ) AS nb_bls_supp,
            (
                -- Fournisseurs distincts portés par les lignes (catalogue achats /
                -- multi-fournisseur) : sert de repli quand l'en-tête est vide.
                SELECT GROUP_CONCAT(nom, '||') FROM (
                    SELECT DISTINCT COALESCE(flx.nom, rlx.fournisseur_nom) AS nom
                    FROM reception_lignes rlx
                    LEFT JOIN fournisseurs flx ON flx.id = rlx.fournisseur_id
                    WHERE rlx.reception_id = r.id
                      AND COALESCE(flx.nom, rlx.fournisseur_nom) IS NOT NULL
                      AND TRIM(COALESCE(flx.nom, rlx.fournisseur_nom)) <> ''
                )
            ) AS fournisseurs_lignes_concat
        FROM receptions r
        LEFT JOIN personnel         p  ON p.id  = r.personnel_id
        LEFT JOIN fournisseurs      f  ON f.id  = r.fournisseur_principal_id
        LEFT JOIN reception_lignes  rl ON rl.reception_id = r.id
        {where}
        GROUP BY r.id
        ORDER BY r.created_at DESC
        LIMIT ? OFFSET ?
        """,
        params + [limit, offset],
    )
    rows = await cursor.fetchall()
    out = []
    for r in rows:
        d = dict(r)
        # Cf. get_reception : l'alias serait masqué par r.fournisseur_nom.
        d["fournisseur_nom"] = d.pop("fournisseur_nom_resolu")
        concat = d.pop("bls_supp_noms_concat", None)
        d["bls_supplementaires_noms"] = (
            [n for n in concat.split("||") if n] if concat else []
        )
        concat_lig = d.pop("fournisseurs_lignes_concat", None)
        d["fournisseurs_lignes"] = (
            [n for n in concat_lig.split("||") if n] if concat_lig else []
        )
        out.append(d)
    return out


async def get_receptions_non_terminees(db: aiosqlite.Connection) -> list[dict]:
    """TOUTES les réceptions non clôturées (plus récente d'abord), pour le bandeau
    « reprise » : une fiche plus ancienne ne doit pas rester cachée derrière la
    dernière (ses produits seraient hors stock et sa commande bloquée)."""
    cursor = await db.execute(
        """
        SELECT r.id, r.date_reception, r.heure_reception, r.created_at,
               r.personnel_id, r.numero_bon_livraison,
               TRIM(p.prenom || ' ' || COALESCE(p.nom, '')) AS personnel_prenom,
               COALESCE(f.nom, r.fournisseur_nom) AS fournisseur_nom,
               (SELECT COUNT(*) FROM reception_lignes rl WHERE rl.reception_id = r.id) AS nb_lignes,
               r.brouillon_saisie
        FROM receptions r
        LEFT JOIN personnel    p ON p.id = r.personnel_id
        LEFT JOIN fournisseurs f ON f.id = r.fournisseur_principal_id
        WHERE r.statut <> 'cloturee'
        ORDER BY r.created_at DESC, r.id DESC
        """
    )
    out = []
    for row in await cursor.fetchall():
        d = dict(row)
        # Nombre de produits du brouillon (cartes pas encore enregistrées) : le
        # bandeau « reprise » propose de reprendre même si aucune ligne n'est en base.
        nb_brouillon = 0
        brut = d.pop("brouillon_saisie", None)
        if brut:
            try:
                nb_brouillon = len((json.loads(brut) or {}).get("cartes") or [])
            except (ValueError, TypeError, AttributeError):
                nb_brouillon = 0
        d["nb_brouillon"] = nb_brouillon
        out.append(d)
    return out


async def get_reception_en_cours(db: aiosqlite.Connection) -> Optional[dict]:
    """Retourne la réception 'en_cours' la plus récente (fiche créée mais non
    clôturée), ou None. Sert au bandeau « reprise » du module réception : une
    fiche quittée sans clôture n'apparaît nulle part (ni stock, ni en attente)
    et piège sa commande liée. On propose donc de la reprendre ou de l'abandonner.
    """
    cursor = await db.execute(
        """
        SELECT r.id, r.date_reception, r.heure_reception, r.created_at,
               r.personnel_id,
               TRIM(p.prenom || ' ' || COALESCE(p.nom, '')) AS personnel_prenom,
               COALESCE(f.nom, r.fournisseur_nom) AS fournisseur_nom,
               (SELECT COUNT(*) FROM reception_lignes rl WHERE rl.reception_id = r.id) AS nb_lignes
        FROM receptions r
        LEFT JOIN personnel    p ON p.id = r.personnel_id
        LEFT JOIN fournisseurs f ON f.id = r.fournisseur_principal_id
        WHERE r.statut <> 'cloturee'
        ORDER BY r.created_at DESC
        LIMIT 1
        """
    )
    row = await cursor.fetchone()
    return dict(row) if row else None


async def get_reception(db: aiosqlite.Connection, reception_id: int) -> Optional[dict]:
    cursor = await db.execute(
        """
        SELECT r.*,
               TRIM(p.prenom || ' ' || COALESCE(p.nom, '')) AS personnel_prenom,
               COALESCE(f.nom, r.fournisseur_nom) AS fournisseur_nom_resolu
        FROM receptions r
        LEFT JOIN personnel    p ON p.id = r.personnel_id
        LEFT JOIN fournisseurs f ON f.id = r.fournisseur_principal_id
        WHERE r.id = ?
        """,
        (reception_id,),
    )
    row = await cursor.fetchone()
    if not row:
        return None
    reception = dict(row)
    # r.* contient déjà une colonne fournisseur_nom (texte libre, souvent NULL) :
    # un alias du même nom serait masqué par elle. On expose le nom résolu.
    reception["fournisseur_nom"] = reception.pop("fournisseur_nom_resolu")

    cur2 = await db.execute(
        """
        SELECT rl.*,
               COALESCE(pr.nom, cf.designation, rl.designation_libre) AS produit_nom,
               pr.espece,
               COALESCE(fv.nom, rl.fournisseur_nom) AS fournisseur_nom
        FROM reception_lignes rl
        LEFT JOIN produits     pr ON pr.id = rl.produit_id
        LEFT JOIN catalogue_fournisseur cf ON cf.id = rl.catalogue_fournisseur_id
        LEFT JOIN fournisseurs fv ON fv.id = rl.fournisseur_id
        WHERE rl.reception_id = ?
        ORDER BY rl.id
        """,
        (reception_id,),
    )
    lignes = await cur2.fetchall()
    reception["lignes"] = await _ajouter_temperature_cible(db, [dict(l) for l in lignes])

    # BLs supplémentaires (cas refus livraison multi-fournisseur)
    cur3 = await db.execute(
        """
        SELECT b.id, b.reception_id, b.fournisseur_id, b.photo_bl_filename, b.ordre,
               COALESCE(f.nom, b.fournisseur_nom) AS fournisseur_nom
        FROM reception_bls_supplementaires b
        LEFT JOIN fournisseurs f ON f.id = b.fournisseur_id
        WHERE b.reception_id = ?
        ORDER BY b.ordre, b.id
        """,
        (reception_id,),
    )
    bls = await cur3.fetchall()
    reception["bls_supplementaires"] = [dict(b) for b in bls]

    # Commandes liées (reprise d'une fiche non terminée, récap)
    cur4 = await db.execute(
        "SELECT commande_id FROM commande_receptions_mapping WHERE reception_id = ? ORDER BY commande_id",
        (reception_id,),
    )
    reception["commande_ids"] = [r[0] for r in await cur4.fetchall()]
    return reception


async def add_reception_bl_supplementaire(
    db: aiosqlite.Connection,
    reception_id: int,
    data: dict,
) -> int:
    """Ajoute un BL supplémentaire à une réception (refus livraison multi-fournisseur)."""
    cur = await db.execute(
        "SELECT COALESCE(MAX(ordre), 0) + 1 AS o FROM reception_bls_supplementaires WHERE reception_id = ?",
        (reception_id,),
    )
    row = await cur.fetchone()
    ordre = row["o"] if row else 1
    cursor = await db.execute(
        """
        INSERT INTO reception_bls_supplementaires
            (reception_id, fournisseur_id, fournisseur_nom, photo_bl_filename, ordre)
        VALUES (?, ?, ?, ?, ?)
        """,
        (
            reception_id,
            data.get("fournisseur_id"),
            data.get("fournisseur_nom"),
            data.get("photo_bl_filename"),
            ordre,
        ),
    )
    await db.commit()
    return cursor.lastrowid


# ---------------------------------------------------------------------------
# Non-conformités fournisseur
# ---------------------------------------------------------------------------

async def create_non_conformite(db: aiosqlite.Connection, data: dict) -> int:
    cursor = await db.execute(
        """
        INSERT INTO non_conformites_fournisseur
            (boutique_id, reception_id, reception_ligne_id, operateur, date_livraison,
             fournisseur_nom, produits, date_fabrication, dlc, nombre_barquettes,
             nature_nc, commentaires, refuse_livraison, nc_apres_livraison, info_ddpp)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            data["boutique_id"],
            data.get("reception_id"),
            data.get("reception_ligne_id"),
            data["operateur"],
            data.get("date_livraison"),
            data.get("fournisseur_nom"),
            data.get("produits"),
            data.get("date_fabrication"),
            data.get("dlc"),
            data.get("nombre_barquettes"),
            json.dumps(data.get("nature_nc", []), ensure_ascii=False) if isinstance(data.get("nature_nc"), list) else data.get("nature_nc"),
            data.get("commentaires"),
            data.get("refuse_livraison", False),
            data.get("nc_apres_livraison", False),
            data.get("info_ddpp", False),
        ),
    )
    await db.commit()
    return cursor.lastrowid


async def get_non_conformites(
    db: aiosqlite.Connection, boutique_id: int, limit: int = 50
) -> list[dict]:
    cursor = await db.execute(
        """
        SELECT * FROM non_conformites_fournisseur
        WHERE boutique_id = ?
        ORDER BY created_at DESC
        LIMIT ?
        """,
        (boutique_id, limit),
    )
    rows = await cursor.fetchall()
    result = []
    for r in rows:
        d = dict(r)
        if d.get("nature_nc"):
            try:
                d["nature_nc"] = json.loads(d["nature_nc"])
            except (json.JSONDecodeError, TypeError):
                pass
        result.append(d)
    return result


# ===========================================================================
# PHASE 2 — Module Tâches HACCP
# ===========================================================================

# ---------------------------------------------------------------------------
# Personnel
# ---------------------------------------------------------------------------

async def get_personnel(db: aiosqlite.Connection, boutique_id: int) -> list[dict]:
    cursor = await db.execute(
        "SELECT * FROM personnel WHERE boutique_id = ? AND actif = 1 ORDER BY prenom",
        (boutique_id,),
    )
    rows = await cursor.fetchall()
    return [dict(r) for r in rows]


async def create_personnel(db: aiosqlite.Connection, data: dict) -> int:
    cursor = await db.execute(
        "INSERT INTO personnel (boutique_id, prenom, nom) VALUES (?, ?, ?)",
        (data["boutique_id"], data["prenom"], data.get("nom")),
    )
    await db.commit()
    return cursor.lastrowid


async def update_personnel(db: aiosqlite.Connection, personnel_id: int, data: dict) -> bool:
    fields = {k: v for k, v in data.items() if k in ("prenom", "nom", "actif")}
    if not fields:
        return False

    # Si le prénom change, propager dans les tables qui stockent l'opérateur en TEXT
    ancien_prenom = None
    nouveau_prenom = fields.get("prenom")
    if nouveau_prenom:
        cursor = await db.execute(
            "SELECT prenom, boutique_id FROM personnel WHERE id = ?", (personnel_id,)
        )
        row = await cursor.fetchone()
        if row and row["prenom"] != nouveau_prenom:
            ancien_prenom = row["prenom"]
            boutique_id = row["boutique_id"]

    set_clause = ", ".join(f"{k} = ?" for k in fields)
    values = list(fields.values()) + [personnel_id]
    await db.execute(f"UPDATE personnel SET {set_clause} WHERE id = ?", values)

    # Propager le changement de prénom dans les tables qui stockent encore l'opérateur
    # en TEXT brut (sans FK personnel_id). Les modules nettoyage/étalonnage/tâches/nuisibles
    # lisent désormais le nom via la FK personnel_id, donc n'ont plus besoin de propagation.
    if ancien_prenom is not None:
        for table in ("etiquettes_generees", "non_conformites_fournisseur"):
            await db.execute(
                f"UPDATE {table} SET operateur = ? WHERE operateur = ? AND boutique_id = ?",
                (nouveau_prenom, ancien_prenom, boutique_id),
            )

    await db.commit()
    return True


# ---------------------------------------------------------------------------
# Types de tâches
# ---------------------------------------------------------------------------

async def get_tache_types(db: aiosqlite.Connection, boutique_id: int) -> list[dict]:
    cursor = await db.execute(
        "SELECT * FROM tache_types WHERE boutique_id = ? AND actif = 1 ORDER BY frequence, libelle",
        (boutique_id,),
    )
    rows = await cursor.fetchall()
    return [dict(r) for r in rows]


async def get_tache_type(db: aiosqlite.Connection, tache_type_id: int) -> Optional[dict]:
    cursor = await db.execute(
        "SELECT * FROM tache_types WHERE id = ?", (tache_type_id,)
    )
    row = await cursor.fetchone()
    return dict(row) if row else None


async def create_tache_type(db: aiosqlite.Connection, data: dict) -> int:
    cursor = await db.execute(
        """
        INSERT INTO tache_types
            (boutique_id, code, libelle, frequence, heure_cible, photo_requise)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (
            data["boutique_id"],
            data["code"],
            data["libelle"],
            data["frequence"],
            data.get("heure_cible"),
            data.get("photo_requise", False),
        ),
    )
    await db.commit()
    return cursor.lastrowid


async def update_tache_type(db: aiosqlite.Connection, tache_type_id: int, data: dict) -> bool:
    fields = {
        k: v for k, v in data.items()
        if k in ("libelle", "frequence", "heure_cible", "photo_requise", "actif")
    }
    if not fields:
        return False
    set_clause = ", ".join(f"{k} = ?" for k in fields)
    values = list(fields.values()) + [tache_type_id]
    await db.execute(f"UPDATE tache_types SET {set_clause} WHERE id = ?", values)
    await db.commit()
    return True


# ---------------------------------------------------------------------------
# Validations de tâches
# ---------------------------------------------------------------------------

async def create_validation(db: aiosqlite.Connection, data: dict) -> int:
    donnees = data.get("donnees_specifiques")
    if isinstance(donnees, dict):
        donnees = json.dumps(donnees, ensure_ascii=False)

    # Résout le prénom courant pour la colonne operateur (compat historique)
    personnel_id = data["personnel_id"]
    cur_p = await db.execute("SELECT prenom FROM personnel WHERE id = ?", (personnel_id,))
    prow = await cur_p.fetchone()
    if not prow:
        raise ValueError("Personnel introuvable")
    operateur = prow["prenom"]

    cursor = await db.execute(
        """
        INSERT INTO tache_validations
            (boutique_id, tache_type_id, operateur, personnel_id, date_tache,
             conforme, photo_path, commentaire, donnees_specifiques)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            data["boutique_id"],
            data["tache_type_id"],
            operateur,
            personnel_id,
            data["date_tache"],
            data.get("conforme"),
            data.get("photo_path"),
            data.get("commentaire"),
            donnees,
        ),
    )
    await db.commit()
    return cursor.lastrowid


async def get_validations(
    db: aiosqlite.Connection,
    boutique_id: int,
    depuis: Optional[datetime] = None,
    jusqu_a: Optional[datetime] = None,
    tache_type_id: Optional[int] = None,
) -> list[dict]:
    depuis = depuis or (datetime.now(timezone.utc) - timedelta(days=30))
    jusqu_a = jusqu_a or datetime.now(timezone.utc)
    params: list = [boutique_id, depuis.date().isoformat(), jusqu_a.date().isoformat()]
    filtre_type = ""
    if tache_type_id:
        filtre_type = " AND tache_type_id = ?"
        params.append(tache_type_id)
    cursor = await db.execute(
        f"""
        SELECT v.*, t.code, t.libelle,
               COALESCE(TRIM(p.prenom || ' ' || COALESCE(p.nom, '')), v.operateur) AS operateur_nom
        FROM tache_validations v
        JOIN tache_types t ON t.id = v.tache_type_id
        LEFT JOIN personnel p ON p.id = v.personnel_id
        WHERE v.boutique_id = ? AND v.date_tache >= ? AND v.date_tache <= ?
        {filtre_type}
        ORDER BY v.heure_validation DESC
        """,
        params,
    )
    rows = await cursor.fetchall()
    result = []
    for r in rows:
        d = dict(r)
        # Affichage : nom courant (prénom + nom) via la FK, fallback ancien operateur TEXT
        if d.get("operateur_nom"):
            d["operateur"] = d["operateur_nom"]
        d.pop("operateur_nom", None)
        if d.get("donnees_specifiques"):
            try:
                d["donnees_specifiques"] = json.loads(d["donnees_specifiques"])
            except (json.JSONDecodeError, TypeError):
                pass
        result.append(d)
    return result


async def get_taches_today(
    db: aiosqlite.Connection, boutique_id: int
) -> dict:
    """
    Retourne les tâches du jour (quotidiennes + hebdomadaires si bonne semaine
    + éventuelles) avec leur statut : fait / a_faire / en_retard.
    """
    from datetime import date, time as time_type
    from datetime import datetime as dt

    aujourd_hui = date.today()
    now = dt.now()
    jour_semaine = aujourd_hui.weekday()  # 0=lundi ... 6=dimanche

    # Types actifs
    cursor = await db.execute(
        "SELECT * FROM tache_types WHERE boutique_id = ? AND actif = 1",
        (boutique_id,),
    )
    types = [dict(r) for r in await cursor.fetchall()]

    # Validations déjà faites aujourd'hui
    cursor2 = await db.execute(
        """
        SELECT tache_type_id, COUNT(*) AS nb
        FROM tache_validations
        WHERE boutique_id = ? AND date_tache = ?
        GROUP BY tache_type_id
        """,
        (boutique_id, aujourd_hui.isoformat()),
    )
    faits_raw = await cursor2.fetchall()
    faits = {r["tache_type_id"]: r["nb"] for r in faits_raw}

    a_faire, fait, en_retard = [], [], []

    for t in types:
        freq = t["frequence"]
        # Filtre fréquence
        if freq == "quotidien":
            pass  # toujours inclus
        elif freq == "hebdomadaire":
            if jour_semaine != 0:  # lundi uniquement par défaut
                continue
        elif freq in ("evenementiel", "exceptionnel", "ponctuel"):
            continue  # pas dans la vue automatique du jour

        deja_fait = faits.get(t["id"], 0) > 0
        en_retard_flag = False

        if not deja_fait and t.get("heure_cible"):
            try:
                h, m = t["heure_cible"].split(":")
                heure_cible_dt = now.replace(hour=int(h), minute=int(m), second=0, microsecond=0)
                if now > heure_cible_dt:
                    en_retard_flag = True
            except Exception:
                pass

        tache_info = {
            "id": t["id"],
            "code": t["code"],
            "libelle": t["libelle"],
            "frequence": t["frequence"],
            "heure_cible": t.get("heure_cible"),
            "photo_requise": t.get("photo_requise", False),
        }

        if deja_fait:
            fait.append(tache_info)
        elif en_retard_flag:
            en_retard.append(tache_info)
        else:
            a_faire.append(tache_info)

    return {
        "date": aujourd_hui.isoformat(),
        "en_retard": en_retard,
        "a_faire": a_faire,
        "fait": fait,
    }


async def get_taches_en_retard(
    db: aiosqlite.Connection, boutique_id: int
) -> list[dict]:
    """Tâches quotidiennes/hebdomadaires non validées dont l'heure cible est dépassée."""
    data = await get_taches_today(db, boutique_id)
    return data["en_retard"]


# ===========================================================================
# PHASE 2 — Admin : pièges
# ===========================================================================

async def get_pieges(db: aiosqlite.Connection, boutique_id: int) -> list[dict]:
    cursor = await db.execute(
        "SELECT * FROM pieges WHERE boutique_id = ? AND actif = 1 ORDER BY type, identifiant",
        (boutique_id,),
    )
    rows = await cursor.fetchall()
    return [dict(r) for r in rows]


async def create_piege(db: aiosqlite.Connection, data: dict) -> int:
    cursor = await db.execute(
        "INSERT INTO pieges (boutique_id, type, identifiant, localisation) VALUES (?, ?, ?, ?)",
        (data["boutique_id"], data["type"], data["identifiant"], data.get("localisation")),
    )
    await db.commit()
    return cursor.lastrowid


# ---------------------------------------------------------------------------
# Fiches incident (PCR01)
# ---------------------------------------------------------------------------

async def create_fiche_incident(db: aiosqlite.Connection, data: dict) -> int:
    from datetime import datetime, timezone
    now = datetime.now(timezone.utc)
    cursor = await db.execute(
        """
        INSERT INTO fiches_incident
            (reception_id, reception_ligne_id, date_incident, heure_incident,
             fournisseur_id, fournisseur_nom, produit_id, numero_lot, nature_probleme,
             description, action_immediate, livreur_present, signature_livreur_filename,
             etiquette_reprise_imprimee, action_corrective, commentaire,
             temperature_coeur, statut)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            data["reception_id"],
            data.get("reception_ligne_id"),
            data.get("date_incident", now.strftime("%Y-%m-%d")),
            data.get("heure_incident", now.strftime("%H:%M")),
            data.get("fournisseur_id"),
            data.get("fournisseur_nom"),
            data.get("produit_id"),
            data.get("numero_lot"),
            data["nature_probleme"],
            data.get("description"),
            data["action_immediate"],
            int(data.get("livreur_present", 0)),
            data.get("signature_livreur_filename"),
            int(data.get("etiquette_reprise_imprimee", 0)),
            data.get("action_corrective"),
            data.get("commentaire"),
            data.get("temperature_coeur"),
            data.get("statut", "ouverte"),
        ),
    )
    await db.commit()
    return cursor.lastrowid


async def get_fiches_incident(
    db: aiosqlite.Connection,
    statut: Optional[str] = None,
    fournisseur_id: Optional[int] = None,
    date_debut: Optional[str] = None,
    date_fin: Optional[str] = None,
    limit: int = 50,
) -> list:
    conditions = []
    params: list = []
    if statut:
        conditions.append("fi.statut = ?")
        params.append(statut)
    if fournisseur_id is not None:
        conditions.append("fi.fournisseur_id = ?")
        params.append(fournisseur_id)
    if date_debut:
        conditions.append("fi.date_incident >= ?")
        params.append(date_debut)
    if date_fin:
        conditions.append("fi.date_incident <= ?")
        params.append(date_fin)

    where = ("WHERE " + " AND ".join(conditions)) if conditions else ""
    params.append(limit)

    cursor = await db.execute(
        f"""
        SELECT
            fi.*,
            COALESCE(NULLIF(fi.fournisseur_nom, ''), f.nom) AS fournisseur_nom,
            p.nom  AS produit_nom,
            rl.origine AS origine,
            TRIM(per.prenom || ' ' || COALESCE(per.nom, '')) AS cloturee_par_prenom
        FROM fiches_incident fi
        LEFT JOIN fournisseurs f   ON f.id  = fi.fournisseur_id
        LEFT JOIN produits     p   ON p.id  = fi.produit_id
        LEFT JOIN reception_lignes rl ON rl.id = fi.reception_ligne_id
        LEFT JOIN personnel    per ON per.id = fi.cloturee_par
        {where}
        ORDER BY fi.created_at DESC
        LIMIT ?
        """,
        params,
    )
    rows = await cursor.fetchall()
    return [dict(r) for r in rows]


async def get_fiche_incident(db: aiosqlite.Connection, fiche_id: int) -> Optional[dict]:
    cursor = await db.execute(
        """
        SELECT
            fi.*,
            COALESCE(NULLIF(fi.fournisseur_nom, ''), f.nom) AS fournisseur_nom,
            p.nom  AS produit_nom,
            rl.origine AS origine,
            TRIM(per.prenom || ' ' || COALESCE(per.nom, '')) AS cloturee_par_prenom
        FROM fiches_incident fi
        LEFT JOIN fournisseurs f   ON f.id  = fi.fournisseur_id
        LEFT JOIN produits     p   ON p.id  = fi.produit_id
        LEFT JOIN reception_lignes rl ON rl.id = fi.reception_ligne_id
        LEFT JOIN personnel    per ON per.id = fi.cloturee_par
        WHERE fi.id = ?
        """,
        (fiche_id,),
    )
    row = await cursor.fetchone()
    return dict(row) if row else None


async def update_fiche_incident(db: aiosqlite.Connection, fiche_id: int, data: dict) -> bool:
    from datetime import datetime, timezone
    allowed = {"action_corrective", "suivi", "statut", "cloturee_par",
               "etiquette_reprise_imprimee"}
    updates = {k: v for k, v in data.items() if k in allowed and v is not None}
    if not updates:
        return False

    # Auto-remplir cloturee_le si passage à 'cloturee'
    if updates.get("statut") == "cloturee" and "cloturee_le" not in updates:
        updates["cloturee_le"] = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")

    set_clause = ", ".join(f"{k} = ?" for k in updates)
    params = list(updates.values()) + [fiche_id]
    cursor = await db.execute(
        f"UPDATE fiches_incident SET {set_clause} WHERE id = ?", params
    )
    await db.commit()
    return cursor.rowcount > 0


# ===========================================================================
# PHASE 3 — Module Fabrication (Recettes & Traçabilité)
# ===========================================================================

async def get_recettes(db: aiosqlite.Connection) -> list[dict]:
    """Retourne la liste des recettes avec le nom du produit fini (catalogue de vente)."""
    cur = await db.execute(
        """
        SELECT r.id, r.nom, r.dlc_jours, r.instructions, r.created_at,
               r.catalogue_vente_id,
               cv.nom            AS produit_fini_nom,
               cv.prix_vente_ttc AS prix_vente_ttc
        FROM recettes r
        LEFT JOIN catalogue_vente cv ON cv.id = r.catalogue_vente_id
        ORDER BY r.nom
        """
    )
    rows = await cur.fetchall()
    return [dict(row) for row in rows]


async def get_recette(db: aiosqlite.Connection, recette_id: int) -> Optional[dict]:
    """Retourne une recette avec ses ingrédients (articles du catalogue achats)."""
    cur = await db.execute(
        """
        SELECT r.id, r.nom, r.dlc_jours, r.instructions, r.created_at,
               r.catalogue_vente_id,
               cv.nom                      AS produit_fini_nom,
               cv.prix_vente_ttc           AS prix_vente_ttc,
               cv.temperature_conservation AS temperature_conservation,
               cv.format_etiquette         AS format_etiquette
        FROM recettes r
        LEFT JOIN catalogue_vente cv ON cv.id = r.catalogue_vente_id
        WHERE r.id = ?
        """,
        (recette_id,),
    )
    row = await cur.fetchone()
    if not row:
        return None
    recette = dict(row)

    # Ingrédients = articles du catalogue achats. La designation est stockée sur
    # la ligne (autonome) ; on remonte aussi le fournisseur quand l'article existe.
    cur2 = await db.execute(
        """
        SELECT ri.id, ri.quantite, ri.unite,
               ri.catalogue_fournisseur_id,
               COALESCE(cf.designation, ri.designation) AS designation,
               COALESCE(cf.designation, ri.designation) AS produit_nom,
               f.nom AS fournisseur_nom
        FROM recette_ingredients ri
        LEFT JOIN catalogue_fournisseur cf ON cf.id = ri.catalogue_fournisseur_id
        LEFT JOIN fournisseurs           f ON f.id = cf.fournisseur_id
        WHERE ri.recette_id = ?
        ORDER BY ri.id
        """,
        (recette_id,),
    )
    recette["ingredients"] = [dict(r) for r in await cur2.fetchall()]
    return recette


async def create_recette(
    db: aiosqlite.Connection,
    nom: str,
    catalogue_vente_id: Optional[int],
    dlc_jours: int,
    instructions: Optional[str],
    ingredients: list[dict],
) -> dict:
    """
    Crée une recette complète (recette + recette_ingredients).
    Chaque item de `ingredients` peut contenir :
        catalogue_fournisseur_id?, designation?, quantite?, unite?
    """
    cur = await db.execute(
        "INSERT INTO recettes (nom, catalogue_vente_id, dlc_jours, instructions) VALUES (?,?,?,?)",
        (nom, catalogue_vente_id, dlc_jours, instructions),
    )
    recette_id = cur.lastrowid

    for ing in ingredients:
        await db.execute(
            """INSERT INTO recette_ingredients
                   (recette_id, catalogue_fournisseur_id, designation, quantite, unite)
               VALUES (?,?,?,?,?)""",
            (recette_id, ing.get("catalogue_fournisseur_id"), ing.get("designation"),
             ing.get("quantite"), ing.get("unite")),
        )

    await db.commit()
    result = await get_recette(db, recette_id)
    return result


class RecetteIngredientEnUsage(Exception):
    """Levée quand on tente de retirer un ingrédient référencé par une fabrication."""
    def __init__(self, nom: str):
        super().__init__(nom)
        self.nom = nom


async def update_recette(
    db: aiosqlite.Connection,
    recette_id: int,
    nom: str,
    catalogue_vente_id: Optional[int],
    dlc_jours: int,
    instructions: Optional[str],
    ingredients: list[dict],
) -> Optional[dict]:
    """
    Met à jour une recette existante (champs + ingrédients).

    Diff intelligent sur les ingrédients (préserve la traçabilité) :
      - Item avec `id` connu  → UPDATE quantite/unite/article
      - Item sans `id`        → INSERT
      - Id existant absent du payload → DELETE si non référencé par fabrication_lots,
        sinon RecetteIngredientEnUsage est levée.

    Retourne la recette mise à jour (via get_recette) ou None si la recette n'existe pas.
    """
    cur = await db.execute("SELECT id FROM recettes WHERE id = ?", (recette_id,))
    if not await cur.fetchone():
        return None

    await db.execute(
        "UPDATE recettes SET nom = ?, catalogue_vente_id = ?, dlc_jours = ?, instructions = ? WHERE id = ?",
        (nom, catalogue_vente_id, dlc_jours, instructions, recette_id),
    )

    cur = await db.execute(
        """
        SELECT ri.id, COALESCE(cf.designation, ri.designation) AS produit_nom
        FROM recette_ingredients ri
        LEFT JOIN catalogue_fournisseur cf ON cf.id = ri.catalogue_fournisseur_id
        WHERE ri.recette_id = ?
        """,
        (recette_id,),
    )
    existants = {row["id"]: row["produit_nom"] for row in await cur.fetchall()}

    ids_payload = {int(ing["id"]) for ing in ingredients if ing.get("id") is not None}
    a_supprimer = set(existants.keys()) - ids_payload

    for ri_id in a_supprimer:
        cur = await db.execute(
            "SELECT 1 FROM fabrication_lots WHERE recette_ingredient_id = ? LIMIT 1",
            (ri_id,),
        )
        if await cur.fetchone():
            await db.rollback()
            raise RecetteIngredientEnUsage(existants[ri_id] or "ingrédient")
        await db.execute("DELETE FROM recette_ingredients WHERE id = ?", (ri_id,))

    for ing in ingredients:
        if ing.get("id") is not None and int(ing["id"]) in existants:
            await db.execute(
                """UPDATE recette_ingredients
                   SET quantite = ?, unite = ?,
                       catalogue_fournisseur_id = ?, designation = ?
                   WHERE id = ?""",
                (ing.get("quantite"), ing.get("unite"),
                 ing.get("catalogue_fournisseur_id"), ing.get("designation"),
                 int(ing["id"])),
            )
        else:
            await db.execute(
                """INSERT INTO recette_ingredients
                       (recette_id, catalogue_fournisseur_id, designation, quantite, unite)
                   VALUES (?,?,?,?,?)""",
                (recette_id, ing.get("catalogue_fournisseur_id"), ing.get("designation"),
                 ing.get("quantite"), ing.get("unite")),
            )

    await db.commit()
    return await get_recette(db, recette_id)


async def get_fifo_lots(db: aiosqlite.Connection, recette_id: int) -> list[dict]:
    """
    Moteur FIFO : pour chaque ingrédient de la recette, retourne le lot de
    réception le plus ancien à utiliser en priorité.

    Règle FIFO :
      1. DLC la plus courte en premier (produit qui expire le plus tôt)
      2. À DLC égale, date de réception la plus ancienne
      3. Si aucun lot en stock → lot = None (le front demande la saisie manuelle)
    """
    recette = await get_recette(db, recette_id)
    if not recette:
        return []

    result = []
    for ing in recette["ingredients"]:
        cat_id = ing.get("catalogue_fournisseur_id")
        lot = None
        if cat_id is not None:
            cur = await db.execute(
                """
                SELECT rl.id        AS reception_ligne_id,
                       rl.numero_lot,
                       rl.origine    AS origine,
                       rl.dlc,
                       rl.dluo,
                       rl.poids_kg,
                       r.date_reception
                FROM   reception_lignes rl
                JOIN   receptions r ON r.id = rl.reception_id
                WHERE  rl.catalogue_fournisseur_id = ?
                  AND r.statut = 'cloturee'
                  AND rl.conforme = 1
                  AND r.livraison_refusee = 0
                  AND (COALESCE(rl.dlc, rl.dluo) IS NULL
                       OR COALESCE(rl.dlc, rl.dluo) >= r.date_reception)
                  AND NOT EXISTS (
                      SELECT 1 FROM dlc_devenir d
                      WHERE d.source_type = 'reception_ligne' AND d.source_id = rl.id
                  )
                ORDER BY
                    CASE WHEN COALESCE(rl.dlc, rl.dluo) IS NOT NULL THEN 0 ELSE 1 END,
                    COALESCE(rl.dlc, rl.dluo) ASC,
                    r.date_reception ASC
                LIMIT 1
                """,
                (cat_id,),
            )
            lot_row = await cur.fetchone()
            lot = dict(lot_row) if lot_row else None

        result.append({
            "recette_ingredient_id":   ing["id"],
            "catalogue_fournisseur_id": cat_id,
            "produit_nom":             ing["produit_nom"],
            "quantite_prevue":         ing["quantite"],
            "unite":                   ing["unite"],
            "lot_fifo":                lot,
        })

    return result


def _initiales_recette(nom: str) -> str:
    """Calcule les initiales d'un nom de recette (mots > 2 lettres), en majuscules.

    Exemple : "Merguez forte de boeuf" → "MFB"
    Les mots de 2 lettres ou moins (de, la, le, du…) sont ignorés.
    Retourne "FAB" si aucune lettre n'est trouvée.
    """
    mots = nom.strip().split()
    initiales = "".join(m[0].upper() for m in mots if len(m) > 2)
    return initiales or "FAB"


async def generer_lot_fabrication(db: aiosqlite.Connection, recette_nom: str) -> str:
    """
    Génère un numéro de lot interne fabrication unique.
    Format : {INITIALES}-YYYYMMDD-XXXX  (XXXX = compteur 4 chiffres, remis à 0 chaque jour)
    Les initiales sont dérivées du nom de la recette (mots > 2 lettres).
    """
    from datetime import date as _date
    today = _date.today()
    date_str    = today.strftime("%Y%m%d")
    code_unique = _initiales_recette(recette_nom)

    await db.execute(
        """
        INSERT INTO lot_interne_counters (code_unique, date_jjmmyy, counter)
        VALUES (?, ?, 1)
        ON CONFLICT(code_unique, date_jjmmyy) DO UPDATE SET counter = counter + 1
        """,
        (code_unique, date_str),
    )
    await db.commit()

    cur = await db.execute(
        "SELECT counter FROM lot_interne_counters WHERE code_unique = ? AND date_jjmmyy = ?",
        (code_unique, date_str),
    )
    row = await cur.fetchone()
    counter = row[0] if row else 1
    return f"{code_unique}-{date_str}-{counter:04d}"


async def create_fabrication(
    db: aiosqlite.Connection,
    recette_id: int,
    date: str,
    personnel_id: int,
    lots: list[dict],
    info_complementaire: Optional[str] = None,
    recette_nom: str = "FAB",
    dlc_finale: Optional[str] = None,
    poids_fabrique: Optional[float] = None,
) -> dict:
    """
    Enregistre une fabrication complète.

    `lots` : liste de dicts avec :
        - recette_ingredient_id : int
        - reception_ligne_id    : int  (lot fournisseur utilisé)

    `dlc_finale` : date ISO "YYYY-MM-DD" calculée côté client selon règle HACCP
    (min entre DLC théorique produit et DLC la plus courte des ingrédients).

    Retourne la fabrication créée avec son lot_interne.
    """
    lot_interne = await generer_lot_fabrication(db, recette_nom)

    cur = await db.execute(
        """
        INSERT INTO fabrications
            (recette_id, date, lot_interne, personnel_id, info_complementaire, dlc_finale, poids_fabrique)
        VALUES (?,?,?,?,?,?,?)
        """,
        (recette_id, date, lot_interne, personnel_id, info_complementaire, dlc_finale, poids_fabrique),
    )
    fabrication_id = cur.lastrowid

    for lot in lots:
        await db.execute(
            """
            INSERT INTO fabrication_lots
                (fabrication_id, recette_ingredient_id, reception_ligne_id)
            VALUES (?,?,?)
            """,
            (fabrication_id, lot["recette_ingredient_id"], lot["reception_ligne_id"]),
        )

    await db.commit()

    cur2 = await db.execute(
        "SELECT * FROM fabrications WHERE id = ?", (fabrication_id,)
    )
    row = await cur2.fetchone()
    return dict(row)


async def get_fabrications_historique(
    db: aiosqlite.Connection,
    date_debut: Optional[str] = None,
    date_fin: Optional[str] = None,
    recette_id: Optional[int] = None,
    limit: int = 50,
    offset: int = 0,
) -> list:
    """
    Retourne la liste des fabrications (ordre anti-chronologique) avec,
    pour chaque fabrication, la liste des ingrédients utilisés.
    """
    conditions: list[str] = []
    params: list = []

    if date_debut:
        conditions.append("f.date >= ?")
        params.append(date_debut)
    if date_fin:
        conditions.append("f.date <= ?")
        params.append(date_fin)
    if recette_id is not None:
        conditions.append("f.recette_id = ?")
        params.append(recette_id)

    where = ("WHERE " + " AND ".join(conditions)) if conditions else ""

    cur = await db.execute(
        f"""
        SELECT
            f.id,
            f.lot_interne,
            f.date,
            f.dlc_finale,
            f.poids_fabrique,
            f.info_complementaire,
            r.nom           AS recette_nom,
            r.instructions  AS recette_instructions,
            TRIM(pe.prenom || ' ' || COALESCE(pe.nom, '')) AS personnel_prenom
        FROM fabrications f
        JOIN recettes  r  ON r.id  = f.recette_id
        JOIN personnel pe ON pe.id = f.personnel_id
        {where}
        ORDER BY f.date DESC, f.id DESC
        LIMIT ? OFFSET ?
        """,
        (*params, limit, offset),
    )
    rows = await cur.fetchall()
    fabrications = [dict(r) for r in rows]

    for fab in fabrications:
        cur2 = await db.execute(
            """
            SELECT
                COALESCE(cf.designation, ri.designation) AS produit_nom,
                rl.numero_lot,
                rl.origine      AS origine,
                rl.dlc,
                ri.quantite     AS quantite_base,
                ri.unite,
                rec.id          AS reception_id
            FROM fabrication_lots fl
            JOIN recette_ingredients ri ON ri.id  = fl.recette_ingredient_id
            LEFT JOIN catalogue_fournisseur cf ON cf.id = ri.catalogue_fournisseur_id
            LEFT JOIN reception_lignes rl  ON rl.id  = fl.reception_ligne_id
            LEFT JOIN receptions       rec ON rec.id = rl.reception_id
            WHERE fl.fabrication_id = ?
            ORDER BY produit_nom
            """,
            (fab["id"],),
        )
        ing_rows = await cur2.fetchall()
        fab["ingredients"] = [dict(r) for r in ing_rows]

    return fabrications


# ===========================================================================
# Paramètres génériques (key/value)
# ===========================================================================

async def get_parametre(
    db: aiosqlite.Connection, boutique_id: int, cle: str, defaut: Optional[str] = None
) -> Optional[str]:
    cur = await db.execute(
        "SELECT valeur FROM parametres WHERE boutique_id = ? AND cle = ?",
        (boutique_id, cle),
    )
    row = await cur.fetchone()
    return row["valeur"] if row else defaut


async def get_parametres_prefix(
    db: aiosqlite.Connection, boutique_id: int, prefixe: str
) -> dict:
    cur = await db.execute(
        "SELECT cle, valeur FROM parametres WHERE boutique_id = ? AND cle LIKE ?",
        (boutique_id, f"{prefixe}%"),
    )
    rows = await cur.fetchall()
    return {r["cle"]: r["valeur"] for r in rows}


async def set_parametre(
    db: aiosqlite.Connection, boutique_id: int, cle: str, valeur: str
) -> None:
    await db.execute(
        """
        INSERT INTO parametres (boutique_id, cle, valeur) VALUES (?, ?, ?)
        ON CONFLICT(boutique_id, cle) DO UPDATE SET valeur = excluded.valeur
        """,
        (boutique_id, cle, valeur),
    )
    await db.commit()


# ===========================================================================
# DLC — Calendrier & devenir
# ===========================================================================

async def get_dlc_calendrier(
    db: aiosqlite.Connection,
    boutique_id: int,
    date_debut: str,   # "YYYY-MM-DD"
    date_fin: str,     # "YYYY-MM-DD"
    source: Optional[str] = None,       # 'reception' | 'fabrication' | 'cuisson' | 'refroidissement' | None
    categorie: Optional[str] = None,    # filtre produit
) -> list[dict]:
    """
    Retourne la liste des DLCs (réceptions + fabrications + cuissons + refroidissements)
    sur la période, enrichie du statut devenir s'il est renseigné.

    Émojis source pour le frontend :
        📦 reception_ligne    🔪 fabrication    🔥 cuisson    ❄️ refroidissement
    """
    items: list[dict] = []

    if source in (None, "reception"):
        cat_filter = "AND p.categorie = ?" if categorie else ""
        cat_params = (categorie,) if categorie else ()
        cur = await db.execute(
            f"""
            SELECT
                rl.id                AS source_id,
                'reception_ligne'    AS source_type,
                rl.dlc               AS dlc,
                rl.numero_lot        AS numero_lot,
                rl.origine           AS origine,
                rl.poids_kg          AS quantite,
                'kg'                 AS unite,
                p.id                 AS produit_id,
                COALESCE(p.nom, cf.designation, rl.designation_libre) AS produit_nom,
                COALESCE(p.categorie, 'matiere_premiere') AS categorie,
                f.nom                AS fournisseur_nom,
                r.date_reception     AS date_origine,
                r.heure_reception    AS heure_origine,
                TRIM(pers_recep.prenom || ' ' || COALESCE(pers_recep.nom, '')) AS receveur_prenom,
                r.id                 AS reception_id,
                dd.statut            AS devenir_statut,
                dd.commentaire       AS devenir_commentaire,
                dd.created_at        AS devenir_at,
                TRIM(pers.prenom || ' ' || COALESCE(pers.nom, '')) AS devenir_prenom
            FROM reception_lignes rl
            JOIN receptions r       ON r.id  = rl.reception_id
            LEFT JOIN produits   p       ON p.id  = rl.produit_id
            LEFT JOIN catalogue_fournisseur cf ON cf.id = rl.catalogue_fournisseur_id
            LEFT JOIN fournisseurs f ON f.id = rl.fournisseur_id
            LEFT JOIN personnel pers_recep ON pers_recep.id = r.personnel_id
            LEFT JOIN dlc_devenir dd
                   ON dd.source_type = 'reception_ligne' AND dd.source_id = rl.id
            LEFT JOIN personnel pers ON pers.id = dd.personnel_id
            WHERE rl.dlc IS NOT NULL
              AND rl.dlc BETWEEN ? AND ?
              AND (p.id IS NULL OR p.boutique_id = ?)
              AND r.statut = 'cloturee'
              AND rl.conforme = 1
              AND r.livraison_refusee = 0
              AND COALESCE(rl.statut, 'complet') <> 'en_attente'
              {cat_filter}
            """,
            (date_debut, date_fin, boutique_id, *cat_params),
        )
        for row in await cur.fetchall():
            items.append(dict(row))

    if source in (None, "fabrication"):
        # Produit fini = catalogue de vente. Le filtre « catégorie » s'applique
        # sur la famille du produit de vente (équivalent fonctionnel).
        cat_filter = "AND cv.famille = ?" if categorie else ""
        cat_params = (categorie,) if categorie else ()
        cur = await db.execute(
            f"""
            SELECT
                fab.id               AS source_id,
                'fabrication'        AS source_type,
                fab.dlc_finale       AS dlc,
                fab.lot_interne      AS numero_lot,
                fab.poids_fabrique   AS quantite,
                fab.poids_fabrique   AS poids_fabrique,
                r.instructions       AS recette_instructions,
                'kg'                 AS unite,
                cv.id                AS produit_id,
                COALESCE(cv.nom, r.nom) AS produit_nom,
                cv.famille           AS categorie,
                NULL                 AS fournisseur_nom,
                fab.date             AS date_origine,
                fab.created_at       AS fabrication_created_at,
                NULL                 AS reception_id,
                dd.statut            AS devenir_statut,
                dd.commentaire       AS devenir_commentaire,
                dd.created_at        AS devenir_at,
                TRIM(pers.prenom || ' ' || COALESCE(pers.nom, '')) AS devenir_prenom
            FROM fabrications fab
            JOIN recettes   r ON r.id = fab.recette_id
            LEFT JOIN catalogue_vente cv ON cv.id = r.catalogue_vente_id
            LEFT JOIN dlc_devenir dd
                   ON dd.source_type = 'fabrication' AND dd.source_id = fab.id
            LEFT JOIN personnel pers ON pers.id = dd.personnel_id
            WHERE fab.dlc_finale IS NOT NULL
              AND fab.dlc_finale BETWEEN ? AND ?
              AND (cv.boutique_id = ? OR cv.boutique_id IS NULL)
              {cat_filter}
            """,
            (date_debut, date_fin, boutique_id, *cat_params),
        )
        fab_rows = [dict(r) for r in await cur.fetchall()]

        # Récupère les ingrédients de chaque fabrication (pour déroulé dans modal)
        for fab in fab_rows:
            cur2 = await db.execute(
                """
                SELECT
                    COALESCE(cf.designation, ri.designation) AS produit_nom,
                    rl.numero_lot,
                    rl.origine      AS origine,
                    rl.dlc,
                    ri.quantite     AS quantite_base,
                    ri.unite,
                    rec.id          AS reception_id
                FROM fabrication_lots fl
                JOIN recette_ingredients ri ON ri.id  = fl.recette_ingredient_id
                LEFT JOIN catalogue_fournisseur cf ON cf.id = ri.catalogue_fournisseur_id
                LEFT JOIN reception_lignes rl  ON rl.id  = fl.reception_ligne_id
                LEFT JOIN receptions       rec ON rec.id = rl.reception_id
                WHERE fl.fabrication_id = ?
                ORDER BY produit_nom
                """,
                (fab["source_id"],),
            )
            fab["ingredients"] = [dict(r) for r in await cur2.fetchall()]
            items.append(fab)

    # Cuissons / refroidissements : depuis la v7.4 le produit s'identifie surtout par
    # les catalogues (produit_id NULL). L'ancien JOIN strict sur `produits` les
    # faisait disparaître du calendrier (corrigé v8.7, comme dans get_stock_unifie).
    if source in (None, "cuisson"):
        cat_filter = "AND COALESCE(p.categorie, cv_c.famille, cf_c.famille) = ?" if categorie else ""
        cat_params = (categorie,) if categorie else ()
        cur = await db.execute(
            f"""
            SELECT
                c.id                 AS source_id,
                'cuisson'            AS source_type,
                c.dlc_finale         AS dlc,
                COALESCE(rl.numero_lot, fab.lot_interne, 'C-' || c.id) AS numero_lot,
                rl.origine           AS origine,
                c.quantite           AS quantite,
                COALESCE(c.unite, 'kg') AS unite,
                p.id                 AS produit_id,
                COALESCE(p.nom, cv_c.nom, cf_c.designation, 'Produit cuit') AS produit_nom,
                COALESCE(p.categorie, cv_c.famille, cf_c.famille) AS categorie,
                NULL                 AS fournisseur_nom,
                c.date_cuisson       AS date_origine,
                c.heure_fin          AS heure_origine,
                NULL                 AS reception_id,
                c.type_cuisson       AS type_cuisson,
                c.temperature_sortie AS temperature_sortie,
                dd.statut            AS devenir_statut,
                dd.commentaire       AS devenir_commentaire,
                dd.created_at        AS devenir_at,
                TRIM(pers.prenom || ' ' || COALESCE(pers.nom, '')) AS devenir_prenom
            FROM cuissons c
            LEFT JOIN produits p ON p.id = c.produit_id
            LEFT JOIN catalogue_vente cv_c ON cv_c.id = c.catalogue_vente_id
            LEFT JOIN catalogue_fournisseur cf_c ON cf_c.id = c.catalogue_fournisseur_id
            LEFT JOIN reception_lignes rl ON rl.id = c.reception_ligne_id
            LEFT JOIN fabrications     fab ON fab.id = c.fabrication_id
            LEFT JOIN dlc_devenir dd
                   ON dd.source_type = 'cuisson' AND dd.source_id = c.id
            LEFT JOIN personnel pers ON pers.id = dd.personnel_id
            WHERE c.dlc_finale IS NOT NULL
              AND c.dlc_finale BETWEEN ? AND ?
              AND c.boutique_id = ?
              -- Fiche ouverte mais pas encore cuite (v8.7) : pas un produit cuit.
              AND c.heure_fin IS NOT NULL
              AND c.temperature_sortie IS NOT NULL
              -- Si la cuisson a été refroidie, on ne l'affiche plus (seul le refroidissement reste pertinent)
              AND NOT EXISTS (
                  SELECT 1 FROM refroidissements rf WHERE rf.cuisson_id = c.id
              )
              {cat_filter}
            """,
            (date_debut, date_fin, boutique_id, *cat_params),
        )
        for row in await cur.fetchall():
            items.append(dict(row))

    if source in (None, "refroidissement"):
        cat_filter = "AND COALESCE(p.categorie, cv_r.famille, cf_r.famille) = ?" if categorie else ""
        cat_params = (categorie,) if categorie else ()
        cur = await db.execute(
            f"""
            SELECT
                rf.id                  AS source_id,
                'refroidissement'      AS source_type,
                rf.dlc_finale          AS dlc,
                COALESCE(rf.numero_lot, rl.numero_lot, fab.lot_interne, 'R-' || rf.id) AS numero_lot,
                rl.origine             AS origine,
                NULL                   AS quantite,
                'kg'                   AS unite,
                p.id                   AS produit_id,
                COALESCE(p.nom, cv_r.nom, cf_r.designation, 'Produit refroidi') AS produit_nom,
                COALESCE(p.categorie, cv_r.famille, cf_r.famille) AS categorie,
                NULL                   AS fournisseur_nom,
                rf.date_refroidissement AS date_origine,
                rf.heure_fin           AS heure_origine,
                NULL                   AS reception_id,
                rf.cuisson_id          AS cuisson_id,
                rf.temperature_finale  AS temperature_finale,
                rf.duree_minutes       AS duree_minutes,
                dd.statut              AS devenir_statut,
                dd.commentaire         AS devenir_commentaire,
                dd.created_at          AS devenir_at,
                TRIM(pers.prenom || ' ' || COALESCE(pers.nom, '')) AS devenir_prenom
            FROM refroidissements rf
            LEFT JOIN produits p ON p.id = rf.produit_id
            LEFT JOIN catalogue_vente cv_r ON cv_r.id = rf.catalogue_vente_id
            LEFT JOIN catalogue_fournisseur cf_r ON cf_r.id = rf.catalogue_fournisseur_id
            LEFT JOIN cuissons c2 ON c2.id = rf.cuisson_id
            LEFT JOIN reception_lignes rl ON rl.id = c2.reception_ligne_id
            LEFT JOIN fabrications     fab ON fab.id = c2.fabrication_id
            LEFT JOIN dlc_devenir dd
                   ON dd.source_type = 'refroidissement' AND dd.source_id = rf.id
            LEFT JOIN personnel pers ON pers.id = dd.personnel_id
            WHERE rf.dlc_finale IS NOT NULL
              AND rf.dlc_finale BETWEEN ? AND ?
              AND rf.boutique_id = ?
              -- Refroidissements jetés à la saisie (cuisson ratée) : déjà tracés via dlc_devenir
              AND rf.jeter = 0
              {cat_filter}
            """,
            (date_debut, date_fin, boutique_id, *cat_params),
        )
        for row in await cur.fetchall():
            items.append(dict(row))

    items.sort(key=lambda x: (x["dlc"], x["produit_nom"] or ""))
    return items


# ===========================================================================
# Stock unifié — vue FIFO toutes sources confondues
# ===========================================================================

# Émoji par source — utilisé par le frontend pour identification visuelle
_SRC_ICONS = {
    "reception_ligne": "📦",
    "fabrication":     "🔪",
    "cuisson":         "🔥",
    "refroidissement": "❄️",
}


async def get_stock_unifie(
    db: aiosqlite.Connection,
    boutique_id: int,
    type_produit: str = "tous",         # 'tous' | 'brut' | 'fini'
    categorie: Optional[str] = None,
    produit_id: Optional[int] = None,
    inclure_expires: bool = False,
    dlc_max: Optional[str] = None,      # 'YYYY-MM-DD' inclusif
    sources: Optional[list[str]] = None,  # restreint aux source_type listés
) -> list[dict]:
    """
    Retourne le stock vivant FIFO, toutes sources confondues :
        📦 reception_lignes   🔪 fabrications   🔥 cuissons   ❄️ refroidissements

    Filtres communs : DLC future (sauf si inclure_expires=True), pas dans dlc_devenir,
    refroidissements jetés exclus, cuissons déjà refroidies masquées.

    `sources` : si fourni, ne retourne que les source_type listés (ex:
    ['reception_ligne'] pour le module Cuisson, ['cuisson'] pour Refroidissement).
    Source unique de vérité du stock disponible à chaque étape de la chaîne HACCP.

    Tri : DLC croissante (plus pressé en premier), puis date_origine croissante.
    """
    from datetime import date as _date

    today = _date.today().isoformat()
    items: list[dict] = []

    def _src_actif(src: str) -> bool:
        return sources is None or src in sources

    inclure_brut = type_produit in ("tous", "brut")
    inclure_fini = type_produit in ("tous", "fini")

    def _build_filters(dlc_col: str) -> tuple[str, list]:
        """Construit le SQL et les paramètres pour les filtres optionnels communs."""
        sql_parts = []
        params: list = []
        if not inclure_expires:
            sql_parts.append(f"AND ({dlc_col} IS NULL OR {dlc_col} >= ?)")
            params.append(today)
        if dlc_max:
            sql_parts.append(f"AND {dlc_col} <= ?")
            params.append(dlc_max)
        if categorie:
            sql_parts.append("AND p.categorie = ?")
            params.append(categorie)
        if produit_id:
            sql_parts.append("AND p.id = ?")
            params.append(produit_id)
        return "\n              ".join(sql_parts), params

    # ── 📦 reception_lignes ────────────────────────────────────────────────
    if inclure_brut and _src_actif("reception_ligne"):
        extra_sql, extra_params = _build_filters("COALESCE(rl.dlc, rl.dluo)")
        cur = await db.execute(
            f"""
            SELECT
                'reception_ligne'  AS source_type,
                rl.id              AS source_id,
                p.id               AS produit_id,
                -- Depuis la v6, l'identité d'un lot vient du catalogue d'achats :
                -- produit_id est NULL pour 99 % des lignes. Les consommateurs doivent
                -- s'identifier sur catalogue_fournisseur_id (cf. module Cuisson).
                cf.id              AS catalogue_fournisseur_id,
                NULL               AS catalogue_vente_id,
                COALESCE(p.nom, cf.designation, rl.designation_libre) AS produit_nom,
                COALESCE(p.categorie, 'matiere_premiere') AS categorie,
                COALESCE(p.type_produit, 'brut')          AS type_produit,
                -- `espece` n'existe que sur l'ancienne table `produits` (vide pour 99 %
                -- du stock réel, cf. v6.0). Le catalogue achats porte la même info sous
                -- famille='Viande'/sous_famille=Boeuf|Veau|Agneau|Porc|Volaille|Cheval —
                -- on la réutilise telle quelle plutôt que d'ajouter un nouveau champ.
                COALESCE(p.espece, CASE WHEN cf.famille = 'Viande' THEN cf.sous_famille END) AS espece,
                COALESCE(rl.dlc, rl.dluo) AS dlc,
                rl.dlc IS NULL AND rl.dluo IS NOT NULL AS est_dluo,
                rl.numero_lot      AS numero_lot,
                rl.origine         AS origine,
                rl.poids_kg        AS quantite,
                'kg'               AS unite,
                r.date_reception   AS date_origine,
                r.heure_reception  AS heure_origine,
                TRIM(pers_recep.prenom || ' ' || COALESCE(pers_recep.nom, '')) AS receveur_prenom,
                f.nom              AS fournisseur_nom
            FROM reception_lignes rl
            JOIN receptions   r ON r.id = rl.reception_id
            LEFT JOIN produits     p ON p.id = rl.produit_id
            LEFT JOIN catalogue_fournisseur cf ON cf.id = rl.catalogue_fournisseur_id
            LEFT JOIN fournisseurs f ON f.id = rl.fournisseur_id
            LEFT JOIN personnel pers_recep ON pers_recep.id = r.personnel_id
            WHERE (p.id IS NULL OR p.boutique_id = ?)
              AND r.statut = 'cloturee'
              AND rl.conforme = 1
              AND r.livraison_refusee = 0
              AND COALESCE(rl.statut, 'complet') <> 'en_attente'
              {extra_sql}
              AND NOT EXISTS (
                  SELECT 1 FROM dlc_devenir dd
                  WHERE dd.source_type = 'reception_ligne' AND dd.source_id = rl.id
              )
            """,
            (boutique_id, *extra_params),
        )
        items.extend(dict(r) for r in await cur.fetchall())

    # ── 🔪 fabrications ────────────────────────────────────────────────────
    if inclure_fini and _src_actif("fabrication"):
        extra_sql, extra_params = _build_filters("fab.dlc_finale")
        cur = await db.execute(
            f"""
            SELECT
                'fabrication'      AS source_type,
                fab.id             AS source_id,
                cv.id              AS produit_id,
                NULL               AS catalogue_fournisseur_id,
                cv.id              AS catalogue_vente_id,
                COALESCE(cv.nom, rec.nom) AS produit_nom,
                cv.famille         AS categorie,
                'transforme'       AS type_produit,
                NULL               AS espece,
                fab.dlc_finale     AS dlc,
                fab.lot_interne    AS numero_lot,
                fab.poids_fabrique AS quantite,
                'kg'               AS unite,
                fab.date           AS date_origine,
                fab.created_at     AS fabrication_created_at,
                NULL               AS fournisseur_nom
            FROM fabrications fab
            JOIN recettes rec ON rec.id = fab.recette_id
            LEFT JOIN catalogue_vente cv ON cv.id = rec.catalogue_vente_id
            WHERE (cv.boutique_id = ? OR cv.boutique_id IS NULL)
              AND fab.dlc_finale IS NOT NULL
              {extra_sql}
              AND NOT EXISTS (
                  SELECT 1 FROM dlc_devenir dd
                  WHERE dd.source_type = 'fabrication' AND dd.source_id = fab.id
              )
            """,
            (boutique_id, *extra_params),
        )
        items.extend(dict(r) for r in await cur.fetchall())

    # ── 🔥 cuissons (hors celles refroidies) ───────────────────────────────
    if inclure_fini and _src_actif("cuisson"):
        extra_sql, extra_params = _build_filters("c.dlc_finale")
        cur = await db.execute(
            f"""
            SELECT
                'cuisson'             AS source_type,
                c.id                  AS source_id,
                p.id                  AS produit_id,
                c.catalogue_fournisseur_id AS catalogue_fournisseur_id,
                c.catalogue_vente_id  AS catalogue_vente_id,
                -- LEFT JOIN + COALESCE (v7.4) : une cuisson issue du catalogue d'achats
                -- n'a pas de produit interne. Avec l'ancien JOIN strict elle disparaissait
                -- du stock, donc du module Refroidissement — la chaîne HACCP s'arrêtait là.
                COALESCE(p.nom, cv_c.nom, cf_c.designation, 'Produit cuit') AS produit_nom,
                COALESCE(p.categorie, cv_c.famille, cf_c.famille) AS categorie,
                COALESCE(p.type_produit, 'transforme') AS type_produit,
                COALESCE(p.espece, CASE WHEN cf_c.famille = 'Viande' THEN cf_c.sous_famille END) AS espece,
                c.dlc_finale          AS dlc,
                COALESCE(rl.numero_lot, fab.lot_interne, 'C-' || c.id) AS numero_lot,
                rl.origine            AS origine,
                c.quantite            AS quantite,
                COALESCE(c.unite,'kg') AS unite,
                c.date_cuisson        AS date_origine,
                c.heure_fin           AS heure_origine,
                NULL                  AS fournisseur_nom
            FROM cuissons c
            LEFT JOIN produits p ON p.id = c.produit_id
            LEFT JOIN catalogue_vente cv_c ON cv_c.id = c.catalogue_vente_id
            LEFT JOIN catalogue_fournisseur cf_c ON cf_c.id = c.catalogue_fournisseur_id
            LEFT JOIN reception_lignes rl ON rl.id = c.reception_ligne_id
            LEFT JOIN fabrications fab ON fab.id = c.fabrication_id
            WHERE c.boutique_id = ?
              AND c.dlc_finale IS NOT NULL
              -- v8.7 : une fiche ouverte mais pas encore terminée n'est pas un produit cuit.
              AND c.heure_fin IS NOT NULL
              AND c.temperature_sortie IS NOT NULL
              {extra_sql}
              AND NOT EXISTS (
                  SELECT 1 FROM refroidissements rf WHERE rf.cuisson_id = c.id
              )
              AND NOT EXISTS (
                  SELECT 1 FROM dlc_devenir dd
                  WHERE dd.source_type = 'cuisson' AND dd.source_id = c.id
              )
            """,
            (boutique_id, *extra_params),
        )
        items.extend(dict(r) for r in await cur.fetchall())

    # ── ❄️ refroidissements (jeter=0) ──────────────────────────────────────
    if inclure_fini and _src_actif("refroidissement"):
        extra_sql, extra_params = _build_filters("rf.dlc_finale")
        cur = await db.execute(
            f"""
            SELECT
                'refroidissement'      AS source_type,
                rf.id                  AS source_id,
                p.id                   AS produit_id,
                rf.catalogue_fournisseur_id AS catalogue_fournisseur_id,
                rf.catalogue_vente_id  AS catalogue_vente_id,
                -- Même correction v7.4 que la branche cuisson : sans LEFT JOIN, un produit
                -- refroidi issu du catalogue d'achats n'apparaîtrait jamais en stock.
                COALESCE(p.nom, cv_r.nom, cf_r.designation, 'Produit refroidi') AS produit_nom,
                COALESCE(p.categorie, cv_r.famille, cf_r.famille) AS categorie,
                COALESCE(p.type_produit, 'transforme') AS type_produit,
                COALESCE(p.espece, CASE WHEN cf_r.famille = 'Viande' THEN cf_r.sous_famille END) AS espece,
                rf.dlc_finale          AS dlc,
                COALESCE(rf.numero_lot, rl.numero_lot, fab.lot_interne, 'R-' || rf.id) AS numero_lot,
                rl.origine             AS origine,
                NULL                   AS quantite,
                'kg'                   AS unite,
                rf.date_refroidissement AS date_origine,
                rf.heure_fin           AS heure_origine,
                NULL                   AS fournisseur_nom
            FROM refroidissements rf
            LEFT JOIN produits p ON p.id = rf.produit_id
            LEFT JOIN catalogue_vente cv_r ON cv_r.id = rf.catalogue_vente_id
            LEFT JOIN catalogue_fournisseur cf_r ON cf_r.id = rf.catalogue_fournisseur_id
            LEFT JOIN cuissons c2 ON c2.id = rf.cuisson_id
            LEFT JOIN reception_lignes rl ON rl.id = c2.reception_ligne_id
            LEFT JOIN fabrications fab ON fab.id = c2.fabrication_id
            WHERE rf.boutique_id = ?
              AND rf.dlc_finale IS NOT NULL
              AND rf.jeter = 0
              {extra_sql}
              AND NOT EXISTS (
                  SELECT 1 FROM dlc_devenir dd
                  WHERE dd.source_type = 'refroidissement' AND dd.source_id = rf.id
              )
            """,
            (boutique_id, *extra_params),
        )
        items.extend(dict(r) for r in await cur.fetchall())

    # ── Enrichissement Python : icône + jours_restants + tri FIFO ──────────
    today_d = _date.fromisoformat(today)
    for it in items:
        it["source_icon"] = _SRC_ICONS.get(it["source_type"], "")
        if it["dlc"]:
            try:
                it["jours_restants"] = (_date.fromisoformat(it["dlc"]) - today_d).days
            except ValueError:
                it["jours_restants"] = None
        else:
            it["jours_restants"] = None

    items.sort(key=lambda x: (x["dlc"] or "9999-12-31",
                              x.get("date_origine") or "9999-12-31",
                              x["produit_nom"] or ""))
    return items


async def update_stock_item(
    db: aiosqlite.Connection,
    source_type: str,
    source_id: int,
    dlc: str | None = None,
    quantite: float | None = None,
) -> bool:
    """
    Modifie la DLC et/ou la quantité d'un article en stock.
    Le N° de lot (numero_lot / lot_interne) n'est jamais touché.
    Retourne True si la ligne a été modifiée, False si introuvable.
    """
    SOURCES = {
        "reception_ligne": {
            "table":    "reception_lignes",
            "col_dlc":  "dlc",
            "col_qte":  "poids_kg",
        },
        "fabrication": {
            "table":    "fabrications",
            "col_dlc":  "dlc_finale",
            "col_qte":  "poids_fabrique",
        },
        "cuisson": {
            "table":    "cuissons",
            "col_dlc":  "dlc_finale",
            "col_qte":  "quantite",
        },
        "refroidissement": {
            "table":    "refroidissements",
            "col_dlc":  "dlc_finale",
            "col_qte":  None,  # pas de colonne quantité
        },
    }
    if source_type not in SOURCES:
        raise ValueError(f"source_type inconnu : {source_type}")

    cfg = SOURCES[source_type]
    sets, params = [], []

    if dlc is not None:
        sets.append(f"{cfg['col_dlc']} = ?")
        params.append(dlc)

    if quantite is not None and cfg["col_qte"] is not None:
        sets.append(f"{cfg['col_qte']} = ?")
        params.append(quantite)

    if not sets:
        return True  # rien à faire

    params.append(source_id)
    sql = f"UPDATE {cfg['table']} SET {', '.join(sets)} WHERE id = ?"
    async with db.execute(sql, params) as cur:
        await db.commit()
        return cur.rowcount > 0


async def _insert_dlc_devenir(
    db: aiosqlite.Connection,
    source_type: str,
    source_id: int,
    statut: str,
    personnel_id: Optional[int],
    commentaire: Optional[str],
    replace: bool,
) -> int:
    """Insert atomique dans dlc_devenir, sans commit. `replace=False` préserve un statut existant."""
    if replace:
        sql = """
            INSERT INTO dlc_devenir (source_type, source_id, statut, personnel_id, commentaire)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(source_type, source_id) DO UPDATE SET
                statut       = excluded.statut,
                personnel_id = excluded.personnel_id,
                commentaire  = excluded.commentaire,
                created_at   = CURRENT_TIMESTAMP
        """
    else:
        sql = """
            INSERT OR IGNORE INTO dlc_devenir
                (source_type, source_id, statut, personnel_id, commentaire)
            VALUES (?, ?, ?, ?, ?)
        """
    cur = await db.execute(sql, (source_type, source_id, statut, personnel_id, commentaire))
    return cur.lastrowid or 0


async def _cascade_dlc_aval(
    db: aiosqlite.Connection,
    source_type: str,
    source_id: int,
    statut: str,
    personnel_id: Optional[int],
    commentaire_amont: Optional[str],
) -> None:
    """
    Propage la sortie de stock vers l'aval de la chaîne HACCP :
        reception_ligne → cuissons → refroidissements
        cuisson         → refroidissements

    Utilise INSERT OR IGNORE : si l'aval a déjà été tracé (ex: cuisson marquée
    "consommée"), on préserve l'historique existant.
    """
    cascade_msg = f"Cascade depuis sortie {source_type} #{source_id} ({statut})"
    if commentaire_amont:
        cascade_msg += f" — {commentaire_amont}"

    cuisson_ids: list[int] = []
    if source_type == "reception_ligne":
        cur = await db.execute(
            "SELECT id FROM cuissons WHERE reception_ligne_id = ?", (source_id,)
        )
        cuisson_ids = [r[0] for r in await cur.fetchall()]
        for cid in cuisson_ids:
            await _insert_dlc_devenir(
                db, "cuisson", cid, statut, personnel_id, cascade_msg, replace=False,
            )
    elif source_type == "cuisson":
        cuisson_ids = [source_id]

    if cuisson_ids:
        placeholders = ",".join("?" * len(cuisson_ids))
        cur = await db.execute(
            f"SELECT id FROM refroidissements WHERE cuisson_id IN ({placeholders})",
            cuisson_ids,
        )
        for rid in [r[0] for r in await cur.fetchall()]:
            await _insert_dlc_devenir(
                db, "refroidissement", rid, statut, personnel_id, cascade_msg, replace=False,
            )


async def create_dlc_devenir(
    db: aiosqlite.Connection,
    source_type: str,
    source_id: int,
    statut: str,
    personnel_id: Optional[int] = None,
    commentaire: Optional[str] = None,
) -> int:
    """
    Sortie de stock (jeté/vendu/consommé/autre) avec cascade aval.

    Logique métier : la matière première alimente la cuisson qui alimente le
    refroidissement. Sortir un maillon amont sort tout l'aval qui en dépend.
    """
    nouveau_id = await _insert_dlc_devenir(
        db, source_type, source_id, statut, personnel_id, commentaire, replace=True,
    )
    await _cascade_dlc_aval(db, source_type, source_id, statut, personnel_id, commentaire)
    await db.commit()
    return nouveau_id


_DLC_SOURCE_TABLE_FIELD = {
    "reception_ligne":  ("reception_lignes",   "dlc"),
    "fabrication":      ("fabrications",        "dlc_finale"),
    "cuisson":          ("cuissons",            "dlc_finale"),
    "refroidissement":  ("refroidissements",    "dlc_finale"),
}


async def update_dlc_source_date(
    db: aiosqlite.Connection,
    source_type: str,
    source_id: int,
    nouvelle_dlc: str,
) -> None:
    """Met à jour la date DLC d'un enregistrement source (toute table)."""
    table, field = _DLC_SOURCE_TABLE_FIELD[source_type]
    await db.execute(
        f"UPDATE {table} SET {field} = ? WHERE id = ?",
        (nouvelle_dlc, source_id),
    )
    await db.commit()
