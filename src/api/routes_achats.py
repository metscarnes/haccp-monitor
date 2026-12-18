"""
routes_achats.py — Module Achats : Fournisseurs, Catalogue, Commandes

GET    /api/achats/fournisseurs                          → liste fournisseurs enrichis
POST   /api/achats/fournisseurs                          → créer fournisseur
PUT    /api/achats/fournisseurs/{id}                     → modifier fournisseur

GET    /api/achats/catalogue                             → catalogue fournisseur (filtres)
GET    /api/achats/catalogue/{id}                        → détail article
POST   /api/achats/catalogue                             → créer article
PUT    /api/achats/catalogue/{id}                        → modifier article
DELETE /api/achats/catalogue/{id}                        → désactiver article
POST   /api/achats/catalogue/import                      → import Excel
GET    /api/achats/catalogue/template                    → télécharger template Excel

GET    /api/achats/commandes                             → liste commandes (filtres)
GET    /api/achats/commandes/{id}                        → détail commande + lignes
POST   /api/achats/commandes                             → créer commande
PUT    /api/achats/commandes/{id}                        → modifier commande
POST   /api/achats/commandes/{id}/envoyer                → envoyer mail fournisseur
POST   /api/achats/commandes/{id}/dupliquer              → dupliquer commande
GET    /api/achats/commandes/{id}/lignes                 → lignes de commande
POST   /api/achats/commandes/{id}/lignes                 → ajouter ligne
PUT    /api/achats/commandes/{id}/lignes/{ligne_id}      → modifier ligne
DELETE /api/achats/commandes/{id}/lignes/{ligne_id}      → supprimer ligne

GET    /api/achats/factures                              → liste factures (filtres)
GET    /api/achats/factures/{id}                         → détail facture + lignes + écarts
POST   /api/achats/factures/depuis-reception/{rid}       → facture pré-remplie (réception + commande)
POST   /api/achats/factures                              → créer facture manuelle
PUT    /api/achats/factures/{id}                         → modifier entête (n°, date, statut)
PUT    /api/achats/factures/{id}/lignes/{ligne_id}       → saisir poids/prix facturé → recalcul écarts
DELETE /api/achats/factures/{id}/lignes/{ligne_id}       → supprimer ligne
DELETE /api/achats/factures/{id}                         → supprimer facture

GET    /api/achats/panier                                → lignes du panier sauvegardé
PUT    /api/achats/panier                                → sauvegarder le panier
DELETE /api/achats/panier                                → vider le panier
POST   /api/achats/panier/generer                        → générer les commandes (1/fournisseur)
GET    /api/achats/panier/references                     → lignes d'achat ⭐ du comparatif
PUT    /api/achats/panier/references/{id}                → cacher / remettre l'étoile ⭐ dans Commandes
GET    /api/achats/panier/suggestions                    → suggestions (récurrence + score)
GET    /api/achats/panier/oublis?fournisseur_ids=        → articles habituels absents (pop-up avant génération)
GET    /api/achats/panier/cadencier                      → cadencier par semaine/mois

GET    /api/achats/pilotage/ca                            → historique CA (filtre période)
GET    /api/achats/pilotage/ca/{date_ca}                  → CA d'un jour (ou null)
POST   /api/achats/pilotage/ca                            → enregistrer/corriger le CA d'un jour (upsert)
GET    /api/achats/pilotage/ca/stats/resume               → totaux & moyennes (mois courant + 30j)
GET    /api/achats/pilotage/ca/stats/comparatif            → période vs période décalée (j/s/m/a × n)
GET    /api/achats/pilotage/ca/stats/comparer-dates        → comparaison de deux jours précis
GET    /api/achats/pilotage/ca/stats/par-periode           → CA agrégé jour/semaine/mois + évolution
GET    /api/achats/pilotage/ca/stats/profil-semaine        → moyenne par jour de semaine + glissantes 7/30j
GET    /api/achats/pilotage/ca/stats/prochain-a-saisir      → jour à saisir par défaut (dernier non saisi)
GET    /api/achats/pilotage/ca/stats/derniere-journee       → dernière journée complète (borne des tendances)
GET    /api/achats/pilotage/ca/objectif                     → objectif du mois + réalisé + projection fin de mois
PUT    /api/achats/pilotage/ca/objectif                     → fixer / supprimer l'objectif d'un mois
GET    /api/achats/pilotage/ca/marge-achats                 → marge apparente sur achats, 4 semaines glissantes
GET    /api/achats/pilotage/ca/marge-achats/periodes        → marge sur achats par semaine / mois / année (dépliable)
"""

import asyncio
import io
import logging
import sqlite3
import unicodedata
from datetime import date, datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, StreamingResponse
from pydantic import BaseModel, field_validator

from src.printing.brother_ql_prix import mentions_json

from src.api.routes_auth import require_admin
from src.database import get_db

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/achats", tags=["achats"])


# ---------------------------------------------------------------------------
# Modèles Pydantic
# ---------------------------------------------------------------------------

class FournisseurCreate(BaseModel):
    nom: str
    nom_commercial: Optional[str] = None
    email_commercial: Optional[str] = None
    emails_copie: Optional[str] = None  # JSON list ex: '["cc1@x.fr","cc2@x.fr"]'
    telephone: Optional[str] = None
    adresse: Optional[str] = None
    conditions_paiement: Optional[str] = None
    delai_paiement_jours: Optional[int] = None
    jours_livraison: Optional[str] = None
    rythme_livraison: Optional[str] = None
    heure_limite_commande: Optional[str] = None
    heure_livraison: Optional[str] = None
    commentaire: Optional[str] = None
    actif: Optional[bool] = True


class FournisseurUpdate(BaseModel):
    nom: Optional[str] = None
    nom_commercial: Optional[str] = None
    email_commercial: Optional[str] = None
    emails_copie: Optional[str] = None  # JSON list ex: '["cc1@x.fr","cc2@x.fr"]'
    telephone: Optional[str] = None
    adresse: Optional[str] = None
    conditions_paiement: Optional[str] = None
    delai_paiement_jours: Optional[int] = None
    jours_livraison: Optional[str] = None
    rythme_livraison: Optional[str] = None
    heure_limite_commande: Optional[str] = None
    heure_livraison: Optional[str] = None
    commentaire: Optional[str] = None
    actif: Optional[bool] = None


def _article_lu(row) -> dict:
    """Ligne catalogue_fournisseur → dict, mentions en liste."""
    from src.printing.brother_ql_prix import lire_mentions
    a = dict(row)
    a["mentions"] = lire_mentions(a.get("mentions"))
    return a


class CatalogueArticleCreate(BaseModel):
    fournisseur_id: int
    code_article: str
    designation: str
    prix_achat_ht: float
    format_prix: Optional[str] = "kg"        # 'kg' (prix au kilo) | 'colis' (prix au colis/pièce)
    qte_par_colis: Optional[float] = None     # nb de pièces par colis (brut, si format 'colis')
    poids_unitaire_kg: Optional[float] = None # poids d'une pièce en kg (brut, si format 'colis')
    tva_percent: Optional[float] = 5.5
    conditionnement: Optional[str] = None
    unites_autorisees: Optional[str] = None   # CSV parmi kg/piece/colis
    famille: Optional[str] = None
    sous_famille: Optional[str] = None
    dlc_type: Optional[str] = "dlc"
    # v9.0 : mentions (Label Rouge, AOP…) — reprises par le produit de vente créé ensuite.
    mentions: Optional[list[str]] = None

    @field_validator("mentions")
    @classmethod
    def _mentions(cls, v):
        from src.printing.brother_ql_prix import valider_mentions
        return valider_mentions(v)


class CatalogueArticleUpdate(BaseModel):
    fournisseur_id: Optional[int] = None
    code_article: Optional[str] = None
    designation: Optional[str] = None
    prix_achat_ht: Optional[float] = None
    format_prix: Optional[str] = None
    qte_par_colis: Optional[float] = None
    poids_unitaire_kg: Optional[float] = None
    tva_percent: Optional[float] = None
    conditionnement: Optional[str] = None
    unites_autorisees: Optional[str] = None   # CSV parmi kg/piece/colis
    famille: Optional[str] = None
    sous_famille: Optional[str] = None
    dlc_type: Optional[str] = None
    actif: Optional[bool] = None
    mentions: Optional[list[str]] = None

    @field_validator("mentions")
    @classmethod
    def _mentions(cls, v):
        from src.printing.brother_ql_prix import valider_mentions
        return valider_mentions(v)


class ComparatifGroupeCreate(BaseModel):
    nom: str
    sous_famille: Optional[str] = None


class ComparatifGroupeUpdate(BaseModel):
    nom: Optional[str] = None
    sous_famille: Optional[str] = None


class ComparatifLigneAdd(BaseModel):
    catalogue_fournisseur_id: int


class ComparatifFromCluster(BaseModel):
    nom: str
    catalogue_fournisseur_ids: List[int]


class ComparatifVenteLink(BaseModel):
    # Associer un produit de vente au groupe (1 groupe → N ventes).
    catalogue_vente_id: int


class ComparatifVenteUpdate(BaseModel):
    # Édition d'un produit de vente associé depuis le comparateur (simulation marge) :
    # prix TTC, unité de vente (kg|piece), poids d'une pièce, et classification
    # famille/sous-famille (utile pour les viandes type « Collier » non classées).
    # Champs optionnels ; l'endpoint regarde `model_fields_set` pour ne toucher qu'aux fournis.
    prix_vente_ttc: Optional[float] = None
    unite_vente: Optional[str] = None       # 'kg' | 'piece'
    poids_piece_kg: Optional[float] = None
    famille: Optional[str] = None
    sous_famille: Optional[str] = None


class ComparatifReferenceUpdate(BaseModel):
    # La ligne fournisseur de référence (⭐). null = retirer l'étoile.
    ligne_choisie_id: Optional[int] = None


class CommandeLigneCreate(BaseModel):
    catalogue_fournisseur_id: Optional[int] = None
    code_article: Optional[str] = None
    designation: str
    prix_unitaire_ht: float = 0.0
    quantite_commandee: float = 1.0
    unite: Optional[str] = "kg"
    commentaire_ligne: Optional[str] = None


class CommandeLigneUpdate(BaseModel):
    quantite_commandee: Optional[float] = None
    prix_unitaire_ht: Optional[float] = None
    unite: Optional[str] = None
    commentaire_ligne: Optional[str] = None


class CommandeCreate(BaseModel):
    fournisseur_id: int
    date_commande: Optional[str] = None
    date_livraison_prevue: Optional[str] = None
    commentaire: Optional[str] = None
    personnel_id: Optional[int] = None
    lignes: Optional[List[CommandeLigneCreate]] = []


class CommandeUpdate(BaseModel):
    date_livraison_prevue: Optional[str] = None
    statut: Optional[str] = None
    commentaire: Optional[str] = None


# --- Factures (sous-module rapprochement commande ↔ réception ↔ facture) ---

class FactureUpdate(BaseModel):
    numero_facture: Optional[str] = None
    date_facture: Optional[str] = None
    statut: Optional[str] = None          # brouillon|validee|litige
    commentaire: Optional[str] = None
    # Totaux LUS SUR LE PAPIER (bouclage) — envoyables à null pour effacer.
    total_ht_papier: Optional[float] = None
    total_ttc_papier: Optional[float] = None


class FactureLigneUpdate(BaseModel):
    # Rattachement manuel à un article du catalogue (écran « lignes non rattachées ») :
    # sans lui, la ligne reste invisible dans l'analyse achats par produit/famille.
    catalogue_fournisseur_id: Optional[int] = None
    poids_facture_kg: Optional[float] = None
    prix_facture_ht: Optional[float] = None
    montant_facture_ht: Optional[float] = None  # saisie directe du montant ligne (prioritaire)
    quantite_facturee: Optional[float] = None   # nb colis/pièces facturés (unité de prix non-kg)
    unite_prix: Optional[str] = None            # kg|colis|piece
    designation: Optional[str] = None           # édition libre (lignes annexes surtout)
    tva_pct: Optional[float] = None
    statut_ligne: Optional[str] = None    # ok|litige
    commentaire_litige: Optional[str] = None


class FactureLigneCreate(BaseModel):
    catalogue_fournisseur_id: Optional[int] = None
    reception_ligne_id: Optional[int] = None
    code_article: Optional[str] = None
    designation: str
    type_ligne: Optional[str] = "marchandise"   # marchandise|transport|taxe|consigne|remise|ajustement
    tva_pct: Optional[float] = None             # défaut : 5,5 marchandise / 20 annexe
    unite: Optional[str] = "kg"
    unite_prix: Optional[str] = "kg"            # kg|colis|piece (unité du PRIX facturé)
    quantite_facturee: Optional[float] = None
    poids_recu_kg: Optional[float] = None
    prix_commande_ht: Optional[float] = None
    quantite_commandee: Optional[float] = None
    poids_facture_kg: Optional[float] = None
    prix_facture_ht: Optional[float] = None
    montant_facture_ht: Optional[float] = None  # annexes : montant saisi directement


class FactureCreate(BaseModel):
    """Création manuelle d'une facture (ligne par ligne) — usage libre.

    Pour le cas standard, utiliser POST /factures/depuis-reception/{reception_id}
    qui pré-remplit les lignes à partir de la réception et de la commande mappée.
    """
    fournisseur_id: int
    reception_id: Optional[int] = None
    commande_id: Optional[int] = None
    numero_facture: Optional[str] = None
    date_facture: Optional[str] = None
    type: Optional[str] = "facture"       # facture|avoir (avoir = document séparé)
    facture_liee_id: Optional[int] = None  # avoir → facture d'origine
    personnel_id: Optional[int] = None
    commentaire: Optional[str] = None
    lignes: Optional[List[FactureLigneCreate]] = []


class CaJournalierUpsert(BaseModel):
    """Saisie (ou correction) du chiffre d'affaires d'un jour, ventilé en deux
    sections (matin 9-13h / soir 16-19h30).

    Une seule ligne par date (UPSERT sur date_ca). Le total du jour est la somme
    des deux sections (calculé côté serveur). Les tickets sont facultatifs et
    servent au calcul du panier moyen (global et par section).
    """
    date_ca:           str                      # YYYY-MM-DD
    montant_ttc_matin: float = 0.0
    nb_tickets_matin:  Optional[int] = None
    montant_ttc_soir:  float = 0.0
    nb_tickets_soir:   Optional[int] = None
    meteo:             Optional[str] = None   # 'soleil' | 'pluie' | None
    commentaire:       Optional[str] = None
    ferme:             bool = False            # boutique fermée ce jour (CA = 0, hors moyennes)
    personnel_id:      Optional[int] = None


class CaObjectifBody(BaseModel):
    """Objectif de CA d'un mois (TTC). objectif_ttc = None supprime l'objectif."""
    mois:         str                      # 'AAAA-MM'
    objectif_ttc: Optional[float] = None


# ---------------------------------------------------------------------------
# Helpers catalogue
# ---------------------------------------------------------------------------

def _normaliser_format_prix(valeur) -> str:
    """Ramène le format de prix à 'kg', 'colis' ou 'piece'.

    Trois formats non ambigus (le prix saisi est exprimé dans l'unité du format) :
      - 'kg'    : prix au kilo
      - 'colis' : prix du colis entier
      - 'piece' : prix d'une pièce
    Tolère les libellés saisis par un fournisseur dans le template
    ('au kilo', 'au colis', 'à la pièce', 'unité'...).
    """
    v = (str(valeur) if valeur is not None else "").strip().lower()
    if v in ("kg", "kilo", "au kilo", "kilogramme", "/kg"):
        return "kg"
    if v in ("piece", "pièce", "à la pièce", "a la piece", "unite", "unité", "/piece", "/pièce"):
        return "piece"
    if v in ("colis", "au colis", "carton", "/colis"):
        return "colis"
    return "kg"  # défaut prudent : au kilo


def _calc_poids_colis_kg(qte_par_colis, poids_unitaire_kg):
    """Champ généré : poids total d'un colis = qte_par_colis × poids_unitaire_kg.

    Retourne None si une des deux données brutes manque (cas prix au kg, où le
    poids du colis n'est pas fixe).
    """
    try:
        if qte_par_colis in (None, "") or poids_unitaire_kg in (None, ""):
            return None
        return round(float(qte_par_colis) * float(poids_unitaire_kg), 3)
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------------------
# Fournisseurs
# ---------------------------------------------------------------------------

@router.get("/fournisseurs")
async def get_fournisseurs_achats(actif_only: bool = Query(True)):
    async with get_db() as db:
        q = "SELECT * FROM fournisseurs WHERE boutique_id = 1"
        if actif_only:
            q += " AND actif = 1"
        q += " ORDER BY nom"
        cur = await db.execute(q)
        rows = await cur.fetchall()
        fournisseurs = [dict(r) for r in rows]

        # Ajouter le nombre d'articles catalogue pour chaque fournisseur
        for f in fournisseurs:
            cur2 = await db.execute(
                "SELECT COUNT(*) FROM catalogue_fournisseur WHERE fournisseur_id = ? AND actif = 1",
                (f["id"],)
            )
            f["nb_articles"] = (await cur2.fetchone())[0]

        return fournisseurs


@router.post("/fournisseurs", status_code=201)
async def create_fournisseur_achats(body: FournisseurCreate, _=Depends(require_admin)):
    async with get_db() as db:
        cur = await db.execute(
            """INSERT INTO fournisseurs
               (boutique_id, nom, nom_commercial, email_commercial, emails_copie, telephone, adresse,
                conditions_paiement, delai_paiement_jours, jours_livraison,
                rythme_livraison, heure_limite_commande, heure_livraison,
                commentaire, actif)
               VALUES (1, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (body.nom, body.nom_commercial, body.email_commercial, body.emails_copie, body.telephone, body.adresse,
             body.conditions_paiement, body.delai_paiement_jours, body.jours_livraison,
             body.rythme_livraison, body.heure_limite_commande, body.heure_livraison,
             body.commentaire, 1 if body.actif else 0)
        )
        await db.commit()
        fid = cur.lastrowid
        cur2 = await db.execute("SELECT * FROM fournisseurs WHERE id = ?", (fid,))
        return dict(await cur2.fetchone())


@router.put("/fournisseurs/{fid}")
async def update_fournisseur_achats(fid: int, body: FournisseurUpdate, _=Depends(require_admin)):
    async with get_db() as db:
        cur = await db.execute("SELECT * FROM fournisseurs WHERE id = ?", (fid,))
        existing = await cur.fetchone()
        if not existing:
            raise HTTPException(404, "Fournisseur introuvable")

        dump = body.model_dump()
        # emails_copie peut légitimement être None (vider la liste) → toujours inclure si présent dans le body
        fields = {k: v for k, v in dump.items() if v is not None or k == "emails_copie"}
        if not fields:
            return dict(existing)

        set_clause = ", ".join(f"{k} = ?" for k in fields)
        values = list(fields.values()) + [fid]
        await db.execute(f"UPDATE fournisseurs SET {set_clause} WHERE id = ?", values)
        await db.commit()

        cur2 = await db.execute("SELECT * FROM fournisseurs WHERE id = ?", (fid,))
        return dict(await cur2.fetchone())


@router.delete("/fournisseurs/{fid}", status_code=200)
async def delete_fournisseur(fid: int, _=Depends(require_admin)):
    async with get_db() as db:
        cur = await db.execute("SELECT id, nom FROM fournisseurs WHERE id = ?", (fid,))
        existing = await cur.fetchone()
        if not existing:
            raise HTTPException(404, "Fournisseur introuvable")
        cur2 = await db.execute(
            "SELECT COUNT(*) AS nb FROM catalogue_fournisseur WHERE fournisseur_id = ?", (fid,)
        )
        nb_articles = (await cur2.fetchone())["nb"]
        if nb_articles > 0:
            raise HTTPException(
                409,
                f"Impossible de supprimer : ce fournisseur a {nb_articles} article(s) dans le catalogue. "
                "Supprimez d'abord les articles ou réassignez-les."
            )
        await db.execute("DELETE FROM fournisseurs WHERE id = ?", (fid,))
        await db.commit()
        return {"ok": True, "nom": existing["nom"]}


# ---------------------------------------------------------------------------
# Catalogue fournisseur
# ---------------------------------------------------------------------------

@router.get("/catalogue")
async def get_catalogue(
    fournisseur_id: Optional[int] = Query(None),
    q: Optional[str] = Query(None),
    famille: Optional[str] = Query(None),
    sous_famille: Optional[str] = Query(None),
    actif_only: bool = Query(True),
    avec_stock: bool = Query(False),
):
    async with get_db() as db:
        # groupe_id / groupe_nom : groupe de comparaison auquel l'article est rattaché
        # (suivi de marge). NULL = non relié. Sous-requêtes pour ne pas dupliquer les lignes
        # si l'article appartient à plusieurs groupes (on expose le premier).
        sql = """
            SELECT c.*, f.nom AS fournisseur_nom,
                   (SELECT gl.groupe_id FROM comparatif_groupe_ligne gl
                     WHERE gl.catalogue_fournisseur_id = c.id LIMIT 1) AS groupe_id,
                   (SELECT g.nom FROM comparatif_groupe_ligne gl
                      JOIN comparatif_groupe g ON g.id = gl.groupe_id
                     WHERE gl.catalogue_fournisseur_id = c.id LIMIT 1) AS groupe_nom
            FROM catalogue_fournisseur c
            JOIN fournisseurs f ON f.id = c.fournisseur_id
            WHERE f.boutique_id = 1
        """
        params = []
        if fournisseur_id:
            sql += " AND c.fournisseur_id = ?"
            params.append(fournisseur_id)
        if actif_only:
            sql += " AND c.actif = 1"
        if q:
            sql += " AND (c.designation LIKE ? OR c.code_article LIKE ?)"
            params += [f"%{q}%", f"%{q}%"]
        if famille:
            sql += " AND c.famille = ?"
            params.append(famille)
        if sous_famille:
            sql += " AND c.sous_famille = ?"
            params.append(sous_famille)
        sql += " ORDER BY f.nom, c.famille, c.sous_famille, c.designation"
        cur = await db.execute(sql, params)
        articles = [_article_lu(r) for r in await cur.fetchall()]

        # Prix au kilo normalisé (None si incalculable) — attendu par le comparateur et
        # tout consommateur de ce catalogue ; les écrans qui l'ignorent ne sont pas affectés.
        # prix_piece : poids d'une pièce dérivé, pour pré-remplir la marge/poids à la vente.
        for a in articles:
            a["prix_kg"] = _prix_kg_article(a)
            a["prix_piece"] = _prix_piece_article(a)

        # Produits de vente liés + marge calculée AVEC CET ACHAT (1 requête pour tout le catalogue).
        ventes_par_article = await _ventes_liees_par_article(db)
        for a in articles:
            a["ventes"] = _ventes_avec_marge(a, ventes_par_article.get(a["id"], []))

        if avec_stock and articles:
            stocks = await _compter_stock_par_article(db)
            for a in articles:
                a["stock"] = stocks.get(a["id"], 0)

        return articles


async def _ventes_liees_par_article(db) -> dict:
    """{catalogue_fournisseur_id: [produits de vente ACTIFS liés via un groupe comparatif]}.
    Un article peut être dans plusieurs groupes et un groupe porter plusieurs ventes : on
    dédoublonne par produit de vente."""
    cur = await db.execute(
        """
        SELECT gl.catalogue_fournisseur_id AS cf_id, v.id, v.nom, v.prix_vente_ttc,
               v.tva_percent, v.unite_vente, v.poids_piece_kg, gv.ligne_choisie_id
        FROM comparatif_groupe_ligne gl
        JOIN comparatif_groupe g        ON g.id = gl.groupe_id AND g.boutique_id = 1
        JOIN comparatif_groupe_vente gv ON gv.groupe_id = gl.groupe_id
        JOIN catalogue_vente v          ON v.id = gv.catalogue_vente_id
        WHERE v.boutique_id = 1 AND COALESCE(v.actif, 1) = 1
        ORDER BY v.nom
        """
    )
    res, vus = {}, set()
    for r in await cur.fetchall():
        cle = (r["cf_id"], r["id"])
        if cle in vus:
            continue
        vus.add(cle)
        res.setdefault(r["cf_id"], []).append(dict(r))
    return res


def _ventes_avec_marge(article: dict, ventes: list) -> list:
    """Pour chaque produit de vente lié : prix + marge calculée sur le coût de CET article
    (même règle que _calc_marge). est_reference = la marge officielle du produit est
    calculée sur cet achat ; sinon elle l'est sur un autre achat du groupe."""
    out = []
    for v in ventes:
        out.append({
            "id": v["id"],
            "nom": v["nom"],
            "prix_vente_ttc": v["prix_vente_ttc"],
            "unite_vente": v["unite_vente"] or "kg",
            "est_reference": v["ligne_choisie_id"] == article["id"],
            "marge": _calc_marge(
                v["prix_vente_ttc"], v["tva_percent"], article.get("prix_kg"),
                unite_vente=v["unite_vente"] or "kg",
                poids_piece_kg=v["poids_piece_kg"],
                achat_ref_piece=article.get("prix_piece"),
            ),
        })
    # Référence d'abord, puis par nom.
    out.sort(key=lambda x: (not x["est_reference"], (x["nom"] or "").lower()))
    return out


async def _compter_stock_par_article(db) -> dict:
    """Compte le nombre de lignes de réception encore en stock, groupées par
    catalogue_fournisseur_id. « En stock » = réception clôturée + conforme +
    non refusée + DLC non dépassée + pas encore sortie (dlc_devenir).

    Une ligne de réception = une unité reçue (carcasse, colis, pièce…) toujours
    présente. Retourne { catalogue_fournisseur_id: nombre }.
    """
    today = date.today().isoformat()
    cur = await db.execute(
        """
        SELECT rl.catalogue_fournisseur_id AS cat_id, COUNT(*) AS nb
        FROM reception_lignes rl
        JOIN receptions r ON r.id = rl.reception_id
        WHERE rl.catalogue_fournisseur_id IS NOT NULL
          AND r.statut = 'cloturee'
          AND rl.conforme = 1
          AND r.livraison_refusee = 0
          AND (COALESCE(rl.dlc, rl.dluo) IS NULL OR COALESCE(rl.dlc, rl.dluo) >= ?)
          AND NOT EXISTS (
              SELECT 1 FROM dlc_devenir dd
              WHERE dd.source_type = 'reception_ligne' AND dd.source_id = rl.id
          )
        GROUP BY rl.catalogue_fournisseur_id
        """,
        (today,),
    )
    return {row["cat_id"]: row["nb"] for row in await cur.fetchall()}


@router.get("/catalogue/export")
async def export_catalogue(fournisseur_id: Optional[int] = Query(None)):
    """Exporte le catalogue fournisseur en Excel (filtre optionnel par fournisseur)."""
    try:
        import openpyxl
        from openpyxl.styles import Font, PatternFill, Alignment
    except ImportError:
        raise HTTPException(500, "openpyxl requis")

    async with get_db() as db:
        sql = """
            SELECT c.*, f.nom AS fournisseur_nom
            FROM catalogue_fournisseur c
            JOIN fournisseurs f ON f.id = c.fournisseur_id
            WHERE f.boutique_id = 1 AND c.actif = 1
        """
        params = []
        if fournisseur_id:
            sql += " AND c.fournisseur_id = ?"
            params.append(fournisseur_id)
        sql += " ORDER BY f.nom, c.famille, c.sous_famille, c.designation"
        cur = await db.execute(sql, params)
        articles = [dict(r) for r in await cur.fetchall()]

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Catalogue Fournisseur"

    cols = [
        ("fournisseur_nom",   "Fournisseur"),
        ("code_article",      "Code article"),
        ("designation",       "Désignation"),
        ("prix_achat_ht",     "Prix achat HT (€)"),
        ("format_prix",       "Prix au (kg / colis)"),
        ("qte_par_colis",     "Qté par colis"),
        ("poids_unitaire_kg", "Poids unitaire (kg)"),
        ("poids_colis_kg",    "Poids total colis (kg)"),
        ("tva_percent",       "TVA (%)"),
        ("unites_autorisees",  "Unités de commande"),
        ("famille",           "Famille"),
        ("sous_famille",      "Sous-famille"),
        ("dlc_type",          "Type DLC"),
    ]

    header_fill = PatternFill("solid", fgColor="2D7D46")
    for col_idx, (_, label) in enumerate(cols, 1):
        cell = ws.cell(row=1, column=col_idx, value=label)
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = header_fill
        cell.alignment = Alignment(horizontal="center")
        ws.column_dimensions[cell.column_letter].width = 22

    for row_idx, art in enumerate(articles, 2):
        for col_idx, (key, _) in enumerate(cols, 1):
            ws.cell(row=row_idx, column=col_idx, value=art.get(key) or "")

    ws.auto_filter.ref = f"A1:{ws.cell(row=1, column=len(cols)).column_letter}1"

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    fname = "catalogue_fournisseur.xlsx"
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename={fname}"}
    )


@router.get("/catalogue/template")
async def download_template():
    """Télécharger le template Excel d'import catalogue fournisseur."""
    try:
        import openpyxl
        from openpyxl.styles import Font, PatternFill, Alignment
    except ImportError:
        raise HTTPException(500, "openpyxl requis pour générer le template")

    from openpyxl.comments import Comment
    from openpyxl.worksheet.datavalidation import DataValidation
    from openpyxl.workbook.defined_name import DefinedName

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Catalogue"

    # Chaque colonne : (clé, en-tête lisible, note d'aide, ex. au kg, ex. au colis)
    colonnes = [
        ("fournisseur_nom",   "Fournisseur",
         "Nom exact de votre société (tel qu'enregistré chez le client).",
         "Boucherie Martin", "Boucherie Martin"),
        ("code_article",      "Code article",
         "Votre référence produit. Obligatoire.",
         "CARC-BF", "STK-185"),
        ("designation",       "Désignation",
         "Libellé complet du produit. Obligatoire.",
         "Carcasse boeuf", "Steak haché 185g"),
        ("prix_achat_ht",     "Prix achat HT (€)",
         "Prix HT. ATTENTION : prix AU KILO ou prix AU COLIS selon la colonne suivante. Obligatoire.",
         "9.70", "18.00"),
        ("format_prix",       "Prix au (kg / colis)",
         "Écrire 'kg' si le prix ci-contre est au kilo, ou 'colis' s'il est pour un colis/une pièce entière. Obligatoire.",
         "kg", "colis"),
        ("qte_par_colis",     "Qté par colis",
         "Nombre de pièces dans un colis. LAISSER VIDE si le prix est au kg.",
         "", "10"),
        ("poids_unitaire_kg", "Poids unitaire (kg)",
         "Poids d'UNE pièce en kg (ex: 0.185 pour 185 g). LAISSER VIDE si le prix est au kg.",
         "", "0.185"),
        ("tva_percent",       "TVA (%)",
         "Taux de TVA : 5.5 pour la viande, 20 sinon.",
         "5.5", "5.5"),
        ("unites_autorisees", "Unités de commande",
         "Unités que le fournisseur accepte. Séparer par virgule parmi : kg, piece, colis. Laisser vide = tout autorisé.",
         "kg,piece,colis", "colis"),
        ("famille",           "Famille",
         "Catégorie : Viande | Charcuterie | Traiteur | Aide culinaire | Hygiène et emballage | Festif. Facultatif.",
         "Viande", "Viande"),
        ("sous_famille",      "Sous-famille",
         "Sous-catégorie selon la famille (ex pour Viande : Boeuf, Veau, Agneau, Porc, Volaille, Cheval). Facultatif.",
         "Boeuf", "Boeuf"),
        ("dlc_type",          "Type de DLC",
         "dlc = date limite classique | date_abattage = produit carcasse daté à l'abattage | no_dlc = sans DLC.",
         "date_abattage", "dlc"),
    ]

    header_fill = PatternFill("solid", fgColor="2D7D46")
    note_fill   = PatternFill("solid", fgColor="E8F5E9")
    ex_fill     = PatternFill("solid", fgColor="FFF8E1")
    wrap_top    = Alignment(horizontal="left", vertical="top", wrap_text=True)

    # Colonnes numériques → format Excel appliqué aux cellules de données.
    # Les exemples sont convertis en nombre pour ne pas rester du texte.
    FORMATS_NUM = {
        "prix_achat_ht":     "0.00",    # D — prix : 2 décimales
        "qte_par_colis":     "0",       # F — quantité : entier
        "poids_unitaire_kg": "0.000",   # G — poids : 3 décimales
        "tva_percent":       "0.0",     # H — TVA : 1 décimale
    }

    def _to_num(v):
        """Convertit une valeur d'exemple en nombre, ou la laisse vide/texte."""
        if v in (None, ""):
            return None
        try:
            return float(v)
        except (TypeError, ValueError):
            return v

    DERNIERE_LIGNE = 500  # plage de saisie sur laquelle on applique le format

    for col, (key, header, note, ex_kg, ex_colis) in enumerate(colonnes, 1):
        letter = ws.cell(row=1, column=col).column_letter
        est_num = key in FORMATS_NUM

        # Ligne 1 : en-tête lisible
        cell = ws.cell(row=1, column=col, value=header)
        cell.font = Font(bold=True, color="FFFFFF", size=11)
        cell.fill = header_fill
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        # Le nom technique reste en commentaire (pour l'import, insensible à l'ordre)
        cell.comment = Comment(f"Colonne technique : {key}", "HACCP")

        # Ligne 2 : note d'aide
        note_cell = ws.cell(row=2, column=col, value=note)
        note_cell.fill = note_fill
        note_cell.font = Font(italic=True, size=9, color="2D5A3A")
        note_cell.alignment = wrap_top

        # Lignes 3 et 4 : deux exemples concrets (au kg / au colis)
        v3, v4 = (_to_num(ex_kg), _to_num(ex_colis)) if est_num else (ex_kg, ex_colis)
        c3 = ws.cell(row=3, column=col, value=v3)
        c4 = ws.cell(row=4, column=col, value=v4)
        for c in (c3, c4):
            c.fill = ex_fill
            c.font = Font(size=10, color="8A6D3B")
            c.alignment = wrap_top

        # Format nombre appliqué aux exemples ET à toute la zone de saisie
        if est_num:
            for r in range(3, DERNIERE_LIGNE + 1):
                ws.cell(row=r, column=col).number_format = FORMATS_NUM[key]

        ws.column_dimensions[letter].width = 20

    # Étiquettes des lignes d'exemple, dans une colonne hors tableau (à droite)
    note_col = len(colonnes) + 2
    ws.cell(row=3, column=note_col, value="◀ Exemple : produit vendu AU KILO (carcasse)").font = Font(italic=True, size=9, color="8A6D3B")
    ws.cell(row=4, column=note_col, value="◀ Exemple : produit vendu AU COLIS (10 steaks de 185g)").font = Font(italic=True, size=9, color="8A6D3B")

    ws.row_dimensions[2].height = 58
    ws.freeze_panes = "A5"  # données à saisir à partir de la ligne 5

    # Colonne E — format_prix : kg / colis  [OBLIGATOIRE]
    fmt_letter = ws.cell(row=1, column=5).column_letter
    dv = DataValidation(type="list", formula1='"kg,colis"', allow_blank=False,
                        showErrorMessage=True, errorTitle="Valeur requise",
                        error="Choisissez « kg » ou « colis » dans la liste.")
    dv.prompt = "Choisir : kg (prix au kilo) ou colis (prix au colis/pièce)"
    dv.promptTitle = "Le prix est au..."
    ws.add_data_validation(dv)
    dv.add(f"{fmt_letter}5:{fmt_letter}500")

    # Colonne J — famille  [OBLIGATOIRE]
    fam_col = next(i for i, (k, *_rest) in enumerate(colonnes, 1) if k == "famille")
    fam_letter = ws.cell(row=1, column=fam_col).column_letter
    dv_fam = DataValidation(
        type="list",
        formula1='"Viande,Charcuterie,Traiteur,Aide culinaire,Hygiène et emballage,Festif"',
        allow_blank=False,
        showErrorMessage=True, errorTitle="Valeur requise",
        error="Choisissez une famille dans la liste.",
    )
    dv_fam.prompt = "Choisir une famille de produit"
    dv_fam.promptTitle = "Famille"
    ws.add_data_validation(dv_fam)
    dv_fam.add(f"{fam_letter}5:{fam_letter}500")

    # Onglet Listes (caché) : sous-familles par colonne + plages nommées pour INDIRECT
    FAMILLES_SF = {
        'Viande':               ['Boeuf', 'Veau', 'Agneau', 'Porc', 'Volaille', 'Cheval'],
        'Charcuterie':          ['Jambon', 'Pâté, Terrine et Rillette', 'Salaison et Pièce séchée',
                                 'Saucisse à cuire et Saucisson cuit', 'Spécialité charcutière'],
        'Traiteur':             ['Crudité', 'Fromage', 'Plat préparé', 'Accompagnement', 'Pané', 'Dessert'],
        'Aide culinaire':       ['Épices et Aromates', 'Boyaux et Ficellerie', 'Marinades, Sauces et huile',
                                 'Bases et Liants', 'Fruits secs et Inclusions', 'Alcools de cuisson'],
        'Hygiène et emballage': ['Hygiène', 'Emballage'],
        'Festif':               ['Volaille', 'Traiteur'],
    }
    ws_listes = wb.create_sheet("Listes")
    ws_listes.sheet_state = "hidden"
    for col_l, (fam, sfs) in enumerate(FAMILLES_SF.items(), 1):
        for row_l, sf in enumerate(sfs, 1):
            ws_listes.cell(row=row_l, column=col_l, value=sf)
        col_letter_l = ws_listes.cell(row=1, column=col_l).column_letter
        range_ref    = f"Listes!${col_letter_l}$1:${col_letter_l}${len(sfs)}"
        safe_name    = fam.replace(" ", "_").replace("é", "e").replace("è", "e").replace("ê", "e").replace("î", "i").replace("ô", "o").replace("â", "a").replace("û", "u")
        wb.defined_names[safe_name] = DefinedName(safe_name, attr_text=range_ref)

    # Colonne K — sous_famille : liste dépendante de la famille via INDIRECT
    sf_col    = next(i for i, (k, *_rest) in enumerate(colonnes, 1) if k == "sous_famille")
    sf_letter = ws.cell(row=1, column=sf_col).column_letter
    dv_sf = DataValidation(
        type="list",
        formula1=f'INDIRECT(SUBSTITUTE(SUBSTITUTE(SUBSTITUTE({fam_letter}5,"é","e"),"è","e")," ","_"))',
        allow_blank=True, showErrorMessage=False,
    )
    dv_sf.promptTitle = "Sous-famille"
    dv_sf.prompt = "Choisissez d'abord une famille (colonne Famille)"
    ws.add_data_validation(dv_sf)
    dv_sf.add(f"{sf_letter}5:{sf_letter}500")

    # Masquer la colonne L (dlc_type) — avancé, rarement saisi manuellement
    for hidden_key in ("dlc_type",):
        hidden_col = next(i for i, (k, *_rest) in enumerate(colonnes, 1) if k == hidden_key)
        hidden_letter = ws.cell(row=1, column=hidden_col).column_letter
        ws.column_dimensions[hidden_letter].hidden = True

    # --- Colonnes F et G bloquées si E = kg (validation custom) ---
    # Excel évalue la formule sur la cellule cible : autorisé seulement si E de la même ligne = "colis"
    for blocked_key in ("qte_par_colis", "poids_unitaire_kg"):
        b_col = next(i for i, (k, *_rest) in enumerate(colonnes, 1) if k == blocked_key)
        b_letter = ws.cell(row=1, column=b_col).column_letter
        dv_block = DataValidation(
            type="custom",
            formula1=f'=EXACT(E5,"colis")',
            allow_blank=True,
            showErrorMessage=True,
            errorTitle="Colonne non applicable",
            error='Cette colonne n\'est à remplir que si "Prix au" (colonne E) vaut "colis". Laissez vide pour un produit au kilo.',
        )
        dv_block.showInputMessage = True
        dv_block.promptTitle = "Au kilo ?"
        dv_block.prompt = "Laisser vide si le prix est au kilo (colonne E = kg)."
        ws.add_data_validation(dv_block)
        dv_block.add(f"{b_letter}5:{b_letter}500")


    # --- Onglet « Mode d'emploi » -------------------------------------------
    guide = wb.create_sheet("Mode d'emploi")
    guide.column_dimensions["A"].width = 100
    title_fill  = PatternFill("solid", fgColor="2D7D46")
    section_fill = PatternFill("solid", fgColor="E8F5E9")
    ex_fill2    = PatternFill("solid", fgColor="FFF8E1")

    lignes_guide = [
        # (texte, gras, couleur_texte, couleur_fond, taille)
        ("COMMENT REMPLIR CE CATALOGUE — MODE D'EMPLOI", True,  "FFFFFF", "2D7D46", 13),
        ("", False, "333333", None, 11),
        ("VUE D'ENSEMBLE", True, "2D7D46", "E8F5E9", 11),
        ("• Ce fichier contient 2 onglets : « Catalogue » (vos données) et ce mode d'emploi.", False, "333333", "E8F5E9", 11),
        ("• Une ligne = un produit. Commencez à saisir à partir de la LIGNE 5 de l'onglet « Catalogue ».", False, "333333", "E8F5E9", 11),
        ("• Les lignes 3 et 4 sont des exemples — vous pouvez les écraser ou les supprimer.", False, "333333", "E8F5E9", 11),
        ("• Les colonnes marquées OBLIGATOIRE doivent être remplies, les autres sont facultatives.", False, "333333", "E8F5E9", 11),
        ("", False, "333333", None, 11),
        ("COLONNE PAR COLONNE", True, "2D7D46", None, 12),
        ("", False, "333333", None, 11),
        ("1. Fournisseur  [OBLIGATOIRE]", True, "2D5A3A", None, 11),
        ("   Le nom exact de votre société, tel qu'il est enregistré dans notre système.", False, "333333", None, 11),
        ("   Exemple : « Boucherie Martin »", False, "8A6D3B", "FFF8E1", 10),
        ("", False, "333333", None, 11),
        ("2. Code article  [OBLIGATOIRE]", True, "2D5A3A", None, 11),
        ("   Votre référence interne du produit. Doit être unique par fournisseur.", False, "333333", None, 11),
        ("   Exemples : « CARC-BF », « STK-185 », « PORC-ECH-001 »", False, "8A6D3B", "FFF8E1", 10),
        ("", False, "333333", None, 11),
        ("3. Désignation  [OBLIGATOIRE]", True, "2D5A3A", None, 11),
        ("   Libellé complet et lisible du produit.", False, "333333", None, 11),
        ("   Exemples : « Carcasse bœuf », « Steak haché 185g », « Épaule d'agneau »", False, "8A6D3B", "FFF8E1", 10),
        ("", False, "333333", None, 11),
        ("4. Prix achat HT (€)  [OBLIGATOIRE]", True, "2D5A3A", None, 11),
        ("   Le prix hors-taxe. ATTENTION : ce prix est-il AU KILO ou AU COLIS ?", False, "333333", None, 11),
        ("   C'est la colonne suivante (« Prix au ») qui le précise.", False, "333333", None, 11),
        ("   Exemples : 9.70  (au kilo)  |  18.00  (au colis)", False, "8A6D3B", "FFF8E1", 10),
        ("", False, "333333", None, 11),
        ("5. Prix au (kg / colis)  [OBLIGATOIRE] — LA COLONNE CLÉ", True, "C0392B", None, 11),
        ("   Écrivez exactement « kg » ou « colis » (liste déroulante disponible) :", False, "333333", None, 11),
        ("     • kg    → le prix de la colonne 4 est le prix d'UN KILO.", False, "333333", None, 11),
        ("     • colis → le prix de la colonne 4 est le prix d'UN COLIS entier (ou d'une pièce).", False, "333333", None, 11),
        ("", False, "333333", None, 11),
        ("6. Qté par colis  [si prix au colis]", True, "2D5A3A", None, 11),
        ("   Nombre de pièces contenues dans un colis.", False, "333333", None, 11),
        ("   → Laisser VIDE si le prix est au kilo.", False, "333333", None, 11),
        ("   Exemple : 10  (un carton de 10 steaks)", False, "8A6D3B", "FFF8E1", 10),
        ("", False, "333333", None, 11),
        ("7. Poids unitaire (kg)  [si prix au colis]", True, "2D5A3A", None, 11),
        ("   Poids d'UNE SEULE pièce, en kilos. Utilisez un point comme séparateur décimal.", False, "333333", None, 11),
        ("   → Laisser VIDE si le prix est au kilo.", False, "333333", None, 11),
        ("   Exemples : 0.185  (185 g)  |  2.500  (2,5 kg)  |  0.350  (350 g)", False, "8A6D3B", "FFF8E1", 10),
        ("   Note : la virgule est aussi acceptée (0,185 fonctionne).", False, "888888", None, 10),
        ("", False, "333333", None, 11),
        ("8. TVA (%)  [OBLIGATOIRE]", True, "2D5A3A", None, 11),
        ("   5.5  pour la viande, charcuterie et produits alimentaires de base.", False, "333333", None, 11),
        ("   20   pour tout le reste (emballages, produits d'hygiène, etc.).", False, "333333", None, 11),
        ("", False, "333333", None, 11),
        ("9. Unités de commande  [facultatif, défaut = tout autorisé]", True, "2D5A3A", None, 11),
        ("   Indique quelles unités le fournisseur accepte en commande.", False, "333333", None, 11),
        ("   Saisir une ou plusieurs valeurs séparées par des virgules parmi : kg, piece, colis", False, "333333", None, 11),
        ("   Laisser vide = toutes les unités sont autorisées (équivalent à « kg,piece,colis »).", False, "333333", None, 11),
        ("   Exemples :", False, "333333", None, 11),
        ("   « colis »          → fournisseur vend uniquement au colis entier (commande à la pièce interdite)", False, "8A6D3B", "FFF8E1", 10),
        ("   « kg,colis »       → fournisseur vend au kilo ou au colis, mais pas à la pièce", False, "8A6D3B", "FFF8E1", 10),
        ("   « kg,piece,colis » → toutes les conversions autorisées (ou laisser vide)", False, "8A6D3B", "FFF8E1", 10),
        ("", False, "333333", None, 11),
        ("10. Famille  [facultatif]", True, "2D5A3A", None, 11),
        ("    Catégorie principale du produit (liste déroulante) :", False, "333333", None, 11),
        ("    Viande | Charcuterie | Traiteur | Aide culinaire | Hygiène et emballage | Festif", False, "8A6D3B", "FFF8E1", 10),
        ("", False, "333333", None, 11),
        ("11. Sous-famille  [facultatif]", True, "2D5A3A", None, 11),
        ("    Sous-catégorie selon la famille choisie.", False, "333333", None, 11),
        ("    Exemples pour Viande : Boeuf | Veau | Agneau | Porc | Volaille | Cheval", False, "8A6D3B", "FFF8E1", 10),
        ("    Exemples pour Charcuterie : Saucisse | Jambon | Pâté | Rillettes", False, "8A6D3B", "FFF8E1", 10),
        ("", False, "333333", None, 11),
        ("12. Type de DLC  [facultatif, défaut = dlc]", True, "2D5A3A", None, 11),
        ("    Indique comment la date de consommation est gérée pour ce produit :", False, "333333", None, 11),
        ("    • dlc           → Date Limite de Consommation classique (étiquette apposée).", False, "333333", None, 11),
        ("    • date_abattage → Produit carcasse : la date est celle de l'abattage (tracé par lot).", False, "333333", None, 11),
        ("    • no_dlc        → Produit sans DLC (ex : emballage, sel, épice...).", False, "333333", None, 11),
        ("", False, "333333", None, 11),
        ("EXEMPLES COMPLETS", True, "2D7D46", "E8F5E9", 12),
        ("", False, "333333", None, 11),
        ("Exemple A — Carcasse bœuf vendue AU KILO :", True, "2D5A3A", None, 11),
        ("   Fournisseur=Boucherie Martin | Code=CARC-BF | Désignation=Carcasse bœuf", False, "8A6D3B", "FFF8E1", 10),
        ("   Prix=9.70 | Prix au=kg | Qté colis=(vide) | Poids unitaire=(vide)", False, "8A6D3B", "FFF8E1", 10),
        ("   TVA=5.5 | Unités=kg,piece,colis | Famille=Viande | Sous-famille=Boeuf | DLC=date_abattage", False, "8A6D3B", "FFF8E1", 10),
        ("", False, "333333", None, 11),
        ("Exemple B — Steaks hachés vendus AU COLIS (carton de 10 × 185 g), commande au colis uniquement :", True, "2D5A3A", None, 11),
        ("   Fournisseur=Boucherie Martin | Code=STK-185 | Désignation=Steak haché 185g", False, "8A6D3B", "FFF8E1", 10),
        ("   Prix=18.00 | Prix au=colis | Qté colis=10 | Poids unitaire=0.185", False, "8A6D3B", "FFF8E1", 10),
        ("   TVA=5.5 | Unités=colis | Famille=Viande | Sous-famille=Boeuf | DLC=dlc", False, "8A6D3B", "FFF8E1", 10),
        ("   → Poids total du colis calculé automatiquement : 10 × 0,185 = 1,85 kg", False, "555555", None, 10),
        ("   → Unités=colis : seule la commande au colis entier est autorisée pour ce fournisseur", False, "555555", None, 10),
        ("", False, "333333", None, 11),
        ("QUESTIONS FRÉQUENTES", True, "2D7D46", None, 12),
        ("", False, "333333", None, 11),
        ("Q : Mon produit est une pièce unique (ex : épaule entière à 12 €). Comment le saisir ?", True, "2D5A3A", None, 11),
        ("R : Prix au = « colis », Qté par colis = 1, Poids unitaire = poids moyen de la pièce.", False, "333333", None, 11),
        ("", False, "333333", None, 11),
        ("Q : J'ai des produits sans poids fixe (ex : pièces au kilo variable). Comment faire ?", True, "2D5A3A", None, 11),
        ("R : Utilisez « kg » comme format de prix. Les colonnes Qté et Poids unitaire restent vides.", False, "333333", None, 11),
        ("", False, "333333", None, 11),
        ("Q : La colonne « Poids total colis » est calculée — que dois-je saisir ?", True, "2D5A3A", None, 11),
        ("R : Rien. Elle est calculée automatiquement à l'import (Qté × Poids unitaire). Laissez-la vide.", False, "333333", None, 11),
        ("", False, "333333", None, 11),
        ("Merci ! En cas de doute, contactez-nous — nous vous aiderons à compléter le fichier.", True, "2D7D46", "E8F5E9", 11),
    ]

    for i, row_data in enumerate(lignes_guide, 1):
        txt, bold, color, bg, size = row_data
        c = guide.cell(row=i, column=1, value=txt)
        c.font = Font(bold=bold, size=size, color=color)
        c.alignment = Alignment(wrap_text=True, vertical="top")
        if bg:
            c.fill = PatternFill("solid", fgColor=bg)
        guide.row_dimensions[i].height = 18 if txt else 8

    wb.active = wb.sheetnames.index("Catalogue")

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": "attachment; filename=template_catalogue_fournisseur.xlsx"}
    )


@router.post("/catalogue/import")
async def import_catalogue(fichier: bytes = None):
    """Import Excel catalogue fournisseur — voir /catalogue/template pour le format."""
    raise HTTPException(501, "Utiliser POST multipart/form-data avec champ 'fichier'")


@router.post("/catalogue/import/xlsx", status_code=200)
async def import_catalogue_xlsx(fichier: bytes):
    from fastapi import UploadFile, File
    raise HTTPException(501, "Route implémentée via form upload — voir import_catalogue_form")


from fastapi import UploadFile, File

@router.post("/catalogue/import/upload", status_code=200)
async def import_catalogue_upload(fichier: UploadFile = File(...), _=Depends(require_admin)):
    """Import Excel catalogue fournisseur."""
    try:
        import openpyxl
    except ImportError:
        raise HTTPException(500, "openpyxl requis")

    content = await fichier.read()
    wb = openpyxl.load_workbook(io.BytesIO(content))
    # L'onglet de données s'appelle "Catalogue" dans le template ; sinon onglet actif.
    ws = wb["Catalogue"] if "Catalogue" in wb.sheetnames else wb.active

    # Correspondance libellé lisible (template fournisseur) → clé technique.
    # On accepte aussi directement les clés techniques (anciens exports).
    LIBELLE_VERS_CLE = {
        "fournisseur": "fournisseur_nom",
        "code article": "code_article",
        "désignation": "designation", "designation": "designation",
        "prix achat ht (€)": "prix_achat_ht", "prix achat ht": "prix_achat_ht",
        "prix au (kg / colis)": "format_prix", "prix au": "format_prix",
        "qté par colis": "qte_par_colis", "qte par colis": "qte_par_colis",
        "poids unitaire (kg)": "poids_unitaire_kg", "poids unitaire": "poids_unitaire_kg",
        "poids total colis (kg)": "poids_colis_kg",
        "tva (%)": "tva_percent", "tva": "tva_percent",
        "conditionnement (texte libre)": "conditionnement", "conditionnement": "conditionnement",
        "unités de commande": "unites_autorisees", "unites de commande": "unites_autorisees",
        "unites_autorisees": "unites_autorisees",
        "famille": "famille",
        "sous-famille": "sous_famille", "sous famille": "sous_famille", "sous_famille": "sous_famille",
        "type de dlc": "dlc_type", "type dlc": "dlc_type",
    }

    def _cle(libelle):
        l = libelle.strip().lower()
        return LIBELLE_VERS_CLE.get(l, l)  # libellé connu → clé, sinon tel quel

    headers = [_cle(str(ws.cell(row=1, column=c).value or "")) for c in range(1, ws.max_column + 1)]
    required = {"fournisseur_nom", "code_article", "designation", "prix_achat_ht"}
    missing = required - set(headers)
    if missing:
        raise HTTPException(400, f"Colonnes manquantes : {missing}")

    def col(row, name):
        idx = headers.index(name) + 1
        v = ws.cell(row=row, column=idx).value
        return str(v).strip() if v is not None else ""

    stats = {"crees": 0, "mis_a_jour": 0, "erreurs": []}

    # Lignes 1=en-têtes, 2=notes, 3-4=exemples → vraies données à partir de la ligne 5.
    # On saute aussi toute ligne d'exemple résiduelle laissée par le fournisseur.
    EXEMPLES_CODES = {"carc-bf", "stk-185"}

    async with get_db() as db:
        # Nouveau tarif importé → propositions de prix de vente pour les produits dont
        # le coût de l'achat de référence change (photo de tous les coûts avant import).
        from src.prix_vente import photo_couts_avant, propager_variations_cout
        couts_avant = await photo_couts_avant(db, tous=True)
        for row_num in range(5, ws.max_row + 1):
            nom_fourn = col(row_num, "fournisseur_nom")
            code = col(row_num, "code_article")
            if not nom_fourn or not code:
                continue
            # Ignorer une ligne d'exemple que le fournisseur aurait laissée en place
            if code.strip().lower() in EXEMPLES_CODES and nom_fourn.strip().lower() == "boucherie martin":
                continue

            # Trouver le fournisseur
            cur = await db.execute(
                "SELECT id FROM fournisseurs WHERE boutique_id = 1 AND LOWER(TRIM(nom)) = LOWER(TRIM(?))",
                (nom_fourn,)
            )
            fourn = await cur.fetchone()
            if not fourn:
                stats["erreurs"].append(f"Ligne {row_num} : fournisseur '{nom_fourn}' introuvable")
                continue

            designation = col(row_num, "designation")
            try:
                prix = float(col(row_num, "prix_achat_ht") or 0)
            except ValueError:
                stats["erreurs"].append(f"Ligne {row_num} : prix invalide")
                continue

            tva_raw = col(row_num, "tva_percent") if "tva_percent" in headers else "5.5"
            try:
                tva = float(tva_raw or 5.5)
            except ValueError:
                tva = 5.5

            format_prix       = _normaliser_format_prix(col(row_num, "format_prix")) if "format_prix" in headers else "kg"
            conditionnement   = col(row_num, "conditionnement")   if "conditionnement"   in headers else None
            unites_autorisees = col(row_num, "unites_autorisees") if "unites_autorisees" in headers else None
            famille           = col(row_num, "famille")           if "famille"           in headers else None
            sous_famille    = col(row_num, "sous_famille")    if "sous_famille"    in headers else None
            dlc_type        = col(row_num, "dlc_type")        if "dlc_type"        in headers else "dlc"

            def _num(name):
                """Lit une cellule numérique optionnelle (qte/poids), '' → None."""
                if name not in headers:
                    return None
                raw = col(row_num, name).replace(",", ".")  # tolère la virgule décimale
                if not raw:
                    return None
                try:
                    return float(raw)
                except ValueError:
                    return None

            qte_par_colis     = _num("qte_par_colis")
            poids_unitaire_kg = _num("poids_unitaire_kg")
            poids_colis_kg    = _calc_poids_colis_kg(qte_par_colis, poids_unitaire_kg)

            # UPSERT
            cur2 = await db.execute(
                "SELECT id FROM catalogue_fournisseur WHERE fournisseur_id = ? AND code_article = ?",
                (fourn["id"], code)
            )
            existing = await cur2.fetchone()
            if existing:
                await db.execute(
                    """UPDATE catalogue_fournisseur
                       SET designation=?, prix_achat_ht=?, format_prix=?,
                           qte_par_colis=?, poids_unitaire_kg=?, poids_colis_kg=?,
                           tva_percent=?, conditionnement=?, unites_autorisees=?,
                           famille=?, sous_famille=?, dlc_type=?, date_maj=CURRENT_TIMESTAMP
                       WHERE id=?""",
                    (designation, prix, format_prix,
                     qte_par_colis, poids_unitaire_kg, poids_colis_kg,
                     tva, conditionnement or None, unites_autorisees or None,
                     famille or None, sous_famille or None,
                     dlc_type or "dlc", existing["id"])
                )
                stats["mis_a_jour"] += 1
            else:
                await db.execute(
                    """INSERT INTO catalogue_fournisseur
                       (fournisseur_id, code_article, designation, prix_achat_ht, format_prix,
                        qte_par_colis, poids_unitaire_kg, poids_colis_kg, tva_percent, conditionnement,
                        unites_autorisees, famille, sous_famille, dlc_type)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (fourn["id"], code, designation, prix, format_prix,
                     qte_par_colis, poids_unitaire_kg, poids_colis_kg,
                     tva, conditionnement or None, unites_autorisees or None,
                     famille or None, sous_famille or None,
                     dlc_type or "dlc")
                )
                stats["crees"] += 1

        await db.commit()
        stats["propositions_prix_vente"] = len(
            await propager_variations_cout(db, couts_avant, origine="import_achat")
        )

    return stats


@router.get("/catalogue/recherche")
async def rechercher_catalogue(fournisseur_id: int, q: str = "", limite: int = 20):
    """Recherche d'articles du catalogue d'un fournisseur, pour rattacher une ligne
    facture à la main. Classement : correspondance texte, puis FRÉQUENCE DE RÉCEPTION
    sur 6 mois — « on commande toujours la même chose », donc l'article reçu 18 fois
    doit arriver avant celui reçu une fois. Sans terme de recherche, renvoie
    directement les plus reçus.

    (Déclarée AVANT /catalogue/{article_id} : FastAPI résout dans l'ordre, une route
    littérale placée après serait capturée par le paramètre de chemin.)"""
    async with get_db() as db:
        cur = await db.execute(
            "SELECT id FROM fournisseurs WHERE id = ? AND boutique_id = 1", (fournisseur_id,)
        )
        if not await cur.fetchone():
            raise HTTPException(404, "Fournisseur introuvable")

        articles = await db.execute_fetchall(
            """SELECT id, code_article, designation, prix_achat_ht, famille,
                      sous_famille, actif
               FROM catalogue_fournisseur WHERE fournisseur_id = ?""",
            (fournisseur_id,),
        )
        freq = await _frequences_reception(db, fournisseur_id)
        terme = (q or "").strip()
        tokens = _normaliser_texte(terme)

        resultats = []
        for a in articles:
            item = dict(a)
            item["nb_receptions_6mois"] = freq.get(a["id"], 0)
            if terme:
                tokens_art = _normaliser_texte(a["designation"] or "")
                code_norm = set(_cles_code_article(a["code_article"]))
                correspond = (
                    bool(tokens and tokens <= tokens_art)
                    or bool(code_norm & set(_cles_code_article(terme)))
                    or terme.lower() in (a["designation"] or "").lower()
                    or terme.lower() in (a["code_article"] or "").lower()
                )
                if not correspond:
                    continue
                item["similarite"] = round(_similarite(terme, a["designation"] or ""), 3)
            else:
                item["similarite"] = 0.0
            resultats.append(item)

        resultats.sort(key=lambda r: (-r["similarite"], -r["nb_receptions_6mois"],
                                      r["designation"] or ""))
        return {"fournisseur_id": fournisseur_id, "q": terme,
                "nb": len(resultats), "articles": resultats[:limite]}


@router.get("/catalogue/variations-prix")
async def variations_prix_catalogue(
    jours: int = Query(30, ge=1, le=3650),
    fournisseur_id: Optional[int] = Query(None),
):
    """Vue d'ensemble des variations de prix d'achat sur une période (€/kg).

    Pour chaque article ayant au moins 2 prix constatés dans la fenêtre `jours`,
    compare le PREMIER et le DERNIER prix constaté de la période et renvoie la
    variation %. Pour un article reçu UNE SEULE fois dans la fenêtre, on compare
    la réception au PRIX DE RÉFÉRENCE catalogue de l'époque (prix_kg_precedent) :
    la variation est ainsi visible dès la 1re livraison, sans attendre une 2e
    réception (marquée `base_reference=True`). Tri par ampleur de variation
    décroissante (hausses fortes en haut). Sert la vue « Variations de prix » du
    catalogue (pas de clic article par article). Réutilise historique_prix_achat :
    les prix_kg y sont déjà normalisés au moment du constat, aucune reconversion.

    ⚠️ Cette route STATIQUE doit rester déclarée AVANT `/catalogue/{article_id}`
    (route dynamique une seule segment) sinon FastAPI parse « variations-prix »
    comme un article_id → 422.
    """
    borne = (date.today() - timedelta(days=jours)).isoformat()
    async with get_db() as db:
        cur = await db.execute(
            """
            SELECT h.catalogue_fournisseur_id AS cat_id,
                   cf.designation, cf.code_article, cf.fournisseur_id,
                   f.nom AS fournisseur_nom,
                   h.date_constat, h.prix_kg, h.prix_kg_precedent, h.applique_au_catalogue
            FROM historique_prix_achat h
            JOIN catalogue_fournisseur cf ON cf.id = h.catalogue_fournisseur_id
            LEFT JOIN fournisseurs f ON f.id = cf.fournisseur_id
            WHERE h.date_constat >= ?
              AND h.prix_kg IS NOT NULL
              AND (? IS NULL OR cf.fournisseur_id = ?)
            ORDER BY h.catalogue_fournisseur_id, h.date_constat ASC, h.id ASC
            """,
            (borne, fournisseur_id, fournisseur_id),
        )
        rows = [dict(r) for r in await cur.fetchall()]

    # Regroupe les points par article (déjà triés date ASC par la requête).
    par_article: dict = {}
    for r in rows:
        par_article.setdefault(r["cat_id"], []).append(r)

    variations = []
    for cat_id, pts in par_article.items():
        if len(pts) >= 2:
            # Au moins 2 réceptions : variation premier → dernier prix constaté.
            premier = pts[0]["prix_kg"]
            dernier = pts[-1]["prix_kg"]
            if premier is None or dernier is None or premier <= 0:
                continue
            pts_courbe = pts
            base_reference = False
        else:
            # Une SEULE réception dans la fenêtre : on la compare au PRIX DE RÉFÉRENCE
            # catalogue tel qu'il était au moment de cette réception (prix_kg_precedent),
            # pour rendre visible une variation dès la 1re livraison (ex. 12,80 → 11,11)
            # sans attendre une 2e réception.
            obs = pts[0]
            premier = obs["prix_kg_precedent"]
            dernier = obs["prix_kg"]
            if premier is None or dernier is None or premier <= 0:
                continue
            # obs = référence (ou prix déjà répercuté au catalogue) → aucune variation à montrer.
            if round(dernier, 4) == round(premier, 4):
                continue
            base_reference = True
            # Point de départ synthétique = référence catalogue, puis l'observation réelle.
            pts_courbe = [
                {"date_constat": obs["date_constat"], "prix_kg": premier, "applique_au_catalogue": 0},
                obs,
            ]
        ecart_pct = (dernier - premier) / premier * 100
        variations.append({
            "catalogue_fournisseur_id": cat_id,
            "designation": pts[0]["designation"],
            "code_article": pts[0]["code_article"],
            "fournisseur_nom": pts[0]["fournisseur_nom"],
            "prix_kg_debut": round(premier, 4),
            "prix_kg_fin": round(dernier, 4),
            "ecart_pct": round(ecart_pct, 2),
            "nb_releves": len(pts),
            # True quand le « début » est le prix de référence catalogue (une seule réception),
            # pas un prix réellement constaté → le front l'indique (« réf. catalogue »).
            "base_reference": base_reference,
            "date_debut": pts_courbe[0]["date_constat"],
            "date_fin": pts[-1]["date_constat"],
            # Points pour la mini-sparkline (même forme que /historique-prix).
            "points": [
                {
                    "date_constat": p["date_constat"],
                    "prix_kg": p["prix_kg"],
                    "applique_au_catalogue": p["applique_au_catalogue"],
                }
                for p in pts_courbe
            ],
        })

    # Tri par ampleur de variation décroissante (les plus gros mouvements d'abord),
    # hausses et baisses confondues, les articles stables se retrouvent en bas.
    variations.sort(key=lambda v: abs(v["ecart_pct"]), reverse=True)
    return {"jours": jours, "nb_articles": len(variations), "variations": variations}


@router.get("/catalogue/{article_id}")
async def get_article(article_id: int):
    async with get_db() as db:
        cur = await db.execute(
            "SELECT c.*, f.nom AS fournisseur_nom FROM catalogue_fournisseur c JOIN fournisseurs f ON f.id = c.fournisseur_id WHERE c.id = ?",
            (article_id,)
        )
        row = await cur.fetchone()
        if not row:
            raise HTTPException(404, "Article introuvable")
        return dict(row)


@router.post("/catalogue", status_code=201)
async def create_article(body: CatalogueArticleCreate, _=Depends(require_admin)):
    async with get_db() as db:
        cur_f = await db.execute("SELECT id FROM fournisseurs WHERE id = ? AND boutique_id = 1", (body.fournisseur_id,))
        if not await cur_f.fetchone():
            raise HTTPException(404, "Fournisseur introuvable")

        cur_dup = await db.execute(
            "SELECT id FROM catalogue_fournisseur WHERE fournisseur_id = ? AND code_article = ?",
            (body.fournisseur_id, body.code_article)
        )
        if await cur_dup.fetchone():
            raise HTTPException(409, f"Code article '{body.code_article}' déjà existant pour ce fournisseur")

        format_prix = _normaliser_format_prix(body.format_prix)
        poids_colis = _calc_poids_colis_kg(body.qte_par_colis, body.poids_unitaire_kg)
        cur = await db.execute(
            """INSERT INTO catalogue_fournisseur
               (fournisseur_id, code_article, designation, prix_achat_ht, format_prix,
                qte_par_colis, poids_unitaire_kg, poids_colis_kg, tva_percent, conditionnement,
                unites_autorisees, famille, sous_famille, dlc_type, mentions)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (body.fournisseur_id, body.code_article, body.designation, body.prix_achat_ht,
             format_prix, body.qte_par_colis, body.poids_unitaire_kg,
             poids_colis, body.tva_percent, body.conditionnement,
             body.unites_autorisees or 'kg,piece,colis',
             body.famille, body.sous_famille, body.dlc_type, mentions_json(body.mentions))
        )
        await db.commit()
        cur2 = await db.execute("SELECT * FROM catalogue_fournisseur WHERE id = ?", (cur.lastrowid,))
        article = _article_lu(await cur2.fetchone())
        # Champs dérivés (mêmes règles métier que le catalogue) : la modale de liaison
        # au produit de vente s'en sert pour afficher la marge et pré-remplir le poids.
        article["prix_kg"] = _prix_kg_article(article)
        article["prix_piece"] = _prix_piece_article(article)
        return article


# Champs d'un article d'achat dont dépend le coût matière (€/kg, prix pièce).
_CHAMPS_COUT_ACHAT = {"prix_achat_ht", "format_prix", "qte_par_colis", "poids_unitaire_kg",
                      "poids_colis_kg", "famille"}


@router.put("/catalogue/{article_id}")
async def update_article(article_id: int, body: CatalogueArticleUpdate, _=Depends(require_admin)):
    async with get_db() as db:
        cur = await db.execute("SELECT * FROM catalogue_fournisseur WHERE id = ?", (article_id,))
        existing = await cur.fetchone()
        if not existing:
            raise HTTPException(404, "Article introuvable")

        fields = {k: v for k, v in body.model_dump().items() if v is not None}
        if not fields:
            raise HTTPException(400, "Aucun champ à modifier")

        if "format_prix" in fields:
            fields["format_prix"] = _normaliser_format_prix(fields["format_prix"])
        if "mentions" in fields:                  # liste → JSON en base ([] = aucune)
            fields["mentions"] = mentions_json(fields["mentions"])

        # Recalcule le poids du colis si une des deux données brutes est modifiée,
        # en repartant des valeurs existantes pour celle qui ne change pas.
        if "qte_par_colis" in fields or "poids_unitaire_kg" in fields:
            qte = fields.get("qte_par_colis", existing["qte_par_colis"])
            pu = fields.get("poids_unitaire_kg", existing["poids_unitaire_kg"])
            fields["poids_colis_kg"] = _calc_poids_colis_kg(qte, pu)

        fields["date_maj"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        set_clause = ", ".join(f"{k} = ?" for k in fields)
        values = list(fields.values()) + [article_id]
        # Un champ qui change le €/kg ou le prix pièce → propositions de prix de vente
        # pour les produits dont cet article est l'achat de référence.
        from src.prix_vente import suivre_variations_cout
        impact_cout = bool(_CHAMPS_COUT_ACHAT & set(fields))
        async with suivre_variations_cout(
            db, origine="catalogue_achat",
            catalogue_fournisseur_ids=[article_id] if impact_cout else None,
        ):
            try:
                await db.execute(f"UPDATE catalogue_fournisseur SET {set_clause} WHERE id = ?", values)
                await db.commit()
            except sqlite3.IntegrityError:
                raise HTTPException(409, "Ce code article existe déjà pour ce fournisseur")

        cur2 = await db.execute("SELECT * FROM catalogue_fournisseur WHERE id = ?", (article_id,))
        article = _article_lu(await cur2.fetchone())
        article["prix_kg"] = _prix_kg_article(article)
        article["prix_piece"] = _prix_piece_article(article)
        return article


class ReferencesMargeBody(BaseModel):
    ids: List[int]


@router.post("/catalogue/references-marge")
async def references_marge(body: ReferencesMargeBody, _=Depends(require_admin)):
    """Produits de vente (actifs) dont la marge prend un de ces articles comme achat de
    référence. Appelé AVANT de désactiver/supprimer : un article retiré en silence laissait
    la marge calculée sur un prix figé (cas Pintade / Haricot vert, 02/10/2026)."""
    if not body.ids:
        return []
    ph = ",".join("?" for _ in body.ids)
    async with get_db() as db:
        rows = await db.execute_fetchall(
            f"""SELECT gv.ligne_choisie_id AS catalogue_fournisseur_id, v.id AS catalogue_vente_id,
                       v.nom, cf.designation
                FROM comparatif_groupe_vente gv
                JOIN catalogue_vente v ON v.id = gv.catalogue_vente_id
                JOIN catalogue_fournisseur cf ON cf.id = gv.ligne_choisie_id
                WHERE gv.ligne_choisie_id IN ({ph}) AND v.actif = 1 AND v.boutique_id = 1
                ORDER BY cf.designation, v.nom""",
            body.ids,
        )
    return [dict(r) for r in rows]


@router.delete("/catalogue/{article_id}", status_code=200)
async def delete_article(article_id: int, permanent: bool = Query(False), _=Depends(require_admin)):
    async with get_db() as db:
        if permanent:
            # Couper les liens FK avant suppression (les lignes historiques restent, juste délié)
            await db.execute(
                "UPDATE commande_lignes SET catalogue_fournisseur_id = NULL WHERE catalogue_fournisseur_id = ?",
                (article_id,)
            )
            await db.execute(
                "UPDATE reception_lignes SET catalogue_fournisseur_id = NULL WHERE catalogue_fournisseur_id = ?",
                (article_id,)
            )
            await db.execute("DELETE FROM catalogue_fournisseur WHERE id = ?", (article_id,))
        else:
            await db.execute("UPDATE catalogue_fournisseur SET actif = 0 WHERE id = ?", (article_id,))
        await db.commit()
    return {"ok": True}


# ---------------------------------------------------------------------------
# Commandes
# ---------------------------------------------------------------------------

async def _generer_numero_commande(db) -> str:
    """Numéro du jour au format CMD-AAAAMMJJ-NNN.

    Le rang vient du plus grand suffixe déjà attribué aujourd'hui, et non d'un
    COUNT(*) : supprimer une commande du jour faisait retomber la numérotation
    sur un numéro existant, or la colonne numero_commande est UNIQUE — la
    génération partait alors en 500 pour le reste de la journée.
    """
    prefixe = f"CMD-{date.today().strftime('%Y%m%d')}-"
    cur = await db.execute(
        "SELECT numero_commande FROM commandes WHERE numero_commande LIKE ?",
        (prefixe + "%",)
    )
    rang = 0
    for row in await cur.fetchall():
        suffixe = (row["numero_commande"] or "")[len(prefixe):]
        if suffixe.isdigit():
            rang = max(rang, int(suffixe))
    return f"{prefixe}{rang + 1:03d}"


async def _recalculer_total(db, commande_id: int):
    cur = await db.execute(
        "SELECT COALESCE(SUM(montant_ht), 0) FROM commande_lignes WHERE commande_id = ?",
        (commande_id,)
    )
    total = (await cur.fetchone())[0]
    await db.execute("UPDATE commandes SET montant_total_ht = ? WHERE id = ?", (total, commande_id))


@router.get("/commandes")
async def get_commandes(
    fournisseur_id: Optional[int] = Query(None),
    statut: Optional[str] = Query(None),
    limit: int = Query(50),
    non_liee: bool = Query(False),
):
    async with get_db() as db:
        sql = """
            SELECT c.*, f.nom AS fournisseur_nom, f.email_commercial,
                   p.prenom AS personnel_prenom
            FROM commandes c
            JOIN fournisseurs f ON f.id = c.fournisseur_id
            LEFT JOIN personnel p ON p.id = c.personnel_id
            WHERE c.boutique_id = 1
        """
        params = []
        if fournisseur_id:
            sql += " AND c.fournisseur_id = ?"
            params.append(fournisseur_id)
        if statut:
            sql += " AND c.statut = ?"
            params.append(statut)
        if non_liee:
            # Une commande n'est masquée que si elle est liée à une réception
            # CLÔTURÉE. Tant que la réception liée est 'en_cours' (fiche créée puis
            # abandonnée sans clôture), la commande reste sélectionnable — sinon
            # elle se retrouve piégée à une réception fantôme (ni au stock, ni en
            # attente, ni livrée).
            sql += """ AND NOT EXISTS (
                SELECT 1 FROM commande_receptions_mapping m
                JOIN receptions r ON r.id = m.reception_id
                WHERE m.commande_id = c.id AND r.statut = 'cloturee'
            )"""
        sql += " ORDER BY c.date_commande DESC LIMIT ?"
        params.append(limit)
        cur = await db.execute(sql, params)
        commandes = [dict(r) for r in await cur.fetchall()]

        # Ajouter le nombre de lignes pour chaque commande
        for cmd in commandes:
            cur2 = await db.execute(
                "SELECT COUNT(*) FROM commande_lignes WHERE commande_id = ?", (cmd["id"],)
            )
            cmd["nb_lignes"] = (await cur2.fetchone())[0]

        return commandes


@router.get("/commandes/{commande_id}")
async def get_commande(commande_id: int):
    async with get_db() as db:
        cur = await db.execute(
            """SELECT c.*, f.nom AS fournisseur_nom, f.email_commercial, f.telephone, f.adresse,
                      p.prenom AS personnel_prenom
               FROM commandes c
               JOIN fournisseurs f ON f.id = c.fournisseur_id
               LEFT JOIN personnel p ON p.id = c.personnel_id
               WHERE c.id = ?""",
            (commande_id,)
        )
        commande = await cur.fetchone()
        if not commande:
            raise HTTPException(404, "Commande introuvable")
        result = dict(commande)

        cur2 = await db.execute(
            """SELECT cl.*, cf.dlc_type AS dlc_type, cf.tva_percent AS tva_percent
               FROM commande_lignes cl
               LEFT JOIN catalogue_fournisseur cf ON cf.id = cl.catalogue_fournisseur_id
               WHERE cl.commande_id = ? ORDER BY cl.id""",
            (commande_id,)
        )
        result["lignes"] = [dict(r) for r in await cur2.fetchall()]

        # Réception rapprochée (mapping) + facture éventuelle — pour le bouton "Saisir la facture".
        cur3 = await db.execute(
            """SELECT reception_id FROM commande_receptions_mapping
               WHERE commande_id = ? ORDER BY date_liaison DESC LIMIT 1""",
            (commande_id,),
        )
        map_row = await cur3.fetchone()
        result["reception_id"] = map_row["reception_id"] if map_row else None

        cur4 = await db.execute(
            "SELECT id FROM factures WHERE commande_id = ? OR reception_id = ? LIMIT 1",
            (commande_id, result["reception_id"]),
        )
        fac_row = await cur4.fetchone()
        result["facture_id"] = fac_row["id"] if fac_row else None

        return result


@router.post("/commandes", status_code=201)
async def create_commande(body: CommandeCreate):
    async with get_db() as db:
        cur_f = await db.execute(
            "SELECT * FROM fournisseurs WHERE id = ? AND boutique_id = 1",
            (body.fournisseur_id,)
        )
        if not await cur_f.fetchone():
            raise HTTPException(404, "Fournisseur introuvable")

        numero = await _generer_numero_commande(db)
        date_cmd = body.date_commande or date.today().isoformat()

        cur = await db.execute(
            """INSERT INTO commandes (boutique_id, fournisseur_id, numero_commande, date_commande,
                                      date_livraison_prevue, commentaire, personnel_id)
               VALUES (1, ?, ?, ?, ?, ?, ?)""",
            (body.fournisseur_id, numero, date_cmd, body.date_livraison_prevue,
             body.commentaire, body.personnel_id)
        )
        await db.commit()
        commande_id = cur.lastrowid

        # Insérer les lignes si fournies
        for ligne in (body.lignes or []):
            montant = ligne.quantite_commandee * ligne.prix_unitaire_ht
            await db.execute(
                """INSERT INTO commande_lignes
                   (commande_id, catalogue_fournisseur_id, code_article, designation,
                    prix_unitaire_ht, quantite_commandee, unite, montant_ht, commentaire_ligne)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (commande_id, ligne.catalogue_fournisseur_id, ligne.code_article or '',
                 ligne.designation, ligne.prix_unitaire_ht, ligne.quantite_commandee,
                 ligne.unite, montant, ligne.commentaire_ligne)
            )

        await _recalculer_total(db, commande_id)
        await db.commit()

        return await get_commande(commande_id)


@router.put("/commandes/{commande_id}")
async def update_commande(commande_id: int, body: CommandeUpdate):
    async with get_db() as db:
        cur = await db.execute("SELECT * FROM commandes WHERE id = ?", (commande_id,))
        if not await cur.fetchone():
            raise HTTPException(404, "Commande introuvable")

        fields = {k: v for k, v in body.model_dump().items() if v is not None}
        if not fields:
            raise HTTPException(400, "Aucun champ à modifier")

        set_clause = ", ".join(f"{k} = ?" for k in fields)
        values = list(fields.values()) + [commande_id]
        await db.execute(f"UPDATE commandes SET {set_clause} WHERE id = ?", values)
        await db.commit()

        return await get_commande(commande_id)


@router.post("/commandes/{commande_id}/lignes", status_code=201)
async def add_ligne(commande_id: int, body: CommandeLigneCreate):
    async with get_db() as db:
        cur = await db.execute("SELECT statut FROM commandes WHERE id = ?", (commande_id,))
        cmd = await cur.fetchone()
        if not cmd:
            raise HTTPException(404, "Commande introuvable")
        if cmd["statut"] not in ("brouillon",):
            raise HTTPException(400, "Impossible de modifier une commande déjà confirmée")

        montant = body.quantite_commandee * body.prix_unitaire_ht
        cur2 = await db.execute(
            """INSERT INTO commande_lignes
               (commande_id, catalogue_fournisseur_id, code_article, designation,
                prix_unitaire_ht, quantite_commandee, unite, montant_ht, commentaire_ligne)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (commande_id, body.catalogue_fournisseur_id, body.code_article, body.designation,
             body.prix_unitaire_ht, body.quantite_commandee, body.unite, montant, body.commentaire_ligne)
        )
        await _recalculer_total(db, commande_id)
        await db.commit()

        cur3 = await db.execute("SELECT * FROM commande_lignes WHERE id = ?", (cur2.lastrowid,))
        return dict(await cur3.fetchone())


@router.put("/commandes/{commande_id}/lignes/{ligne_id}")
async def update_ligne(commande_id: int, ligne_id: int, body: CommandeLigneUpdate):
    async with get_db() as db:
        cur = await db.execute(
            "SELECT * FROM commande_lignes WHERE id = ? AND commande_id = ?",
            (ligne_id, commande_id)
        )
        ligne = await cur.fetchone()
        if not ligne:
            raise HTTPException(404, "Ligne introuvable")

        fields = {k: v for k, v in body.model_dump().items() if v is not None}
        if not fields:
            raise HTTPException(400, "Aucun champ à modifier")

        # Recalculer montant si quantité ou prix change
        qte = fields.get("quantite_commandee", ligne["quantite_commandee"])
        prix = fields.get("prix_unitaire_ht", ligne["prix_unitaire_ht"])
        fields["montant_ht"] = qte * prix

        set_clause = ", ".join(f"{k} = ?" for k in fields)
        values = list(fields.values()) + [ligne_id]
        await db.execute(f"UPDATE commande_lignes SET {set_clause} WHERE id = ?", values)
        await _recalculer_total(db, commande_id)
        await db.commit()

        cur2 = await db.execute("SELECT * FROM commande_lignes WHERE id = ?", (ligne_id,))
        return dict(await cur2.fetchone())


@router.delete("/commandes/{commande_id}/lignes/{ligne_id}", status_code=204)
async def delete_ligne(commande_id: int, ligne_id: int):
    async with get_db() as db:
        await db.execute(
            "DELETE FROM commande_lignes WHERE id = ? AND commande_id = ?",
            (ligne_id, commande_id)
        )
        await _recalculer_total(db, commande_id)
        await db.commit()


@router.delete("/commandes/{commande_id}", status_code=204)
async def delete_commande(commande_id: int):
    """Supprime une commande et toutes ses lignes (sauf si livrée)."""
    async with get_db() as db:
        cur = await db.execute("SELECT id, statut FROM commandes WHERE id = ?", (commande_id,))
        row = await cur.fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Commande introuvable")
        if row["statut"] == "livree":
            raise HTTPException(status_code=409, detail="Impossible de supprimer une commande déjà livrée")
        await db.execute("DELETE FROM commande_lignes WHERE commande_id = ?", (commande_id,))
        await db.execute("DELETE FROM commande_receptions_mapping WHERE commande_id = ?", (commande_id,))
        await db.execute("DELETE FROM commandes WHERE id = ?", (commande_id,))
        await db.commit()


class SuppressionProtegeeBody(BaseModel):
    password: str


@router.post("/commandes/{commande_id}/supprimer-protege", status_code=204)
async def supprimer_commande_protege(commande_id: int, body: SuppressionProtegeeBody, request: Request):
    """Suppression définitive d'une commande confirmée par le mot de passe
    administrateur (utilisée depuis l'écran réception, sur tablette, pour éviter
    qu'une fausse manipulation efface une commande)."""
    from src.api.routes_auth import verifier_mot_de_passe_admin
    verifier_mot_de_passe_admin(request, body.password)
    await delete_commande(commande_id)


@router.post("/commandes/{commande_id}/dupliquer", status_code=201)
async def dupliquer_commande(commande_id: int, personnel_id: Optional[int] = None):
    """Duplique une commande existante en brouillon avec les mêmes lignes."""
    async with get_db() as db:
        cur = await db.execute("SELECT * FROM commandes WHERE id = ?", (commande_id,))
        source = await cur.fetchone()
        if not source:
            raise HTTPException(404, "Commande introuvable")

        numero = await _generer_numero_commande(db)
        cur2 = await db.execute(
            """INSERT INTO commandes (boutique_id, fournisseur_id, numero_commande, date_commande,
                                      date_livraison_prevue, commentaire, personnel_id, statut)
               VALUES (1, ?, ?, ?, ?, ?, ?, 'brouillon')""",
            (source["fournisseur_id"], numero, date.today().isoformat(),
             source["date_livraison_prevue"], source["commentaire"], personnel_id or source["personnel_id"])
        )
        await db.commit()
        new_id = cur2.lastrowid

        # Copier les lignes
        cur3 = await db.execute(
            "SELECT * FROM commande_lignes WHERE commande_id = ?", (commande_id,)
        )
        lignes = await cur3.fetchall()
        for l in lignes:
            await db.execute(
                """INSERT INTO commande_lignes
                   (commande_id, catalogue_fournisseur_id, code_article, designation,
                    prix_unitaire_ht, quantite_commandee, unite, montant_ht, commentaire_ligne)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (new_id, l["catalogue_fournisseur_id"], l["code_article"], l["designation"],
                 l["prix_unitaire_ht"], l["quantite_commandee"], l["unite"], l["montant_ht"],
                 l["commentaire_ligne"])
            )

        await _recalculer_total(db, new_id)
        await db.commit()

        return await get_commande(new_id)


# ---------------------------------------------------------------------------
# Panier multi-fournisseurs
# ---------------------------------------------------------------------------

class PanierLigneCreate(BaseModel):
    catalogue_fournisseur_id: Optional[int] = None
    fournisseur_id: int
    fournisseur_nom: str
    code_article: str
    designation: str
    quantite: float
    unite: Optional[str] = "kg"
    prix_ht: float


class PanierSave(BaseModel):
    lignes: List[PanierLigneCreate]


class PanierGenerer(BaseModel):
    date_livraison_prevue: Optional[str] = None
    commentaire: Optional[str] = None


@router.get("/panier")
async def get_panier():
    async with get_db() as db:
        cur = await db.execute(
            "SELECT * FROM panier_lignes WHERE boutique_id = 1 ORDER BY fournisseur_nom, designation"
        )
        return [dict(r) for r in await cur.fetchall()]


@router.put("/panier", status_code=200)
async def save_panier(body: PanierSave):
    async with get_db() as db:
        await db.execute("DELETE FROM panier_lignes WHERE boutique_id = 1")
        for l in body.lignes:
            await db.execute(
                """INSERT INTO panier_lignes
                   (boutique_id, catalogue_fournisseur_id, fournisseur_id, fournisseur_nom,
                    code_article, designation, quantite, unite, prix_ht)
                   VALUES (1, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (l.catalogue_fournisseur_id, l.fournisseur_id, l.fournisseur_nom,
                 l.code_article, l.designation, l.quantite, l.unite, l.prix_ht)
            )
        await db.commit()
    return {"ok": True, "nb_lignes": len(body.lignes)}


@router.delete("/panier", status_code=204)
async def delete_panier():
    async with get_db() as db:
        await db.execute("DELETE FROM panier_lignes WHERE boutique_id = 1")
        await db.commit()


# ---------------------------------------------------------------------------
# Commande semi-automatique : produits de référence + suggestions
# ---------------------------------------------------------------------------
# Squelette du système de commande semi-automatique :
#   1. /panier/references  → les lignes d'achat « de référence » (⭐) arbitrées
#      dans le comparatif fournisseurs (comparatif_groupe_vente.ligne_choisie_id),
#      pour les mettre en avant dans le panier.
#   2. /panier/suggestions → moteur de suggestions basé sur la RÉCURRENCE des
#      commandes passées, avec un score de prédominance par article.

# Pondérations du score de prédominance (somme = 1). Centralisées ici pour
# pouvoir ajuster le moteur sans toucher au calcul. L'activité étant
# irrégulière (commandes du jour au lendemain), le moteur ne prédit PAS quand
# commander : il estime le BESOIN au moment où l'utilisateur ouvre le panier,
# via la consommation induite (quantités commandées ÷ durée d'activité).
SUGGESTION_POIDS_FREQUENCE = 0.60   # part des commandes contenant l'article
SUGGESTION_POIDS_BESOIN    = 0.40   # besoin estimé vs commande type
# Un article est « à commander » quand le besoin estimé atteint cette fraction
# de sa quantité moyenne de commande.
SUGGESTION_SEUIL_BESOIN = 0.5
# Durée minimale d'historique (jours) pour estimer une consommation fiable.
SUGGESTION_MIN_JOURS_CONSO = 7


@router.get("/panier/references")
async def get_panier_references():
    """Lignes d'achat de référence (⭐) choisies dans le comparatif fournisseurs.

    Une ligne catalogue peut servir de référence à plusieurs produits de vente
    (et plusieurs groupes) : on agrège par ligne d'achat.
    """
    async with get_db() as db:
        cur = await db.execute(
            """
            SELECT gv.ligne_choisie_id                  AS catalogue_fournisseur_id,
                   GROUP_CONCAT(DISTINCT g.nom)         AS groupes,
                   COUNT(gv.catalogue_vente_id)         AS nb_produits_vente
            FROM comparatif_groupe_vente gv
            JOIN comparatif_groupe g ON g.id = gv.groupe_id
            JOIN catalogue_fournisseur cf ON cf.id = gv.ligne_choisie_id
            WHERE gv.ligne_choisie_id IS NOT NULL AND g.boutique_id = 1
              AND COALESCE(cf.ref_masquee_commande, 0) = 0
            GROUP BY gv.ligne_choisie_id
            """
        )
        return [dict(r) for r in await cur.fetchall()]


class RefMasqueeBody(BaseModel):
    masquee: bool


@router.put("/panier/references/{catalogue_id}")
async def masquer_reference_commande(catalogue_id: int, body: RefMasqueeBody):
    """Cache (ou remet) l'étoile ⭐ d'un article dans la page Commandes.

    Ne modifie PAS le comparatif : la ligne de référence reste celle utilisée
    pour les calculs de marge."""
    async with get_db() as db:
        cur = await db.execute(
            "UPDATE catalogue_fournisseur SET ref_masquee_commande = ? WHERE id = ?",
            (1 if body.masquee else 0, catalogue_id),
        )
        if cur.rowcount == 0:
            raise HTTPException(404, "Article introuvable")
        await db.commit()
    return {"ok": True, "catalogue_fournisseur_id": catalogue_id, "masquee": body.masquee}


async def _calculer_suggestions(db, date_debut: date, fenetre_jours: int):
    """Métriques de récurrence + score de prédominance par article catalogue.

    Partagé entre /panier/suggestions et /panier/cadencier. Ne considère que
    les commandes réellement passées (confirmées ou livrées — les brouillons
    et annulées sont du bruit) depuis date_debut, les articles actifs, et
    exclut la prestation désossage (gérée automatiquement).

    Retourne (suggestions triées par score décroissant, nb_commandes_total,
    occurrences par article : {catalogue_id: [{date_commande, quantite_commandee,
    unite, commande_id}, …]}).
    """
    cur = await db.execute(
        """
        SELECT cl.catalogue_fournisseur_id,
               c.id AS commande_id,
               c.date_commande,
               cl.quantite_commandee,
               cl.unite
        FROM commande_lignes cl
        JOIN commandes c ON c.id = cl.commande_id
        JOIN catalogue_fournisseur cf ON cf.id = cl.catalogue_fournisseur_id
        WHERE c.boutique_id = 1
          AND c.statut IN ('confirmee', 'livree')
          AND c.date_commande >= ?
          AND cl.catalogue_fournisseur_id IS NOT NULL
          AND cf.actif = 1
          AND cf.code_article != ?
        ORDER BY cl.catalogue_fournisseur_id, c.date_commande
        """,
        (date_debut.isoformat(), CODE_PREST_DESOSSAGE),
    )
    lignes = [dict(r) for r in await cur.fetchall()]

    # Nombre total de commandes passées de la fenêtre, pour normaliser la
    # fréquence : un article présent dans toutes les commandes → 1.0.
    cur_n = await db.execute(
        """SELECT COUNT(*) AS n FROM commandes
           WHERE boutique_id = 1 AND statut IN ('confirmee', 'livree')
             AND date_commande >= ?""",
        (date_debut.isoformat(),),
    )
    nb_commandes_total = (await cur_n.fetchone())["n"]

    # Nombre de commandes PAR FOURNISSEUR : la fréquence d'un article se mesure
    # sur les commandes de SON fournisseur. (Avant : sur toutes les commandes, un
    # article présent dans 100 % des commandes Saveurs n'avait que 33 % si
    # Elivia était commandé deux fois plus souvent — audit du 15/11/2026.)
    cur_nf = await db.execute(
        """SELECT fournisseur_id, COUNT(*) AS n FROM commandes
           WHERE boutique_id = 1 AND statut IN ('confirmee', 'livree')
             AND date_commande >= ?
           GROUP BY fournisseur_id""",
        (date_debut.isoformat(),),
    )
    nb_cmd_par_fourn = {r["fournisseur_id"]: r["n"] for r in await cur_nf.fetchall()}

    # Lignes de référence du comparatif (⭐) pour marquage.
    cur_ref = await db.execute(
        """SELECT DISTINCT gv.ligne_choisie_id AS id
           FROM comparatif_groupe_vente gv
           JOIN comparatif_groupe g ON g.id = gv.groupe_id
           JOIN catalogue_fournisseur cf ON cf.id = gv.ligne_choisie_id
           WHERE gv.ligne_choisie_id IS NOT NULL AND g.boutique_id = 1
             AND COALESCE(cf.ref_masquee_commande, 0) = 0"""
    )
    refs = {r["id"] for r in await cur_ref.fetchall()}

    # Infos catalogue pour l'affichage et les filtres (famille / sous-famille).
    cat_ids = {l["catalogue_fournisseur_id"] for l in lignes}
    cat = {}
    if cat_ids:
        placeholders = ",".join("?" * len(cat_ids))
        cur_c = await db.execute(
            f"""SELECT c.id, c.code_article, c.designation, c.fournisseur_id,
                       c.famille, c.sous_famille, f.nom AS fournisseur_nom
                FROM catalogue_fournisseur c
                JOIN fournisseurs f ON f.id = c.fournisseur_id
                WHERE c.id IN ({placeholders})""",
            list(cat_ids),
        )
        cat = {r["id"]: dict(r) for r in await cur_c.fetchall()}

    # Agrégation par article (en Python : intervalles + unité dominante).
    from collections import defaultdict
    par_article = defaultdict(list)
    for l in lignes:
        par_article[l["catalogue_fournisseur_id"]].append(l)

    aujourd_hui = date.today()
    suggestions = []
    for cat_id, occ in par_article.items():
        a = cat.get(cat_id)
        if not a:
            continue

        # Dates de commande distinctes (un article 2× dans la même commande ou
        # le même jour compte une fois pour la récurrence). Déjà triées par SQL.
        dates = sorted({date.fromisoformat(o["date_commande"][:10]) for o in occ})
        nb_cmd = len({o["commande_id"] for o in occ})
        derniere = dates[-1]
        jours_depuis = (aujourd_hui - derniere).days

        # Récurrence : intervalle moyen entre deux commandes successives.
        intervalle_moyen = None
        if len(dates) >= 2:
            ecarts = [(d2 - d1).days for d1, d2 in zip(dates, dates[1:])]
            intervalle_moyen = round(sum(ecarts) / len(ecarts), 1)

        # Quantités dans l'unité la plus fréquente (pas de conversion hasardeuse).
        unites = defaultdict(list)
        for o in occ:
            unites[o["unite"] or "kg"].append(o["quantite_commandee"] or 0)
        unite_dominante = max(unites, key=lambda u: len(unites[u]))
        qtes = unites[unite_dominante]
        quantite_moyenne = round(sum(qtes) / len(qtes), 3)
        qte_max = max(qtes)
        derniere_qte = next(
            (o["quantite_commandee"] or 0 for o in reversed(occ) if (o["unite"] or "kg") == unite_dominante),
            qtes[-1]
        )

        # ── Consommation induite ────────────────────────────────────
        # Le commerce est irrégulier : on ne prédit pas QUAND commander, on
        # estime le besoin MAINTENANT. Ce qui a été commandé AVANT la dernière
        # commande a été consommé entre la première et la dernière commande →
        # conso/jour = quantités hors dernière commande ÷ (dernière − première).
        # (Avant : total y compris la dernière commande ÷ jours jusqu'à
        # aujourd'hui, ce qui comptait comme consommée une livraison encore en
        # chambre froide.) Le besoin estimé = conso/jour × jours depuis la
        # dernière commande, plafonné à la plus grosse commande passée (un long
        # trou — congés, saison — ne doit pas gonfler la suggestion).
        premiere = dates[0]
        jours_activite = (derniere - premiere).days
        conso_jour = None
        if len(dates) >= 2 and jours_activite >= SUGGESTION_MIN_JOURS_CONSO:
            qtes_avant = [o["quantite_commandee"] or 0 for o in occ
                          if (o["unite"] or "kg") == unite_dominante
                          and date.fromisoformat(o["date_commande"][:10]) < derniere]
            conso_jour = sum(qtes_avant) / jours_activite
        besoin_estime = None
        if conso_jour:
            besoin_estime = round(min(conso_jour * jours_depuis, qte_max), 3)

        # Article ARRÊTÉ (ou saisonnier) : plus commandé depuis plus de 3 fois
        # son rythme habituel (au moins 14 j). Il n'est plus « à commander »
        # (avant : un article arrêté depuis 100 j restait « à commander »).
        arrete = bool(
            intervalle_moyen and jours_depuis > max(3 * intervalle_moyen, 14)
        )

        # Quantité suggérée : le besoin estimé si calculable, sinon la
        # commande type (moyenne) — répond à « combien je commande, là ».
        quantite_suggeree = besoin_estime if besoin_estime else quantite_moyenne

        # ── Score de prédominance (0-100) ───────────────────────────
        # fréquence : part des commandes de la fenêtre contenant l'article —
        # « on commande toujours la même chose », c'est elle qui domine.
        nb_cmd_fourn = nb_cmd_par_fourn.get(a["fournisseur_id"]) or 0
        frequence = min(1.0, nb_cmd / nb_cmd_fourn) if nb_cmd_fourn else 0.0
        # besoin : besoin estimé rapporté à la commande type. Neutre (0.5)
        # quand la consommation n'est pas encore calculable.
        if arrete:
            besoin = 0.0          # article arrêté : aucun besoin, il descend dans la liste
        elif besoin_estime is not None and quantite_moyenne > 0:
            besoin = min(1.0, besoin_estime / quantite_moyenne)
        else:
            besoin = 0.5
        score = round(100 * (
            SUGGESTION_POIDS_FREQUENCE * frequence
            + SUGGESTION_POIDS_BESOIN * besoin
        ))

        a_commander = bool(
            not arrete
            and besoin_estime is not None and quantite_moyenne > 0
            and besoin_estime >= SUGGESTION_SEUIL_BESOIN * quantite_moyenne
        )

        suggestions.append({
            "catalogue_fournisseur_id": cat_id,
            "code_article": a["code_article"],
            "designation": a["designation"],
            "fournisseur_id": a["fournisseur_id"],
            "fournisseur_nom": a["fournisseur_nom"],
            "famille": a["famille"],
            "sous_famille": a["sous_famille"],
            "est_reference": cat_id in refs,
            "nb_commandes": nb_cmd,
            "derniere_commande": derniere.isoformat(),
            "derniere_qte": derniere_qte,
            "jours_depuis": jours_depuis,
            "intervalle_moyen_jours": intervalle_moyen,
            "quantite_moyenne": quantite_moyenne,
            "conso_hebdo": round(conso_jour * 7, 3) if conso_jour else None,
            "besoin_estime": besoin_estime,
            "quantite_suggeree": quantite_suggeree,
            "unite_suggeree": unite_dominante,
            "score": score,
            "composantes": {
                "frequence": round(frequence, 3),
                "besoin": round(besoin, 3),
            },
            "a_commander": a_commander,
            "arrete": arrete,
        })

    suggestions.sort(key=lambda s: s["score"], reverse=True)
    return suggestions, nb_commandes_total, par_article


@router.get("/panier/suggestions")
async def get_panier_suggestions(fenetre_jours: int = Query(180, ge=7, le=730)):
    """Suggestions « quoi commander et combien », basées sur la consommation
    induite par les commandes passées (confirmées/livrées).

    Pour chaque article commandé dans la fenêtre :
      - conso_hebdo : quantité commandée ÷ durée d'activité (consommation) ;
      - besoin_estime : conso/jour × jours depuis la dernière commande,
        plafonné à la plus grosse commande passée ;
      - quantite_suggeree : le besoin estimé, sinon la commande type (moyenne) ;
      - score (0-100) de prédominance = fréquence (0.6) + besoin (0.4) ;
      - a_commander : besoin estimé ≥ moitié d'une commande type.
    """
    async with get_db() as db:
        suggestions, nb_total, _ = await _calculer_suggestions(
            db, date.today() - timedelta(days=fenetre_jours), fenetre_jours
        )
    return {
        "fenetre_jours": fenetre_jours,
        "nb_commandes_total": nb_total,
        "suggestions": suggestions,
    }


# ── Oublis probables (pop-up avant de générer une commande) ──────────────────
# Règle volontairement simple et explicable, indépendante du moteur de
# suggestions : pour chaque fournisseur du panier, on regarde ses N dernières
# commandes passées. Un article est un « oubli probable » s'il était dans au
# moins la moitié d'entre elles ET dans au moins une des 3 dernières (sinon il
# est considéré comme arrêté / saisonnier).
OUBLIS_NB_COMMANDES = 8
OUBLIS_SEUIL_PRESENCE = 0.5
OUBLIS_RECENCE = 3
OUBLIS_MIN_HISTORIQUE = 3


@router.get("/panier/oublis")
async def get_panier_oublis(fournisseur_ids: str = Query(..., description="ids séparés par des virgules")):
    """Articles habituellement commandés chez ces fournisseurs (voir règle
    ci-dessus). Le front retire ceux déjà au panier."""
    try:
        ids = [int(x) for x in fournisseur_ids.split(",") if x.strip()]
    except ValueError:
        raise HTTPException(400, "fournisseur_ids invalide")
    resultats = []
    async with get_db() as db:
        for fid in ids:
            cur = await db.execute(
                """SELECT id, date_commande FROM commandes
                   WHERE boutique_id = 1 AND fournisseur_id = ?
                     AND statut IN ('confirmee', 'livree')
                   ORDER BY date_commande DESC, id DESC LIMIT ?""",
                (fid, OUBLIS_NB_COMMANDES),
            )
            cmds = [dict(r) for r in await cur.fetchall()]
            if len(cmds) < OUBLIS_MIN_HISTORIQUE:
                continue   # pas assez d'historique : on ne devine rien
            rang = {c["id"]: i for i, c in enumerate(cmds)}   # 0 = la plus récente
            ph = ",".join("?" * len(cmds))
            cur = await db.execute(
                f"""SELECT cl.commande_id, cl.catalogue_fournisseur_id, cl.quantite_commandee,
                           cl.unite, cf.designation, cf.code_article, cf.famille,
                           cf.sous_famille, f.nom AS fournisseur_nom
                    FROM commande_lignes cl
                    JOIN catalogue_fournisseur cf ON cf.id = cl.catalogue_fournisseur_id
                    JOIN fournisseurs f ON f.id = cf.fournisseur_id
                    WHERE cl.commande_id IN ({ph})
                      AND cf.actif = 1 AND cf.code_article != ?""",
                [c["id"] for c in cmds] + [CODE_PREST_DESOSSAGE],
            )
            par_article: dict = {}
            for l in await cur.fetchall():
                l = dict(l)
                a = par_article.setdefault(l["catalogue_fournisseur_id"], {"rangs": set(), "lignes": []})
                a["rangs"].add(rang[l["commande_id"]])
                a["lignes"].append(l)
            for cat_id, a in par_article.items():
                nb = len(a["rangs"])
                if nb / len(cmds) < OUBLIS_SEUIL_PRESENCE:
                    continue
                if min(a["rangs"]) >= OUBLIS_RECENCE:
                    continue
                # Quantité de la commande la plus récente qui le contenait.
                r_min = min(a["rangs"])
                derniere = next(l for l in a["lignes"] if rang[l["commande_id"]] == r_min)
                resultats.append({
                    "catalogue_fournisseur_id": cat_id,
                    "fournisseur_id": fid,
                    "fournisseur_nom": derniere["fournisseur_nom"],
                    "designation": derniere["designation"],
                    "code_article": derniere["code_article"],
                    "famille": derniere["famille"],
                    "sous_famille": derniere["sous_famille"],
                    "nb_presences": nb,
                    "nb_commandes": len(cmds),
                    "derniere_qte": derniere["quantite_commandee"],
                    "derniere_unite": derniere["unite"] or "kg",
                    "derniere_date": cmds[r_min]["date_commande"],
                })
    resultats.sort(key=lambda r: (r["fournisseur_nom"], -r["nb_presences"], r["designation"]))
    return resultats


MOIS_COURTS = ["janv", "févr", "mars", "avr", "mai", "juin",
               "juil", "août", "sept", "oct", "nov", "déc"]
JOURS_COURTS = ["lun", "mar", "mer", "jeu", "ven", "sam", "dim"]


@router.get("/panier/cadencier")
async def get_panier_cadencier(
    granularite: str = Query("semaine", pattern="^(jour|semaine|mois)$"),
    periodes: int = Query(12, ge=2, le=31),
):
    """Cadencier « panier intelligent » : quantités commandées par article et
    par période (jour, semaine ISO ou mois civil), enrichies des métriques de
    suggestion (récurrence, score, quantité suggérée).

    Les quantités d'une ligne sont sommées dans l'unité dominante de l'article ;
    si d'autres unités apparaissent dans l'historique, unites_mixtes=True (les
    occurrences dans une autre unité ne sont pas sommées — pas de conversion
    hasardeuse). Tri/filtres (fournisseur, famille, sous-famille) côté front.
    """
    aujourd_hui = date.today()
    if granularite == "jour":
        debuts = [aujourd_hui - timedelta(days=i) for i in range(periodes - 1, -1, -1)]
        buckets = [
            {"label": f"{JOURS_COURTS[d.weekday()]} {d.day}", "debut": d.isoformat(),
             "fin": d.isoformat()}
            for d in debuts
        ]

        def index_periode(d: date) -> int:
            return (d - debuts[0]).days
    elif granularite == "semaine":
        lundi_courant = aujourd_hui - timedelta(days=aujourd_hui.weekday())
        debuts = [lundi_courant - timedelta(weeks=i) for i in range(periodes - 1, -1, -1)]
        buckets = [
            {"label": f"S{d.isocalendar()[1]}", "debut": d.isoformat(),
             "fin": (d + timedelta(days=6)).isoformat()}
            for d in debuts
        ]

        def index_periode(d: date) -> int:
            return ((d - timedelta(days=d.weekday())) - debuts[0]).days // 7
    else:
        debuts = []
        cur_mois = aujourd_hui.replace(day=1)
        for _ in range(periodes):
            debuts.append(cur_mois)
            cur_mois = (cur_mois - timedelta(days=1)).replace(day=1)
        debuts.reverse()

        def fin_mois(d: date) -> date:
            return (d + timedelta(days=32)).replace(day=1) - timedelta(days=1)

        buckets = [
            {"label": f"{MOIS_COURTS[d.month - 1]} {d.year % 100:02d}",
             "debut": d.isoformat(), "fin": fin_mois(d).isoformat()}
            for d in debuts
        ]

        def index_periode(d: date) -> int:
            return (d.year * 12 + d.month) - (debuts[0].year * 12 + debuts[0].month)

    fenetre_jours = (aujourd_hui - debuts[0]).days + 1
    async with get_db() as db:
        suggestions, nb_total, par_article = await _calculer_suggestions(
            db, debuts[0], fenetre_jours
        )

    lignes = []
    for s in suggestions:
        qtes = [0.0] * periodes
        unites_mixtes = False
        for o in par_article.get(s["catalogue_fournisseur_id"], []):
            d = date.fromisoformat(o["date_commande"][:10])
            i = index_periode(d)
            if not (0 <= i < periodes):
                continue
            if (o["unite"] or "kg") == s["unite_suggeree"]:
                qtes[i] += o["quantite_commandee"] or 0
            else:
                unites_mixtes = True
        lignes.append({
            **s,
            "qtes": [round(q, 3) for q in qtes],
            "total": round(sum(qtes), 3),
            "unites_mixtes": unites_mixtes,
        })

    return {
        "granularite": granularite,
        "nb_commandes_total": nb_total,
        "periodes": buckets,
        "lignes": lignes,
    }


# Code de l'article de prestation désossage veau (cf. règle métier ci-dessous).
CODE_PREST_DESOSSAGE = "99864-1"


async def _appliquer_regle_desossage(db, lignes: list) -> list:
    """Règle métier : quand une commande contient du veau (famille=Viande,
    sous-famille=Veau), le fournisseur dont le catalogue contient l'article
    99864-1 reçoit une ligne de prestation désossage dont la quantité (kg) =
    poids total de veau commandé chez CE fournisseur.

    Recalcule à partir du catalogue (source de vérité : famille/sous_famille et
    poids ne sont pas stockés dans panier_lignes). Remplace toute ligne 99864-1
    déjà présente pour rester idempotent. Retourne la liste des lignes augmentée.
    """
    # Charger les infos catalogue nécessaires pour toutes les lignes du panier
    cat_ids = [l["catalogue_fournisseur_id"] for l in lignes if l.get("catalogue_fournisseur_id")]
    cat = {}
    if cat_ids:
        placeholders = ",".join("?" * len(cat_ids))
        cur = await db.execute(
            f"""SELECT id, fournisseur_id, code_article, designation, famille, sous_famille,
                       format_prix, prix_achat_ht, poids_colis_kg, poids_unitaire_kg, qte_par_colis
                FROM catalogue_fournisseur WHERE id IN ({placeholders})""",
            cat_ids,
        )
        cat = {r["id"]: dict(r) for r in await cur.fetchall()}

    def poids_kg(a, qte, unite):
        if not qte:
            return 0.0
        if unite == "kg":
            return qte
        if unite == "piece":
            p = a.get("poids_unitaire_kg")
            return qte * p if p else None
        if unite == "colis":
            p = a.get("poids_colis_kg")
            return qte * p if p else None
        return None

    # Cumuler le poids de veau par fournisseur (hors article prestation lui-même)
    veau_kg = {}
    for l in lignes:
        a = cat.get(l.get("catalogue_fournisseur_id"))
        if not a or a["code_article"] == CODE_PREST_DESOSSAGE:
            continue
        if a.get("famille") == "Viande" and a.get("sous_famille") == "Veau":
            kg = poids_kg(a, l["quantite"], l.get("unite") or "kg")
            if kg:
                veau_kg[a["fournisseur_id"]] = veau_kg.get(a["fournisseur_id"], 0.0) + kg

    # Retirer toute ligne désossage existante (on la régénère proprement)
    lignes = [l for l in lignes if l["code_article"] != CODE_PREST_DESOSSAGE]

    # Ajouter une ligne désossage par fournisseur ayant du veau ET l'article 99864-1
    for fid, kg in veau_kg.items():
        cur = await db.execute(
            """SELECT id, fournisseur_id, code_article, designation, prix_achat_ht
               FROM catalogue_fournisseur
               WHERE fournisseur_id = ? AND code_article = ? AND actif = 1
               LIMIT 1""",
            (fid, CODE_PREST_DESOSSAGE),
        )
        prest = await cur.fetchone()
        if not prest:
            continue  # veau sans prestation au catalogue : ignoré (signalé côté front)
        prest = dict(prest)
        lignes.append({
            "catalogue_fournisseur_id": prest["id"],
            "fournisseur_id": fid,
            "fournisseur_nom": next((l["fournisseur_nom"] for l in lignes if l["fournisseur_id"] == fid), ""),
            "code_article": prest["code_article"],
            "designation": prest["designation"],
            "quantite": round(kg, 3),
            "unite": "kg",
            "prix_ht": prest.get("prix_achat_ht") or 0,
        })
    return lignes


@router.post("/panier/generer", status_code=201)
async def generer_commandes_depuis_panier(body: PanierGenerer):
    """Regroupe le panier par fournisseur et crée une commande brouillon par fournisseur."""
    async with get_db() as db:
        cur = await db.execute(
            "SELECT * FROM panier_lignes WHERE boutique_id = 1 ORDER BY fournisseur_id"
        )
        lignes = [dict(r) for r in await cur.fetchall()]

        if not lignes:
            raise HTTPException(400, "Le panier est vide")

        # Garantir la prestation désossage veau (source de vérité serveur)
        lignes = await _appliquer_regle_desossage(db, lignes)

    # Regrouper par fournisseur
    from collections import defaultdict
    par_fournisseur = defaultdict(list)
    for l in lignes:
        par_fournisseur[l["fournisseur_id"]].append(l)

    commandes_creees = []
    for fournisseur_id, items in par_fournisseur.items():
        cmd_body = CommandeCreate(
            fournisseur_id=fournisseur_id,
            date_livraison_prevue=body.date_livraison_prevue,
            commentaire=body.commentaire,
            lignes=[
                CommandeLigneCreate(
                    catalogue_fournisseur_id=i["catalogue_fournisseur_id"],
                    code_article=i["code_article"],
                    designation=i["designation"],
                    quantite_commandee=i["quantite"],
                    unite=i["unite"],
                    prix_unitaire_ht=i["prix_ht"],
                )
                for i in items
            ]
        )
        cmd = await create_commande(cmd_body)
        commandes_creees.append(cmd)

    # Vider le panier
    async with get_db() as db:
        await db.execute("DELETE FROM panier_lignes WHERE boutique_id = 1")
        await db.commit()

    return {"nb_commandes": len(commandes_creees), "commandes": commandes_creees}


class MappingCreate(BaseModel):
    commande_id: int
    reception_id: int
    personnel_id: Optional[int] = None


@router.post("/commande_receptions_mapping", status_code=201)
async def create_mapping(body: MappingCreate):
    """Lie une réception à une commande (appelé depuis le module réception)."""
    async with get_db() as db:
        try:
            # Nettoyer un éventuel lien vers une réception NON clôturée (fiche
            # abandonnée sans clôture) : on remplace ce lien fantôme par le nouveau.
            await db.execute(
                """DELETE FROM commande_receptions_mapping
                   WHERE commande_id = ?
                     AND reception_id <> ?
                     AND reception_id IN (
                         SELECT id FROM receptions WHERE statut <> 'cloturee'
                     )""",
                (body.commande_id, body.reception_id),
            )
            await db.execute(
                """INSERT OR IGNORE INTO commande_receptions_mapping
                   (commande_id, reception_id, personnel_id)
                   VALUES (?, ?, ?)""",
                (body.commande_id, body.reception_id, body.personnel_id)
            )
            await db.commit()
        except Exception as e:
            raise HTTPException(400, str(e))
        return {"ok": True, "commande_id": body.commande_id, "reception_id": body.reception_id}


@router.post("/commandes/{commande_id}/envoyer")
async def envoyer_commande(commande_id: int):
    """Envoie le récapitulatif de commande par mail au commercial fournisseur."""
    async with get_db() as db:
        cur = await db.execute(
            """SELECT c.*, f.nom AS fournisseur_nom, f.email_commercial, f.emails_copie
               FROM commandes c JOIN fournisseurs f ON f.id = c.fournisseur_id
               WHERE c.id = ?""",
            (commande_id,)
        )
        commande = await cur.fetchone()
        if not commande:
            raise HTTPException(404, "Commande introuvable")

        if not commande["email_commercial"]:
            raise HTTPException(400, "Aucun email commercial renseigné pour ce fournisseur")

        cur2 = await db.execute(
            """SELECT cl.*,
                      cf.prix_achat_ht AS cat_prix_ht,
                      cf.format_prix   AS cat_format_prix
               FROM commande_lignes cl
               LEFT JOIN catalogue_fournisseur cf ON cf.id = cl.catalogue_fournisseur_id
               WHERE cl.commande_id = ? ORDER BY cl.id""",
            (commande_id,)
        )
        lignes = [dict(r) for r in await cur2.fetchall()]

        # Lire config SMTP avant de construire le HTML (from_addr utilisé dans le pied)
        import os, smtplib
        from email.mime.text import MIMEText
        from email.mime.multipart import MIMEMultipart

        smtp_host = os.getenv("SMTP_HOST", "")
        smtp_port = int(os.getenv("SMTP_PORT", "587"))
        smtp_user = os.getenv("SMTP_USER", "")
        smtp_pass = os.getenv("SMTP_PASSWORD", "")
        from_addr = os.getenv("SMTP_FROM", smtp_user)

        # Construire le corps du mail (HTML + fallback texte)
        def _fmt_date_fr(d):
            """Date ISO (aaaa-mm-jj) → jj/mm/aa. Renvoie '' si vide/illisible."""
            if not d:
                return ''
            try:
                return datetime.strptime(d[:10], '%Y-%m-%d').strftime('%d/%m/%y')
            except (ValueError, TypeError):
                return d

        def _fmt_qte(qte, unite):
            """Quantité lisible pour le fournisseur, sans « 5.0 » pris pour « 50 ».
            - pièce / colis : indivisibles → entier (5.0 → « 5 ») ;
            - kg : décimales utiles seulement, virgule française (2.50 → « 2,5 »)."""
            if qte is None:
                return '—'
            try:
                q = float(qte)
            except (TypeError, ValueError):
                return str(qte)
            if (unite or 'kg') in ('piece', 'pièce', 'colis') and q.is_integer():
                return str(int(q))
            txt = f"{q:.3f}".rstrip('0').rstrip('.')
            return txt.replace('.', ',')

        def _fmt_unite(qte, unite):
            """Libellé d'unité en bon français : « pièce(s) » accentué et accordé."""
            u = unite or 'kg'
            if u in ('piece', 'pièce'):
                try:
                    return 'pièces' if float(qte) > 1 else 'pièce'
                except (TypeError, ValueError):
                    return 'pièce(s)'
            return u

        def _prix_catalogue(l):
            prix = l.get('cat_prix_ht')
            fmt  = l.get('cat_format_prix') or 'kg'
            if prix is None:
                return '—'
            unite_lbl = '€/kg' if fmt == 'kg' else '€/colis'
            return f"{prix:.2f} {unite_lbl}"

        lignes_rows = "".join(
            f"""<tr>
              <td style="padding:10px 12px;border-bottom:1px solid #f1ead9;font-family:monospace;font-size:13px;color:#5a3e28;">{l['code_article'] or '—'}</td>
              <td style="padding:10px 12px;border-bottom:1px solid #f1ead9;font-size:14px;">{l['designation']}</td>
              <td style="padding:10px 12px;border-bottom:1px solid #f1ead9;text-align:right;white-space:nowrap;">{_fmt_qte(l['quantite_commandee'], l['unite'])} {_fmt_unite(l['quantite_commandee'], l['unite'])}</td>
              <td style="padding:10px 12px;border-bottom:1px solid #f1ead9;text-align:right;white-space:nowrap;">{_prix_catalogue(l)}</td>
            </tr>"""
            for l in lignes
        )
        # Encart commentaire mis en avant, placé AVANT le tableau de commande.
        commentaire_bloc = (
            '<tr><td style="padding:16px 32px 0;">'
            '<table width="100%" cellpadding="0" cellspacing="0" '
            'style="background:#fff7ed;border:1px solid #f0c9a0;border-left:4px solid #d97706;border-radius:6px;">'
            '<tr><td style="padding:12px 16px;">'
            '<p style="margin:0 0 4px;font-size:12px;font-weight:700;color:#b45309;text-transform:uppercase;letter-spacing:.5px;">'
            '&#128221; Instructions particuli&#232;res</p>'
            f'<p style="margin:0;font-size:14px;color:#2d1f0f;line-height:1.5;">{commande["commentaire"]}</p>'
            '</td></tr></table></td></tr>'
        ) if commande['commentaire'] else ""

        app_url = os.getenv("APP_URL", "http://localhost:8000").rstrip("/")
        logo_url = f"{app_url}/static/assets/logo.png"

        corps_html = (
            '<!DOCTYPE html><html lang="fr"><head><meta charset="utf-8"></head>'
            '<body style="margin:0;padding:0;background:#f5f0e8;font-family:Georgia,serif;color:#2d1f0f;">'
            '<table width="100%" cellpadding="0" cellspacing="0" style="background:#f5f0e8;padding:32px 16px;">'
            '<tr><td align="center">'
            '<table width="620" cellpadding="0" cellspacing="0" style="background:#fff;border-radius:10px;overflow:hidden;box-shadow:0 2px 12px rgba(0,0,0,.1);">'
            '<tr><td style="background:#6b2d0f;padding:24px 32px;text-align:center;">'
            f'<img src="{logo_url}" alt="Au Comptoir des Lilas" style="max-width:140px;height:auto;margin-bottom:12px;display:block;margin-left:auto;margin-right:auto;">'
            '<p style="margin:0;font-size:20px;font-weight:700;color:#fff;letter-spacing:1px;">Au Comptoir des Lilas</p>'
            '<p style="margin:4px 0 0;font-size:12px;color:#f9d5b0;letter-spacing:2px;text-transform:uppercase;">Boucherie &#8226; Charcuterie</p>'
            '</td></tr>'
            '<tr><td style="padding:24px 32px 8px;border-bottom:2px solid #e8d9c4;">'
            '<p style="margin:0;font-size:18px;font-weight:700;color:#6b2d0f;">Bon de commande</p>'
            '<p style="margin:6px 0 0;font-size:14px;color:#2d1f0f;">'
            '&#128204; <strong>Destinataire : ' + commande['fournisseur_nom'] + '</strong>'
            ' &nbsp;&#183;&nbsp; ' + commande['email_commercial'] +
            '</p>'
            '<p style="margin:4px 0 0;font-size:13px;color:#6b7280;">'
            'N&#176; <strong style="color:#2d1f0f;">' + commande['numero_commande'] + '</strong>'
            ' &nbsp;&#183;&nbsp; Date : <strong style="color:#2d1f0f;">' + _fmt_date_fr(commande['date_commande']) + '</strong>'
            ' &nbsp;&#183;&nbsp; Heure d\'envoi : <strong style="color:#2d1f0f;">' + datetime.now().strftime('%H:%M') + '</strong>'
            ' &nbsp;&#183;&nbsp; Livraison souhait&#233;e : <strong style="color:#2d1f0f;">' + (_fmt_date_fr(commande['date_livraison_prevue']) or '&#192; d&#233;finir') + '</strong>'
            '</p></td></tr>'
            + commentaire_bloc +
            '<tr><td style="padding:0 32px;">'
            '<table width="100%" cellpadding="0" cellspacing="0" style="margin-top:20px;">'
            '<thead><tr style="background:#f3ebdf;">'
            '<th style="padding:10px 12px;text-align:left;font-size:12px;color:#5a3e28;text-transform:uppercase;border-bottom:2px solid #d4c5af;">Code</th>'
            '<th style="padding:10px 12px;text-align:left;font-size:12px;color:#5a3e28;text-transform:uppercase;border-bottom:2px solid #d4c5af;">D&#233;signation</th>'
            '<th style="padding:10px 12px;text-align:right;font-size:12px;color:#5a3e28;text-transform:uppercase;border-bottom:2px solid #d4c5af;">Qt&#233;</th>'
            '<th style="padding:10px 12px;text-align:right;font-size:12px;color:#5a3e28;text-transform:uppercase;border-bottom:2px solid #d4c5af;">Prix HT</th>'
            '</tr></thead>'
            '<tbody>' + lignes_rows + '</tbody>'
            '</table></td></tr>'
            '<tr><td style="background:#f9f4ed;padding:16px 32px;border-top:1px solid #e8d9c4;">'
            '<table width="100%" cellpadding="0" cellspacing="0"><tr>'
            '<td style="font-size:11px;color:#6b7280;line-height:1.6;">'
            '<p style="margin:0 0 8px;font-weight:700;color:#5a3e28;">Au Comptoir des Lilas</p>'
            '<p style="margin:0 0 2px;">122 rue de Paris &nbsp;&#183;&nbsp; 93260 Les Lilas &nbsp;&#183;&nbsp; France</p>'
            '<p style="margin:0;">Tel. 06 88 50 43 41 &nbsp;&#183;&nbsp; ' + from_addr + '</p>'
            '<p style="margin:4px 0 0;font-size:10px;color:#9a7c5a;">SIRET : 103 577 607 00015</p>'
            '</td></tr></table>'
            '</td></tr>'
            '</table></td></tr></table></body></html>'
        )

        corps_txt = "\n".join(
            f"  • {l['code_article']} — {l['designation']} : {_fmt_qte(l['quantite_commandee'], l['unite'])} {_fmt_unite(l['quantite_commandee'], l['unite'])} "
            f"× {l['prix_unitaire_ht']:.2f}€ HT = {l['montant_ht']:.2f}€ HT"
            for l in lignes
        )
        corps = f"Commande {commande['numero_commande']} du {_fmt_date_fr(commande['date_commande'])}\nDestinataire : {commande['fournisseur_nom']} <{commande['email_commercial']}>\n\n{corps_txt}"

        # Envoi mail via smtplib (config dans variables d'env)
        if not smtp_host or not smtp_user:
            return {
                "envoye": False,
                "message": "Configuration SMTP manquante (SMTP_HOST, SMTP_USER, SMTP_PASSWORD non définis)",
                "destinataire": commande["email_commercial"],
                "sujet": f"Commande {commande['numero_commande']} — Au Comptoir des Lilas",
                "corps": corps,
            }

        import json as _json
        emails_copie = []
        try:
            raw_cc = commande["emails_copie"]
            if raw_cc:
                emails_copie = _json.loads(raw_cc) if isinstance(raw_cc, str) else raw_cc
        except Exception:
            pass

        msg = MIMEMultipart("alternative")
        msg["From"]    = from_addr
        msg["To"]      = commande["email_commercial"]
        if emails_copie:
            msg["Cc"] = ", ".join(emails_copie)
        msg["Subject"] = f"Commande {commande['numero_commande']} — Au Comptoir des Lilas"
        msg.attach(MIMEText(corps, "plain", "utf-8"))
        msg.attach(MIMEText(corps_html, "html", "utf-8"))

        all_recipients = [commande["email_commercial"]] + emails_copie

        try:
            with smtplib.SMTP(smtp_host, smtp_port) as server:
                server.starttls()
                server.login(smtp_user, smtp_pass)
                server.sendmail(from_addr, all_recipients, msg.as_string())

            await db.execute(
                "UPDATE commandes SET statut = 'confirmee', date_envoi_mail = CURRENT_TIMESTAMP WHERE id = ?",
                (commande_id,)
            )
            await db.commit()
            return {"envoye": True, "destinataire": commande["email_commercial"], "copie": emails_copie}

        except Exception as e:
            logger.error("Erreur envoi mail commande %d : %s", commande_id, e)
            raise HTTPException(500, f"Erreur envoi mail : {e}")


# ===========================================================================
# Comparateur fournisseurs
#
# On regroupe plusieurs articles du catalogue (de fournisseurs différents) qui
# désignent le même produit physique, puis on les compare au **prix au kilo**
# normalisé pour arbitrer le meilleur achat. Le €/kg est calculé à la volée
# depuis le catalogue ; quand le poids manque, on n'invente PAS de chiffre.
# ===========================================================================


def _calc_prix_kg(format_prix, prix_achat_ht, poids_colis_kg, famille=None,
                  poids_unitaire_kg=None, qte_par_colis=None):
    """Prix au kilo normalisé d'un article catalogue, selon son format de saisie.

    Convention des 3 formats (le prix saisi = le prix DANS l'unité du format) :
      - 'kg'    : prix déjà au kilo → tel quel.
      - 'colis' : prix du COLIS entier → €/kg = prix ÷ poids_colis_kg.
      - 'piece' : prix d'UNE pièce    → €/kg = prix ÷ poids_unitaire_kg.

    Le format EXPLICITE prime toujours (y compris pour la viande) : c'est lui qui lève
    l'ambiguïté kg/colis/pièce. La règle « viande = €/kg direct » n'est plus qu'un repli
    pour les données historiques rangées en 'colis' sans poids exploitable.

    Retourne None si le €/kg n'est pas dérivable honnêtement (prix absent, ou poids
    nécessaire manquant) → l'UI affiche « €/kg indisponible » plutôt qu'un chiffre faux.
    0 € reste un prix réel (gratuit/offert) → €/kg = 0, pas None.
    """
    if prix_achat_ht is None:
        return None
    prix = float(prix_achat_ht)

    if format_prix == "kg":
        return round(prix, 4)
    if format_prix == "piece":
        if poids_unitaire_kg:
            return round(prix / float(poids_unitaire_kg), 4)
        return None  # prix pièce sans poids → €/kg indérivable
    if format_prix == "colis":
        if poids_colis_kg:
            return round(prix / float(poids_colis_kg), 4)
        return None  # colis sans poids → €/kg indérivable

    # Format inconnu / legacy : repli viande = prix pris comme €/kg direct.
    if (famille or "").strip().lower() == "viande":
        return round(prix, 4)
    return None


def _prix_kg_article(a) -> Optional[float]:
    """€/kg d'un article catalogue (dict) : passe tous les champs à _calc_prix_kg,
    y compris poids_unitaire_kg / qte_par_colis nécessaires au format 'piece'.
    Raccourci pour ne rien oublier au fil des appels."""
    return _calc_prix_kg(
        a.get("format_prix"), a.get("prix_achat_ht"), a.get("poids_colis_kg"),
        a.get("famille"), a.get("poids_unitaire_kg"), a.get("qte_par_colis"),
    )


def _prix_piece_article(a) -> Optional[float]:
    """Prix d'UNE pièce d'un article catalogue (dict). Raccourci de _calc_prix_piece."""
    return _calc_prix_piece(
        a.get("format_prix"), a.get("prix_achat_ht"),
        a.get("qte_par_colis"), a.get("poids_unitaire_kg"),
    )


def _calc_prix_piece(format_prix, prix_achat_ht, qte_par_colis, poids_unitaire_kg=None):
    """Prix d'achat d'UNE pièce, selon le format. None si non dérivable.

    Convention des 3 formats :
      - 'piece' : le prix saisi EST déjà le prix d'une pièce → tel quel.
      - 'colis' avec qte_par_colis > 0 : prix du colis ÷ qte_par_colis.
      - 'kg'    : prix au kilo × poids_unitaire_kg (poids d'une pièce), si connu.

    Pour les articles comptés à la pièce, c'est la voie la plus fiable (pas de €/kg
    intermédiaire dépendant d'un poids parfois approximatif). None → l'appelant retombe
    sur la valorisation au €/kg.
    """
    if prix_achat_ht is None:
        return None
    prix = float(prix_achat_ht)

    if format_prix == "piece":
        return round(prix, 4)
    if format_prix == "colis" and qte_par_colis:
        try:
            n = float(qte_par_colis)
        except (TypeError, ValueError):
            return None
        if n > 0:
            return round(prix / n, 4)
        return None
    if format_prix == "kg" and poids_unitaire_kg:
        return round(prix * float(poids_unitaire_kg), 4)
    return None


# Plancher d'écart ABSOLU (€/kg) au-delà duquel une variation est jugée significative,
# même si l'écart relatif reste sous `seuil_pct`. Sur un article cher, 2 % = plusieurs
# dizaines de centimes : 5 ct/kg (une vraie hausse pour un boucher) passerait sinon
# inaperçu. 0.01 €/kg = 1 centime, la plus petite variation lisible à 2 décimales.
SEUIL_ECART_ABS_KG = 0.01


def _comparer_prix_bl_catalogue(prix_bl, unite_bl, cat_format_prix, cat_prix_ht,
                                cat_poids_colis_kg, cat_famille, seuil_pct):
    """Compare un prix lu sur le BL au prix de référence catalogue, TOUS DEUX en €/kg.

    C'est ici qu'on neutralise le piège kg/colis : on ramène le prix BL ET le prix
    catalogue au €/kg via `_calc_prix_kg` avant de comparer. Sans ça, un prix/colis BL
    confronté à un prix/kg catalogue donnerait un écart absurde.

    Retourne un dict : prix_kg_bl, prix_kg_catalogue, ecart_kg, ecart_pct,
    ecart_significatif (|ecart_pct| > seuil), comparable (False si on ne peut pas
    comparer honnêtement, ex. BL au colis sur de la viande dont le €/kg n'est pas dérivable).
    """
    est_viande = (cat_famille or "").strip().lower() == "viande"

    # €/kg du catalogue (référence) — réutilise la logique existante.
    prix_kg_cat = _calc_prix_kg(cat_format_prix, cat_prix_ht, cat_poids_colis_kg, cat_famille)

    # €/kg du BL : on applique la même normalisation, mais avec l'unité LUE sur le BL.
    # Cas non fiable : prix BL au colis/pièce sur de la viande → _calc_prix_kg prendrait
    # le prix tel quel (règle viande = €/kg direct), ce qui serait faux ici. On le signale.
    comparable = True
    prix_kg_bl = None
    if prix_bl is not None:
        if est_viande and unite_bl in ("colis", "piece"):
            comparable = False  # prix BL pas au kg sur de la viande : non rapprochable sûrement
        else:
            # poids_colis_kg du BL inconnu → on emprunte celui du catalogue (même article).
            prix_kg_bl = _calc_prix_kg(unite_bl or "kg", prix_bl, cat_poids_colis_kg, cat_famille)
            if unite_bl == "colis" and not cat_poids_colis_kg:
                comparable = False  # colis sans poids → €/kg indérivable

    ecart_kg = None
    ecart_pct = None
    significatif = False
    if comparable and prix_kg_bl is not None and prix_kg_cat is not None:
        ecart_kg = round(prix_kg_bl - prix_kg_cat, 4)
        if prix_kg_cat > 0:
            ecart_pct = round((prix_kg_bl - prix_kg_cat) / prix_kg_cat * 100, 2)
            # Significatif si l'écart RELATIF dépasse le seuil OU si l'écart ABSOLU
            # atteint le plancher (1 ct/kg) : ne jamais rater une hausse/baisse réelle
            # sur un article cher où 5 ct/kg reste sous les 2 %.
            significatif = abs(ecart_kg) >= SEUIL_ECART_ABS_KG or abs(ecart_pct) > seuil_pct
        elif prix_kg_bl > 0:
            # référence à 0 € mais BL non nul : changement réel, à signaler.
            significatif = True

    return {
        "prix_kg_bl": prix_kg_bl,
        "prix_kg_catalogue": prix_kg_cat,
        "ecart_kg": ecart_kg,
        "ecart_pct": ecart_pct,
        "ecart_significatif": significatif,
        "comparable": comparable,
    }


class ComparerPrixItem(BaseModel):
    catalogue_fournisseur_id: int
    prix_unitaire: Optional[float] = None
    unite_prix: Optional[str] = None         # 'kg' | 'piece' | 'colis' (issu de l'OCR)


class ComparerPrixBody(BaseModel):
    items: List[ComparerPrixItem]
    seuil_pct: float = 2.0                    # écart relatif au-delà duquel on alerte


@router.post("/catalogue/comparer-prix")
async def comparer_prix_catalogue(body: ComparerPrixBody):
    """Compare en lot des prix BL (réception) aux prix de référence catalogue, en €/kg.

    Sert l'alerte d'écart de l'écran réception : pour chaque article du catalogue, on
    renvoie le €/kg du BL, le €/kg de référence, l'écart et s'il est significatif.
    En lot (une réception = N lignes) pour un seul aller-retour réseau (réseau DDNS lent).
    """
    if not body.items:
        return {"resultats": [], "seuil_pct": body.seuil_pct}

    ids = [it.catalogue_fournisseur_id for it in body.items]
    placeholders = ",".join("?" for _ in ids)
    async with get_db() as db:
        cur = await db.execute(
            f"""SELECT id, designation, format_prix, prix_achat_ht, poids_colis_kg, famille
                FROM catalogue_fournisseur WHERE id IN ({placeholders})""",
            ids,
        )
        cat = {r["id"]: dict(r) for r in await cur.fetchall()}

    resultats = []
    for it in body.items:
        art = cat.get(it.catalogue_fournisseur_id)
        if not art:
            resultats.append({
                "catalogue_fournisseur_id": it.catalogue_fournisseur_id,
                "trouve": False,
            })
            continue
        # unite_prix est déjà normalisée par l'OCR (_normaliser_unite_prix → kg|piece|colis).
        # On NE passe PAS par _normaliser_format_prix ici : il écrase 'piece' en 'colis' (OK
        # pour le catalogue, mais on a besoin de distinguer pièce/colis dans la comparaison).
        unite_bl = (it.unite_prix or "").strip().lower() or None
        comp = _comparer_prix_bl_catalogue(
            it.prix_unitaire, unite_bl,
            art["format_prix"], art["prix_achat_ht"], art["poids_colis_kg"], art["famille"],
            body.seuil_pct,
        )
        resultats.append({
            "catalogue_fournisseur_id": it.catalogue_fournisseur_id,
            "trouve": True,
            "designation": art["designation"],
            "prix_achat_ht_catalogue": art["prix_achat_ht"],
            "format_prix_catalogue": art["format_prix"],
            **comp,
        })

    return {"resultats": resultats, "seuil_pct": body.seuil_pct}


def _cout_matiere(achat_ref_kg, unite_vente="kg", poids_piece_kg=None, achat_ref_piece=None):
    """Coût matière HT d'UNE unité de vente (kg ou pièce), à partir de l'achat de référence.

    Règle unique partagée par `_calc_marge` et le moteur de prix de vente (src/prix_vente.py) :
      - kg    : achat €/kg.
      - pièce : achat €/kg × poids_piece_kg (catalogue vente, fiable) SINON prix d'une pièce
                dérivé de l'achat (repli).
    None si non dérivable — jamais de chiffre inventé.
    """
    achat = float(achat_ref_kg) if achat_ref_kg is not None else None
    if unite_vente == "piece":
        if achat is not None and poids_piece_kg and float(poids_piece_kg) > 0:
            return achat * float(poids_piece_kg)
        if achat_ref_piece is not None:
            return float(achat_ref_piece)
        return None
    return achat


def _calc_marge(prix_vente_ttc, tva_percent, achat_ref_kg,
                unite_vente="kg", poids_piece_kg=None, achat_ref_piece=None):
    """Marge à la volée d'un produit revendu en l'état, au kg OU à la pièce.

    - `achat_ref_kg` = €/kg HT de la ligne fournisseur CHOISIE (⭐), normalisé par
      `_calc_prix_kg`.
    - `achat_ref_piece` = prix d'achat d'UNE pièce dérivé du colis (prix_colis ÷ qte_par_colis,
      ou achat_€/kg × poids_unitaire_kg de l'article ACHAT, via `_calc_prix_piece`). Utilisé en
      repli seulement (voir plus bas) : `poids_unitaire_kg` côté catalogue achats est souvent un
      résidu de saisie sans rapport avec le poids d'une pièce vendue (ex. poids du COLIS entier
      copié par erreur — cas réel « Tende tranche » 18 kg → marge Carpaccio à -238 €/pièce,
      28/08/2026), donc pas fiable pour arbitrer une marge.
    - `prix_vente_ttc` = prix de vente, exprimé dans l'unité de vente (€/kg ou €/pièce).
    - `unite_vente` : 'kg' (défaut) ou 'piece'.
    - `poids_piece_kg` : poids d'une pièce vendue, saisi côté catalogue VENTE (sous contrôle
      direct, fiable) — PRIORITAIRE pour dériver le coût matière d'une vente à la pièce.

    Le calcul se fait DANS l'unité de vente :
      - kg    : coût matière = achat €/kg ; marge = vente HT/kg − coût.
      - pièce : coût matière = achat €/kg × poids_piece_kg (catalogue vente) SINON prix pièce
                dérivé du colis achat (repli, seulement si le poids vente est absent).
    Renvoie un dict {unite, base_label, prix_vente_ht, cout_matiere, marge, taux_marge,
    coef, achat_ref_kg, ...} ou None.
    """
    if prix_vente_ttc is None:
        return None
    try:
        ttc = float(prix_vente_ttc)
    except (TypeError, ValueError):
        return None
    if ttc <= 0:
        return None
    # Achat €/kg peut manquer si l'article est au colis sans poids ; on garde None sans planter.
    achat = float(achat_ref_kg) if achat_ref_kg is not None else None

    tva = float(tva_percent) if tva_percent is not None else 0.0
    prix_vente_ht = ttc / (1.0 + tva / 100.0)

    # Pièce : achat €/kg × poids de la pièce VENDUE (catalogue vente, sous contrôle direct),
    # repli prix d'une pièce côté achat. Kg : achat €/kg. None → marge incalculable.
    cout_matiere = _cout_matiere(achat, unite_vente, poids_piece_kg, achat_ref_piece)
    if cout_matiere is None:
        return None
    base_label = "€/pièce" if unite_vente == "piece" else "€/kg"

    marge = prix_vente_ht - cout_matiere
    taux = marge / prix_vente_ht if prix_vente_ht > 0 else None
    # Coef HT/HT : même base que marge et taux (taux de marque = 1 − 1/coef).
    coef = prix_vente_ht / cout_matiere if cout_matiere > 0 else None

    # Équivalents au kilo (utiles surtout pour la pièce : comparer vente vs achat en €/kg).
    # Chaque terme n'est renseigné que s'il est dérivable — sinon None (jamais inventé).
    if unite_vente == "piece":
        ppk = float(poids_piece_kg) if poids_piece_kg and float(poids_piece_kg) > 0 else None
        vente_ht_kg = round(prix_vente_ht / ppk, 4) if ppk else None
        # Coût matière ramené au kg : soit l'achat €/kg direct, soit coût pièce ÷ poids.
        if achat is not None:
            cout_kg = round(achat, 4)
        elif ppk:
            cout_kg = round(cout_matiere / ppk, 4)
        else:
            cout_kg = None
    else:
        vente_ht_kg = round(prix_vente_ht, 4)
        cout_kg = round(cout_matiere, 4)

    return {
        "unite": "piece" if unite_vente == "piece" else "kg",
        "base_label": base_label,
        "prix_vente_ttc": round(ttc, 2),
        "prix_vente_ht": round(prix_vente_ht, 4),
        "tva_percent": round(tva, 2),
        "achat_ref_kg": round(achat, 4) if achat is not None else None,
        "poids_piece_kg": round(float(poids_piece_kg), 4) if poids_piece_kg else None,
        "cout_matiere": round(cout_matiere, 4),
        # Équivalents au kilo (utiles surtout pour la pièce : comparer vente vs achat en €/kg).
        "vente_ht_kg": vente_ht_kg,
        "cout_kg": cout_kg,
        # 'marge_kg' conservé comme alias générique de la marge dans l'unité (rétrocompat front).
        "marge_kg": round(marge, 4),
        "marge": round(marge, 4),
        "taux_marge": round(taux, 4) if taux is not None else None,
        "coef": round(coef, 4) if coef is not None else None,
    }


def _normaliser_texte(s: str) -> set:
    """Tokens normalisés (minuscule, sans accents, mots de 2+ lettres) d'un libellé,
    pour mesurer la proximité sémantique entre désignations fournisseurs."""
    if not s:
        return set()
    s = unicodedata.normalize("NFKD", s.lower())
    s = "".join(c for c in s if not unicodedata.combining(c))
    return {t for t in "".join(c if c.isalnum() else " " for c in s).split() if len(t) >= 2}


def _similarite(a: str, b: str) -> float:
    """Indice de Jaccard entre les tokens de deux désignations (0..1)."""
    ta, tb = _normaliser_texte(a), _normaliser_texte(b)
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


@router.get("/comparatif/stats")
async def comparatif_stats(_=Depends(require_admin)):
    """Nombre d'articles actifs du catalogue non encore rattachés à un groupe."""
    async with get_db() as db:
        rows = await db.execute_fetchall(
            """
            SELECT COUNT(*) FROM catalogue_fournisseur c
            JOIN fournisseurs f ON f.id = c.fournisseur_id
            WHERE f.boutique_id = 1 AND c.actif = 1
              AND c.id NOT IN (SELECT catalogue_fournisseur_id FROM comparatif_groupe_ligne)
            """
        )
        return {"articles_non_groupes": rows[0][0] if rows else 0}


@router.get("/comparatif/ventes-non-reliees")
async def comparatif_ventes_non_reliees(_=Depends(require_admin)):
    """Produits du catalogue de VENTE actifs qui ne sont reliés à AUCUN groupe de comparaison
    → aucun suivi de marge. Vue « couverture du catalogue »."""
    async with get_db() as db:
        cur = await db.execute(
            """
            SELECT v.id, v.nom, v.prix_vente_ttc, v.unite_vente, v.famille, v.sous_famille
            FROM catalogue_vente v
            WHERE v.boutique_id = 1 AND v.actif = 1
              AND v.id NOT IN (SELECT catalogue_vente_id FROM comparatif_groupe_vente)
            ORDER BY v.famille, v.sous_famille, v.nom
            """
        )
        produits = [dict(r) for r in await cur.fetchall()]
        return {"total": len(produits), "produits": produits}


@router.get("/comparatif/recherche-ventes")
async def comparatif_recherche_ventes(q: str = "", _=Depends(require_admin)):
    """Recherche un produit du catalogue de VENTE par nom et renvoie, pour chacun,
    le groupe de comparaison auquel il est relié (s'il y en a un). Sert à partir du
    produit à vendre pour sauter directement à son VS / sa marge."""
    terme = (q or "").strip()
    async with get_db() as db:
        sql = """
            SELECT v.id, v.nom, v.prix_vente_ttc, v.unite_vente, v.famille, v.sous_famille,
                   gv.groupe_id AS groupe_id, g.nom AS groupe_nom
            FROM catalogue_vente v
            LEFT JOIN comparatif_groupe_vente gv ON gv.catalogue_vente_id = v.id
            LEFT JOIN comparatif_groupe g        ON g.id = gv.groupe_id
            WHERE v.boutique_id = 1 AND v.actif = 1
        """
        params: list = []
        if terme:
            sql += " AND v.nom LIKE ?"
            params.append(f"%{terme}%")
        sql += " ORDER BY v.nom LIMIT 50"
        cur = await db.execute(sql, params)
        produits = [dict(r) for r in await cur.fetchall()]
        return {"total": len(produits), "produits": produits}


@router.get("/comparatif/recherche-achats")
async def comparatif_recherche_achats(q: str = "", _=Depends(require_admin)):
    """Recherche un article du catalogue d'ACHAT par désignation (ou code) et renvoie, pour
    chacun, le groupe de comparaison auquel il est déjà rattaché (s'il y en a un) + son €/kg.
    Miroir de recherche-ventes : sert à partir d'un produit de vente pour retrouver l'article
    d'achat à lui associer (suivi de marge)."""
    terme = (q or "").strip()
    async with get_db() as db:
        # Un article peut appartenir à plusieurs groupes (PK composite) : on n'en garde qu'un
        # représentatif (le plus petit groupe_id) via une sous-requête, pour éviter les doublons.
        sql = """
            SELECT c.*, f.nom AS fournisseur_nom,
                   (SELECT MIN(gl.groupe_id) FROM comparatif_groupe_ligne gl
                    WHERE gl.catalogue_fournisseur_id = c.id) AS groupe_id,
                   (SELECT g.nom FROM comparatif_groupe_ligne gl
                    JOIN comparatif_groupe g ON g.id = gl.groupe_id
                    WHERE gl.catalogue_fournisseur_id = c.id
                    ORDER BY gl.groupe_id LIMIT 1) AS groupe_nom
            FROM catalogue_fournisseur c
            JOIN fournisseurs f ON f.id = c.fournisseur_id
            WHERE f.boutique_id = 1 AND c.actif = 1
        """
        params: list = []
        if terme:
            sql += " AND (c.designation LIKE ? OR c.code_article LIKE ?)"
            params.extend([f"%{terme}%", f"%{terme}%"])
        sql += " ORDER BY c.designation LIMIT 50"
        cur = await db.execute(sql, params)
        articles = []
        for r in await cur.fetchall():
            a = dict(r)
            a["prix_kg"] = _prix_kg_article(a)
            a["prix_piece"] = _prix_piece_article(a)
            articles.append(a)
        return {"total": len(articles), "articles": articles}


# ── Liaison directe vente ↔ achat (sans passer par l'écran du comparateur) ──────────
# La liaison reste portée par le groupe comparatif (cf. get_comparatif) : ces routes ne
# font que la LIRE / l'ÉCRIRE depuis un produit de vente ou un article d'achat.

def _achat_resume(ligne: dict, reference_id) -> dict:
    return {
        "id": ligne["id"],
        "designation": ligne.get("designation"),
        "code_article": ligne.get("code_article"),
        "fournisseur_nom": ligne.get("fournisseur_nom"),
        "format_prix": ligne.get("format_prix"),
        "prix_achat_ht": ligne.get("prix_achat_ht"),
        "prix_kg": ligne.get("prix_kg"),
        "prix_piece": _prix_piece_article(ligne),
        "actif": bool(ligne.get("actif")),
        "meilleur": bool(ligne.get("meilleur")),
        "est_reference": ligne["id"] == reference_id,
    }


async def _liaison_vente(cv_id: int, auth) -> dict:
    async with get_db() as db:
        cur = await db.execute(
            "SELECT groupe_id FROM comparatif_groupe_vente WHERE catalogue_vente_id = ?", (cv_id,)
        )
        r = await cur.fetchone()
    if not r:
        return {"catalogue_vente_id": cv_id, "groupe_id": None, "groupe_nom": None,
                "reference_id": None, "reference_inactive": False, "marge": None,
                "achats": [], "autres_ventes": []}
    detail = await get_comparatif(r["groupe_id"], auth)
    pv = next((p for p in detail["produits_vente"] if p["id"] == cv_id), None) or {}
    ref = pv.get("ligne_choisie_id")
    return {
        "catalogue_vente_id": cv_id,
        "groupe_id": detail["groupe"]["id"],
        "groupe_nom": detail["groupe"]["nom"],
        "reference_id": ref,
        "reference_inactive": bool(pv.get("reference_inactive")),
        "marge": pv.get("marge"),
        # Référence d'abord, puis les autres achats du groupe.
        "achats": sorted((_achat_resume(l, ref) for l in detail["lignes"]),
                         key=lambda a: not a["est_reference"]),
        # Autres produits de vente qui partagent ce groupe (retirer un achat les concerne aussi).
        "autres_ventes": [p["nom"] for p in detail["produits_vente"] if p["id"] != cv_id],
    }


@router.get("/comparatif/liaison-vente/{cv_id}")
async def comparatif_liaison_vente(cv_id: int, _=Depends(require_admin)):
    """Articles d'ACHAT liés à un produit de VENTE (ceux de son groupe), la référence en tête,
    + la marge du produit. groupe_id null = produit non relié."""
    return await _liaison_vente(cv_id, _)


@router.get("/comparatif/liaison-achat/{cf_id}")
async def comparatif_liaison_achat(cf_id: int, _=Depends(require_admin)):
    """Produits de VENTE liés à un article d'ACHAT (via les groupes qui contiennent l'article).
    Pour chacun : cet article est-il SA référence de marge ? sinon, quel achat l'est."""
    async with get_db() as db:
        cur = await db.execute(
            """SELECT gl.groupe_id FROM comparatif_groupe_ligne gl
               JOIN comparatif_groupe g ON g.id = gl.groupe_id AND g.boutique_id = 1
               WHERE gl.catalogue_fournisseur_id = ? ORDER BY gl.groupe_id""",
            (cf_id,),
        )
        groupes = [r["groupe_id"] for r in await cur.fetchall()]
    ventes = []
    for gid in groupes:
        detail = await get_comparatif(gid, _)
        par_id = {l["id"]: l for l in detail["lignes"]}
        cette_ligne = par_id.get(cf_id) or {}
        for pv in detail["produits_vente"]:
            ref = pv.get("ligne_choisie_id")
            ref_ligne = par_id.get(ref)
            # Marge si ce produit était calculé sur CET achat (= la marge officielle s'il est la réf).
            marge_cet_achat = _calc_marge(
                pv.get("prix_vente_ttc"), pv.get("tva_percent"), cette_ligne.get("prix_kg"),
                unite_vente=pv.get("unite_vente") or "kg",
                poids_piece_kg=pv.get("poids_piece_kg"),
                achat_ref_piece=_prix_piece_article(cette_ligne) if cette_ligne else None,
            )
            ventes.append({
                "id": pv["id"],
                "nom": pv.get("nom"),
                "prix_vente_ttc": pv.get("prix_vente_ttc"),
                "unite_vente": pv.get("unite_vente") or "kg",
                "actif": bool(pv.get("actif")),
                "groupe_id": gid,
                "groupe_nom": detail["groupe"]["nom"],
                "est_reference": ref == cf_id,
                "reference_designation": ref_ligne.get("designation") if ref_ligne else None,
                "reference_fournisseur": ref_ligne.get("fournisseur_nom") if ref_ligne else None,
                "reference_inactive": bool(pv.get("reference_inactive")),
                "marge": pv.get("marge"),
                "marge_cet_achat": marge_cet_achat,
            })
    return {"catalogue_fournisseur_id": cf_id, "ventes": ventes}


class LiaisonDirecte(BaseModel):
    catalogue_vente_id: int
    catalogue_fournisseur_id: int
    # True = devient la référence de marge du produit ; None = seulement si le produit
    # n'a pas encore de référence valable ; False = ne touche pas à la référence.
    reference: Optional[bool] = None


@router.post("/comparatif/lier")
async def comparatif_lier(body: LiaisonDirecte, _=Depends(require_admin)):
    """Relie en un appel un produit de vente et un article d'achat : retrouve (ou crée) le
    groupe du produit de vente, y ajoute l'article, et le prend comme référence de marge si
    demandé ou si le produit n'en a pas encore. Renvoie l'état de liaison du produit."""
    cv_id, cf_id = body.catalogue_vente_id, body.catalogue_fournisseur_id
    async with get_db() as db:
        cur_v = await db.execute(
            "SELECT nom, sous_famille FROM catalogue_vente WHERE id = ? AND boutique_id = 1",
            (cv_id,),
        )
        v = await cur_v.fetchone()
        if not v:
            raise HTTPException(404, "Produit de vente introuvable")
        cur_a = await db.execute(
            """SELECT c.id FROM catalogue_fournisseur c
               JOIN fournisseurs f ON f.id = c.fournisseur_id
               WHERE c.id = ? AND f.boutique_id = 1""",
            (cf_id,),
        )
        if not await cur_a.fetchone():
            raise HTTPException(404, "Article d'achat introuvable")

        cur_g = await db.execute(
            "SELECT groupe_id, ligne_choisie_id FROM comparatif_groupe_vente WHERE catalogue_vente_id = ?",
            (cv_id,),
        )
        gv = await cur_g.fetchone()
        if gv:
            groupe_id, ref_actuelle = gv["groupe_id"], gv["ligne_choisie_id"]
        else:
            cur_n = await db.execute(
                "INSERT INTO comparatif_groupe (boutique_id, nom, sous_famille) VALUES (1, ?, ?)",
                (v["nom"], v["sous_famille"]),
            )
            groupe_id, ref_actuelle = cur_n.lastrowid, None
            await db.execute(
                "INSERT INTO comparatif_groupe_vente (groupe_id, catalogue_vente_id) VALUES (?, ?)",
                (groupe_id, cv_id),
            )
        await db.execute(
            "INSERT OR IGNORE INTO comparatif_groupe_ligne (groupe_id, catalogue_fournisseur_id) VALUES (?, ?)",
            (groupe_id, cf_id),
        )

        # La référence actuelle est-elle encore valable (dans le groupe ET active) ?
        ref_valable = False
        if ref_actuelle is not None:
            cur_r = await db.execute(
                """SELECT c.actif FROM comparatif_groupe_ligne gl
                   JOIN catalogue_fournisseur c ON c.id = gl.catalogue_fournisseur_id
                   WHERE gl.groupe_id = ? AND gl.catalogue_fournisseur_id = ?""",
                (groupe_id, ref_actuelle),
            )
            rr = await cur_r.fetchone()
            ref_valable = bool(rr and rr["actif"])
        await db.commit()

    prendre_ref = body.reference is True or (body.reference is None and not ref_valable)
    if prendre_ref and ref_actuelle != cf_id:
        # Même porte que le comparateur (suivi des variations de coût → prix à revoir).
        await set_comparatif_vente_reference(
            groupe_id, cv_id, ComparatifReferenceUpdate(ligne_choisie_id=cf_id), _
        )
    return await _liaison_vente(cv_id, _)


@router.post("/comparatif/groupes/from-vente", status_code=201)
async def create_groupe_from_vente(body: ComparatifVenteLink, _=Depends(require_admin)):
    """Crée un groupe de comparaison nommé d'après un produit de vente et lui associe ce produit,
    en un seul appel. Sert à démarrer le suivi de marge d'un produit vendu non encore relié."""
    async with get_db() as db:
        cur_v = await db.execute(
            "SELECT nom, sous_famille FROM catalogue_vente WHERE id = ? AND boutique_id = 1 AND actif = 1",
            (body.catalogue_vente_id,),
        )
        v = await cur_v.fetchone()
        if not v:
            raise HTTPException(404, "Produit de vente introuvable")
        # Refus si déjà relié (cardinalité vente unique).
        cur_d = await db.execute(
            "SELECT 1 FROM comparatif_groupe_vente WHERE catalogue_vente_id = ?",
            (body.catalogue_vente_id,),
        )
        if await cur_d.fetchone():
            raise HTTPException(409, "Ce produit de vente est déjà associé à un groupe")

        cur_g = await db.execute(
            "INSERT INTO comparatif_groupe (boutique_id, nom, sous_famille) VALUES (1, ?, ?)",
            (v["nom"], v["sous_famille"]),
        )
        groupe_id = cur_g.lastrowid
        await db.execute(
            "INSERT INTO comparatif_groupe_vente (groupe_id, catalogue_vente_id) VALUES (?, ?)",
            (groupe_id, body.catalogue_vente_id),
        )
        await db.commit()
        cur2 = await db.execute("SELECT * FROM comparatif_groupe WHERE id = ?", (groupe_id,))
        return dict(await cur2.fetchone())


@router.post("/comparatif/groupes/from-ventes-bulk", status_code=201)
async def create_groupes_from_ventes_bulk(_=Depends(require_admin)):
    """Crée d'un coup un groupe par produit de vente NON ENCORE RELIÉ (nommé d'après le produit,
    associé). Démarre le suivi de marge sur tout le reste du catalogue vente en une fois.
    Idempotent vis-à-vis du re-clic : ne touche pas aux produits déjà reliés."""
    async with get_db() as db:
        cur = await db.execute(
            """
            SELECT id, nom, sous_famille FROM catalogue_vente
            WHERE boutique_id = 1 AND actif = 1
              AND id NOT IN (SELECT catalogue_vente_id FROM comparatif_groupe_vente)
            ORDER BY nom
            """
        )
        produits = [dict(r) for r in await cur.fetchall()]
        cree = 0
        for p in produits:
            cur_g = await db.execute(
                "INSERT INTO comparatif_groupe (boutique_id, nom, sous_famille) VALUES (1, ?, ?)",
                (p["nom"], p["sous_famille"]),
            )
            await db.execute(
                "INSERT INTO comparatif_groupe_vente (groupe_id, catalogue_vente_id) VALUES (?, ?)",
                (cur_g.lastrowid, p["id"]),
            )
            cree += 1
        await db.commit()
    return {"crees": cree}


@router.post("/comparatif/viande/reorganiser", status_code=200)
async def reorganiser_viande(_=Depends(require_admin)):
    """Réorganise la VIANDE par sous-famille (Bœuf, Veau…) au lieu d'un groupe par produit.

    1) Supprime les groupes dont le produit de vente associé est de famille « Viande », SANS
       référence d'achat choisie ET SANS aucun article d'achat (vraiment vides → 0 travail perdu).
       Les groupes viande qui ont déjà des achats sont ÉPARGNÉS et listés (epargnes).
    2) Crée un groupe par SOUS-FAMILLE viande ayant ≥ 1 produit de vente, et y associe tous les
       produits de vente viande de cette sous-famille (libérés en 1 ou pas encore reliés).
    Idempotent : relancer ne duplique pas (réutilise un groupe existant de même sous-famille viande).
    """
    async with get_db() as db:
        # — Étape 1 : supprimer les groupes viande vides (sans réf + sans article d'achat) —
        cur = await db.execute(
            """
            SELECT g.id AS groupe_id, gv.catalogue_vente_id, gv.ligne_choisie_id,
                   v.nom AS vente_nom, v.sous_famille,
                   (SELECT COUNT(*) FROM comparatif_groupe_ligne gl WHERE gl.groupe_id = g.id) AS nb_achats
            FROM comparatif_groupe g
            JOIN comparatif_groupe_vente gv ON gv.groupe_id = g.id
            JOIN catalogue_vente v ON v.id = gv.catalogue_vente_id
            WHERE g.boutique_id = 1 AND LOWER(TRIM(COALESCE(v.famille,''))) = 'viande'
            """
        )
        rows = [dict(r) for r in await cur.fetchall()]

        # Sous-familles viande de référence (un groupe nommé ainsi = groupe-cible, à ne PAS supprimer).
        SF_VIANDE = {"boeuf", "bœuf", "veau", "agneau", "porc", "cheval", "volaille"}

        supprimes = 0
        epargnes = []          # groupes viande gardés car ils ont déjà des achats
        produits_a_replacer = []  # (catalogue_vente_id, sous_famille) à regrouper par sous-famille
        for r in rows:
            vide = (r["ligne_choisie_id"] is None) and (r["nb_achats"] == 0)
            # Ne JAMAIS supprimer un groupe-cible (nom = sous-famille viande) : c'est la destination.
            cur_nom = await db.execute("SELECT nom FROM comparatif_groupe WHERE id = ?", (r["groupe_id"],))
            nom_g = (await cur_nom.fetchone())["nom"]
            est_cible = (nom_g or "").strip().lower() in SF_VIANDE
            if est_cible:
                continue  # groupe-cible (destination) : on n'y touche pas, ni suppr ni épargne
            if vide:
                # Supprime le groupe (la liaison vente part en CASCADE) → produit libéré.
                await db.execute("DELETE FROM comparatif_groupe_ligne WHERE groupe_id = ?", (r["groupe_id"],))
                await db.execute("DELETE FROM comparatif_groupe_vente WHERE groupe_id = ?", (r["groupe_id"],))
                await db.execute("DELETE FROM comparatif_groupe WHERE id = ?", (r["groupe_id"],))
                supprimes += 1
                produits_a_replacer.append((r["catalogue_vente_id"], r["sous_famille"]))
            else:
                # Groupe « 1 par produit » avec déjà des achats → on l'épargne (travail réel).
                epargnes.append({"groupe_id": r["groupe_id"], "vente_nom": r["vente_nom"],
                                 "nb_achats": r["nb_achats"]})

        # Ajouter aussi les produits de vente viande NON ENCORE RELIÉS (à regrouper).
        cur_libres = await db.execute(
            """
            SELECT v.id, v.sous_famille FROM catalogue_vente v
            WHERE v.boutique_id = 1 AND v.actif = 1
              AND LOWER(TRIM(COALESCE(v.famille,''))) = 'viande'
              AND v.id NOT IN (SELECT catalogue_vente_id FROM comparatif_groupe_vente)
            """
        )
        for r in await cur_libres.fetchall():
            produits_a_replacer.append((r["id"], r["sous_famille"]))

        # — Étape 2 : (re)grouper par sous-famille —
        # Regrouper les produits à replacer par sous-famille (ignorer ceux sans sous-famille :
        # impossible de les ranger automatiquement → on les laisse non reliés, signalés à part).
        par_sf = {}
        sans_sf = 0
        vus = set()
        for cv_id, sf in produits_a_replacer:
            if cv_id in vus:        # un produit supprimé puis re-capté comme « libre » : 1 seule fois
                continue
            vus.add(cv_id)
            sf_norm = (sf or "").strip()
            if not sf_norm:
                sans_sf += 1
                continue
            par_sf.setdefault(sf_norm, []).append(cv_id)

        groupes_crees = 0
        for sf, cv_ids in par_sf.items():
            # Réutiliser un groupe viande existant de cette sous-famille s'il y en a un
            # (épargné à l'étape 1), sinon en créer un nommé d'après la sous-famille.
            cur_ex = await db.execute(
                """
                SELECT g.id FROM comparatif_groupe g
                WHERE g.boutique_id = 1 AND g.nom = ? AND g.sous_famille = ? LIMIT 1
                """,
                (sf, sf),
            )
            ex = await cur_ex.fetchone()
            if ex:
                groupe_id = ex["id"]
            else:
                cur_g = await db.execute(
                    "INSERT INTO comparatif_groupe (boutique_id, nom, sous_famille) VALUES (1, ?, ?)",
                    (sf, sf),
                )
                groupe_id = cur_g.lastrowid
                groupes_crees += 1
            for cv_id in cv_ids:
                await db.execute(
                    "INSERT OR IGNORE INTO comparatif_groupe_vente (groupe_id, catalogue_vente_id) VALUES (?, ?)",
                    (groupe_id, cv_id),
                )

        await db.commit()
    return {
        "groupes_supprimes": supprimes,
        "groupes_crees": groupes_crees,
        "sous_familles": sorted(par_sf.keys()),
        "produits_sans_sous_famille": sans_sf,
        "groupes_epargnes": epargnes,
    }


@router.get("/comparatif/groupes/{groupe_id}/achats-suggestions")
async def comparatif_achats_suggestions(groupe_id: int, _=Depends(require_admin)):
    """Articles d'ACHAT du catalogue à proposer pour CE groupe, par proximité sémantique
    avec le nom du groupe (= le produit de vente). Sert à remplir un groupe créé depuis un
    produit de vente. Exclut les articles déjà dans le groupe. Trié par similarité décroissante
    puis €/kg croissant. Seuls les articles avec un minimum de proximité (> 0) sont renvoyés.

    Si le produit de vente associé a une sous-famille, les achats de la MÊME sous-famille sont
    BOOSTÉS (remontent en tête) — préférence, pas exclusion : tout reste visible."""
    async with get_db() as db:
        cur = await db.execute(
            "SELECT nom FROM comparatif_groupe WHERE id = ? AND boutique_id = 1", (groupe_id,)
        )
        grp = await cur.fetchone()
        if not grp:
            raise HTTPException(404, "Groupe introuvable")
        nom = grp["nom"]

        # Sous-famille du produit de vente associé (pour le boost de pertinence).
        cur_sf = await db.execute(
            """SELECT v.sous_famille FROM comparatif_groupe_vente gv
               JOIN catalogue_vente v ON v.id = gv.catalogue_vente_id
               WHERE gv.groupe_id = ? LIMIT 1""",
            (groupe_id,),
        )
        row_sf = await cur_sf.fetchone()
        sf_vente = (row_sf["sous_famille"] or "").strip().lower() if row_sf else ""

        cur_d = await db.execute(
            "SELECT catalogue_fournisseur_id FROM comparatif_groupe_ligne WHERE groupe_id = ?",
            (groupe_id,),
        )
        deja = {r[0] for r in await cur_d.fetchall()}

        cur_c = await db.execute(
            """
            SELECT c.*, f.nom AS fournisseur_nom
            FROM catalogue_fournisseur c
            JOIN fournisseurs f ON f.id = c.fournisseur_id
            WHERE f.boutique_id = 1 AND c.actif = 1
            """
        )
        # Cœur sémantique du nom de groupe (mêmes règles que le clustering : sans packaging/unités).
        coeur_nom = _coeur_tokens(nom)
        suggestions = []
        for r in await cur_c.fetchall():
            a = dict(r)
            if a["id"] in deja:
                continue
            score = _similarite(nom, a["designation"])
            # Exiger au moins un mot-cœur commun pour éviter le bruit (ex. juste « de »).
            if score <= 0 or not (coeur_nom & _coeur_tokens(a["designation"])):
                continue
            # Boost si même sous-famille que le produit de vente (préférence).
            meme_sf = bool(sf_vente) and (a.get("sous_famille") or "").strip().lower() == sf_vente
            a["meme_sous_famille"] = meme_sf
            a["score"] = round(score, 3)
            a["prix_kg"] = _prix_kg_article(a)
            suggestions.append(a)

        # Tri : même sous-famille d'abord, puis score, puis €/kg croissant (None en dernier).
        suggestions.sort(key=lambda x: (
            not x["meme_sous_famille"],
            -x["score"],
            x["prix_kg"] is None,
            x["prix_kg"] if x["prix_kg"] is not None else 0.0,
        ))
        return suggestions[:40]


@router.get("/comparatif/marge-incalculable")
async def comparatif_marge_incalculable(_=Depends(require_admin)):
    """Groupes DÉJÀ associés à un produit de vente, mais dont la marge ne peut pas
    être calculée parce qu'il manque une info en amont. On ne signale que là où il y
    a une intention de marge (produit de vente relié) — pas tout le catalogue.

    Une entrée par PRODUIT DE VENTE associé (1 groupe → N ventes) dont la marge est bloquée.
    Motif (premier rencontré) :
      - 'reference'   : aucune ligne fournisseur de référence (⭐) choisie pour le groupe.
      - 'prix_achat'  : la référence existe mais son €/kg est indisponible (prix absent / colis sans poids).
      - 'prix_vente'  : le produit de vente n'a pas de prix de vente.
      - 'poids_piece' : produit vendu à la pièce sans poids unitaire renseigné.
    (0 € d'achat n'est PAS un trou : produit gratuit, marge = 100 %.)
    """
    async with get_db() as db:
        cur = await db.execute(
            """
            SELECT g.id AS groupe_id, g.nom AS groupe_nom, gv.ligne_choisie_id,
                   v.id AS catalogue_vente_id, v.nom AS vente_nom, v.prix_vente_ttc,
                   v.unite_vente, v.poids_piece_kg
            FROM comparatif_groupe_vente gv
            JOIN comparatif_groupe g ON g.id = gv.groupe_id
            JOIN catalogue_vente v   ON v.id = gv.catalogue_vente_id
            WHERE g.boutique_id = 1
            ORDER BY g.nom, v.nom
            """
        )
        assoc = [dict(r) for r in await cur.fetchall()]

        # €/kg des références (mémoïsé par ligne_choisie_id).
        ref_cache = {}
        async def ref_kg(ligne_id):
            if ligne_id in ref_cache:
                return ref_cache[ligne_id]
            cur_l = await db.execute(
                "SELECT format_prix, prix_achat_ht, poids_colis_kg, famille, poids_unitaire_kg, qte_par_colis FROM catalogue_fournisseur WHERE id = ?",
                (ligne_id,),
            )
            l = await cur_l.fetchone()
            pk = _prix_kg_article(dict(l)) if l else None
            ref_cache[ligne_id] = pk
            return pk

        bloques = []
        for a in assoc:
            motif = detail = None
            if a["ligne_choisie_id"] is None:
                motif, detail = "reference", "Aucun fournisseur de référence choisi"
            elif await ref_kg(a["ligne_choisie_id"]) is None:
                motif, detail = "prix_achat", "Prix au kilo de la référence indisponible (prix manquant ou colis sans poids)"
            elif a["prix_vente_ttc"] is None:
                motif, detail = "prix_vente", "Pas de prix de vente sur le produit"
            elif (a.get("unite_vente") == "piece") and not a.get("poids_piece_kg"):
                motif, detail = "poids_piece", "Vendu à la pièce mais poids d'une pièce non renseigné"
            if motif:
                bloques.append({
                    "groupe_id": a["groupe_id"],
                    "groupe_nom": a["groupe_nom"],
                    "catalogue_vente_id": a["catalogue_vente_id"],
                    "vente_nom": a["vente_nom"],
                    "motif": motif,
                    "detail": detail,
                })
        return {"total": len(bloques), "groupes": bloques}


@router.get("/comparatif/groupes")
async def list_comparatif_groupes(_=Depends(require_admin)):
    """Liste des groupes de comparaison, avec le nombre d'articles de chacun."""
    async with get_db() as db:
        cur = await db.execute(
            """
            SELECT g.*, COUNT(gl.catalogue_fournisseur_id) AS nb_lignes
            FROM comparatif_groupe g
            LEFT JOIN comparatif_groupe_ligne gl ON gl.groupe_id = g.id
            WHERE g.boutique_id = 1
            GROUP BY g.id
            ORDER BY g.nom
            """
        )
        return [dict(r) for r in await cur.fetchall()]


@router.post("/comparatif/groupes", status_code=201)
async def create_comparatif_groupe(body: ComparatifGroupeCreate, _=Depends(require_admin)):
    nom = (body.nom or "").strip()
    if not nom:
        raise HTTPException(400, "Le nom du groupe est obligatoire")
    async with get_db() as db:
        cur = await db.execute(
            "INSERT INTO comparatif_groupe (boutique_id, nom, sous_famille) VALUES (1, ?, ?)",
            (nom, body.sous_famille),
        )
        await db.commit()
        cur2 = await db.execute("SELECT * FROM comparatif_groupe WHERE id = ?", (cur.lastrowid,))
        return dict(await cur2.fetchone())


@router.put("/comparatif/groupes/{groupe_id}")
async def update_comparatif_groupe(groupe_id: int, body: ComparatifGroupeUpdate, _=Depends(require_admin)):
    async with get_db() as db:
        cur = await db.execute(
            "SELECT id FROM comparatif_groupe WHERE id = ? AND boutique_id = 1", (groupe_id,)
        )
        if not await cur.fetchone():
            raise HTTPException(404, "Groupe introuvable")
        fields = {k: v for k, v in body.model_dump().items() if v is not None}
        if "nom" in fields:
            fields["nom"] = fields["nom"].strip()
            if not fields["nom"]:
                raise HTTPException(400, "Le nom ne peut pas être vide")
        if not fields:
            raise HTTPException(400, "Aucun champ à modifier")
        set_clause = ", ".join(f"{k} = ?" for k in fields)
        await db.execute(
            f"UPDATE comparatif_groupe SET {set_clause} WHERE id = ?",
            list(fields.values()) + [groupe_id],
        )
        await db.commit()
        cur2 = await db.execute("SELECT * FROM comparatif_groupe WHERE id = ?", (groupe_id,))
        return dict(await cur2.fetchone())


@router.delete("/comparatif/groupes/{groupe_id}")
async def delete_comparatif_groupe(groupe_id: int, _=Depends(require_admin)):
    async with get_db() as db:
        cur = await db.execute(
            "SELECT id FROM comparatif_groupe WHERE id = ? AND boutique_id = 1", (groupe_id,)
        )
        if not await cur.fetchone():
            raise HTTPException(404, "Groupe introuvable")
        await db.execute("DELETE FROM comparatif_groupe_ligne WHERE groupe_id = ?", (groupe_id,))
        await db.execute("DELETE FROM comparatif_groupe WHERE id = ?", (groupe_id,))
        await db.commit()
        return {"supprime": True}


@router.post("/comparatif/groupes/{groupe_id}/lignes", status_code=201)
async def add_comparatif_ligne(groupe_id: int, body: ComparatifLigneAdd, _=Depends(require_admin)):
    """Ajoute un article du catalogue au groupe de comparaison."""
    async with get_db() as db:
        cur = await db.execute(
            "SELECT id FROM comparatif_groupe WHERE id = ? AND boutique_id = 1", (groupe_id,)
        )
        if not await cur.fetchone():
            raise HTTPException(404, "Groupe introuvable")
        cur_a = await db.execute(
            """SELECT c.id FROM catalogue_fournisseur c
               JOIN fournisseurs f ON f.id = c.fournisseur_id
               WHERE c.id = ? AND f.boutique_id = 1""",
            (body.catalogue_fournisseur_id,),
        )
        if not await cur_a.fetchone():
            raise HTTPException(404, "Article catalogue introuvable")
        await db.execute(
            "INSERT OR IGNORE INTO comparatif_groupe_ligne (groupe_id, catalogue_fournisseur_id) VALUES (?, ?)",
            (groupe_id, body.catalogue_fournisseur_id),
        )
        await db.commit()
        return {"ajoute": True}


@router.delete("/comparatif/groupes/{groupe_id}/lignes/{cat_id}")
async def remove_comparatif_ligne(groupe_id: int, cat_id: int, _=Depends(require_admin)):
    async with get_db() as db:
        await db.execute(
            "DELETE FROM comparatif_groupe_ligne WHERE groupe_id = ? AND catalogue_fournisseur_id = ?",
            (groupe_id, cat_id),
        )
        # Nettoyer les références orphelines : tout produit de vente qui pointait cette ligne
        # d'achat perd sa référence (sa marge retombera « indisponible » proprement).
        await db.execute(
            "UPDATE comparatif_groupe_vente SET ligne_choisie_id = NULL WHERE groupe_id = ? AND ligne_choisie_id = ?",
            (groupe_id, cat_id),
        )
        # (Legacy) ancienne référence globale du groupe, si encore renseignée.
        await db.execute(
            "UPDATE comparatif_groupe SET ligne_choisie_id = NULL WHERE id = ? AND ligne_choisie_id = ?",
            (groupe_id, cat_id),
        )
        await db.commit()
        return {"retire": True}


@router.get("/comparatif/groupes/{groupe_id}")
async def get_comparatif(groupe_id: int, _=Depends(require_admin)):
    """Le « VS » : les articles du groupe enrichis du prix €/kg normalisé, le moins
    cher (par €/kg calculable) marqué `meilleur`."""
    async with get_db() as db:
        cur = await db.execute(
            "SELECT * FROM comparatif_groupe WHERE id = ? AND boutique_id = 1", (groupe_id,)
        )
        groupe = await cur.fetchone()
        if not groupe:
            raise HTTPException(404, "Groupe introuvable")

        cur_l = await db.execute(
            """
            SELECT c.*, f.nom AS fournisseur_nom
            FROM comparatif_groupe_ligne gl
            JOIN catalogue_fournisseur c ON c.id = gl.catalogue_fournisseur_id
            JOIN fournisseurs f ON f.id = c.fournisseur_id
            WHERE gl.groupe_id = ?
            ORDER BY f.nom, c.designation
            """,
            (groupe_id,),
        )
        lignes = [dict(r) for r in await cur_l.fetchall()]

        groupe = dict(groupe)

        # €/kg de chaque ligne d'achat (indexé pour la marge par produit de vente).
        # On indexe AUSSI le prix d'UNE pièce dérivé du colis (prix_colis ÷ qte_par_colis) :
        # pour une vente à la pièce, c'est le coût honnête, sans passer par le poids (qui,
        # mal saisi, fausse tout — cf. audit conversions pièce/colis/kg).
        prix_kg_par_ligne = {}
        prix_piece_par_ligne = {}
        for ligne in lignes:
            pk = _prix_kg_article(ligne)
            ligne["prix_kg"] = pk
            ligne["meilleur"] = False
            prix_kg_par_ligne[ligne["id"]] = pk
            prix_piece_par_ligne[ligne["id"]] = _prix_piece_article(ligne)

        # Un article désactivé (plus commandé) ne peut pas être « le meilleur achat ».
        prix_valides = [l["prix_kg"] for l in lignes if l["prix_kg"] is not None and l.get("actif")]
        if prix_valides:
            meilleur_prix = min(prix_valides)
            for ligne in lignes:
                if ligne["prix_kg"] == meilleur_prix and ligne.get("actif"):
                    ligne["meilleur"] = True

        # Tri des colonnes du moins cher au plus cher (par €/kg normalisé). Les articles
        # sans €/kg calculable (poids colis manquant) passent EN TÊTE pour qu'on pense à
        # les compléter. Tri stable secondaire = ordre SQL (fournisseur, désignation).
        lignes.sort(key=lambda l: (l["prix_kg"] is not None, l["prix_kg"] if l["prix_kg"] is not None else 0.0))

        # Produits de vente associés (1 groupe → N ventes). CHAQUE produit choisit SA propre
        # ligne d'achat de référence (gv.ligne_choisie_id) — 3 cordons bleus vendus = 3 achats
        # différents. Pas de référence choisie → marge indisponible pour ce produit (pas d'héritage).
        cur_v = await db.execute(
            """
            SELECT v.*, gv.ligne_choisie_id AS ligne_choisie_id
            FROM comparatif_groupe_vente gv
            JOIN catalogue_vente v ON v.id = gv.catalogue_vente_id
            WHERE gv.groupe_id = ? AND v.boutique_id = 1
            ORDER BY v.nom
            """,
            (groupe_id,),
        )
        actif_par_ligne = {l["id"]: bool(l.get("actif")) for l in lignes}
        produits_vente = []
        for r in await cur_v.fetchall():
            pv = dict(r)
            ref = pv.get("ligne_choisie_id")
            # Référence désactivée : son prix est figé/périmé → pas de marge affichée, on le signale.
            pv["reference_inactive"] = ref in actif_par_ligne and not actif_par_ligne[ref]
            if pv["reference_inactive"]:
                pv["marge"] = None
                produits_vente.append(pv)
                continue
            # La ligne de référence doit appartenir au groupe (sinon ignorée).
            achat_ref_kg    = prix_kg_par_ligne.get(ref)    if ref in prix_kg_par_ligne    else None
            achat_ref_piece = prix_piece_par_ligne.get(ref) if ref in prix_piece_par_ligne else None
            pv["marge"] = _calc_marge(
                pv.get("prix_vente_ttc"),
                pv.get("tva_percent"),
                achat_ref_kg,
                unite_vente=pv.get("unite_vente") or "kg",
                poids_piece_kg=pv.get("poids_piece_kg"),
                achat_ref_piece=achat_ref_piece,
            )
            produits_vente.append(pv)

        return {
            "groupe": groupe,
            "lignes": lignes,
            "produits_vente": produits_vente,
            # Compat ascendante : 1er produit + sa marge (front legacy / lecture simple).
            "catalogue_vente": produits_vente[0] if produits_vente else None,
            "marge": produits_vente[0]["marge"] if produits_vente else None,
        }


async def _ensure_groupe(db, groupe_id):
    cur = await db.execute(
        "SELECT id FROM comparatif_groupe WHERE id = ? AND boutique_id = 1", (groupe_id,)
    )
    if not await cur.fetchone():
        raise HTTPException(404, "Groupe introuvable")


@router.post("/comparatif/groupes/{groupe_id}/ventes", status_code=201)
async def add_comparatif_vente(
    groupe_id: int, body: ComparatifVenteLink, _=Depends(require_admin)
):
    """Associe un produit de VENTE au groupe (1 groupe → N produits de vente).

    Unicité côté vente : un produit n'appartient qu'à UN groupe. S'il est déjà ailleurs, on le
    DÉPLACE vers ce groupe (retire l'ancienne liaison + sa référence d'achat, devenue caduque).
    """
    async with get_db() as db:
        await _ensure_groupe(db, groupe_id)
        cur_v = await db.execute(
            "SELECT id FROM catalogue_vente WHERE id = ? AND boutique_id = 1 AND actif = 1",
            (body.catalogue_vente_id,),
        )
        if not await cur_v.fetchone():
            raise HTTPException(404, "Produit de vente introuvable")
        # Déjà rattaché ailleurs ? → on déplace (supprime l'ancienne liaison).
        cur_dup = await db.execute(
            "SELECT groupe_id FROM comparatif_groupe_vente WHERE catalogue_vente_id = ?",
            (body.catalogue_vente_id,),
        )
        dup = await cur_dup.fetchone()
        if dup and dup["groupe_id"] != groupe_id:
            await db.execute(
                "DELETE FROM comparatif_groupe_vente WHERE catalogue_vente_id = ?",
                (body.catalogue_vente_id,),
            )
        await db.execute(
            # ligne_choisie_id NULL : la réf d'achat de l'ancien groupe ne vaut plus ici.
            "INSERT OR REPLACE INTO comparatif_groupe_vente (groupe_id, catalogue_vente_id, ligne_choisie_id) VALUES (?, ?, NULL)",
            (groupe_id, body.catalogue_vente_id),
        )
        await db.commit()
    return await get_comparatif(groupe_id, _)


@router.delete("/comparatif/groupes/{groupe_id}/ventes/{cv_id}")
async def remove_comparatif_vente(groupe_id: int, cv_id: int, _=Depends(require_admin)):
    """Délie un produit de vente du groupe (le produit lui-même n'est pas supprimé)."""
    async with get_db() as db:
        await _ensure_groupe(db, groupe_id)
        await db.execute(
            "DELETE FROM comparatif_groupe_vente WHERE groupe_id = ? AND catalogue_vente_id = ?",
            (groupe_id, cv_id),
        )
        await db.commit()
    return await get_comparatif(groupe_id, _)


@router.put("/comparatif/groupes/{groupe_id}/ventes/{cv_id}")
async def update_comparatif_vente(
    groupe_id: int, cv_id: int, body: ComparatifVenteUpdate, _=Depends(require_admin)
):
    """Édite un produit de vente associé depuis le comparateur (prix TTC, unité, poids pièce)
    pour simuler la marge. N'agit que sur un produit RÉELLEMENT rattaché à ce groupe."""
    fournis = body.model_fields_set
    async with get_db() as db:
        await _ensure_groupe(db, groupe_id)
        cur = await db.execute(
            "SELECT 1 FROM comparatif_groupe_vente WHERE groupe_id = ? AND catalogue_vente_id = ?",
            (groupe_id, cv_id),
        )
        if not await cur.fetchone():
            raise HTTPException(404, "Ce produit de vente n'est pas associé à ce groupe")

        sets, vals = [], []
        if "unite_vente" in fournis:
            unite = body.unite_vente if body.unite_vente in ("kg", "piece") else "kg"
            sets.append("unite_vente = ?"); vals.append(unite)
        if "poids_piece_kg" in fournis:
            sets.append("poids_piece_kg = ?"); vals.append(body.poids_piece_kg)
        if "famille" in fournis:
            sets.append("famille = ?"); vals.append(body.famille or None)
        if "sous_famille" in fournis:
            sets.append("sous_famille = ?"); vals.append(body.sous_famille or None)
        if sets:
            vals += [cv_id]
            await db.execute(
                f"UPDATE catalogue_vente SET {', '.join(sets)} WHERE id = ? AND boutique_id = 1",
                vals,
            )
        # Le prix passe par la porte unique du prix de vente (historique + clôture d'une
        # proposition en attente), après l'unité/le poids pour tracer la bonne marge.
        if "prix_vente_ttc" in fournis:
            from src.prix_vente import changer_prix_vente
            await changer_prix_vente(db, cv_id, body.prix_vente_ttc, motif="comparateur",
                                     role=_.get("role", "admin") if isinstance(_, dict) else None)
        await db.commit()
    return await get_comparatif(groupe_id, _)


@router.put("/comparatif/groupes/{groupe_id}/ventes/{cv_id}/reference")
async def set_comparatif_vente_reference(
    groupe_id: int, cv_id: int, body: ComparatifReferenceUpdate, _=Depends(require_admin)
):
    """Désigne la ligne d'achat de RÉFÉRENCE propre à CE produit de vente (sa marge se calcule
    dessus). null = retirer la référence. La ligne doit appartenir au groupe."""
    async with get_db() as db:
        await _ensure_groupe(db, groupe_id)
        cur = await db.execute(
            "SELECT 1 FROM comparatif_groupe_vente WHERE groupe_id = ? AND catalogue_vente_id = ?",
            (groupe_id, cv_id),
        )
        if not await cur.fetchone():
            raise HTTPException(404, "Ce produit de vente n'est pas associé à ce groupe")

        ref_id = body.ligne_choisie_id
        if ref_id is not None:
            cur_m = await db.execute(
                """SELECT 1 FROM comparatif_groupe_ligne
                   WHERE groupe_id = ? AND catalogue_fournisseur_id = ?""",
                (groupe_id, ref_id),
            )
            if not await cur_m.fetchone():
                raise HTTPException(400, "Cette ligne d'achat n'appartient pas au groupe")

        # Changer d'achat de référence change le coût matière : proposition de prix si
        # le coût bouge (la marge de référence reste celle d'avant le changement).
        from src.prix_vente import suivre_variations_cout
        async with suivre_variations_cout(db, origine="reference", cv_ids=[cv_id]):
            await db.execute(
                "UPDATE comparatif_groupe_vente SET ligne_choisie_id = ? WHERE groupe_id = ? AND catalogue_vente_id = ?",
                (ref_id, groupe_id, cv_id),
            )
            await db.commit()
    return await get_comparatif(groupe_id, _)


@router.get("/comparatif/groupes/{groupe_id}/vente-suggestions")
async def comparatif_vente_suggestions(
    groupe_id: int,
    q: Optional[str] = Query(None, description="Recherche libre ; vide = suggestions sémantiques"),
    famille: Optional[str] = Query(None),
    sous_famille: Optional[str] = Query(None),
    _=Depends(require_admin),
):
    """Produits du catalogue de VENTE à proposer pour l'association du groupe.

    - q et/ou filtre famille/sous-famille fourni → recherche filtrée (LIKE + égalité), triée alpha.
    - rien fourni → suggestions SÉMANTIQUES : classe TOUS les produits actifs par proximité (Jaccard)
      avec le NOM DU GROUPE, les plus proches d'abord (longue traîne conservée).
    Exclut les produits DÉJÀ associés à un groupe (cardinalité vente unique).
    """
    async with get_db() as db:
        cur = await db.execute(
            "SELECT nom FROM comparatif_groupe WHERE id = ? AND boutique_id = 1",
            (groupe_id,),
        )
        grp = await cur.fetchone()
        if not grp:
            raise HTTPException(404, "Groupe introuvable")
        nom_groupe = grp["nom"]

        # Groupe actuel de chaque produit déjà associé (pour proposer un DÉPLACEMENT).
        # On exclut seulement ceux déjà dans CE groupe ; les autres sont proposés avec mention.
        cur_d = await db.execute(
            """SELECT gv.catalogue_vente_id, gv.groupe_id, g.nom AS groupe_nom
               FROM comparatif_groupe_vente gv JOIN comparatif_groupe g ON g.id = gv.groupe_id"""
        )
        assoc = {r["catalogue_vente_id"]: (r["groupe_id"], r["groupe_nom"]) for r in await cur_d.fetchall()}

        def enrichir(p):
            ga = assoc.get(p["id"])
            p["groupe_actuel_id"] = ga[0] if ga else None
            p["groupe_actuel_nom"] = ga[1] if ga else None
            return p

        def garder(p):
            ga = assoc.get(p["id"])
            return not (ga and ga[0] == groupe_id)  # exclure uniquement ceux déjà dans CE groupe

        q = (q or "").strip()
        if q or famille or sous_famille:
            sql = "SELECT * FROM catalogue_vente WHERE boutique_id = 1 AND actif = 1"
            params = []
            if q:
                sql += " AND nom LIKE ?"; params.append(f"%{q}%")
            if famille:
                sql += " AND famille = ?"; params.append(famille)
            if sous_famille:
                sql += " AND sous_famille = ?"; params.append(sous_famille)
            sql += " ORDER BY nom LIMIT 100"
            cur_v = await db.execute(sql, params)
            items = [enrichir(dict(r)) for r in await cur_v.fetchall() if garder(dict(r))]
            return items[:100]

        # Suggestions sémantiques sur le nom du groupe.
        cur_v = await db.execute(
            "SELECT * FROM catalogue_vente WHERE boutique_id = 1 AND actif = 1 ORDER BY nom"
        )
        produits = [enrichir(dict(r)) for r in await cur_v.fetchall() if garder(dict(r))]
        for p in produits:
            p["score"] = _similarite(nom_groupe, p.get("nom") or "")
        # Plus proches d'abord ; à score égal, les LIBRES avant ceux à déplacer.
        produits.sort(key=lambda p: (-p["score"], p["groupe_actuel_id"] is not None, (p.get("nom") or "").lower()))
        return produits[:60]


@router.put("/comparatif/groupes/{groupe_id}/reference")
async def set_comparatif_reference(
    groupe_id: int, body: ComparatifReferenceUpdate, _=Depends(require_admin)
):
    """Désigne (ou retire) la ligne fournisseur de RÉFÉRENCE du groupe — l'arbitrage manuel
    de l'utilisateur (⭐). La ligne doit appartenir au groupe. null = retirer l'étoile."""
    async with get_db() as db:
        cur = await db.execute(
            "SELECT id FROM comparatif_groupe WHERE id = ? AND boutique_id = 1", (groupe_id,)
        )
        if not await cur.fetchone():
            raise HTTPException(404, "Groupe introuvable")

        ref_id = body.ligne_choisie_id
        if ref_id is not None:
            cur_m = await db.execute(
                """SELECT 1 FROM comparatif_groupe_ligne
                   WHERE groupe_id = ? AND catalogue_fournisseur_id = ?""",
                (groupe_id, ref_id),
            )
            if not await cur_m.fetchone():
                raise HTTPException(400, "Cette ligne n'appartient pas au groupe")

        await db.execute(
            "UPDATE comparatif_groupe SET ligne_choisie_id = ? WHERE id = ?",
            (ref_id, groupe_id),
        )
        await db.commit()
    return await get_comparatif(groupe_id, _)


@router.get("/comparatif/suggestions")
async def comparatif_suggestions(
    ligne_id: int = Query(..., description="Article catalogue de référence"),
    groupe_id: Optional[int] = Query(None, description="Exclure les articles déjà dans ce groupe"),
    _=Depends(require_admin),
):
    """Suggère des articles catalogue proches de `ligne_id` : même sous-famille,
    triés par similarité de désignation. Assiste la construction d'un groupe ;
    l'utilisateur garde la décision finale."""
    async with get_db() as db:
        cur = await db.execute(
            """SELECT c.* FROM catalogue_fournisseur c
               JOIN fournisseurs f ON f.id = c.fournisseur_id
               WHERE c.id = ? AND f.boutique_id = 1""",
            (ligne_id,),
        )
        ref = await cur.fetchone()
        if not ref:
            raise HTTPException(404, "Article de référence introuvable")
        ref = dict(ref)

        deja = set()
        if groupe_id:
            cur_d = await db.execute(
                "SELECT catalogue_fournisseur_id FROM comparatif_groupe_ligne WHERE groupe_id = ?",
                (groupe_id,),
            )
            deja = {r[0] for r in await cur_d.fetchall()}

        # Strict : même sous-famille uniquement (si renseignée sur la référence).
        sql = """
            SELECT c.*, f.nom AS fournisseur_nom
            FROM catalogue_fournisseur c
            JOIN fournisseurs f ON f.id = c.fournisseur_id
            WHERE f.boutique_id = 1 AND c.actif = 1 AND c.id != ?
        """
        params = [ref["id"]]
        if ref.get("sous_famille"):
            sql += " AND c.sous_famille = ?"
            params.append(ref["sous_famille"])
        cur_c = await db.execute(sql, params)
        candidats = [dict(r) for r in await cur_c.fetchall()]

        suggestions = []
        for c in candidats:
            if c["id"] in deja:
                continue
            score = _similarite(ref["designation"], c["designation"])
            if score > 0:
                c["score"] = round(score, 3)
                c["prix_kg"] = _prix_kg_article(c)
                suggestions.append(c)

        suggestions.sort(key=lambda x: x["score"], reverse=True)
        return suggestions[:20]


# ---------------------------------------------------------------------------
# Auto-proposition de groupes (clustering assisté)
#
# Réglages calibrés sur un export réel (725 articles, 5 fournisseurs, juin 2026).
# La désignation est réduite à son « cœur sémantique » (on retire chiffres, unités
# et mots de conditionnement/marque/label) ; deux articles sont rapprochés s'ils
# partagent ≥ 2 mots-cœur ET au moins un mot PIVOT (le morceau/type de produit :
# cuisse, filet, quiche…), avec un indice de Jaccard ≥ SEUIL. Le pivot évite la
# grappe fourre-tout « tout le poulet ». Ces constantes sont volontairement en clair
# pour être ajustées si les libellés fournisseurs évoluent.
# ---------------------------------------------------------------------------

CLUSTER_SEUIL = 0.30          # indice de Jaccard minimal entre deux cœurs sémantiques
CLUSTER_MIN_TOKENS = 2        # nb minimal de mots-cœur communs
CLUSTER_MIN_FOURNISSEURS = 2  # une grappe n'a d'intérêt qu'avec ≥ 2 fournisseurs

# Unités de mesure (retirées du cœur).
_CLUSTER_UNITES = {"kg", "g", "gr", "l", "cl", "ml", "mg"}

# Conditionnement, marques, labels, prépositions : du bruit pour le rapprochement.
_CLUSTER_PACK = {
    "colis", "carton", "barquette", "bqt", "sachet", "scht", "sous", "vide", "satm",
    "atm", "pac", "pce", "piece", "pieces", "tranche", "tranches", "pc", "pcs", "tp",
    "plat", "col", "pv", "ofr", "sda", "vf", "aop", "hve", "bbc", "gde", "igp", "vpf",
    "bn", "pp", "sv", "vrac", "format", "demi", "lune", "entiere", "entier", "plaque",
    "poche", "seau", "bidon", "pot", "boite", "unite", "unites", "sup", "superieure",
    "superieur", "pur", "pure", "av", "peau", "pch", "bio", "certifie", "fermier",
    "fermiere", "frais", "nature", "nu",
    "de", "des", "la", "le", "les", "du", "au", "aux", "et", "en", "a",
}

# Mots « pivot » = morceau ou type de produit. Au moins un doit être commun.
_CLUSTER_PIVOTS = {
    "cuisse", "haut", "filet", "escalope", "aiguillette", "magret", "roti", "tournedos",
    "pave", "supreme", "manchon", "pilon", "aile", "gesier", "foie", "saute", "emince",
    "paupiette", "ballotine", "coffre", "grignette", "chorizo", "saucisson", "saucisse",
    "chipolata", "boudin", "andouillette", "merguez", "quiche", "pizza", "panini",
    "croissant", "parmentier", "gratin", "lasagne", "brandade", "puree", "taboule",
    "mousse", "terrine", "pate", "rillette", "cordon", "nugget", "donuts", "coquelet",
    "dinde", "canard", "poulet", "lapin", "caille", "pintade", "morue", "saumon",
    "jambon", "bacon", "boeuf", "veau", "agneau", "porc",
}


def _coeur_tokens(designation: str) -> set:
    """Cœur sémantique : tokens normalisés d'une désignation, débarrassés des
    nombres, unités et mots de conditionnement/marque/label."""
    s = unicodedata.normalize("NFKD", str(designation or "").lower())
    s = "".join(c for c in s if not unicodedata.combining(c))
    toks = "".join(c if c.isalnum() else " " for c in s).split()
    out = set()
    for t in toks:
        if any(ch.isdigit() for ch in t):
            continue
        if t in _CLUSTER_UNITES or t in _CLUSTER_PACK or len(t) < 2:
            continue
        out.add(t)
    return out


def _coeurs_proches(a: set, b: set) -> bool:
    """Deux cœurs sont rapprochés s'ils partagent ≥ CLUSTER_MIN_TOKENS mots dont
    au moins un PIVOT, avec un Jaccard ≥ CLUSTER_SEUIL."""
    inter = a & b
    if len(inter) < CLUSTER_MIN_TOKENS:
        return False
    if not (inter & _CLUSTER_PIVOTS):
        return False
    union = a | b
    return bool(union) and len(inter) / len(union) >= CLUSTER_SEUIL


def _nom_suggere(coeurs: list, designations: list) -> str:
    """Nom proposé pour une grappe : les pivots communs à tous les articles, sinon
    les mots communs, sinon la 1re désignation tronquée."""
    if not coeurs:
        return (designations[0] if designations else "Groupe").strip()
    communs = set(coeurs[0])
    for c in coeurs[1:]:
        communs &= c
    pivots = [t for t in communs if t in _CLUSTER_PIVOTS]
    mots = pivots or list(communs)
    if not mots:
        return designations[0].strip()[:60]
    # Ordre d'apparition dans la 1re désignation, pour un libellé naturel.
    ordre = [t for t in _coeur_ordre(designations[0]) if t in mots]
    ordre += [t for t in mots if t not in ordre]
    return " ".join(ordre).capitalize()


def _coeur_ordre(designation: str) -> list:
    """Comme _coeur_tokens mais en conservant l'ordre (pour nommer joliment)."""
    s = unicodedata.normalize("NFKD", str(designation or "").lower())
    s = "".join(c for c in s if not unicodedata.combining(c))
    toks = "".join(c if c.isalnum() else " " for c in s).split()
    return [t for t in toks
            if not any(ch.isdigit() for ch in t)
            and t not in _CLUSTER_UNITES and t not in _CLUSTER_PACK and len(t) >= 2]


@router.get("/comparatif/proposer")
async def proposer_groupes(_=Depends(require_admin)):
    """Balaie le catalogue et propose des grappes d'articles équivalents (même
    sous-famille, désignations proches, ≥ 2 fournisseurs) à valider d'un clic.
    Exclut les articles déjà rattachés à un groupe pour ne pas reproposer en boucle."""
    async with get_db() as db:
        cur = await db.execute(
            """
            SELECT c.*, f.nom AS fournisseur_nom
            FROM catalogue_fournisseur c
            JOIN fournisseurs f ON f.id = c.fournisseur_id
            WHERE f.boutique_id = 1 AND c.actif = 1
              AND c.id NOT IN (SELECT catalogue_fournisseur_id FROM comparatif_groupe_ligne)
            ORDER BY c.sous_famille, c.designation
            """
        )
        articles = [dict(r) for r in await cur.fetchall()]

    # Regroupement par sous-famille (les sans-sous-famille = bucket « moins fiable »).
    par_sf = {}
    for a in articles:
        a["_coeur"] = _coeur_tokens(a["designation"])
        sf = (a.get("sous_famille") or "").strip()
        par_sf.setdefault(sf, []).append(a)

    grappes = []
    mono_fournisseur = 0
    for sf, items in par_sf.items():
        pool = list(items)
        while pool:
            graine = pool.pop(0)
            grappe = [graine]
            reste = []
            for x in pool:
                if _coeurs_proches(graine["_coeur"], x["_coeur"]):
                    grappe.append(x)
                else:
                    reste.append(x)
            pool = reste
            fournisseurs = {g["fournisseur_id"] for g in grappe}
            if len(fournisseurs) < CLUSTER_MIN_FOURNISSEURS:
                if len(grappe) >= 1:
                    mono_fournisseur += 1
                continue
            lignes = []
            for g in grappe:
                lignes.append({
                    "id": g["id"],
                    "designation": g["designation"],
                    "fournisseur_nom": g["fournisseur_nom"],
                    "code_article": g["code_article"],
                    "prix_kg": _prix_kg_article(g),
                })
            grappes.append({
                "nom_suggere": _nom_suggere([g["_coeur"] for g in grappe], [g["designation"] for g in grappe]),
                "sous_famille": sf,
                "fiable": bool(sf),  # sans sous-famille → moins fiable
                "nb_fournisseurs": len(fournisseurs),
                "lignes": lignes,
            })

    grappes.sort(key=lambda g: len(g["lignes"]), reverse=True)
    return {"grappes": grappes, "mono_fournisseur": mono_fournisseur}


@router.post("/comparatif/groupes/from-cluster", status_code=201)
async def create_groupe_from_cluster(body: ComparatifFromCluster, _=Depends(require_admin)):
    """Crée un groupe et y rattache les articles d'une grappe validée, en un appel."""
    nom = (body.nom or "").strip()
    if not nom:
        raise HTTPException(400, "Le nom du groupe est obligatoire")
    if not body.catalogue_fournisseur_ids:
        raise HTTPException(400, "Aucun article à rattacher")
    async with get_db() as db:
        cur = await db.execute(
            "INSERT INTO comparatif_groupe (boutique_id, nom) VALUES (1, ?)", (nom,)
        )
        groupe_id = cur.lastrowid
        for cat_id in body.catalogue_fournisseur_ids:
            await db.execute(
                "INSERT OR IGNORE INTO comparatif_groupe_ligne (groupe_id, catalogue_fournisseur_id) VALUES (?, ?)",
                (groupe_id, cat_id),
            )
        await db.commit()
        cur2 = await db.execute("SELECT * FROM comparatif_groupe WHERE id = ?", (groupe_id,))
        return dict(await cur2.fetchone())


# ===========================================================================
# FACTURES — rapprochement commande ↔ réception ↔ facture fournisseur
# ===========================================================================
#
# Principe : la facture ne modifie JAMAIS la réception (poids HACCP pesé à quai).
# Elle copie le poids reçu (figé), saisit le poids/prix FACTURÉ par le fournisseur,
# et croise la COMMANDE (prix négocié) pour révéler les écarts. Tout écart est
# calculé : facturé − reçu (poids), facturé − commande (prix), et sur le montant.


# Tolérance de rapprochement : sous ce seuil, un écart de montant est du bruit
# d'arrondi (le fournisseur arrondit chaque ligne au centime), pas un litige.
TOLERANCE_ECART_LIGNE_EUR = 0.02
TOLERANCE_ECART_TOTAL_EUR = 0.05

# Unités de prix dont le montant se calcule sur la QUANTITÉ (pas le poids).
UNITES_PRIX_QUANTITE = ("colis", "piece")

# Types de lignes : 'marchandise' participe au rapprochement poids/prix ; les
# ANNEXES comptent dans le total facture (bouclage) mais pas dans les écarts.
TYPES_LIGNE_ANNEXES = ("transport", "taxe", "consigne", "remise", "ajustement")
TYPES_LIGNE = ("marchandise",) + TYPES_LIGNE_ANNEXES

# TVA par défaut (éditable ligne à ligne) : 5,5 % alimentaire pour la marchandise,
# 20 % pour les frais annexes (transport, prestations…).
TVA_DEFAUT_MARCHANDISE = 5.5
TVA_DEFAUT_ANNEXE = 20.0

# Cycle de vie d'une facture : brouillon ⇄ rapprochee (bouclage OK, automatique)
# → validee (VERROUILLÉE : toute correction passe par un avoir) ; litige = état
# posé quand des lignes sont en litige.
STATUTS_FACTURE = ("brouillon", "rapprochee", "litige", "validee", "annulee")


def _verifier_facture_modifiable(facture_row):
    """409 si la facture est validée : une facture validée est VERROUILLÉE
    (règle comptable — les corrections passent par un avoir, jamais par
    modification du document). Le déverrouillage explicite reste possible
    via PUT statut (outil de gestion, pas la comptabilité légale)."""
    if (facture_row["statut"] or "") == "validee":
        raise HTTPException(
            409,
            "Facture validée (verrouillée). Déverrouillez-la explicitement ou "
            "enregistrez un avoir pour la corriger.",
        )


def _cles_code_article(code) -> list:
    """Formes comparables d'un code article entre le CATALOGUE et le PAPIER du
    fournisseur, qui ne l'impriment pas pareil. Deux normalisations, car le tiret
    est tantôt un séparateur de segments tantôt un simple ornement :
      - par segment, zéros de tête ôtés : « 07991-07 » et « 7991-7 » → « 7991-7 »
        (Elivia) ; « 001295 » et « 1295 » → « 1295 » (Saveur d'Antoine) ;
      - tiret retiré puis zéros de tête ôtés : « ART-01 » et « ART01 » → « ART01 ».
    Sert au réappariement du lien catalogue lors d'un import OCR, jamais à écrire
    un code en base."""
    brut = (code or "").strip().upper()
    for sep in (" ", ".", "/"):
        brut = brut.replace(sep, "")
    if not brut:
        return []
    par_segment = "-".join(seg.lstrip("0") or "0" for seg in brut.split("-"))
    sans_tiret = brut.replace("-", "").lstrip("0") or "0"
    return [par_segment] if par_segment == sans_tiret else [par_segment, sans_tiret]


async def _frequences_reception(db, fournisseur_id: int, mois: int = 6) -> dict:
    """{catalogue_fournisseur_id: nb de réceptions} sur une fenêtre glissante.

    La RÉCEPTION est la source de fréquence : c'est ce qui a été physiquement reçu
    (95 % de ses lignes portent le lien catalogue), indépendamment des factures — donc
    non affectée par le bug de perte de lien à l'import OCR. Fenêtre glissante pour
    qu'un article sorti de la gamme cesse de remonter dans les suggestions."""
    depuis = (date.today() - timedelta(days=30 * mois)).isoformat()
    rows = await db.execute_fetchall(
        """SELECT rl.catalogue_fournisseur_id AS cat_id, COUNT(*) AS nb
           FROM reception_lignes rl
           JOIN receptions r ON r.id = rl.reception_id
           JOIN catalogue_fournisseur cf ON cf.id = rl.catalogue_fournisseur_id
           WHERE cf.fournisseur_id = ? AND rl.catalogue_fournisseur_id IS NOT NULL
             AND DATE(r.created_at) >= ?
           GROUP BY rl.catalogue_fournisseur_id""",
        (fournisseur_id, depuis),
    )
    return {r["cat_id"]: r["nb"] for r in rows}


async def _suggerer_articles_catalogue(db, fournisseur_id: int, code_article: str,
                                       designation: str, limite: int = 5) -> list:
    """Articles catalogue les plus probables pour une ligne facture non rattachée.

    Score = similarité de désignation (Jaccard sur tokens, accents neutralisés) + bonus
    de fréquence de réception. « On commande toujours la même chose » : à libellé
    également proche, l'article reçu 18 fois passe devant celui reçu une fois. Le bonus
    est plafonné pour qu'il départage sans jamais imposer un article au libellé éloigné.
    """
    articles = await db.execute_fetchall(
        """SELECT id, code_article, designation, prix_achat_ht, actif
           FROM catalogue_fournisseur WHERE fournisseur_id = ?""",
        (fournisseur_id,),
    )
    if not articles:
        return []
    freq = await _frequences_reception(db, fournisseur_id)
    freq_max = max(freq.values()) if freq else 0
    cles_ligne = set(_cles_code_article(code_article))

    suggestions = []
    for a in articles:
        sim = _similarite(designation or "", a["designation"] or "")
        nb = freq.get(a["id"], 0)
        bonus = 0.25 * (nb / freq_max) if freq_max else 0.0
        # Racine de code identique = signal fort (le suffixe fournisseur n'est pas un
        # identifiant produit stable, cf. Elivia 43549-1 / 43549-02 sur le même article).
        meme_racine = bool(cles_ligne & set(_cles_code_article(a["code_article"])))
        if meme_racine:
            bonus += 0.5
        score = sim + bonus
        if score <= 0:
            continue
        suggestions.append({
            "catalogue_fournisseur_id": a["id"],
            "code_article": a["code_article"],
            "designation": a["designation"],
            "prix_achat_ht": a["prix_achat_ht"],
            "actif": a["actif"],
            "nb_receptions_6mois": nb,
            "similarite": round(sim, 3),
            "score": round(min(score, 1.0), 3),
        })
    suggestions.sort(key=lambda s: (-s["score"], -s["nb_receptions_6mois"]))
    return suggestions[:limite]


async def _resoudre_lien_catalogue(db, fournisseur_id: int, ligne) -> None:
    """Rattache une ligne MARCHANDISE au catalogue du fournisseur quand le front n'a pas
    fourni le lien (saisie manuelle, ajout de ligne, import). Ne touche jamais aux
    annexes (transport/taxe/... n'ont légitimement aucun article).

    Cascade éprouvée sur le rattrapage 2026-08, du plus sûr au moins sûr :
    code exact → code normalisé → racine de code → désignation identique. Chaque niveau
    exige un candidat UNIQUE : en cas d'ambiguïté on laisse NULL et l'appelant proposera
    des suggestions plutôt que de rattacher au hasard (un faux lien fausse l'analyse
    achats plus discrètement qu'une ligne orpheline)."""
    if (ligne.type_ligne or "marchandise").strip().lower() != "marchandise":
        return
    if ligne.catalogue_fournisseur_id is not None:
        return

    code = (ligne.code_article or "").strip()
    desig = (ligne.designation or "").strip()
    if not code and not desig:
        return

    articles = await db.execute_fetchall(
        "SELECT id, code_article, designation FROM catalogue_fournisseur WHERE fournisseur_id = ?",
        (fournisseur_id,),
    )
    if not articles:
        return

    def _unique(candidats):
        ids = {c["id"] for c in candidats}
        return candidats[0]["id"] if len(ids) == 1 else None

    trouve = None
    if code:
        trouve = _unique([a for a in articles if (a["code_article"] or "").strip() == code])
        if trouve is None:
            cles = set(_cles_code_article(code))
            trouve = _unique([a for a in articles
                              if cles & set(_cles_code_article(a["code_article"]))])
        if trouve is None:
            racine = _cles_code_article(code)[0].split("-")[0] if code else ""
            trouve = _unique([a for a in articles
                              if racine and _cles_code_article(a["code_article"])
                              and _cles_code_article(a["code_article"])[0].split("-")[0] == racine])
    if trouve is None and desig:
        cible = desig.upper()
        trouve = _unique([a for a in articles
                          if (a["designation"] or "").strip().upper() == cible])
    if trouve is not None:
        ligne.catalogue_fournisseur_id = trouve


def _arrondi_commercial(x, decimales: int = 2):
    """Arrondi « facture » : ROUND_HALF_UP (2,675 → 2,68), à la différence du
    round() de Python (arrondi bancaire : 2,675 → 2,67). Passe par Decimal(str(x))
    pour neutraliser la représentation binaire des floats. None → None."""
    if x is None:
        return None
    quantum = Decimal(1).scaleb(-decimales)
    return float(Decimal(str(x)).quantize(quantum, rounding=ROUND_HALF_UP))


def _base_montant(unite_prix, poids, quantite):
    """Base de calcul du montant selon l'unité du prix :
    - 'kg' → le poids ; - 'colis'/'piece' → la quantité, avec REPLI sur le poids si
    la quantité est inconnue (lignes historiques d'avant v7.2 : comportement inchangé).
    """
    if unite_prix in UNITES_PRIX_QUANTITE and quantite is not None:
        return quantite
    return poids


def _calc_ecarts_ligne(poids_recu, prix_commande, poids_facture, prix_facture,
                       unite_prix="kg", quantite_facturee=None, quantite_commandee=None):
    """Calcule (montant_facture, ecart_poids, ecart_prix, ecart_montant) pour une ligne.

    - montant facturé = base × prix facturé, où base dépend de l'unité du prix :
        'kg' → poids facturé ; 'colis'/'piece' → quantité facturée
    - écart poids     = poids facturé − poids reçu (positif = facturé en trop)
    - écart prix      = prix facturé − prix commande (positif = plus cher que négocié)
    - écart montant   = montant facturé − montant attendu
        (montant attendu = base attendue × prix commande, base attendue = poids reçu
         ou quantité commandée selon l'unité)
    Les MONTANTS sont arrondis commercialement à 2 décimales (comme sur la facture
    papier) ; les prix unitaires gardent leur précision (3-4 décimales possibles).
    Les valeurs manquantes sont traitées comme 0 pour ne pas casser le calcul.
    """
    pr = poids_recu or 0.0
    pc = prix_commande or 0.0
    pf = poids_facture or 0.0
    prix_f = prix_facture or 0.0

    base_facturee = _base_montant(unite_prix, pf, quantite_facturee) or 0.0
    base_attendue = _base_montant(unite_prix, pr, quantite_commandee) or 0.0

    montant_facture = _arrondi_commercial(base_facturee * prix_f)
    # Pas de prix commande (article livré hors commande, réception sans commande,
    # conversion d'unité impossible) : rien à comparer → attendu = facturé, écart
    # nul. Avant, l'attendu valait 0 et l'écart HT = tout le montant de la ligne.
    if prix_commande is None:
        return montant_facture, round(pf - pr, 3), 0.0, 0.0
    montant_attendu = _arrondi_commercial(base_attendue * pc)
    ecart_poids = round(pf - pr, 3)
    ecart_prix = prix_f - pc
    ecart_montant = _arrondi_commercial(montant_facture - montant_attendu)
    return montant_facture, ecart_poids, ecart_prix, ecart_montant


async def _recalculer_ecarts_ligne(db, ligne_id: int, *, derive_montant: bool = True):
    """Relit une ligne, recalcule montant + écarts, persiste.

    - derive_montant=True (défaut) : le montant facturé est dérivé base × prix
      (base = poids pour un prix au kg, quantité facturée pour colis/pièce).
    - derive_montant=False : le montant facturé déjà stocké est la source de vérité
      (saisi tel quel depuis la facture, on ne re-multiplie PAS) ; le prix unitaire
      est recalé sur montant / base pour rester cohérent à l'affichage.
    Les montants sont arrondis commercialement à 2 décimales.
    """
    cur = await db.execute("SELECT * FROM facture_lignes WHERE id = ?", (ligne_id,))
    ligne = await cur.fetchone()
    if not ligne:
        return

    # Ligne ANNEXE (transport/taxe/…) : le montant saisi fait foi tel quel, pas de
    # rapprochement (aucun attendu commande/réception) → écarts à zéro.
    if (ligne["type_ligne"] or "marchandise") != "marchandise":
        await db.execute(
            """UPDATE facture_lignes
               SET montant_facture_ht = ?,
                   ecart_poids_kg = 0, ecart_prix_ht = 0, ecart_montant_ht = 0
               WHERE id = ?""",
            (_arrondi_commercial(ligne["montant_facture_ht"] or 0.0), ligne_id),
        )
        return

    pr = ligne["poids_recu_kg"] or 0.0
    pc = ligne["prix_commande_ht"] or 0.0
    pf = ligne["poids_facture_kg"] or 0.0
    prix_f = ligne["prix_facture_ht"] or 0.0
    unite_prix = ligne["unite_prix"] or "kg"
    qte_f = ligne["quantite_facturee"]
    qte_c = ligne["quantite_commandee"]

    base_facturee = _base_montant(unite_prix, pf, qte_f) or 0.0

    if derive_montant or ligne["montant_facture_ht"] is None:
        montant = _arrondi_commercial(base_facturee * prix_f)
    else:
        montant = _arrondi_commercial(ligne["montant_facture_ht"])
        if base_facturee > 0:
            prix_f = montant / base_facturee  # prix unitaire cohérent avec le montant saisi

    base_attendue = _base_montant(unite_prix, pr, qte_c) or 0.0
    if ligne["prix_commande_ht"] is None:
        # Pas de prix commande : rien à comparer (cf. _calc_ecarts_ligne).
        montant_attendu, ecart_prix = montant, 0.0
    else:
        montant_attendu, ecart_prix = _arrondi_commercial(base_attendue * pc), prix_f - pc
    await db.execute(
        """UPDATE facture_lignes
           SET montant_facture_ht = ?, prix_facture_ht = ?,
               ecart_poids_kg = ?, ecart_prix_ht = ?, ecart_montant_ht = ?
           WHERE id = ?""",
        (montant, prix_f, round(pf - pr, 3), ecart_prix,
         _arrondi_commercial(montant - montant_attendu), ligne_id),
    )


async def _recalculer_totaux_facture(db, facture_id: int):
    """Recalcule les totaux d'entête (facturé, attendu, écart) depuis les lignes.

    - montant_total_ht_facture = TOUTES les lignes (marchandise + annexes, remises
      négatives incluses) : c'est le total qui doit boucler avec le papier.
    - montant_total_ht_attendu + ecart_total_ht = MARCHANDISE seulement : c'est le
      rapprochement pur commande/réception, non pollué par les frais annexes.
    Le total attendu est la somme des montants attendus PAR LIGNE (chacun arrondi
    au centime, comme le fournisseur), dans l'unité de prix propre à chaque ligne —
    pas un SUM(poids × prix) qui présumerait tout au kg et accumulerait les floats.
    """
    cur = await db.execute(
        """SELECT montant_facture_ht, poids_recu_kg, prix_commande_ht,
                  unite_prix, quantite_commandee, type_ligne
           FROM facture_lignes WHERE facture_id = ?""",
        (facture_id,),
    )
    lignes = await cur.fetchall()
    total_facture = 0.0
    total_marchandise = 0.0
    total_attendu = 0.0
    for l in lignes:
        montant = l["montant_facture_ht"] or 0.0
        total_facture += montant
        if (l["type_ligne"] or "marchandise") != "marchandise":
            continue
        total_marchandise += montant
        if l["prix_commande_ht"] is None:
            total_attendu += montant   # rien à comparer : attendu = facturé
            continue
        base_attendue = _base_montant(
            l["unite_prix"] or "kg", l["poids_recu_kg"], l["quantite_commandee"]
        ) or 0.0
        total_attendu += _arrondi_commercial(base_attendue * (l["prix_commande_ht"] or 0.0))
    total_facture = _arrondi_commercial(total_facture)
    total_marchandise = _arrondi_commercial(total_marchandise)
    total_attendu = _arrondi_commercial(total_attendu)
    await db.execute(
        """UPDATE factures
           SET montant_total_ht_facture = ?, montant_total_ht_attendu = ?, ecart_total_ht = ?
           WHERE id = ?""",
        (total_facture, total_attendu,
         _arrondi_commercial(total_marchandise - total_attendu), facture_id),
    )


async def _maj_statut_rapprochement(db, facture_id: int):
    """Bascule AUTOMATIQUE brouillon ⇄ rapprochee selon le bouclage.

    Une facture dont le total colle au papier (recap.boucle) passe en 'rapprochee' ;
    si le bouclage casse (ligne modifiée, papier changé), elle redevient 'brouillon'.
    Ne touche JAMAIS aux statuts posés par l'utilisateur ('litige', 'validee').
    """
    cur = await db.execute("SELECT * FROM factures WHERE id = ?", (facture_id,))
    fac = await cur.fetchone()
    if not fac or fac["statut"] not in ("brouillon", "rapprochee"):
        return
    cur2 = await db.execute(
        "SELECT * FROM facture_lignes WHERE facture_id = ?", (facture_id,)
    )
    lignes = [dict(r) for r in await cur2.fetchall()]
    recap = _recap_facture(dict(fac), lignes)
    nouveau = "rapprochee" if recap["boucle"] else "brouillon"
    if nouveau != fac["statut"]:
        await db.execute(
            "UPDATE factures SET statut = ? WHERE id = ?", (nouveau, facture_id)
        )


def _recap_facture(facture: dict, lignes: list) -> dict:
    """Récapitulatif de BOUCLAGE d'une facture (calculé à la volée, rien de stocké) :

    - ventilation marchandise / annexes (par type),
    - TVA PAR TAUX sur la base cumulée du taux (comme le fournisseur la calcule —
      pas ligne à ligne, sinon écarts d'un centime systématiques), TTC calculé,
    - « reste à expliquer » = total papier (saisi/OCR) − total calculé, en HT et
      TTC selon ce qui est renseigné ; boucle = |reste| ≤ tolérance.
    """
    marchandise_ht = 0.0
    annexes_ht = 0.0
    annexes_par_type: dict = {}
    bases_par_taux: dict = {}
    nb_sans_tva = 0
    for l in lignes:
        montant = l.get("montant_facture_ht") or 0.0
        if (l.get("type_ligne") or "marchandise") == "marchandise":
            marchandise_ht += montant
        else:
            annexes_ht += montant
            t = l["type_ligne"]
            annexes_par_type[t] = annexes_par_type.get(t, 0.0) + montant
        taux = l.get("tva_pct")
        if taux is None:
            nb_sans_tva += 1
        else:
            bases_par_taux[taux] = bases_par_taux.get(taux, 0.0) + montant

    marchandise_ht = _arrondi_commercial(marchandise_ht)
    annexes_ht = _arrondi_commercial(annexes_ht)
    total_ht = _arrondi_commercial(marchandise_ht + annexes_ht)

    tva_par_taux = []
    total_tva = 0.0
    for taux in sorted(bases_par_taux):
        base = _arrondi_commercial(bases_par_taux[taux])
        tva = _arrondi_commercial(base * taux / 100.0)
        total_tva += tva
        tva_par_taux.append({"taux": taux, "base_ht": base, "tva": tva})
    total_tva = _arrondi_commercial(total_tva)
    total_ttc_calcule = _arrondi_commercial(total_ht + total_tva)

    ht_papier = facture.get("total_ht_papier")
    ttc_papier = facture.get("total_ttc_papier")
    reste_ht = _arrondi_commercial(ht_papier - total_ht) if ht_papier is not None else None
    reste_ttc = (_arrondi_commercial(ttc_papier - total_ttc_calcule)
                 if ttc_papier is not None else None)
    # Bouclage jugé sur le TTC papier si saisi (le chiffre en bas de page), sinon le HT.
    reste_ref = reste_ttc if reste_ttc is not None else reste_ht
    boucle = (abs(reste_ref) <= TOLERANCE_ECART_TOTAL_EUR) if reste_ref is not None else None

    return {
        "marchandise_ht": marchandise_ht,
        "annexes_ht": annexes_ht,
        "annexes_par_type": {t: _arrondi_commercial(v) for t, v in annexes_par_type.items()},
        "total_ht": total_ht,
        "tva_par_taux": tva_par_taux,
        "total_tva": total_tva,
        "total_ttc_calcule": total_ttc_calcule,
        "nb_lignes_sans_tva": nb_sans_tva,
        "total_ht_papier": ht_papier,
        "total_ttc_papier": ttc_papier,
        "reste_a_expliquer_ht": reste_ht,
        "reste_a_expliquer_ttc": reste_ttc,
        "boucle": boucle,
    }


@router.get("/factures/receptions-disponibles")
async def receptions_a_facturer(limit: int = Query(100)):
    """Réceptions clôturées pour la modale « Nouvelle facture ».

    Le nom du fournisseur est résolu en cascade : entête (FK ou texte libre), sinon
    le premier fournisseur trouvé sur les lignes (FK ou texte libre). Évite les
    « Fournisseur ? » quand l'info n'est portée que par les lignes. Chaque réception
    indique si elle est déjà facturée (pour griser le choix côté front).
    """
    async with get_db() as db:
        cur = await db.execute(
            """
            SELECT
                r.id,
                r.date_reception,
                COALESCE(
                    fh.nom,
                    r.fournisseur_nom,
                    (SELECT COALESCE(fl.nom, rl.fournisseur_nom)
                       FROM reception_lignes rl
                       LEFT JOIN fournisseurs fl ON fl.id = rl.fournisseur_id
                      WHERE rl.reception_id = r.id
                        AND COALESCE(fl.nom, rl.fournisseur_nom) IS NOT NULL
                      ORDER BY rl.id LIMIT 1)
                ) AS fournisseur_nom,
                (SELECT COUNT(*) FROM reception_lignes rl2 WHERE rl2.reception_id = r.id) AS nb_lignes,
                (SELECT fac.id FROM factures fac WHERE fac.reception_id = r.id LIMIT 1) AS facture_id
            FROM receptions r
            LEFT JOIN fournisseurs fh ON fh.id = r.fournisseur_principal_id
            WHERE r.statut = 'cloturee'
            ORDER BY r.created_at DESC
            LIMIT ?
            """,
            (limit,),
        )
        rows = [dict(r) for r in await cur.fetchall()]
        for row in rows:
            row["deja_facturee"] = row["facture_id"] is not None
        return rows


@router.get("/factures/totaux")
async def totaux_factures(
    date_debut: Optional[str] = Query(None, description="YYYY-MM-DD (inclus), sur date_facture"),
    date_fin: Optional[str] = Query(None, description="YYYY-MM-DD (inclus), sur date_facture"),
    statut: Optional[str] = Query(None, description="Filtre optionnel ; par défaut exclut 'annulee'"),
):
    """Total HT/TTC des factures — GLOBAL et PAR FOURNISSEUR, sur une période
    optionnelle. Les avoirs (type='avoir') sont comptés en négatif (ils réduisent
    le montant dû à ce fournisseur). Les factures annulées (doublons) sont
    exclues par défaut, comme dans la liste GET /factures.

    TTC : utilise total_ttc_papier quand renseigné (montant réel du document,
    fiable) ; sinon calcule via _recap_facture (TVA par taux sur les lignes) —
    seule approche cohérente avec le reste du module (jamais de TVA à plat)."""
    async with get_db() as db:
        sql = """
            SELECT fac.id, fac.fournisseur_id, f.nom AS fournisseur_nom, fac.type,
                   fac.montant_total_ht_facture AS total_ht, fac.total_ttc_papier
            FROM factures fac
            JOIN fournisseurs f ON f.id = fac.fournisseur_id
            WHERE fac.boutique_id = 1
        """
        params: list = []
        if date_debut:
            sql += " AND fac.date_facture >= ?"
            params.append(date_debut)
        if date_fin:
            sql += " AND fac.date_facture <= ?"
            params.append(date_fin)
        if statut:
            sql += " AND fac.statut = ?"
            params.append(statut)
        else:
            sql += " AND fac.statut <> 'annulee'"
        cur = await db.execute(sql, params)
        factures = [dict(r) for r in await cur.fetchall()]

        # TTC manquant (pas de total papier saisi) : calculé depuis les lignes.
        a_calculer = [f["id"] for f in factures if f["total_ttc_papier"] is None]
        ttc_calcules: dict = {}
        for fid in a_calculer:
            cur_f = await db.execute("SELECT * FROM factures WHERE id = ?", (fid,))
            fac_row = await cur_f.fetchone()
            cur_l = await db.execute(
                "SELECT * FROM facture_lignes WHERE facture_id = ?", (fid,)
            )
            lignes = [dict(r) for r in await cur_l.fetchall()]
            recap = _recap_facture(dict(fac_row), lignes)
            ttc_calcules[fid] = recap["total_ttc_calcule"]

    par_fournisseur: dict = {}
    global_ht = 0.0
    global_ttc = 0.0
    for f in factures:
        signe = -1 if f["type"] == "avoir" else 1
        ht = signe * (f["total_ht"] or 0.0)
        ttc = signe * (f["total_ttc_papier"] if f["total_ttc_papier"] is not None
                        else ttc_calcules.get(f["id"], f["total_ht"] or 0.0))
        global_ht += ht
        global_ttc += ttc
        pf = par_fournisseur.setdefault(f["fournisseur_id"], {
            "fournisseur_id": f["fournisseur_id"],
            "fournisseur_nom": f["fournisseur_nom"],
            "total_ht": 0.0, "total_ttc": 0.0, "nb_factures": 0,
        })
        pf["total_ht"] += ht
        pf["total_ttc"] += ttc
        pf["nb_factures"] += 1

    fournisseurs = sorted(
        (
            {**v, "total_ht": round(v["total_ht"], 2), "total_ttc": round(v["total_ttc"], 2)}
            for v in par_fournisseur.values()
        ),
        key=lambda x: x["total_ht"], reverse=True,
    )
    return {
        "date_debut": date_debut, "date_fin": date_fin,
        "nb_factures": len(factures),
        "global_ht": round(global_ht, 2),
        "global_ttc": round(global_ttc, 2),
        "fournisseurs": fournisseurs,
    }


@router.get("/factures/annexes-frequentes")
async def annexes_frequentes(fournisseur_id: int = Query(...), limit: int = Query(6)):
    """Lignes annexes HABITUELLES d'un fournisseur (transport, taxes…), déduites de
    ses factures passées — pour les proposer pré-remplies sur la facture suivante
    (si Fournisseur X facture toujours une « taxe équarrissage », un clic la rajoute).
    Le montant proposé = celui de la dernière occurrence.
    """
    async with get_db() as db:
        cur = await db.execute(
            """SELECT fl.designation, fl.type_ligne, fl.tva_pct,
                      COUNT(*) AS occurrences,
                      (SELECT fl2.montant_facture_ht FROM facture_lignes fl2
                        JOIN factures f2 ON f2.id = fl2.facture_id
                       WHERE f2.fournisseur_id = ? AND fl2.type_ligne = fl.type_ligne
                         AND fl2.designation = fl.designation
                       ORDER BY fl2.id DESC LIMIT 1) AS dernier_montant_ht
               FROM facture_lignes fl
               JOIN factures f ON f.id = fl.facture_id
               WHERE f.fournisseur_id = ? AND fl.type_ligne <> 'marchandise'
                 AND fl.type_ligne <> 'ajustement'
               GROUP BY fl.designation, fl.type_ligne, fl.tva_pct
               ORDER BY occurrences DESC, MAX(fl.id) DESC
               LIMIT ?""",
            (fournisseur_id, fournisseur_id, limit),
        )
        return [dict(r) for r in await cur.fetchall()]


@router.get("/factures/doublons-potentiels")
async def detecter_doublons_potentiels(fournisseur_id: Optional[int] = Query(None)):
    """Repère les réceptions clôturées du MÊME fournisseur portant le MÊME numéro
    de BL (renseigné) — signe quasi certain d'une même livraison saisie plusieurs
    fois. Comparaison en lecture seule ; ne modifie rien.

    Déclarée AVANT GET /factures/{facture_id} : FastAPI matche les routes dans
    l'ordre de déclaration, sinon 'doublons-potentiels' serait pris pour un id."""
    async with get_db() as db:
        sql = """
            SELECT r.fournisseur_principal_id AS fournisseur_id,
                   f.nom AS fournisseur_nom,
                   r.numero_bon_livraison AS bl,
                   r.id AS reception_id, r.date_reception, r.statut,
                   fac.id AS facture_id, fac.statut AS facture_statut
            FROM receptions r
            JOIN fournisseurs f ON f.id = r.fournisseur_principal_id
            LEFT JOIN factures fac ON fac.reception_id = r.id AND fac.statut <> 'annulee'
            WHERE r.numero_bon_livraison IS NOT NULL
              AND TRIM(r.numero_bon_livraison) <> ''
              AND r.fournisseur_principal_id IN (
                  SELECT fournisseur_principal_id FROM receptions
                  WHERE numero_bon_livraison IS NOT NULL AND TRIM(numero_bon_livraison) <> ''
                  GROUP BY fournisseur_principal_id, numero_bon_livraison
                  HAVING COUNT(*) > 1
              )
        """
        params: list = []
        if fournisseur_id:
            sql += " AND r.fournisseur_principal_id = ?"
            params.append(fournisseur_id)
        sql += " ORDER BY r.fournisseur_principal_id, r.numero_bon_livraison, r.date_reception"
        cur = await db.execute(sql, params)
        rows = [dict(r) for r in await cur.fetchall()]

        # Regroupe par (fournisseur, BL) — ne garde que les groupes réellement ≥ 2
        groupes: dict = {}
        for r in rows:
            cle = (r["fournisseur_id"], r["bl"])
            groupes.setdefault(cle, []).append(r)
        return [
            {"fournisseur_id": cle[0], "fournisseur_nom": recs[0]["fournisseur_nom"],
             "numero_bon_livraison": cle[1], "receptions": recs}
            for cle, recs in groupes.items() if len(recs) > 1
        ]


@router.get("/factures")
async def get_factures(
    fournisseur_id: Optional[int] = Query(None),
    statut: Optional[str] = Query(None),
    date_debut: Optional[str] = Query(None, description="YYYY-MM-DD (inclus), sur date_facture"),
    date_fin: Optional[str] = Query(None, description="YYYY-MM-DD (inclus), sur date_facture"),
    limit: int = Query(50),
):
    async with get_db() as db:
        sql = """
            SELECT fac.*, f.nom AS fournisseur_nom,
                   c.numero_commande AS numero_commande,
                   p.prenom AS personnel_prenom
            FROM factures fac
            JOIN fournisseurs f ON f.id = fac.fournisseur_id
            LEFT JOIN commandes c ON c.id = fac.commande_id
            LEFT JOIN personnel p ON p.id = fac.personnel_id
            WHERE fac.boutique_id = 1
        """
        params: list = []
        if fournisseur_id:
            sql += " AND fac.fournisseur_id = ?"
            params.append(fournisseur_id)
        if statut:
            sql += " AND fac.statut = ?"
            params.append(statut)
        else:
            # Par défaut, les doublons annulés n'encombrent pas la liste (mais restent
            # consultables via ?statut=annulee — jamais supprimés, juste masqués).
            sql += " AND fac.statut <> 'annulee'"
        if date_debut:
            sql += " AND fac.date_facture >= ?"
            params.append(date_debut)
        if date_fin:
            sql += " AND fac.date_facture <= ?"
            params.append(date_fin)
        sql += " ORDER BY fac.date_facture DESC, fac.id DESC LIMIT ?"
        params.append(limit)
        cur = await db.execute(sql, params)
        factures = [dict(r) for r in await cur.fetchall()]

        for fac in factures:
            # nb_non_rattachees : lignes MARCHANDISE sans article catalogue — payées mais
            # invisibles dans l'analyse achats par produit/famille. Compté ici pour que la
            # LISTE les signale, sans avoir à ouvrir chaque facture une par une.
            cur2 = await db.execute(
                """SELECT COUNT(*) AS n,
                          COALESCE(SUM(statut_ligne = 'litige'), 0) AS litiges,
                          COALESCE(SUM(type_ligne = 'marchandise'
                                       AND catalogue_fournisseur_id IS NULL), 0) AS non_rattachees,
                          COALESCE(SUM(CASE WHEN type_ligne = 'marchandise'
                                             AND catalogue_fournisseur_id IS NULL
                                        THEN montant_facture_ht ELSE 0 END), 0) AS montant_non_rattache
                   FROM facture_lignes WHERE facture_id = ?""",
                (fac["id"],),
            )
            r2 = await cur2.fetchone()
            fac["nb_lignes"] = r2["n"]
            fac["nb_litiges"] = r2["litiges"]
            fac["nb_non_rattachees"] = r2["non_rattachees"]
            fac["montant_non_rattache"] = _arrondi_commercial(r2["montant_non_rattache"])

        return factures


@router.get("/factures/{facture_id}")
async def get_facture(facture_id: int):
    async with get_db() as db:
        cur = await db.execute(
            """SELECT fac.*, f.nom AS fournisseur_nom, f.email_commercial, f.telephone, f.adresse,
                      c.numero_commande AS numero_commande, c.date_commande AS date_commande,
                      p.prenom AS personnel_prenom
               FROM factures fac
               JOIN fournisseurs f ON f.id = fac.fournisseur_id
               LEFT JOIN commandes c ON c.id = fac.commande_id
               LEFT JOIN personnel p ON p.id = fac.personnel_id
               WHERE fac.id = ?""",
            (facture_id,),
        )
        facture = await cur.fetchone()
        if not facture:
            raise HTTPException(404, "Facture introuvable")
        result = dict(facture)

        cur2 = await db.execute(
            "SELECT * FROM facture_lignes WHERE facture_id = ? ORDER BY id", (facture_id,)
        )
        result["lignes"] = [dict(r) for r in await cur2.fetchall()]
        result["recap"] = _recap_facture(result, result["lignes"])
        # Réception effective (directe ou via commande mappée) → pilote l'affichage du
        # bouton « importer depuis le BL » et le rejeu de l'analyse sur le BL scanné.
        result["reception_bl_id"] = await _reception_liee_facture(db, facture)
        return result


def _facteur_unite(article: dict, unite_cmd: str, unite_prix: str) -> Optional[float]:
    """Nombre d'unités `unite_prix` contenues dans UNE unité `unite_cmd`, d'après
    le colisage du catalogue (miroir de prixUnitaire() de commandes.js).

    Ex. 1 colis = 2,25 kg → facteur(colis→kg) = 2,25 ; un prix de 20,93 €/colis
    vaut donc 20,93 / 2,25 = 9,30 €/kg. None si la conversion est impossible."""
    unite_cmd = (unite_cmd or "kg").strip().lower()
    if unite_cmd == unite_prix:
        return 1.0

    def _pos(v):
        try:
            v = float(v)
        except (TypeError, ValueError):
            return None
        return v if v > 0 else None

    par_colis = _pos(article.get("qte_par_colis"))
    poids_piece = _pos(article.get("poids_unitaire_kg"))
    poids_colis = _pos(article.get("poids_colis_kg")) or (
        par_colis * poids_piece if par_colis and poids_piece else None)
    # Poids (kg) d'une unité de chaque sorte
    en_kg = {"kg": 1.0, "piece": poids_piece, "colis": poids_colis}
    if unite_cmd == "colis" and unite_prix == "piece":
        return par_colis
    if unite_cmd == "piece" and unite_prix == "colis":
        return 1 / par_colis if par_colis else None
    a, b = en_kg.get(unite_cmd), en_kg.get(unite_prix)
    return a / b if a and b else None


async def _generer_facture_depuis_reception(
    db, reception_id: int, personnel_id: Optional[int] = None,
    prix_source: str = "bl", auto_litige_seuil_pct: Optional[float] = None,
) -> dict:
    """Crée une facture brouillon pré-remplie depuis une réception (logique partagée).

    Utilisée par l'endpoint manuel ET par le hook de clôture de réception. Ne lève
    aucune HTTPException : renvoie un statut structuré que l'appelant interprète.

    Args:
        prix_source : 'bl' → prix facturé pré-rempli avec le prix lu sur le BL (réalité
            constatée à la réception), à défaut le prix commande ; 'commande' → prix
            facturé = prix négocié (comportement d'origine, le gérant ajustera).
        auto_litige_seuil_pct : si fourni, une ligne dont l'écart prix relatif (vs prix
            commande) dépasse ce seuil est marquée 'litige' avec un commentaire.

    Returns:
        {"ok": bool, "facture_id": int|None, "raison": str|None}
        raison ∈ {"introuvable", "deja_facturee", "sans_fournisseur"} quand ok=False.
    """
    cur = await db.execute("SELECT * FROM receptions WHERE id = ?", (reception_id,))
    reception = await cur.fetchone()
    if not reception:
        return {"ok": False, "facture_id": None, "raison": "introuvable"}

    # Une réception = une facture (idempotent : le hook ne doit jamais doubler).
    cur_dup = await db.execute(
        "SELECT id FROM factures WHERE reception_id = ?", (reception_id,)
    )
    existante = await cur_dup.fetchone()
    if existante:
        return {"ok": False, "facture_id": existante["id"], "raison": "deja_facturee"}

    # Commande mappée (s'il y en a une)
    cur_map = await db.execute(
        """SELECT commande_id FROM commande_receptions_mapping
           WHERE reception_id = ? ORDER BY date_liaison DESC LIMIT 1""",
        (reception_id,),
    )
    map_row = await cur_map.fetchone()
    commande_id = map_row["commande_id"] if map_row else None

    # Fournisseur : priorité au fournisseur de la commande, sinon réception
    fournisseur_id = reception["fournisseur_principal_id"]
    if commande_id:
        cur_c = await db.execute(
            "SELECT fournisseur_id FROM commandes WHERE id = ?", (commande_id,)
        )
        c_row = await cur_c.fetchone()
        if c_row:
            fournisseur_id = c_row["fournisseur_id"]
    if not fournisseur_id:
        return {"ok": False, "facture_id": None, "raison": "sans_fournisseur"}

    # Lignes de réception (poids HACCP figé + prix BL indicatif) + désignation via COALESCE.
    # format_prix (catalogue) donne l'unité du prix ; nb_colis (réception) la quantité.
    cur_rl = await db.execute(
        """SELECT rl.id AS reception_ligne_id, rl.catalogue_fournisseur_id,
                  rl.poids_kg AS poids_recu_kg, rl.prix_unitaire_ht AS prix_bl_ht,
                  rl.nb_colis AS nb_colis, rl.unite_prix AS unite_prix_bl,
                  COALESCE(p.nom, cf.designation, rl.designation_libre) AS designation,
                  cf.code_article AS code_article, cf.format_prix AS format_prix,
                  cf.qte_par_colis AS qte_par_colis, cf.poids_unitaire_kg AS poids_unitaire_kg,
                  cf.poids_colis_kg AS poids_colis_kg, cf.tva_percent AS tva_catalogue
           FROM reception_lignes rl
           LEFT JOIN produits p ON p.id = rl.produit_id
           LEFT JOIN catalogue_fournisseur cf ON cf.id = rl.catalogue_fournisseur_id
           WHERE rl.reception_id = ?
           ORDER BY rl.id""",
        (reception_id,),
    )
    lignes_reception = [dict(r) for r in await cur_rl.fetchall()]

    # Lignes de commande (prix négocié) pour le matching
    lignes_commande = []
    if commande_id:
        cur_cl = await db.execute(
            "SELECT * FROM commande_lignes WHERE commande_id = ?", (commande_id,)
        )
        lignes_commande = [dict(r) for r in await cur_cl.fetchall()]

    def _trouver_commande(rl):
        """Retrouve la ligne de commande (catalogue d'abord, puis désignation)."""
        if rl.get("catalogue_fournisseur_id"):
            for cl in lignes_commande:
                if cl["catalogue_fournisseur_id"] == rl["catalogue_fournisseur_id"]:
                    return cl
        desig = (rl.get("designation") or "").strip().lower()
        for cl in lignes_commande:
            if (cl["designation"] or "").strip().lower() == desig:
                return cl
        return None

    # Création de l'entête — reprend ce qui a déjà été saisi à la réception pour
    # éviter de le retaper : date = date de réception (pas « aujourd'hui », la
    # réception peut être saisie après coup) ; n° = n° du BL (chez la plupart des
    # fournisseurs le BL fait facture). Le n° reste modifiable, et n'est pas repris
    # s'il est déjà pris par une autre facture du fournisseur (index d'unicité).
    date_fac = (reception["date_reception"] or "")[:10] or date.today().isoformat()
    numero_fac = (reception["numero_bon_livraison"] or "").strip() or None
    if numero_fac:
        cur_num = await db.execute(
            """SELECT 1 FROM factures
               WHERE fournisseur_id = ? AND TRIM(COALESCE(numero_facture, '')) = ?""",
            (fournisseur_id, numero_fac),
        )
        if await cur_num.fetchone():
            numero_fac = None
    cur_ins = await db.execute(
        """INSERT INTO factures (boutique_id, fournisseur_id, reception_id, commande_id,
                                 numero_facture, date_facture, statut, personnel_id)
           VALUES (1, ?, ?, ?, ?, ?, 'brouillon', ?)""",
        (fournisseur_id, reception_id, commande_id, numero_fac, date_fac, personnel_id),
    )
    facture_id = cur_ins.lastrowid

    a_un_litige = False
    commandes_deja_vues: set = set()   # lignes de commande déjà rattachées (lots multiples)
    for rl in lignes_reception:
        cl = _trouver_commande(rl)
        unite = (cl["unite"] if cl else None) or "kg"
        poids_facture = rl["poids_recu_kg"]
        # Unité du PRIX : celle constatée sur le BL à la réception (le prix pré-rempli
        # est celui du BL), sinon le format catalogue, sinon l'unité de commande.
        u = (rl.get("unite_prix_bl") or rl.get("format_prix") or unite or "kg").strip().lower()
        unite_prix = u if u in ("kg",) + UNITES_PRIX_QUANTITE else "kg"

        # Le prix et la quantité de la COMMANDE sont dans l'unité de COMMANDE
        # (ex. 20,93 €/colis pour un article à 9,30 €/kg commandé au colis) : on les
        # ramène dans l'unité du PRIX de la ligne avant toute comparaison. Sans
        # cette conversion, tout article commandé au colis/à la pièce mais facturé
        # au kg partait en « litige » avec un énorme écart HT (audit 04/12/2026).
        # Conversion impossible (poids/colisage absent du catalogue) → pas de prix
        # commande : pas de faux écart ni de faux litige.
        prix_commande = None
        quantite_cmd_conv = None
        if cl:
            facteur = _facteur_unite(rl, unite, unite_prix)
            if facteur:
                prix_commande = (cl["prix_unitaire_ht"] or 0.0) / facteur
                quantite_cmd_conv = (cl["quantite_commandee"] or 0.0) * facteur
        premiere_ligne_cmd = not (cl and cl["id"] in commandes_deja_vues)
        if cl:
            commandes_deja_vues.add(cl["id"])

        # Quantité facturée (colis/pièce) : nb de colis pointé à la réception,
        # repli quantité commandée. NULL pour un prix au kg (le poids fait foi).
        quantite_facturee = None
        # Prix au kg : l'attendu se calcule sur le poids reçu ; la quantité
        # commandée (convertie) n'est gardée qu'à titre d'information.
        quantite_commandee = quantite_cmd_conv if premiere_ligne_cmd else None
        if unite_prix in UNITES_PRIX_QUANTITE:
            # 0 est une vraie valeur : lot supplémentaire d'un article compté à la
            # pièce/au colis, dont la quantité est portée par la 1re ligne.
            if rl.get("nb_colis") is not None:
                quantite_facturee = rl["nb_colis"]
            elif premiere_ligne_cmd:
                quantite_facturee = quantite_cmd_conv
            else:
                quantite_facturee = 0
            # Quantité ATTENDUE = quantité REÇUE (comme le poids reçu pour le kg) :
            # la facture se rapproche de ce qui a été livré ; un manquant à la
            # livraison relève de la réception, pas d'un litige de facture. Elle
            # n'est comptée qu'une fois par article livré en plusieurs lots.
            quantite_commandee = quantite_facturee
        # Prix facturé pré-rempli : prix BL (réalité constatée) si dispo, sinon prix commande.
        if prix_source == "bl":
            prix_facture = rl.get("prix_bl_ht") if rl.get("prix_bl_ht") is not None else prix_commande
        else:
            prix_facture = prix_commande
        montant, e_poids, e_prix, e_montant = _calc_ecarts_ligne(
            rl["poids_recu_kg"], prix_commande, poids_facture, prix_facture,
            unite_prix=unite_prix, quantite_facturee=quantite_facturee,
            quantite_commandee=quantite_commandee,
        )

        # Litige auto : écart prix relatif (vs commande) au-delà du seuil.
        statut_ligne = "ok"
        commentaire_litige = None
        if (auto_litige_seuil_pct is not None and prix_commande and prix_commande > 0
                and prix_facture is not None):
            ecart_pct = abs(prix_facture - prix_commande) / prix_commande * 100
            if ecart_pct > auto_litige_seuil_pct:
                statut_ligne = "litige"
                commentaire_litige = (
                    f"Écart prix automatique : commande {prix_commande:.2f} € / "
                    f"BL {prix_facture:.2f} € ({ecart_pct:+.1f} %)"
                )
                a_un_litige = True

        await db.execute(
            """INSERT INTO facture_lignes
               (facture_id, catalogue_fournisseur_id, reception_ligne_id, code_article,
                designation, type_ligne, tva_pct, unite, unite_prix, quantite_facturee,
                poids_recu_kg, prix_commande_ht, quantite_commandee,
                poids_facture_kg, prix_facture_ht, montant_facture_ht,
                ecart_poids_kg, ecart_prix_ht, ecart_montant_ht,
                statut_ligne, commentaire_litige)
               VALUES (?, ?, ?, ?, ?, 'marchandise', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (facture_id, rl["catalogue_fournisseur_id"], rl["reception_ligne_id"],
             rl["code_article"], rl["designation"] or "Article",
             # TVA du catalogue achats (emballages, hygiène… à 20 %), repli 5,5 %.
             rl["tva_catalogue"] if rl.get("tva_catalogue") is not None
             else TVA_DEFAUT_MARCHANDISE,
             unite, unite_prix, quantite_facturee,
             rl["poids_recu_kg"], prix_commande, quantite_commandee,
             poids_facture, prix_facture, montant, e_poids, e_prix, e_montant,
             statut_ligne, commentaire_litige),
        )

    # Si au moins une ligne est en litige, l'entête passe en 'litige' (sinon brouillon).
    if a_un_litige:
        await db.execute(
            "UPDATE factures SET statut = 'litige' WHERE id = ?", (facture_id,)
        )

    await _recalculer_totaux_facture(db, facture_id)
    await db.commit()
    return {"ok": True, "facture_id": facture_id, "raison": None}


@router.post("/factures/depuis-reception/{reception_id}", status_code=201)
async def creer_facture_depuis_reception(reception_id: int, personnel_id: Optional[int] = None):
    """Crée une facture pré-remplie à partir d'une réception (déclenchement manuel).

    Pour chaque ligne de réception : copie le poids reçu (figé) + la désignation, puis
    va chercher dans la commande mappée le prix négocié. Le prix facturé est pré-rempli
    avec le prix lu sur le BL (à défaut, le prix commande). Le gérant ajuste ensuite.
    """
    async with get_db() as db:
        res = await _generer_facture_depuis_reception(
            db, reception_id, personnel_id, prix_source="bl",
        )
    if not res["ok"]:
        if res["raison"] == "introuvable":
            raise HTTPException(404, "Réception introuvable")
        if res["raison"] == "deja_facturee":
            raise HTTPException(
                409, f"Une facture existe déjà pour cette réception (id={res['facture_id']})"
            )
        if res["raison"] == "sans_fournisseur":
            raise HTTPException(
                400,
                "Aucun fournisseur identifié pour cette réception (commande ou fournisseur principal requis)",
            )
        raise HTTPException(400, "Création de facture impossible")
    return await get_facture(res["facture_id"])


# ───────────────────────────────────────────────────────────────────────────
#  Historisation des prix d'achat + mise à jour semi-auto du catalogue
# ───────────────────────────────────────────────────────────────────────────

async def _historiser_prix_reception(db, reception_id: int, source: str = "bl") -> int:
    """Enregistre dans historique_prix_achat le prix constaté de chaque ligne de la
    réception ayant un prix + un article catalogue. N'écrase JAMAIS le prix de
    référence : se contente d'ajouter une trace (applique_au_catalogue=0).

    Le prix est normalisé en €/kg via `_calc_prix_kg`, en présumant que l'unité du
    prix réception est celle du catalogue (format_prix) — hypothèse correcte pour la
    viande (où _calc_prix_kg prend le prix tel quel) et cohérente sinon, faute d'unité
    stockée sur la ligne de réception. On mémorise aussi le €/kg de référence courant
    (prix_kg_precedent) pour afficher l'évolution.

    Returns: nombre de lignes historisées.
    """
    cur = await db.execute(
        """SELECT rl.id AS reception_ligne_id, rl.prix_unitaire_ht AS prix_bl,
                  rl.unite_prix AS unite_bl, rl.poids_kg AS poids_bl, rl.nb_colis AS nb_bl,
                  rl.catalogue_fournisseur_id AS cat_id,
                  cf.format_prix, cf.prix_achat_ht AS prix_ref, cf.poids_colis_kg, cf.famille,
                  cf.poids_unitaire_kg, cf.qte_par_colis,
                  r.date_reception AS date_reception
           FROM reception_lignes rl
           JOIN catalogue_fournisseur cf ON cf.id = rl.catalogue_fournisseur_id
           JOIN receptions r ON r.id = rl.reception_id
           WHERE rl.reception_id = ? AND rl.prix_unitaire_ht IS NOT NULL""",
        (reception_id,),
    )
    lignes = [dict(r) for r in await cur.fetchall()]
    if not lignes:
        return 0

    # La date du constat = date de réception (quand la marchandise et son prix sont
    # arrivés), pas la date de clôture — plus juste pour la courbe en cas de saisie différée.
    n = 0
    for l in lignes:
        # €/kg du prix BL et du prix de référence, en réutilisant format + poids du catalogue
        # (les 3 formats kg/colis/pièce sont gérés). Le prix diffère (BL vs référence).
        # Le prix BL est exprimé dans l'unité LUE sur le BL (rl.unite_prix), qui peut
        # différer du format catalogue (barquette à la pièce sur un article au kg) :
        # sans ça, 14,95 €/barquette passait pour une hausse à 14,95 €/kg.
        unite_bl = (l.get("unite_bl") or l["format_prix"] or "kg")
        # « Pièce » du BL qui est en fait une barquette de N pièces (poids livré à
        # l'appui) : €/kg = prix ÷ poids de la barquette, pas ÷ poids d'une pièce.
        unite_bl, qte_bl = _unite_bl_reelle(unite_bl, l.get("poids_bl"), l.get("nb_bl"), l)
        art_bl = {**l, "format_prix": unite_bl, "prix_achat_ht": l["prix_bl"]}
        if qte_bl:
            art_bl["qte_par_colis"] = qte_bl
            art_bl["poids_colis_kg"] = _calc_poids_colis_kg(qte_bl, l["poids_unitaire_kg"])
        prix_kg     = _prix_kg_article(art_bl)
        prix_kg_ref = _prix_kg_article({**l, "prix_achat_ht": l["prix_ref"]})
        l["format_prix"] = unite_bl   # format du prix HISTORISÉ = celui du BL
        date_constat = l.get("date_reception") or date.today().isoformat()
        await db.execute(
            """INSERT INTO historique_prix_achat
                   (catalogue_fournisseur_id, reception_id, reception_ligne_id,
                    prix_ht, format_prix, prix_kg, prix_kg_precedent, source,
                    applique_au_catalogue, date_constat)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, ?)""",
            (l["cat_id"], reception_id, l["reception_ligne_id"], l["prix_bl"],
             l["format_prix"], prix_kg, prix_kg_ref, source, date_constat),
        )
        n += 1
    await db.commit()
    return n


@router.get("/catalogue/ecarts-prix/{reception_id}")
async def ecarts_prix_reception(reception_id: int, seuil_pct: float = Query(2.0)):
    """Liste les articles de la réception dont le prix constaté s'écarte du prix de
    référence catalogue au-delà du seuil — pour le bandeau « mettre à jour le catalogue ? ».

    S'appuie sur les lignes historisées de cette réception (la plus récente par article)
    comparées au prix de référence catalogue ACTUEL. Ne renvoie que les écarts significatifs
    et encore non appliqués.
    """
    async with get_db() as db:
        cur = await db.execute(
            """
            SELECT h.catalogue_fournisseur_id AS cat_id,
                   cf.designation, cf.code_article, cf.format_prix,
                   cf.prix_achat_ht AS prix_ref_actuel,
                   h.prix_ht AS prix_constate, h.prix_kg, h.prix_kg_precedent,
                   h.format_prix AS format_constate,
                   cf.poids_unitaire_kg, cf.poids_colis_kg, cf.qte_par_colis,
                   h.id AS historique_id, h.applique_au_catalogue
            FROM historique_prix_achat h
            JOIN catalogue_fournisseur cf ON cf.id = h.catalogue_fournisseur_id
            JOIN (
                SELECT catalogue_fournisseur_id, MAX(id) AS max_id
                FROM historique_prix_achat
                WHERE reception_id = ?
                GROUP BY catalogue_fournisseur_id
            ) last ON last.max_id = h.id
            WHERE h.reception_id = ?
            ORDER BY cf.designation
            """,
            (reception_id, reception_id),
        )
        rows = [dict(r) for r in await cur.fetchall()]

    ecarts = []
    for r in rows:
        # Écart €/kg : prix constaté vs prix de référence au moment du constat
        # (prix_kg_precedent), tous deux déjà normalisés à l'historisation.
        prix_kg = r["prix_kg"]
        ref_kg = r["prix_kg_precedent"]
        if prix_kg is None or ref_kg is None or ref_kg <= 0:
            continue
        ecart_pct = (prix_kg - ref_kg) / ref_kg * 100
        ecart_kg = prix_kg - ref_kg
        # Écart jugé négligeable seulement s'il est PETIT en relatif ET en absolu :
        # 5 ct/kg (< 2 % sur un article cher) reste une vraie variation à signaler.
        if abs(ecart_kg) < SEUIL_ECART_ABS_KG and abs(ecart_pct) <= seuil_pct:
            continue
        # Si le prix de référence a déjà été aligné depuis (égal au constaté), plus d'écart.
        if r["applique_au_catalogue"]:
            continue
        # Prix lu dans une autre unité que celle du catalogue : le nouveau prix de
        # référence proposé est RAMENÉ dans l'unité du catalogue (via le €/kg), sinon
        # « Mettre à jour » écrirait un prix de barquette dans un article au kg.
        prix_constate = r["prix_constate"]
        if (r["format_constate"] or r["format_prix"]) != r["format_prix"]:
            prix_constate = _prix_dans_format(prix_kg, r)
            if prix_constate is None:
                continue
        ecarts.append({
            "catalogue_fournisseur_id": r["cat_id"],
            "designation": r["designation"],
            "code_article": r["code_article"],
            "prix_ref_actuel": r["prix_ref_actuel"],
            "prix_constate": prix_constate,
            "prix_kg_constate": round(prix_kg, 4),
            "prix_kg_reference": round(ref_kg, 4),
            "ecart_pct": round(ecart_pct, 2),
            "deja_applique": bool(r["applique_au_catalogue"]),
        })
    return {"reception_id": reception_id, "seuil_pct": seuil_pct, "ecarts": ecarts}


class AppliquerPrixBody(BaseModel):
    nouveau_prix_ht: float                       # nouveau prix de référence (même format que le catalogue)
    reception_id: Optional[int] = None           # pour marquer la ligne d'historique correspondante


@router.post("/catalogue/{catalogue_id}/appliquer-prix")
async def appliquer_prix_catalogue(catalogue_id: int, body: AppliquerPrixBody):
    """Met à jour le PRIX DE RÉFÉRENCE d'un article catalogue (décision explicite de
    l'utilisateur depuis le bandeau d'écart). Trace la décision dans l'historique
    (applique_au_catalogue=1) pour la dernière observation de cette réception.
    """
    if body.nouveau_prix_ht < 0:
        raise HTTPException(400, "Prix négatif invalide")
    async with get_db() as db:
        cur = await db.execute(
            "SELECT id, prix_achat_ht FROM catalogue_fournisseur WHERE id = ?", (catalogue_id,)
        )
        art = await cur.fetchone()
        if not art:
            raise HTTPException(404, "Article catalogue introuvable")
        ancien = art["prix_achat_ht"]

        # Nouveau prix de référence → propositions de prix de vente pour chaque produit
        # dont cet article est l'achat de référence (marge maintenue, arrondi ,90).
        from src.prix_vente import suivre_variations_cout
        async with suivre_variations_cout(
            db, origine="reception" if body.reception_id is not None else "catalogue_achat",
            catalogue_fournisseur_ids=[catalogue_id], reception_id=body.reception_id,
        ) as suivi:
            await db.execute(
                "UPDATE catalogue_fournisseur SET prix_achat_ht = ?, date_maj = CURRENT_TIMESTAMP WHERE id = ?",
                (body.nouveau_prix_ht, catalogue_id),
            )
            # Marquer la décision dans l'historique (dernière obs. de la réception, sinon la
            # plus récente pour cet article).
            if body.reception_id is not None:
                await db.execute(
                    """UPDATE historique_prix_achat SET applique_au_catalogue = 1
                       WHERE id = (SELECT MAX(id) FROM historique_prix_achat
                                   WHERE catalogue_fournisseur_id = ? AND reception_id = ?)""",
                    (catalogue_id, body.reception_id),
                )
            else:
                await db.execute(
                    """UPDATE historique_prix_achat SET applique_au_catalogue = 1
                       WHERE id = (SELECT MAX(id) FROM historique_prix_achat
                                   WHERE catalogue_fournisseur_id = ?)""",
                    (catalogue_id,),
                )
            await db.commit()
        # Dire POURQUOI il y a (ou pas) une proposition de prix de vente.
        from src.prix_vente import diagnostic_prix_vente
        diagnostic = await diagnostic_prix_vente(db, catalogue_id)
    return {"ok": True, "catalogue_fournisseur_id": catalogue_id,
            "ancien_prix_ht": ancien, "nouveau_prix_ht": body.nouveau_prix_ht,
            "propositions_prix_vente": suivi.propositions,
            "prix_vente_diagnostic": diagnostic}


# ───────────────────────────────────────────────────────────────────────────
#  Unité du BL ≠ configuration du catalogue (audit 04/12/2026)
#  Ex. Cordon bleu configuré au kg, mais Saveurs le facture à la barquette :
#  on PROPOSE (jamais d'office) de passer l'article dans l'unité du BL, à
#  condition que le montant imprimé sur le BL le PROUVE.
# ───────────────────────────────────────────────────────────────────────────

def _prix_dans_format(prix_kg, article) -> Optional[float]:
    """Exprime un €/kg dans l'unité du format catalogue de `article` (None si
    le poids nécessaire manque)."""
    if prix_kg is None:
        return None
    fmt = article.get("format_prix") or "kg"
    if fmt == "kg":
        return round(prix_kg, 4)
    poids = article.get("poids_unitaire_kg") if fmt == "piece" else article.get("poids_colis_kg")
    return round(prix_kg * float(poids), 4) if poids else None


def _unite_bl_reelle(unite_bl, poids_kg, nb, article):
    """Unité RÉELLE d'un prix lu « à la pièce » sur le BL.

    Sur le BL, « pièce » = l'unité de vente du fournisseur, souvent une BARQUETTE
    (Cordon bleu BQT 6x150G : 14,95 € la barquette de 0,9 kg), alors que le
    catalogue range dans poids_unitaire_kg le poids d'UN cordon bleu (0,15 kg).
    Diviser 14,95 € par 0,15 kg donnait 99,67 €/kg : fausse hausse de 500 %.

    Le poids livré le dit : poids ÷ nombre = poids d'une unité du BL. S'il vaut
    nettement plus qu'une pièce du catalogue (≥ 1,5 ×), l'unité du BL est un colis
    de N pièces (N = colisage du catalogue s'il colle, sinon le rapport arrondi).

    Returns: (unite, qte_par_colis) — qte_par_colis n'est renseigné que pour 'colis'.
    """
    if unite_bl != "piece" or not poids_kg or not nb:
        return unite_bl, None
    pu = article.get("poids_unitaire_kg")
    if not pu or float(pu) <= 0:
        return unite_bl, None
    poids_moyen = float(poids_kg) / float(nb)
    rapport = poids_moyen / float(pu)
    if rapport < 1.5:
        return unite_bl, None
    qte = article.get("qte_par_colis")
    if not (qte and float(qte) > 1 and abs(float(qte) * float(pu) - poids_moyen) <= 0.2 * poids_moyen):
        qte = round(rapport)
    return "colis", float(qte)


def _montant_colle(montant, attendu) -> bool:
    return bool(attendu) and attendu > 0 and abs(montant - attendu) <= max(0.02, 0.01 * attendu)


@router.get("/catalogue/ecarts-unite/{reception_id}")
async def ecarts_unite_reception(reception_id: int):
    """Articles de la réception dont le prix a été lu sur le BL dans une autre unité
    que celle configurée au catalogue (kg ↔ pièce/colis).

    PREUVE exigée : si le montant imprimé sur le BL est connu (OCR), il doit coller
    avec prix × base dans l'unité du BL et PAS avec l'unité du catalogue — l'OCR se
    trompe parfois d'unité, on ne casse pas une configuration juste sur une erreur de
    lecture. Sans montant BL (saisie manuelle), l'unité a été choisie à la main : on
    propose aussi, en le disant. Pièce ↔ colis n'est pas proposé (le BL ne permet pas
    de les départager : même compteur « nb »).
    """
    async with get_db() as db:
        rows = await db.execute_fetchall(
            """SELECT rl.catalogue_fournisseur_id AS cat_id, rl.prix_unitaire_ht AS prix,
                      rl.unite_prix AS unite_bl, rl.poids_kg, rl.nb_colis, rl.montant_bl_ht,
                      cf.designation, cf.code_article, cf.format_prix, cf.prix_achat_ht,
                      cf.poids_unitaire_kg, cf.qte_par_colis, cf.poids_colis_kg, cf.famille,
                      cf.unite_bl_ignoree
               FROM reception_lignes rl
               JOIN catalogue_fournisseur cf ON cf.id = rl.catalogue_fournisseur_id
               WHERE rl.reception_id = ? AND rl.prix_unitaire_ht IS NOT NULL
                 AND COALESCE(rl.statut, '') != 'non_recu'
               ORDER BY rl.id""",
            (reception_id,),
        )
    articles: dict = {}
    for r in rows:
        a = articles.setdefault(r["cat_id"], {**dict(r), "poids": 0.0, "nb": 0.0, "montant_bl": None})
        a["poids"] += r["poids_kg"] or 0
        a["nb"] += r["nb_colis"] or 0
        if r["montant_bl_ht"] is not None:
            a["montant_bl"] = (a["montant_bl"] or 0) + r["montant_bl_ht"]

    propositions = []
    for a in articles.values():
        fmt = a["format_prix"] or "kg"
        # Barquette lue « pièce » : c'est un colis de N pièces → proposer le colis.
        u, qte_colis = _unite_bl_reelle(a["unite_bl"], a["poids"], a["nb"], a)
        if not u or u == fmt or "kg" not in (u, fmt) or a["unite_bl_ignoree"] == u:
            continue
        base = {"kg": a["poids"], "piece": a["nb"], "colis": a["nb"]}
        prix = a["prix"]
        if a["montant_bl"] is not None:
            if not (_montant_colle(a["montant_bl"], prix * base[u])
                    and not _montant_colle(a["montant_bl"], prix * base[fmt])):
                continue
            preuve = (f"{base[u]:g} × {prix:.2f} € = {a['montant_bl']:.2f} € sur le BL"
                      if u != "kg" else
                      f"{base[u]:.3f} kg × {prix:.2f} € = {a['montant_bl']:.2f} € sur le BL")
        else:
            preuve = "Unité choisie à la réception (pas de montant du BL pour vérifier)"
        if qte_colis:
            preuve += (f" — 1 unité du BL = {a['poids'] / a['nb']:.2f} kg"
                       f" = {qte_colis:g} pièces de {a['poids_unitaire_kg']:g} kg")
        # Poids moyen d'une pièce constaté sur cette livraison : suggestion quand le
        # catalogue ne le connaît pas (indispensable pour le €/kg d'un prix pièce).
        poids_piece_constate = round(a["poids"] / a["nb"], 3) if a["poids"] and a["nb"] else None
        propositions.append({
            "catalogue_fournisseur_id": a["cat_id"],
            "designation": a["designation"],
            "code_article": a["code_article"],
            "format_actuel": fmt,
            "prix_actuel": a["prix_achat_ht"],
            "unite_bl": u,
            "prix_bl": prix,
            "quantite": a["nb"],
            "poids_kg": round(a["poids"], 3),
            "montant_bl": a["montant_bl"],
            "preuve": preuve,
            "poids_unitaire_kg": a["poids_unitaire_kg"],
            "qte_par_colis": qte_colis or a["qte_par_colis"],
            "poids_piece_constate": poids_piece_constate,
        })
    propositions.sort(key=lambda p: (p["designation"] or ""))
    return {"reception_id": reception_id, "propositions": propositions}


class ChangerUniteBody(BaseModel):
    format_prix: str                              # nouvelle unité du prix : kg | piece | colis
    prix_achat_ht: float                          # prix de référence DANS cette unité
    poids_unitaire_kg: Optional[float] = None     # poids d'une pièce (requis pour 'piece')
    qte_par_colis: Optional[float] = None         # nb de pièces par colis (requis pour 'colis')
    reception_id: Optional[int] = None


@router.post("/catalogue/{catalogue_id}/changer-unite")
async def changer_unite_catalogue(catalogue_id: int, body: ChangerUniteBody):
    """Passe un article dans l'unité de prix constatée sur le BL (décision explicite
    depuis la fin de réception). Le €/kg doit rester calculable — sinon marge,
    coefficient et comparatif tomberaient en « indisponible » : le poids d'une pièce
    (ou le colisage) est donc exigé. Propositions de prix de vente comme pour un
    changement de prix ; l'ancien prix reste dans l'historique."""
    fmt = _normaliser_format_prix(body.format_prix)
    if body.prix_achat_ht < 0:
        raise HTTPException(400, "Prix négatif invalide")
    async with get_db() as db:
        cur = await db.execute("SELECT * FROM catalogue_fournisseur WHERE id = ?", (catalogue_id,))
        art = await cur.fetchone()
        if not art:
            raise HTTPException(404, "Article catalogue introuvable")
        poids_piece = body.poids_unitaire_kg if body.poids_unitaire_kg is not None else art["poids_unitaire_kg"]
        qte_colis = body.qte_par_colis if body.qte_par_colis is not None else art["qte_par_colis"]
        if fmt == "piece" and not (poids_piece and poids_piece > 0):
            raise HTTPException(400, "Indiquez le poids d'une pièce (nécessaire au calcul du €/kg et de la marge).")
        if fmt == "colis" and not (poids_piece and poids_piece > 0 and qte_colis and qte_colis > 0):
            raise HTTPException(400, "Indiquez le nombre de pièces par colis et le poids d'une pièce.")

        from src.prix_vente import suivre_variations_cout
        async with suivre_variations_cout(
            db, origine="reception" if body.reception_id is not None else "catalogue_achat",
            catalogue_fournisseur_ids=[catalogue_id], reception_id=body.reception_id,
        ) as suivi:
            await db.execute(
                """UPDATE catalogue_fournisseur
                   SET format_prix = ?, prix_achat_ht = ?, poids_unitaire_kg = ?, qte_par_colis = ?,
                       poids_colis_kg = ?, unite_bl_ignoree = NULL, date_maj = CURRENT_TIMESTAMP
                   WHERE id = ?""",
                (fmt, body.prix_achat_ht, poids_piece, qte_colis,
                 _calc_poids_colis_kg(qte_colis, poids_piece), catalogue_id),
            )
            if body.reception_id is not None:
                await db.execute(
                    """UPDATE historique_prix_achat SET applique_au_catalogue = 1
                       WHERE id = (SELECT MAX(id) FROM historique_prix_achat
                                   WHERE catalogue_fournisseur_id = ? AND reception_id = ?)""",
                    (catalogue_id, body.reception_id),
                )
            await db.commit()
        from src.prix_vente import diagnostic_prix_vente
        diagnostic = await diagnostic_prix_vente(db, catalogue_id)
    return {"ok": True, "catalogue_fournisseur_id": catalogue_id,
            "prix_vente_diagnostic": diagnostic,
            "ancien_format": art["format_prix"], "ancien_prix_ht": art["prix_achat_ht"],
            "format_prix": fmt, "prix_achat_ht": body.prix_achat_ht,
            "propositions_prix_vente": suivi.propositions}


class IgnorerUniteBody(BaseModel):
    unite: str


@router.post("/catalogue/{catalogue_id}/ignorer-unite")
async def ignorer_unite_catalogue(catalogue_id: int, body: IgnorerUniteBody):
    """« Ne plus me demander » : ne plus proposer de passer cet article dans cette unité."""
    async with get_db() as db:
        cur = await db.execute(
            "UPDATE catalogue_fournisseur SET unite_bl_ignoree = ? WHERE id = ?",
            (_normaliser_format_prix(body.unite), catalogue_id),
        )
        await db.commit()
        if cur.rowcount == 0:
            raise HTTPException(404, "Article catalogue introuvable")
    return {"ok": True}


@router.get("/catalogue/{catalogue_id}/historique-prix")
async def historique_prix_catalogue(catalogue_id: int, limit: int = Query(60, ge=1, le=500)):
    """Courbe d'évolution du prix d'achat (€/kg) d'un article, depuis historique_prix_achat.

    Renvoie les points constatés (à chaque réception), triés du plus ancien au plus récent,
    plus le prix de référence actuel du catalogue pour tracer la ligne de comparaison.
    """
    async with get_db() as db:
        cur = await db.execute(
            "SELECT designation, prix_achat_ht, format_prix, poids_colis_kg, famille, "
            "poids_unitaire_kg, qte_par_colis "
            "FROM catalogue_fournisseur WHERE id = ?",
            (catalogue_id,),
        )
        art = await cur.fetchone()
        if not art:
            raise HTTPException(404, "Article introuvable")
        art = dict(art)

        cur2 = await db.execute(
            """SELECT date_constat, prix_kg, prix_ht, source, applique_au_catalogue
               FROM historique_prix_achat
               WHERE catalogue_fournisseur_id = ?
               ORDER BY date_constat ASC, id ASC
               LIMIT ?""",
            (catalogue_id, limit),
        )
        points = [dict(r) for r in await cur2.fetchall()]

    prix_ref_kg = _prix_kg_article(art)
    return {
        "catalogue_fournisseur_id": catalogue_id,
        "designation": art["designation"],
        "prix_reference_kg": prix_ref_kg,
        "points": points,
    }


async def _verifier_doublon_numero_facture(db, fournisseur_id, numero_facture,
                                           exclure_id: Optional[int] = None):
    """Refuse (409) un numéro de facture déjà enregistré pour ce fournisseur.

    Contrôle anti-double-comptabilisation/paiement standard (le n° fournisseur est
    unique par fournisseur). Les factures sans numéro (brouillons) ne sont pas
    contraintes. Doublé côté BDD par l'index partiel idx_factures_fournisseur_numero.
    """
    numero = (numero_facture or "").strip()
    if not numero or not fournisseur_id:
        return
    sql = """SELECT id FROM factures
             WHERE fournisseur_id = ? AND TRIM(COALESCE(numero_facture, '')) = ?"""
    params = [fournisseur_id, numero]
    if exclure_id is not None:
        sql += " AND id <> ?"
        params.append(exclure_id)
    cur = await db.execute(sql, params)
    doublon = await cur.fetchone()
    if doublon:
        raise HTTPException(
            409,
            f"Le numéro de facture « {numero} » existe déjà pour ce fournisseur "
            f"(facture id={doublon['id']}). Risque de double comptabilisation.",
        )


async def _verifier_coherence_catalogue(db, facture_id: int, catalogue_fournisseur_id) -> None:
    """422 si l'article catalogue n'appartient pas au fournisseur de la facture.

    Incohérence jamais légitime (elle imputerait l'achat au mauvais fournisseur et
    fausserait le comparatif), et jusqu'ici rien ne l'empêchait. Ne bloque que ce cas :
    une ligne SANS lien reste acceptée (annexes, article hors catalogue en cours de
    saisie) — c'est `_resoudre_lien_catalogue` + les suggestions qui la traitent."""
    if catalogue_fournisseur_id is None:
        return
    cur = await db.execute(
        """SELECT cf.fournisseur_id AS cat_fid, f.fournisseur_id AS fac_fid
           FROM factures f LEFT JOIN catalogue_fournisseur cf ON cf.id = ?
           WHERE f.id = ?""",
        (catalogue_fournisseur_id, facture_id),
    )
    row = await cur.fetchone()
    if not row or row["cat_fid"] is None:
        raise HTTPException(422, "Article catalogue introuvable.")
    if row["cat_fid"] != row["fac_fid"]:
        raise HTTPException(
            422,
            "Article catalogue d'un autre fournisseur que celui de la facture : "
            "l'achat serait imputé au mauvais fournisseur.",
        )


async def _inserer_facture_ligne(db, facture_id: int, ligne: FactureLigneCreate) -> int:
    """Insère une ligne (marchandise OU annexe) avec ses calculs, renvoie son id.

    - marchandise : montant/écarts via _calc_ecarts_ligne (unité de prix respectée) ;
      si seul le montant est fourni (sans poids/prix), il est gardé tel quel.
    - annexe (transport/taxe/consigne/remise/ajustement) : le montant saisi fait foi
      (remise = montant négatif), écarts à zéro (pas de rapprochement).
    TVA par défaut si non fournie : 5,5 % marchandise, 20 % annexe.
    """
    type_ligne = (ligne.type_ligne or "marchandise").strip().lower()
    if type_ligne not in TYPES_LIGNE:
        raise HTTPException(422, f"type_ligne invalide : {type_ligne} (attendu : {', '.join(TYPES_LIGNE)})")
    await _verifier_coherence_catalogue(db, facture_id, ligne.catalogue_fournisseur_id)
    u = (ligne.unite_prix or "kg").strip().lower()
    unite_prix = u if u in ("kg",) + UNITES_PRIX_QUANTITE else "kg"

    if type_ligne == "marchandise":
        # TVA : celle saisie/lue sur le papier, sinon celle du catalogue achats,
        # sinon 5,5 % (alimentaire).
        tva = ligne.tva_pct
        if tva is None and ligne.catalogue_fournisseur_id:
            cur_tva = await db.execute(
                "SELECT tva_percent FROM catalogue_fournisseur WHERE id = ?",
                (ligne.catalogue_fournisseur_id,),
            )
            row_tva = await cur_tva.fetchone()
            if row_tva and row_tva["tva_percent"] is not None:
                tva = row_tva["tva_percent"]
        if tva is None:
            tva = TVA_DEFAUT_MARCHANDISE
        a_base = (ligne.poids_facture_kg is not None or ligne.quantite_facturee is not None)
        if a_base and ligne.prix_facture_ht is not None:
            montant, e_poids, e_prix, e_montant = _calc_ecarts_ligne(
                ligne.poids_recu_kg, ligne.prix_commande_ht,
                ligne.poids_facture_kg, ligne.prix_facture_ht,
                unite_prix=unite_prix, quantite_facturee=ligne.quantite_facturee,
                quantite_commandee=ligne.quantite_commandee,
            )
        else:
            # Montant seul (saisi depuis le papier) : conservé tel quel.
            montant = _arrondi_commercial(ligne.montant_facture_ht or 0.0)
            base_attendue = _base_montant(unite_prix, ligne.poids_recu_kg,
                                          ligne.quantite_commandee) or 0.0
            attendu = _arrondi_commercial(base_attendue * (ligne.prix_commande_ht or 0.0))
            e_poids, e_prix = 0.0, 0.0
            e_montant = _arrondi_commercial(montant - attendu)
    else:
        tva = ligne.tva_pct if ligne.tva_pct is not None else TVA_DEFAUT_ANNEXE
        montant = _arrondi_commercial(ligne.montant_facture_ht or 0.0)
        e_poids, e_prix, e_montant = 0.0, 0.0, 0.0

    cur = await db.execute(
        """INSERT INTO facture_lignes
           (facture_id, catalogue_fournisseur_id, reception_ligne_id, code_article,
            designation, type_ligne, tva_pct, unite, unite_prix, quantite_facturee,
            poids_recu_kg, prix_commande_ht, quantite_commandee,
            poids_facture_kg, prix_facture_ht, montant_facture_ht,
            ecart_poids_kg, ecart_prix_ht, ecart_montant_ht)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (facture_id, ligne.catalogue_fournisseur_id, ligne.reception_ligne_id,
         ligne.code_article, ligne.designation, type_ligne, tva,
         ligne.unite or "kg", unite_prix, ligne.quantite_facturee,
         ligne.poids_recu_kg, ligne.prix_commande_ht, ligne.quantite_commandee,
         ligne.poids_facture_kg, ligne.prix_facture_ht, montant,
         e_poids, e_prix, e_montant),
    )
    return cur.lastrowid


@router.post("/factures", status_code=201)
async def create_facture(body: FactureCreate):
    """Création manuelle d'une facture ou d'un AVOIR (entête + lignes optionnelles)."""
    type_doc = (body.type or "facture").strip().lower()
    if type_doc not in ("facture", "avoir"):
        raise HTTPException(422, "type doit être 'facture' ou 'avoir'")
    async with get_db() as db:
        cur_f = await db.execute(
            "SELECT id FROM fournisseurs WHERE id = ? AND boutique_id = 1", (body.fournisseur_id,)
        )
        if not await cur_f.fetchone():
            raise HTTPException(404, "Fournisseur introuvable")

        if body.facture_liee_id is not None:
            cur_l = await db.execute(
                "SELECT id FROM factures WHERE id = ?", (body.facture_liee_id,)
            )
            if not await cur_l.fetchone():
                raise HTTPException(404, "Facture liée introuvable")

        await _verifier_doublon_numero_facture(db, body.fournisseur_id, body.numero_facture)

        date_fac = body.date_facture or date.today().isoformat()
        cur = await db.execute(
            """INSERT INTO factures (boutique_id, fournisseur_id, reception_id, commande_id,
                                     numero_facture, date_facture, statut, type, facture_liee_id,
                                     personnel_id, commentaire)
               VALUES (1, ?, ?, ?, ?, ?, 'brouillon', ?, ?, ?, ?)""",
            (body.fournisseur_id, body.reception_id, body.commande_id, body.numero_facture,
             date_fac, type_doc, body.facture_liee_id, body.personnel_id, body.commentaire),
        )
        facture_id = cur.lastrowid

        for ligne in (body.lignes or []):
            await _resoudre_lien_catalogue(db, body.fournisseur_id, ligne)
            await _inserer_facture_ligne(db, facture_id, ligne)

        await _recalculer_totaux_facture(db, facture_id)
        await db.commit()
        return await get_facture(facture_id)


@router.post("/factures/{facture_id}/lignes", status_code=201)
async def ajouter_facture_ligne(facture_id: int, body: FactureLigneCreate):
    """Ajoute une ligne à une facture existante — surtout les LIGNES ANNEXES
    (transport, taxe, consigne, remise négative, ajustement) qui font boucler le
    total, mais aussi une marchandise oubliée sur le BL."""
    async with get_db() as db:
        cur = await db.execute(
            "SELECT id, statut, fournisseur_id FROM factures WHERE id = ?", (facture_id,)
        )
        fac = await cur.fetchone()
        if not fac:
            raise HTTPException(404, "Facture introuvable")
        _verifier_facture_modifiable(fac)

        await _resoudre_lien_catalogue(db, fac["fournisseur_id"], body)
        ligne_id = await _inserer_facture_ligne(db, facture_id, body)
        await _recalculer_totaux_facture(db, facture_id)
        await _maj_statut_rapprochement(db, facture_id)
        await db.commit()

        cur2 = await db.execute("SELECT * FROM facture_lignes WHERE id = ?", (ligne_id,))
        ligne = dict(await cur2.fetchone())
        # Marchandise restée non rattachée : on laisse passer (jamais de blocage en
        # saisie) mais on renvoie de quoi la rattacher en un clic.
        if (ligne["type_ligne"] == "marchandise"
                and ligne["catalogue_fournisseur_id"] is None):
            ligne["suggestions_catalogue"] = await _suggerer_articles_catalogue(
                db, fac["fournisseur_id"], ligne["code_article"], ligne["designation"]
            )
        return ligne


@router.post("/factures/{facture_id}/solder-ecart", status_code=201)
async def solder_ecart(facture_id: int):
    """CORRECTION RAPIDE : solde le « reste à expliquer » HT par une ligne
    d'AJUSTEMENT traçable, sans corriger ligne à ligne.

    Le total papier fait foi (c'est ce que le fournisseur encaissera) : l'écart non
    détaillé est posé sur une ligne 'ajustement' visible et supprimable — JAMAIS
    d'écrasement silencieux des lignes vérifiées ni du total. La facture peut être
    reprise plus tard à tête reposée (la ligne d'ajustement montre ce qui n'a pas
    été détaillé). Nécessite le Total HT papier (l'ajustement est un montant HT).
    """
    async with get_db() as db:
        cur = await db.execute("SELECT * FROM factures WHERE id = ?", (facture_id,))
        fac = await cur.fetchone()
        if not fac:
            raise HTTPException(404, "Facture introuvable")
        _verifier_facture_modifiable(fac)
        if fac["total_ht_papier"] is None:
            raise HTTPException(
                400, "Saisir d'abord le Total HT papier : l'ajustement est un montant HT."
            )

        cur2 = await db.execute(
            "SELECT * FROM facture_lignes WHERE facture_id = ?", (facture_id,)
        )
        lignes = [dict(r) for r in await cur2.fetchall()]
        recap = _recap_facture(dict(fac), lignes)
        reste = recap["reste_a_expliquer_ht"] or 0.0
        if abs(reste) <= TOLERANCE_ECART_TOTAL_EUR:
            raise HTTPException(400, "Rien à solder : la facture boucle déjà en HT.")

        ligne = FactureLigneCreate(
            designation=f"Ajustement sur total papier du {fac['date_facture']}"
                        " — écart non détaillé",
            type_ligne="ajustement",
            montant_facture_ht=reste,
            tva_pct=TVA_DEFAUT_MARCHANDISE,
        )
        ligne_id = await _inserer_facture_ligne(db, facture_id, ligne)
        await _recalculer_totaux_facture(db, facture_id)
        await _maj_statut_rapprochement(db, facture_id)
        await db.commit()

        cur3 = await db.execute("SELECT * FROM facture_lignes WHERE id = ?", (ligne_id,))
        return {"ligne": dict(await cur3.fetchone()), "montant_solde_ht": reste}


@router.post("/factures/{facture_id}/avoir-depuis-litiges", status_code=201)
async def creer_avoir_depuis_litiges(facture_id: int, personnel_id: Optional[int] = None):
    """Crée un AVOIR brouillon pré-rempli depuis les lignes en litige de la facture
    (une ligne d'avoir par litige, montant = écart en notre défaveur).

    L'avoir est un document SÉPARÉ (type='avoir', facture_liee_id) : la facture
    d'origine n'est jamais modifiée. Son numéro sera saisi quand l'avoir fournisseur
    arrivera. Refuse s'il existe déjà un avoir lié (le compléter plutôt qu'en empiler).
    """
    async with get_db() as db:
        cur = await db.execute("SELECT * FROM factures WHERE id = ?", (facture_id,))
        fac = await cur.fetchone()
        if not fac:
            raise HTTPException(404, "Facture introuvable")
        if fac["type"] == "avoir":
            raise HTTPException(400, "Impossible de créer un avoir depuis un avoir.")

        cur_a = await db.execute(
            "SELECT id FROM factures WHERE facture_liee_id = ? AND type = 'avoir'",
            (facture_id,),
        )
        existant = await cur_a.fetchone()
        if existant:
            raise HTTPException(
                409, f"Un avoir existe déjà pour cette facture (id={existant['id']})."
            )

        cur_l = await db.execute(
            """SELECT * FROM facture_lignes
               WHERE facture_id = ? AND statut_ligne = 'litige'
               ORDER BY id""",
            (facture_id,),
        )
        litiges = [dict(r) for r in await cur_l.fetchall()]
        # Un avoir rembourse le trop-facturé : on ne reprend que les écarts > 0.
        litiges = [l for l in litiges if (l.get("ecart_montant_ht") or 0) > 0]
        if not litiges:
            raise HTTPException(
                400, "Aucune ligne en litige avec un écart en votre défaveur."
            )

        cur_ins = await db.execute(
            """INSERT INTO factures (boutique_id, fournisseur_id, date_facture, statut,
                                     type, facture_liee_id, personnel_id, commentaire)
               VALUES (1, ?, ?, 'brouillon', 'avoir', ?, ?, ?)""",
            (fac["fournisseur_id"], date.today().isoformat(), facture_id, personnel_id,
             f"Avoir attendu sur facture {fac['numero_facture'] or facture_id} "
             f"({len(litiges)} litige(s))"),
        )
        avoir_id = cur_ins.lastrowid

        for l in litiges:
            await _inserer_facture_ligne(db, avoir_id, FactureLigneCreate(
                catalogue_fournisseur_id=l.get("catalogue_fournisseur_id"),
                code_article=l.get("code_article"),
                designation=f"{l['designation']} — écart litige",
                type_ligne="marchandise",
                tva_pct=l.get("tva_pct"),
                montant_facture_ht=l["ecart_montant_ht"],
            ))

        await _recalculer_totaux_facture(db, avoir_id)
        await db.commit()
    return await get_facture(avoir_id)


# ===========================================================================
#  Import de facture — Factur-X (XML embarqué, fiable) puis OCR (repli)
# ===========================================================================
#
# Deux sources : un NOUVEAU document (PDF/image de la facture uploadé ici) ou les
# PAGES DU BL déjà scannées à la réception. Dans les deux cas on tente d'abord
# Factur-X (import direct, sans OCR) puis l'OCR facture. Le résultat n'écrit RIEN
# tout seul : il est renvoyé au front pour un rapprochement ligne à ligne validé
# par l'utilisateur (jamais d'application silencieuse — leçon du module réception).

from pathlib import Path as _Path

FACTURE_DOCS_DIR = _Path(__file__).parent.parent.parent / "data" / "documents_factures"
FACTURE_DOCS_DIR.mkdir(parents=True, exist_ok=True)


async def _nom_fournisseur_facture(db, facture_id: int) -> Optional[str]:
    """Nom du fournisseur de la facture : l'OCR s'en sert pour appliquer la
    consigne de mise en page du fournisseur (ex. Saveurs d'Antoine)."""
    cur = await db.execute(
        """SELECT fo.nom FROM factures f JOIN fournisseurs fo ON fo.id = f.fournisseur_id
           WHERE f.id = ?""",
        (facture_id,),
    )
    row = await cur.fetchone()
    return row["nom"] if row else None


def _analyser_document_facture(raw: bytes, filename: Optional[str],
                               fournisseur: Optional[str] = None) -> dict:
    """Analyse un document de facture : Factur-X d'abord, OCR ensuite.

    Renvoie {source, ...données facture...} + 'has_facturx'. Un PDF Factur-X est
    lu depuis son XML (fiable) ; un PDF/image scanné passe par l'OCR vision.
    """
    from src.api.routes_reception import _est_pdf, _fichier_bl_vers_jpegs

    est_pdf = _est_pdf(raw, filename)
    # 1) Factur-X : uniquement pertinent sur un PDF
    if est_pdf:
        from src.facturx_reader import lire_facture_pdf, FacturXError, FacturXIndisponible
        try:
            data = lire_facture_pdf(raw)
            if data is not None:
                data["has_facturx"] = True
                return data
        except FacturXIndisponible as e:
            # Erreur d'ENVIRONNEMENT (PyMuPDF cassé) : ne PAS basculer silencieusement
            # sur l'OCR, sinon un vrai Factur-X passerait en vision sans qu'on le sache.
            logger.error("Factur-X indisponible sur ce serveur : %s", e)
            raise HTTPException(500, f"Lecture Factur-X indisponible : {e}")
        except FacturXError as e:
            logger.warning("Pas de Factur-X exploitable, bascule OCR : %s", e)

    # 2) OCR facture (repli) : convertit le document en images puis vision
    from src.ocr_facture import extraire_facture, OCRFactureError
    try:
        images = _fichier_bl_vers_jpegs(raw, filename)
    except ValueError as e:
        raise HTTPException(400, f"Document illisible : {e}")
    try:
        data = extraire_facture(images, fournisseur)
    except OCRFactureError as e:
        raise HTTPException(502, str(e))
    data["has_facturx"] = False
    return data


async def _enregistrer_document(db, facture_id: int, raw: bytes, filename: Optional[str],
                                origine: str, has_facturx: bool):
    """Persiste le fichier importé sur disque + une ligne facture_documents
    (conservation légale : jamais supprimé avec les lignes)."""
    from src.api.routes_reception import _est_pdf
    est_pdf = _est_pdf(raw, filename)
    ext = "pdf" if est_pdf else "jpg"
    type_mime = "application/pdf" if est_pdf else "image/jpeg"
    nom = f"FAC-{facture_id}-{datetime.now():%Y%m%d-%H%M%S-%f}.{ext}"
    (FACTURE_DOCS_DIR / nom).write_bytes(raw)
    await db.execute(
        """INSERT INTO facture_documents (facture_id, filename, type_mime, origine, has_facturx)
           VALUES (?, ?, ?, ?, ?)""",
        (facture_id, nom, type_mime, origine, 1 if has_facturx else 0),
    )
    return nom


@router.post("/factures/{facture_id}/importer-document")
async def importer_document_facture(
    facture_id: int, fichier: UploadFile = File(...), personnel_id: Optional[int] = None,
):
    """Importe un NOUVEAU document de facture (PDF/image), l'analyse (Factur-X sinon
    OCR) et renvoie les données extraites pour rapprochement. Le fichier est conservé.

    N'écrit AUCUNE ligne de facture : le front présente l'extraction en regard des
    lignes existantes et l'utilisateur applique ce qu'il valide.
    """
    async with get_db() as db:
        cur = await db.execute(
            "SELECT id, statut FROM factures WHERE id = ?", (facture_id,)
        )
        fac = await cur.fetchone()
        if not fac:
            raise HTTPException(404, "Facture introuvable")
        _verifier_facture_modifiable(fac)

        raw = await fichier.read()
        if not raw:
            raise HTTPException(400, "Fichier vide")
        # Conversion PDF/image + appel OCR (CPU + réseau) déportés sur un thread :
        # sinon ils gèlent tout le serveur (un seul worker Uvicorn sur le Pi)
        # pendant toute leur durée.
        fournisseur = await _nom_fournisseur_facture(db, facture_id)
        data = await asyncio.to_thread(_analyser_document_facture, raw, fichier.filename,
                                       fournisseur)
        await _enregistrer_document(
            db, facture_id, raw, fichier.filename,
            origine="facture", has_facturx=data.get("has_facturx", False),
        )
        await db.commit()
    return data


async def _reception_liee_facture(db, facture_row) -> Optional[int]:
    """Réception rattachée à une facture : reception_id direct, sinon via la
    commande mappée (commande_receptions_mapping). Permet de retrouver le BL même
    quand la facture n'a pas été créée par le flux « depuis-reception »."""
    if facture_row["reception_id"]:
        return facture_row["reception_id"]
    if facture_row["commande_id"]:
        cur = await db.execute(
            """SELECT reception_id FROM commande_receptions_mapping
               WHERE commande_id = ? ORDER BY date_liaison DESC LIMIT 1""",
            (facture_row["commande_id"],),
        )
        row = await cur.fetchone()
        if row:
            return row["reception_id"]
    return None


@router.post("/factures/{facture_id}/importer-depuis-bl")
async def importer_depuis_bl_reception(facture_id: int):
    """Rejoue l'analyse sur le BL déjà scanné à la réception liée (Factur-X sinon
    OCR facture). Pratique quand le BL fait aussi office de facture. Renvoie
    l'extraction pour rapprochement (aucune écriture automatique de lignes)."""
    from src.api.routes_reception import PHOTOS_BL_DIR

    async with get_db() as db:
        cur = await db.execute(
            "SELECT id, statut, reception_id, commande_id FROM factures WHERE id = ?",
            (facture_id,),
        )
        fac = await cur.fetchone()
        if not fac:
            raise HTTPException(404, "Facture introuvable")
        _verifier_facture_modifiable(fac)
        reception_id = await _reception_liee_facture(db, fac)
        if not reception_id:
            raise HTTPException(400, "Cette facture n'est rattachée à aucune réception.")

        # Pages du BL principal (photo_bl_filename + reception_bl_pages)
        cur_r = await db.execute(
            "SELECT photo_bl_filename FROM receptions WHERE id = ?", (reception_id,)
        )
        rec = await cur_r.fetchone()
        fichiers: list = []
        if rec and rec["photo_bl_filename"]:
            fichiers.append(rec["photo_bl_filename"])
        cur_p = await db.execute(
            "SELECT photo_filename FROM reception_bl_pages "
            "WHERE reception_id = ? AND bl_supplementaire_id IS NULL ORDER BY page_num",
            (reception_id,),
        )
        for r in await cur_p.fetchall():
            if r["photo_filename"]:
                fichiers.append(r["photo_filename"])
        if not fichiers:
            raise HTTPException(400, "Aucune page de BL scannée pour cette réception.")

        images = []
        for nom in fichiers:
            chemin = PHOTOS_BL_DIR / nom
            if chemin.exists():
                images.append(chemin.read_bytes())
        if not images:
            raise HTTPException(404, "Fichiers BL introuvables sur le disque.")

        from src.ocr_facture import extraire_facture, OCRFactureError
        try:
            # Déporté sur un thread : appel réseau à Claude (10-30 s), sinon il
            # gèle tout le serveur (un seul worker Uvicorn) pendant sa durée.
            fournisseur = await _nom_fournisseur_facture(db, facture_id)
            data = await asyncio.to_thread(extraire_facture, images, fournisseur)
        except OCRFactureError as e:
            raise HTTPException(502, str(e))
        data["has_facturx"] = False
    return data


class ImportApplication(BaseModel):
    """Application d'une extraction validée : remplace les lignes de la facture par
    les lignes/annexes retenues + reporte l'entête et les totaux papier."""
    numero_facture: Optional[str] = None
    date_facture: Optional[str] = None
    type_document: Optional[str] = None
    total_ht_papier: Optional[float] = None
    total_ttc_papier: Optional[float] = None
    remplacer_lignes: bool = True
    lignes: Optional[List[FactureLigneCreate]] = []


@router.post("/factures/{facture_id}/appliquer-import")
async def appliquer_import(facture_id: int, body: ImportApplication):
    """Applique une extraction VALIDÉE par l'utilisateur : (option) purge les lignes
    existantes puis insère les lignes retenues, reporte le n°/date + les totaux
    papier pour le bouclage. Les montants passent par les calculs standard (unités,
    arrondis, TVA) — l'import n'a pas de chemin de calcul privilégié."""
    async with get_db() as db:
        cur = await db.execute(
            "SELECT id, fournisseur_id, statut FROM factures WHERE id = ?", (facture_id,)
        )
        fac = await cur.fetchone()
        if not fac:
            raise HTTPException(404, "Facture introuvable")
        _verifier_facture_modifiable(fac)

        entete = {}
        if body.numero_facture is not None:
            await _verifier_doublon_numero_facture(
                db, fac["fournisseur_id"], body.numero_facture, exclure_id=facture_id
            )
            entete["numero_facture"] = body.numero_facture
        if body.date_facture is not None:
            entete["date_facture"] = body.date_facture
        if body.type_document in ("facture", "avoir"):
            entete["type"] = body.type_document
        if body.total_ht_papier is not None:
            entete["total_ht_papier"] = body.total_ht_papier
        if body.total_ttc_papier is not None:
            entete["total_ttc_papier"] = body.total_ttc_papier
        if entete:
            set_clause = ", ".join(f"{k} = ?" for k in entete)
            await db.execute(
                f"UPDATE factures SET {set_clause} WHERE id = ?",
                list(entete.values()) + [facture_id],
            )

        # Avant de purger, on sauvegarde le lien catalogue_fournisseur_id/reception_ligne_id
        # des anciennes lignes (posé par la génération auto depuis la réception) : l'OCR
        # relit le papier et ne connaît que le texte/code, jamais ces ID internes — sans ce
        # réappariement, remplacer_lignes les perdrait silencieusement
        # (cf. rétro-rattachement 2026-08 : 707 lignes/38 245 € orphelines sur ~2 mois).
        #
        # Le code_article SEUL ne suffit pas : le code imprimé sur le papier n'est pas
        # celui du catalogue (constaté 2026-08 sur les 2 principaux fournisseurs —
        # Elivia catalogue « 07991-07 » vs papier « 7991-7 » ; Saveur d'Antoine catalogue
        # « 1295 » vs papier « 001295 » : 0 ligne appariée en strict). D'où 3 clés, de la
        # plus sûre à la moins sûre : code exact → code normalisé (zéros de tête) →
        # désignation. Sur le rattrapage réel, la désignation a récupéré le plus de lignes.
        liens_par_code, liens_par_code_norm, liens_par_desig = {}, {}, {}
        if body.remplacer_lignes:
            cur_anciennes = await db.execute(
                """SELECT code_article, designation, catalogue_fournisseur_id,
                          reception_ligne_id
                   FROM facture_lignes
                   WHERE facture_id = ? AND catalogue_fournisseur_id IS NOT NULL""",
                (facture_id,),
            )
            for row in await cur_anciennes.fetchall():
                lien = (row["catalogue_fournisseur_id"], row["reception_ligne_id"])
                if (row["code_article"] or "").strip():
                    liens_par_code[row["code_article"]] = lien
                    for cle in _cles_code_article(row["code_article"]):
                        liens_par_code_norm.setdefault(cle, lien)
                if (row["designation"] or "").strip():
                    liens_par_desig.setdefault(
                        row["designation"].strip().upper(), lien
                    )
            await db.execute(
                "DELETE FROM facture_lignes WHERE facture_id = ?", (facture_id,)
            )
        for ligne in (body.lignes or []):
            if ligne.catalogue_fournisseur_id is None:
                code = (ligne.code_article or "").strip()
                desig = (ligne.designation or "").strip().upper()
                lien = liens_par_code.get(code)
                for cle in (_cles_code_article(code) if not lien else []):
                    lien = liens_par_code_norm.get(cle)
                    if lien:
                        break
                lien = lien or liens_par_desig.get(desig)
                if lien:
                    ligne.catalogue_fournisseur_id = lien[0]
                    if ligne.reception_ligne_id is None:
                        ligne.reception_ligne_id = lien[1]
                else:
                    # Aucune ancienne ligne ne correspond (facture sans réception, ou
                    # article absent du brouillon) : on cherche dans le catalogue.
                    await _resoudre_lien_catalogue(db, fac["fournisseur_id"], ligne)
            await _inserer_facture_ligne(db, facture_id, ligne)

        await _recalculer_totaux_facture(db, facture_id)
        await _maj_statut_rapprochement(db, facture_id)
        await db.commit()
    return await get_facture(facture_id)


@router.get("/factures/{facture_id}/lignes-non-rattachees")
async def lignes_non_rattachees(facture_id: int):
    """Lignes MARCHANDISE sans article catalogue, avec les suggestions de rattachement.

    Ce que l'écran affiche pour corriger avant de valider : on n'a jamais bloqué la
    saisie (une livraison ne doit pas être bloquée parce qu'un article manque au
    catalogue), mais une ligne non rattachée reste invisible dans l'analyse achats —
    d'où ce signalement. Les annexes (transport/taxe/...) sont exclues : elles n'ont
    légitimement aucun article."""
    async with get_db() as db:
        cur = await db.execute(
            "SELECT id, fournisseur_id FROM factures WHERE id = ?", (facture_id,)
        )
        fac = await cur.fetchone()
        if not fac:
            raise HTTPException(404, "Facture introuvable")

        rows = await db.execute_fetchall(
            """SELECT id, code_article, designation, poids_facture_kg, prix_facture_ht,
                      montant_facture_ht
               FROM facture_lignes
               WHERE facture_id = ? AND type_ligne = 'marchandise'
                 AND catalogue_fournisseur_id IS NULL
               ORDER BY montant_facture_ht DESC""",
            (facture_id,),
        )
        lignes = []
        for r in rows:
            ligne = dict(r)
            ligne["suggestions"] = await _suggerer_articles_catalogue(
                db, fac["fournisseur_id"], r["code_article"], r["designation"]
            )
            lignes.append(ligne)
        return {
            "facture_id": facture_id,
            "nb": len(lignes),
            "montant_ht": _arrondi_commercial(
                sum(l["montant_facture_ht"] or 0 for l in lignes)
            ),
            "lignes": lignes,
        }


@router.put("/factures/{facture_id}")
async def update_facture(facture_id: int, body: FactureUpdate):
    async with get_db() as db:
        cur = await db.execute(
            "SELECT id, fournisseur_id, statut, numero_facture FROM factures WHERE id = ?",
            (facture_id,),
        )
        fac = await cur.fetchone()
        if not fac:
            raise HTTPException(404, "Facture introuvable")

        # Les totaux papier sont EFFAÇABLES (null explicite autorisé) : on se base sur
        # les champs réellement envoyés (exclude_unset) ; les autres champs gardent la
        # règle « null = non modifié » (le front envoie tout le formulaire à chaque fois).
        envoyes = body.model_dump(exclude_unset=True)
        fields = {k: v for k, v in envoyes.items()
                  if v is not None or k in ("total_ht_papier", "total_ttc_papier")}
        if not fields:
            raise HTTPException(400, "Aucun champ à modifier")

        if "statut" in fields and fields["statut"] not in STATUTS_FACTURE:
            raise HTTPException(
                422, f"Statut invalide (attendu : {', '.join(STATUTS_FACTURE)})"
            )

        # Facture VALIDÉE = verrouillée : seuls le déverrouillage (statut) et le
        # commentaire restent permis — les corrections passent par un avoir.
        if fac["statut"] == "validee" and not set(fields) <= {"statut", "commentaire"}:
            _verifier_facture_modifiable(fac)

        # Valider EXIGE un numéro de facture : c'est lui qui rattache le document au
        # fournisseur (anti-doublon) et que la compta rapprochera du paiement.
        if fields.get("statut") == "validee":
            numero = fields.get("numero_facture", fac["numero_facture"])
            if not (numero or "").strip():
                raise HTTPException(
                    400, "Numéro de facture obligatoire pour valider (il est sur le papier)."
                )

        if "numero_facture" in fields:
            await _verifier_doublon_numero_facture(
                db, fac["fournisseur_id"], fields["numero_facture"], exclure_id=facture_id
            )

        set_clause = ", ".join(f"{k} = ?" for k in fields)
        values = list(fields.values()) + [facture_id]
        await db.execute(f"UPDATE factures SET {set_clause} WHERE id = ?", values)
        # Un changement de totaux papier peut faire (dé)boucler → statut auto,
        # sauf si l'utilisateur vient de poser lui-même un statut.
        if "statut" not in fields:
            await _maj_statut_rapprochement(db, facture_id)
        await db.commit()
        return await get_facture(facture_id)


@router.put("/factures/{facture_id}/lignes/{ligne_id}")
async def update_facture_ligne(facture_id: int, ligne_id: int, body: FactureLigneUpdate):
    async with get_db() as db:
        cur_f = await db.execute(
            "SELECT id, statut FROM factures WHERE id = ?", (facture_id,)
        )
        fac = await cur_f.fetchone()
        if not fac:
            raise HTTPException(404, "Facture introuvable")
        _verifier_facture_modifiable(fac)

        cur = await db.execute(
            "SELECT id FROM facture_lignes WHERE id = ? AND facture_id = ?", (ligne_id, facture_id)
        )
        if not await cur.fetchone():
            raise HTTPException(404, "Ligne introuvable")

        fields = {k: v for k, v in body.model_dump().items() if v is not None}
        if not fields:
            raise HTTPException(400, "Aucun champ à modifier")

        if "unite_prix" in fields:
            u = (fields["unite_prix"] or "kg").strip().lower()
            if u not in ("kg",) + UNITES_PRIX_QUANTITE:
                raise HTTPException(422, "unite_prix doit être 'kg', 'colis' ou 'piece'")
            fields["unite_prix"] = u

        if "catalogue_fournisseur_id" in fields:
            await _verifier_coherence_catalogue(
                db, facture_id, fields["catalogue_fournisseur_id"]
            )

        set_clause = ", ".join(f"{k} = ?" for k in fields)
        values = list(fields.values()) + [ligne_id]
        await db.execute(f"UPDATE facture_lignes SET {set_clause} WHERE id = ?", values)
        # Si le montant est saisi directement, il fait foi (pas de base × prix).
        montant_direct = "montant_facture_ht" in fields
        # Recalcule écarts de la ligne + totaux d'entête
        await _recalculer_ecarts_ligne(db, ligne_id, derive_montant=not montant_direct)
        await _recalculer_totaux_facture(db, facture_id)
        await _maj_statut_rapprochement(db, facture_id)
        await db.commit()

        cur2 = await db.execute("SELECT * FROM facture_lignes WHERE id = ?", (ligne_id,))
        return dict(await cur2.fetchone())


@router.delete("/factures/{facture_id}/lignes/{ligne_id}", status_code=204)
async def delete_facture_ligne(facture_id: int, ligne_id: int):
    async with get_db() as db:
        cur_f = await db.execute(
            "SELECT id, statut FROM factures WHERE id = ?", (facture_id,)
        )
        fac = await cur_f.fetchone()
        if fac:
            _verifier_facture_modifiable(fac)
        await db.execute(
            "DELETE FROM facture_lignes WHERE id = ? AND facture_id = ?", (ligne_id, facture_id)
        )
        await _recalculer_totaux_facture(db, facture_id)
        await _maj_statut_rapprochement(db, facture_id)
        await db.commit()


@router.delete("/factures/{facture_id}", status_code=204)
async def delete_facture(facture_id: int):
    async with get_db() as db:
        cur = await db.execute(
            "SELECT id, statut FROM factures WHERE id = ?", (facture_id,)
        )
        fac = await cur.fetchone()
        if not fac:
            raise HTTPException(404, "Facture introuvable")
        # Une facture validée ne se supprime pas (pièce comptable) : déverrouiller
        # d'abord, explicitement, si c'est vraiment une erreur de saisie.
        _verifier_facture_modifiable(fac)
        await db.execute("DELETE FROM facture_lignes WHERE facture_id = ?", (facture_id,))
        await db.execute("DELETE FROM factures WHERE id = ?", (facture_id,))
        await db.commit()


# ── Annulation tracée des factures doublon (détection : voir plus haut,
# GET /factures/doublons-potentiels, déclarée avant /factures/{facture_id}) ──
# Une même livraison saisie deux fois (même fournisseur, même n° de BL) génère
# potentiellement deux factures pour le même arrivage → double comptage dans le
# CMV/marge. On ne supprime JAMAIS une facture doublon (perte d'historique) : on
# l'ANNULE (statut='annulee', motif obligatoire, référence à la facture conservée),
# elle disparaît des listes/agrégats mais reste consultable pour l'audit.

class AnnulationDoublon(BaseModel):
    motif: str
    facture_conservee_id: Optional[int] = None


@router.post("/factures/{facture_id}/annuler-doublon")
async def annuler_facture_doublon(facture_id: int, body: AnnulationDoublon):
    """Annule une facture reconnue comme doublon d'une AUTRE facture déjà correcte.
    Ne supprime rien : statut → 'annulee' + motif tracé. La réception d'origine
    n'est pas touchée (elle peut elle-même être annotée séparément)."""
    if not body.motif or not body.motif.strip():
        raise HTTPException(422, "Un motif est obligatoire pour annuler une facture doublon.")
    async with get_db() as db:
        cur = await db.execute("SELECT id, statut FROM factures WHERE id = ?", (facture_id,))
        fac = await cur.fetchone()
        if not fac:
            raise HTTPException(404, "Facture introuvable")
        _verifier_facture_modifiable(fac)

        if body.facture_conservee_id:
            cur_c = await db.execute(
                "SELECT id FROM factures WHERE id = ?", (body.facture_conservee_id,)
            )
            if not await cur_c.fetchone():
                raise HTTPException(404, "Facture conservée introuvable.")

        ref = f" (doublon de la facture #{body.facture_conservee_id})" if body.facture_conservee_id else ""
        commentaire = f"ANNULÉE — {body.motif.strip()}{ref}"
        await db.execute(
            "UPDATE factures SET statut = 'annulee', commentaire = ? WHERE id = ?",
            (commentaire, facture_id),
        )
        await db.commit()

        cur2 = await db.execute("SELECT * FROM factures WHERE id = ?", (facture_id,))
        return dict(await cur2.fetchone())


# ── Exports facture (PDF imprimable + Excel) ─────────────────────────────────
# Le récap contient TOUTES les lignes du rapprochement (pas seulement les litiges),
# avec les écarts mis en évidence. Sert de document de contrôle / demande d'avoir.

async def _charger_facture_complete(facture_id: int) -> dict:
    """Entête enrichie + lignes d'une facture (factorisé pour les exports)."""
    async with get_db() as db:
        cur = await db.execute(
            """SELECT fac.*, f.nom AS fournisseur_nom, f.email_commercial, f.telephone, f.adresse,
                      c.numero_commande AS numero_commande, c.date_commande AS date_commande
               FROM factures fac
               JOIN fournisseurs f ON f.id = fac.fournisseur_id
               LEFT JOIN commandes c ON c.id = fac.commande_id
               WHERE fac.id = ?""",
            (facture_id,),
        )
        facture = await cur.fetchone()
        if not facture:
            raise HTTPException(404, "Facture introuvable")
        result = dict(facture)
        cur2 = await db.execute(
            "SELECT * FROM facture_lignes WHERE facture_id = ? ORDER BY id", (facture_id,)
        )
        result["lignes"] = [dict(r) for r in await cur2.fetchall()]
        return result


def _fmt_eur(v) -> str:
    return f"{(v or 0):.2f} €".replace(".", ",")


def _fmt_kg(v) -> str:
    return "—" if v is None else f"{v:.3f}".replace(".", ",")


def _fmt_signe(v) -> str:
    """Écart signé avec le tiret typographique pour le négatif (cohérent avec le front)."""
    v = v or 0
    if v > 0.0001:
        return "+" + _fmt_eur(v)
    if v < -0.0001:
        return "−" + _fmt_eur(abs(v))
    return _fmt_eur(0)


@router.get("/factures/{facture_id}/export.xlsx")
async def export_facture_xlsx(facture_id: int):
    """Export Excel du rapprochement complet d'une facture."""
    try:
        import openpyxl
        from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
    except ImportError:
        raise HTTPException(500, "openpyxl requis")

    fac = await _charger_facture_complete(facture_id)

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Rapprochement facture"

    # Bandeau entête (méta facture)
    meta = [
        ("Fournisseur", fac.get("fournisseur_nom") or ""),
        ("N° facture", fac.get("numero_facture") or "(non saisi)"),
        ("Date facture", fac.get("date_facture") or ""),
        ("Commande", fac.get("numero_commande") or "—"),
        ("Statut", fac.get("statut") or ""),
    ]
    for i, (label, val) in enumerate(meta, 1):
        ws.cell(row=i, column=1, value=label).font = Font(bold=True)
        ws.cell(row=i, column=2, value=val)

    start = len(meta) + 2  # ligne d'en-tête du tableau

    cols = [
        ("Article", 34),
        ("Reçu (kg)", 14),
        ("Facturé (kg)", 14),
        ("Écart poids (kg)", 16),
        ("Prix cmd HT", 14),
        ("Prix fact. HT", 14),
        ("Montant facturé HT", 18),
        ("Écart HT", 14),
        ("Litige", 10),
        ("Motif litige", 30),
    ]
    header_fill = PatternFill("solid", fgColor="6B2D0F")
    thin = Side(style="thin", color="D4C5AF")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    for ci, (label, width) in enumerate(cols, 1):
        cell = ws.cell(row=start, column=ci, value=label)
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = header_fill
        cell.alignment = Alignment(horizontal="center", wrap_text=True)
        cell.border = border
        ws.column_dimensions[cell.column_letter].width = width

    rouge = Font(color="B91C1C", bold=True)
    vert = Font(color="166534", bold=True)
    for ri, l in enumerate(fac["lignes"], start + 1):
        ecart_montant = l.get("ecart_montant_ht") or 0
        ecart_poids = l.get("ecart_poids_kg") or 0
        litige = l.get("statut_ligne") == "litige"
        valeurs = [
            l.get("designation") or "",
            _fmt_kg(l.get("poids_recu_kg")),
            _fmt_kg(l.get("poids_facture_kg")),
            _fmt_kg(ecart_poids) if abs(ecart_poids) > 1e-9 else "0",
            _fmt_eur(l.get("prix_commande_ht")) if l.get("prix_commande_ht") is not None else "—",
            _fmt_eur(l.get("prix_facture_ht")) if l.get("prix_facture_ht") is not None else "—",
            _fmt_eur(l.get("montant_facture_ht")),
            _fmt_signe(ecart_montant),
            "OUI" if litige else "",
            l.get("commentaire_litige") or "",
        ]
        for ci, val in enumerate(valeurs, 1):
            cell = ws.cell(row=ri, column=ci, value=val)
            cell.border = border
            if ci in (2, 3, 4, 5, 6, 7, 8):
                cell.alignment = Alignment(horizontal="right")
        # Couleur de l'écart HT (col 8)
        if abs(ecart_montant) > 1e-9:
            ws.cell(row=ri, column=8).font = rouge if ecart_montant > 0 else vert

    # Ligne de totaux
    tot = start + 1 + len(fac["lignes"])
    ws.cell(row=tot, column=1, value="TOTAUX").font = Font(bold=True)
    ws.cell(row=tot, column=7, value=_fmt_eur(fac.get("montant_total_ht_facture"))).font = Font(bold=True)
    cell_ecart = ws.cell(row=tot, column=8, value=_fmt_signe(fac.get("ecart_total_ht")))
    et = fac.get("ecart_total_ht") or 0
    cell_ecart.font = rouge if et > 1e-9 else (vert if et < -1e-9 else Font(bold=True))
    ws.cell(row=tot + 1, column=1, value="Attendu (cmd × reçu) HT")
    ws.cell(row=tot + 1, column=7, value=_fmt_eur(fac.get("montant_total_ht_attendu")))

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    num = (fac.get("numero_facture") or f"facture-{facture_id}").replace("/", "-").replace(" ", "_")
    fname = f"rapprochement_{num}.xlsx"
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename={fname}"},
    )


@router.get("/factures/{facture_id}/imprimer", response_class=HTMLResponse)
async def imprimer_facture(facture_id: int):
    """Page HTML imprimable du rapprochement (le navigateur fait « Enregistrer en PDF »).

    Choisi plutôt qu'un PDF serveur : WeasyPrint nécessite des libs natives absentes
    en dev Windows et fragiles sur le Pi ; l'impression navigateur donne un PDF parfait
    sans dépendance serveur.
    """
    import html as _html

    fac = await _charger_facture_complete(facture_id)
    esc = _html.escape

    def cell_ecart(v):
        v = v or 0
        if v > 0.0001:
            return f'<td class="num ecart-haut">{_html.escape(_fmt_signe(v))}</td>'
        if v < -0.0001:
            return f'<td class="num ecart-bas">{_html.escape(_fmt_signe(v))}</td>'
        return f'<td class="num ecart-nul">{_html.escape(_fmt_eur(0))}</td>'

    lignes_html = ""
    for l in fac["lignes"]:
        litige = l.get("statut_ligne") == "litige"
        ecart_poids = l.get("ecart_poids_kg") or 0
        lignes_html += f"""
        <tr class="{'litige' if litige else ''}">
          <td>{esc(l.get('designation') or '')}{f'<div class="sub">{esc(l.get("code_article"))}</div>' if l.get('code_article') else ''}</td>
          <td class="num">{esc(_fmt_kg(l.get('poids_recu_kg')))}</td>
          <td class="num">{esc(_fmt_kg(l.get('poids_facture_kg')))}</td>
          <td class="num">{esc(_fmt_kg(ecart_poids) if abs(ecart_poids) > 1e-9 else '0')}</td>
          <td class="num">{esc(_fmt_eur(l.get('prix_commande_ht')) if l.get('prix_commande_ht') is not None else '—')}</td>
          <td class="num">{esc(_fmt_eur(l.get('prix_facture_ht')) if l.get('prix_facture_ht') is not None else '—')}</td>
          <td class="num">{esc(_fmt_eur(l.get('montant_facture_ht')))}</td>
          {cell_ecart(l.get('ecart_montant_ht'))}
          <td>{'⚠ ' + esc(l.get('commentaire_litige') or 'Litige') if litige else ''}</td>
        </tr>"""

    et = fac.get("ecart_total_ht") or 0
    classe_tot = "ecart-haut" if et > 1e-9 else ("ecart-bas" if et < -1e-9 else "ecart-nul")

    html = f"""<!DOCTYPE html>
<html lang="fr"><head><meta charset="UTF-8">
<meta name="robots" content="noindex, nofollow">
<title>Rapprochement facture {esc(fac.get('numero_facture') or '')}</title>
<style>
  * {{ box-sizing: border-box; }}
  body {{ font-family: 'Segoe UI', Arial, sans-serif; color: #1f2937; margin: 24px; font-size: 13px; }}
  h1 {{ font-size: 20px; margin: 0 0 4px; color: #6b2d0f; }}
  .meta {{ display: grid; grid-template-columns: repeat(2, 1fr); gap: 4px 24px; margin: 12px 0 18px;
           padding: 12px 16px; background: #f9f5ef; border: 1px solid #e8d9c4; border-radius: 6px; max-width: 640px; }}
  .meta b {{ color: #6b7280; font-weight: 600; }}
  table {{ width: 100%; border-collapse: collapse; }}
  th, td {{ border: 1px solid #d4c5af; padding: 6px 8px; text-align: left; }}
  th {{ background: #6b2d0f; color: #fff; font-size: 12px; }}
  td.num, th.num {{ text-align: right; white-space: nowrap; }}
  tr.litige {{ background: #fef2f2; }}
  .sub {{ font-size: 11px; color: #9ca3af; }}
  .ecart-haut {{ color: #b91c1c; font-weight: 700; }}
  .ecart-bas  {{ color: #166534; font-weight: 700; }}
  .ecart-nul  {{ color: #6b7280; }}
  tfoot td {{ font-weight: 700; background: #f3ebdf; }}
  .imprimer {{ margin: 18px 0; }}
  .imprimer button {{ padding: 8px 18px; font-size: 14px; cursor: pointer; border: none;
                      background: #6b2d0f; color: #fff; border-radius: 6px; }}
  @media print {{ .imprimer {{ display: none; }} body {{ margin: 0; }} }}
</style></head><body>
  <h1>🧾 Rapprochement de facture</h1>
  <div class="meta">
    <div><b>Fournisseur :</b> {esc(fac.get('fournisseur_nom') or '')}</div>
    <div><b>N° facture :</b> {esc(fac.get('numero_facture') or '(non saisi)')}</div>
    <div><b>Date facture :</b> {esc(fac.get('date_facture') or '')}</div>
    <div><b>Commande :</b> {esc(fac.get('numero_commande') or '—')}</div>
    <div><b>Statut :</b> {esc(fac.get('statut') or '')}</div>
  </div>
  <div class="imprimer"><button onclick="window.print()">🖨 Imprimer / Enregistrer en PDF</button></div>
  <table>
    <thead><tr>
      <th>Article</th><th class="num">Reçu (kg)</th><th class="num">Facturé (kg)</th>
      <th class="num">Écart poids</th><th class="num">Prix cmd HT</th><th class="num">Prix fact. HT</th>
      <th class="num">Montant HT</th><th class="num">Écart HT</th><th>Litige</th>
    </tr></thead>
    <tbody>{lignes_html}</tbody>
    <tfoot>
      <tr>
        <td colspan="6">Attendu (cmd × reçu) : {esc(_fmt_eur(fac.get('montant_total_ht_attendu')))}</td>
        <td class="num">{esc(_fmt_eur(fac.get('montant_total_ht_facture')))}</td>
        <td class="num {classe_tot}">{esc(_fmt_signe(et))}</td>
        <td></td>
      </tr>
    </tfoot>
  </table>
</body></html>"""
    return HTMLResponse(content=html)


# ===========================================================================
# PILOTAGE — Chiffre d'affaires journalier
# ===========================================================================

def _maintenant_paris() -> datetime:
    """Heure de la boutique (Paris), même si le serveur est en UTC."""
    try:
        from zoneinfo import ZoneInfo
        return datetime.now(ZoneInfo("Europe/Paris")).replace(tzinfo=None)
    except Exception:
        return datetime.now()


def _aujourdhui_paris() -> date:
    """Date du jour à la boutique (heure de Paris), même si le serveur est en UTC."""
    return _maintenant_paris().date()


async def _derniere_journee_terminee(db) -> date:
    """Dernier jour dont le CA est COMPLET : aujourd'hui si sa saisie est finie
    (après-midi saisi, dimanche matin saisi — l'après-midi est fermé —, ou
    boutique fermée), sinon hier. Sert de borne aux moyennes et tendances :
    une journée à moitié saisie ne doit pas les faire baisser."""
    today = _aujourdhui_paris()
    cur = await db.execute(
        "SELECT ferme, montant_ttc_matin, montant_ttc_soir FROM ca_journalier "
        "WHERE boutique_id = 1 AND date_ca = ?", (today.isoformat(),))
    r = await cur.fetchone()
    if r and (r["ferme"] or (r["montant_ttc_soir"] or 0) > 0
              or (today.weekday() == 6 and (r["montant_ttc_matin"] or 0) > 0)):
        return today
    return today - timedelta(days=1)


def _panier(ttc, nb):
    """Panier moyen = CA / tickets, ou None si tickets manquant/nul."""
    if nb and ttc is not None:
        return round(float(ttc) / int(nb), 2)
    return None


# Panier moyen honnête : les tickets sont facultatifs, donc on ne divise que le
# CA des sections DONT on connaît les tickets (sinon le CA d'un jour sans
# tickets gonfle le panier). Anciennes saisies sans ventilation (seulement un
# total + nb_tickets) : on prend le total.
_SQL_TTC_TICKETE = """(CASE
    WHEN nb_tickets_matin IS NULL AND nb_tickets_soir IS NULL
        THEN CASE WHEN nb_tickets > 0 THEN montant_ttc END
    ELSE COALESCE(CASE WHEN nb_tickets_matin > 0 THEN montant_ttc_matin END, 0)
       + COALESCE(CASE WHEN nb_tickets_soir  > 0 THEN montant_ttc_soir  END, 0)
END)"""
_SQL_TICKETS        = "(CASE WHEN nb_tickets > 0 THEN nb_tickets END)"
_SQL_TTC_MATIN_TK   = "(CASE WHEN nb_tickets_matin > 0 THEN montant_ttc_matin END)"
_SQL_TICKETS_MATIN  = "(CASE WHEN nb_tickets_matin > 0 THEN nb_tickets_matin END)"
_SQL_TTC_SOIR_TK    = "(CASE WHEN nb_tickets_soir > 0 THEN montant_ttc_soir END)"
_SQL_TICKETS_SOIR   = "(CASE WHEN nb_tickets_soir > 0 THEN nb_tickets_soir END)"


def _ttc_tickete(d: dict):
    """Version Python de _SQL_TTC_TICKETE pour une journée."""
    tm, ts = d.get("nb_tickets_matin"), d.get("nb_tickets_soir")
    if tm is None and ts is None:
        return d.get("montant_ttc") if (d.get("nb_tickets") or 0) > 0 else None
    return ((d.get("montant_ttc_matin") or 0) if (tm or 0) > 0 else 0) \
         + ((d.get("montant_ttc_soir") or 0) if (ts or 0) > 0 else 0)


def _enrichir_ca(row) -> dict:
    """Ajoute les paniers moyens calculés (global + par section)."""
    d = dict(row)
    d["panier_moyen"]       = _panier(_ttc_tickete(d),            d.get("nb_tickets"))
    d["panier_moyen_matin"] = _panier(d.get("montant_ttc_matin"), d.get("nb_tickets_matin"))
    d["panier_moyen_soir"]  = _panier(d.get("montant_ttc_soir"),  d.get("nb_tickets_soir"))
    return d


async def _agg_periode(db, debut: str, fin: str) -> dict:
    """Agrège le CA d'une période [debut, fin] (dates ISO incluses).

    Renvoie totaux, moyennes, paniers (global/matin/soir) et répartition %.
    Le CA moyen / jour ne compte que les journées TERMINÉES et ouvertes : la
    journée en cours (matin seul) ferait baisser la moyenne.
    """
    fin_complete = (await _derniere_journee_terminee(db)).isoformat()
    cur = await db.execute(
        f"""SELECT
               -- jours fermés : CA 0, ne comptent pas comme jours de vente
               COALESCE(SUM(ferme = 0), 0)                          AS nb_jours,
               COALESCE(SUM(ferme = 0 AND date_ca <= :fc), 0)       AS nb_jours_complets,
               COALESCE(SUM(CASE WHEN date_ca <= :fc THEN montant_ttc END), 0) AS total_ttc_complets,
               COALESCE(SUM(montant_ttc), 0)        AS total_ttc,
               COALESCE(SUM(nb_tickets), 0)         AS total_tickets,
               COALESCE(SUM(montant_ttc_matin), 0)  AS total_ttc_matin,
               COALESCE(SUM(nb_tickets_matin), 0)   AS total_tickets_matin,
               COALESCE(SUM(montant_ttc_soir), 0)   AS total_ttc_soir,
               COALESCE(SUM(nb_tickets_soir), 0)    AS total_tickets_soir,
               SUM({_SQL_TTC_TICKETE})              AS ttc_tickete,
               SUM({_SQL_TICKETS})                  AS tickets_tk,
               SUM({_SQL_TTC_MATIN_TK})             AS ttc_matin_tk,
               SUM({_SQL_TICKETS_MATIN})            AS tickets_matin_tk,
               SUM({_SQL_TTC_SOIR_TK})              AS ttc_soir_tk,
               SUM({_SQL_TICKETS_SOIR})             AS tickets_soir_tk
           FROM ca_journalier
           WHERE boutique_id = 1 AND date_ca >= :debut AND date_ca <= :fin""",
        {"debut": debut, "fin": fin, "fc": fin_complete},
    )
    r = dict(await cur.fetchone())
    nbc = r.pop("nb_jours_complets") or 0
    total_complets = r.pop("total_ttc_complets") or 0
    r["date_debut"]          = debut
    r["date_fin"]            = fin
    r["nb_jours_complets"]   = nbc
    r["ca_moyen_jour"]       = round(total_complets / nbc, 2) if nbc else None
    r["panier_moyen"]        = _panier(r.pop("ttc_tickete"),  r.pop("tickets_tk"))
    r["panier_moyen_matin"]  = _panier(r.pop("ttc_matin_tk"), r.pop("tickets_matin_tk"))
    r["panier_moyen_soir"]   = _panier(r.pop("ttc_soir_tk"),  r.pop("tickets_soir_tk"))
    # Répartition sur le CA ventilé (les anciennes saisies « total seul » n'ont
    # ni matin ni après-midi : elles fausseraient les deux parts).
    ventile = (r["total_ttc_matin"] or 0) + (r["total_ttc_soir"] or 0)
    if ventile > 0:
        r["part_matin"] = round(100 * r["total_ttc_matin"] / ventile, 1)
        r["part_soir"]  = round(100 - r["part_matin"], 1)
    else:
        r["part_matin"] = None
        r["part_soir"]  = None
    return r


def _evolution(courant: float, reference: float) -> dict:
    """Écart absolu et relatif (%) entre période courante et référence.

    pct = None si la référence est nulle (évolution non calculable).
    """
    delta = round((courant or 0) - (reference or 0), 2)
    pct = round(100 * delta / reference, 1) if reference else None
    return {"delta": delta, "pct": pct}


@router.get("/pilotage/ca")
async def get_ca_historique(
    date_debut: Optional[str] = Query(None, description="YYYY-MM-DD (inclus)"),
    date_fin:   Optional[str] = Query(None, description="YYYY-MM-DD (inclus)"),
    limit:      int           = Query(90, ge=1, le=1000),
):
    """Historique du CA, du plus récent au plus ancien (filtre période optionnel)."""
    clauses = ["c.boutique_id = 1"]
    params: list = []
    if date_debut:
        clauses.append("c.date_ca >= ?")
        params.append(date_debut)
    if date_fin:
        clauses.append("c.date_ca <= ?")
        params.append(date_fin)
    where = " AND ".join(clauses)
    async with get_db() as db:
        cur = await db.execute(
            f"""SELECT c.*, p.prenom AS personnel_prenom
                FROM ca_journalier c
                LEFT JOIN personnel p ON p.id = c.personnel_id
                WHERE {where}
                ORDER BY c.date_ca DESC
                LIMIT ?""",
            (*params, limit),
        )
        rows = await cur.fetchall()
        return [_enrichir_ca(r) for r in rows]


@router.get("/pilotage/ca/stats/resume")
async def get_ca_stats():
    """Totaux & moyennes : mois en cours et 30 derniers jours glissants."""
    today = _aujourdhui_paris()
    fin = today.isoformat()
    async with get_db() as db:
        return {
            "mois_courant": await _agg_periode(db, today.replace(day=1).isoformat(), fin),
            "trente_jours": await _agg_periode(db, (today - timedelta(days=29)).isoformat(), fin),
        }


# Préréglages de décalage pour le comparatif "période vs période décalée".
# Chaque entrée décale la période courante d'un nombre de jours fixe (j/s)
# ou via un recul calendaire (mois/année).
_COMPARATIF_PRESETS = {"j-1", "s-1", "m-1", "a-1"}


def _decaler(d: date, preset: str, n: int) -> date:
    """Recule une date selon le préréglage (j=jour, s=semaine, m=mois, a=an)."""
    unite = preset[0]
    if unite == "j":
        return d - timedelta(days=n)
    if unite == "s":
        return d - timedelta(weeks=n)
    if unite == "m":
        mois = d.month - 1 - n
        annee = d.year + mois // 12
        mois = mois % 12 + 1
        # clamp du jour pour les mois plus courts (28/30/31)
        import calendar
        jour = min(d.day, calendar.monthrange(annee, mois)[1])
        return date(annee, mois, jour)
    if unite == "a":
        try:
            return d.replace(year=d.year - n)
        except ValueError:           # 29 février → 28
            return d.replace(year=d.year - n, day=28)
    raise ValueError(f"préréglage inconnu : {preset}")


@router.get("/pilotage/ca/stats/comparatif")
async def get_ca_comparatif(
    date_debut: str = Query(..., description="Début période courante (YYYY-MM-DD)"),
    date_fin:   str = Query(..., description="Fin période courante (YYYY-MM-DD)"),
    preset:     str = Query("j-1", description="Décalage : j-1 | s-1 | m-1 | a-1"),
    n:          int = Query(1, ge=1, le=520, description="Nombre d'unités de recul (X)"),
):
    """Compare une période courante à la même période décalée (J/S/M/A × n).

    Renvoie l'agrégat courant, l'agrégat de référence, et l'évolution (€ et %)
    sur le CA total et chaque section matin/soir.
    """
    preset = preset.lower().strip()
    if preset not in _COMPARATIF_PRESETS:
        raise HTTPException(400, f"preset invalide (attendu : {', '.join(sorted(_COMPARATIF_PRESETS))})")
    try:
        d1 = date.fromisoformat(date_debut)
        d2 = date.fromisoformat(date_fin)
    except ValueError:
        raise HTTPException(400, "dates invalides (format YYYY-MM-DD)")
    if d2 < d1:
        raise HTTPException(400, "date_fin doit être ≥ date_debut")

    ref_debut = _decaler(d1, preset, n)
    ref_fin   = _decaler(d2, preset, n)

    async with get_db() as db:
        courant   = await _agg_periode(db, d1.isoformat(), d2.isoformat())
        reference = await _agg_periode(db, ref_debut.isoformat(), ref_fin.isoformat())

    return {
        "preset":    preset,
        "n":         n,
        "courant":   courant,
        "reference": reference,
        "evolution": {
            "total_ttc":       _evolution(courant["total_ttc"],       reference["total_ttc"]),
            "total_ttc_matin": _evolution(courant["total_ttc_matin"], reference["total_ttc_matin"]),
            "total_ttc_soir":  _evolution(courant["total_ttc_soir"],  reference["total_ttc_soir"]),
        },
    }


@router.get("/pilotage/ca/stats/comparer-dates")
async def get_ca_comparer_dates(
    date_a: str = Query(..., description="Première date (YYYY-MM-DD)"),
    date_b: str = Query(..., description="Seconde date (YYYY-MM-DD)"),
):
    """Compare deux jours précis (A vs B), détail matin/soir + évolution."""
    async with get_db() as db:
        async def _jour(d: str) -> dict:
            cur = await db.execute(
                "SELECT * FROM ca_journalier WHERE boutique_id = 1 AND date_ca = ?", (d,)
            )
            row = await cur.fetchone()
            if row:
                return _enrichir_ca(row)
            # Jour non saisi → zéros (pour comparer quand même)
            return {
                "date_ca": d, "montant_ttc": 0, "nb_tickets": None,
                "montant_ttc_matin": 0, "montant_ttc_soir": 0,
                "panier_moyen": None, "panier_moyen_matin": None, "panier_moyen_soir": None,
                "saisi": False,
            }
        a = await _jour(date_a)
        b = await _jour(date_b)
    a.setdefault("saisi", True)
    b.setdefault("saisi", True)
    return {
        "a": a, "b": b,
        "evolution": {
            "total_ttc":       _evolution(a["montant_ttc"],       b["montant_ttc"]),
            "total_ttc_matin": _evolution(a["montant_ttc_matin"], b["montant_ttc_matin"]),
            "total_ttc_soir":  _evolution(a["montant_ttc_soir"],  b["montant_ttc_soir"]),
        },
    }


# ── CA par période (jour / semaine / mois) ─────────────────────────────────
# Regroupement fait en Python : strftime('%G'/'%V') (semaine ISO) n'existe
# qu'à partir de SQLite 3.46 et la prod (Debian 12) est en 3.40. Le volume
# (une ligne par jour) reste petit.
_GRANULARITES = ("jour", "semaine", "mois")


def _bornes_periode(d: date, gran: str) -> tuple[str, date, date]:
    """Clé et bornes CALENDAIRES de la période qui contient `d`
    (jour : d ; semaine ISO : lundi→dimanche ; mois : 1er→dernier jour ;
    année : 1er janvier→31 décembre)."""
    if gran == "jour":
        return d.isoformat(), d, d
    if gran == "semaine":
        annee, num, _ = d.isocalendar()
        lundi = d - timedelta(days=d.weekday())
        return f"{annee}-S{num:02d}", lundi, lundi + timedelta(days=6)
    if gran == "annee":
        return str(d.year), date(d.year, 1, 1), date(d.year, 12, 31)
    import calendar
    debut = d.replace(day=1)
    fin = d.replace(day=calendar.monthrange(d.year, d.month)[1])
    return d.strftime("%Y-%m"), debut, fin


def _agreger_jours(jours: list[dict]) -> dict:
    """Totaux d'une liste de journées ca_journalier (mêmes règles que _agg_periode)."""
    ttc_tk = [t for t in (_ttc_tickete(j) for j in jours) if t is not None]
    tickets = sum(j["nb_tickets"] for j in jours if (j["nb_tickets"] or 0) > 0)
    return {
        "nb_jours":        sum(1 for j in jours if not j["ferme"]),
        "ferme":           int(bool(jours) and all(j["ferme"] for j in jours)),
        "total_ttc":       round(sum(j["montant_ttc"] or 0 for j in jours), 2),
        "total_tickets":   sum(j["nb_tickets"] or 0 for j in jours),
        "total_ttc_matin": round(sum(j["montant_ttc_matin"] or 0 for j in jours), 2),
        "total_ttc_soir":  round(sum(j["montant_ttc_soir"] or 0 for j in jours), 2),
        "panier_moyen":    _panier(sum(ttc_tk), tickets) if ttc_tk else None,
    }


_SANS_EVOLUTION = {"delta": None, "pct": None}


def _evolutions(courant: dict, ref: Optional[dict]) -> tuple[dict, dict]:
    """(évolution CA, évolution panier) d'un agrégat vs sa référence."""
    if ref is None or courant["ferme"] or ref["ferme"] or not ref["nb_jours"]:
        return _SANS_EVOLUTION, _SANS_EVOLUTION
    evo_ca = _evolution(courant["total_ttc"], ref["total_ttc"])
    evo_panier = (_evolution(courant["panier_moyen"], ref["panier_moyen"])
                  if courant["panier_moyen"] is not None and ref["panier_moyen"] is not None
                  else _SANS_EVOLUTION)
    return evo_ca, evo_panier


@router.get("/pilotage/ca/stats/par-periode")
async def get_ca_par_periode(
    granularite: str = Query("jour", description="jour | semaine | mois"),
    limit:       int = Query(60, ge=1, le=1000),
    date_debut:  Optional[str] = Query(None, description="Ne garder que les périodes qui touchent [date_debut, date_fin]"),
    date_fin:    Optional[str] = Query(None, description="(dépliage : semaines d'un mois, jours d'une semaine)"),
):
    """CA agrégé par période, du plus récent au plus ancien, avec évolution :
    - jour : vs le même jour la semaine précédente (S-1) ;
    - semaine / mois : vs la période calendaire précédente. Si la période est
      EN COURS, on compare à durée égale (mêmes N premiers jours, journées
      terminées seulement) : sinon 25 jours d'octobre seraient comparés aux
      30 jours de septembre (fausse baisse).
    Les jours fermés ne sont jamais une base de comparaison.
    `date_debut` / `date_fin` filtrent les périodes affichées (une semaine à
    cheval sur deux mois apparaît sous les deux), les évolutions restent
    calculées sur tout l'historique."""
    gran = granularite.lower().strip()
    if gran not in _GRANULARITES:
        raise HTTPException(400, "granularite doit valoir jour, semaine ou mois")

    async with get_db() as db:
        fin_complete = await _derniere_journee_terminee(db)
        cur = await db.execute(
            """SELECT date_ca, montant_ttc, nb_tickets, montant_ttc_matin, nb_tickets_matin,
                      montant_ttc_soir, nb_tickets_soir, ferme
               FROM ca_journalier
               WHERE boutique_id = 1
               ORDER BY date_ca"""
        )
        jours = [dict(r) for r in await cur.fetchall()]

    # Regroupement par période calendaire
    groupes: dict[str, dict] = {}
    for j in jours:
        cle, debut_cal, fin_cal = _bornes_periode(date.fromisoformat(j["date_ca"]), gran)
        g = groupes.setdefault(cle, {"debut_cal": debut_cal, "fin_cal": fin_cal, "jours": []})
        g["jours"].append(j)

    cles = sorted(groupes, reverse=True)
    if date_debut or date_fin:
        lo, hi = date_debut or "0000-01-01", date_fin or "9999-12-31"
        cles = [c for c in cles
                if groupes[c]["debut_cal"].isoformat() <= hi and groupes[c]["fin_cal"].isoformat() >= lo]

    lignes = []
    for cle in cles[:limit]:
        g = groupes[cle]
        ligne = {"periode": cle,
                 "date_debut": g["jours"][0]["date_ca"], "date_fin": g["jours"][-1]["date_ca"],
                 **_agreger_jours(g["jours"])}

        if gran == "jour":
            ref_g = groupes.get((g["debut_cal"] - timedelta(days=7)).isoformat())
            ref = _agreger_jours(ref_g["jours"]) if ref_g else None
            evo, evo_panier = _evolutions(ligne, ref)
            label = "vs S-1"
        else:
            # Période précédente : la veille du 1er jour de celle-ci
            cle_prec, debut_prec, fin_prec = _bornes_periode(g["debut_cal"] - timedelta(days=1), gran)
            prec_g = groupes.get(cle_prec)
            if g["fin_cal"] > fin_complete:
                # En cours : journées terminées de la période vs le même
                # nombre de premiers jours de la période précédente.
                n = (fin_complete - g["debut_cal"]).days
                courant = _agreger_jours([j for j in g["jours"] if j["date_ca"] <= fin_complete.isoformat()])
                borne = min(debut_prec + timedelta(days=n), fin_prec).isoformat() if n >= 0 else ""
                ref = (_agreger_jours([j for j in prec_g["jours"] if j["date_ca"] <= borne])
                       if prec_g and n >= 0 else None)
                label = "vs même nb de jours"
            else:
                courant = ligne
                ref = _agreger_jours(prec_g["jours"]) if prec_g else None
                label = "vs préc."
            evo, evo_panier = _evolutions(courant, ref)
        ligne.update(evolution=evo, evolution_panier=evo_panier, evolution_label=label)
        lignes.append(ligne)

    return {"granularite": gran, "lignes": lignes}


@router.get("/pilotage/ca/stats/profil-semaine")
async def get_ca_profil_semaine(
    jour: Optional[str] = Query(None, description="Jour à analyser (YYYY-MM-DD). Défaut : dernier saisi."),
):
    """Profil par jour de semaine (moyenne CA lundi→dimanche) + moyennes
    glissantes 7 / 30 derniers jours, et analyse d'un jour (le dernier saisi
    par défaut, ou `jour` si fourni)."""
    async with get_db() as db:
        fin_complete = await _derniere_journee_terminee(db)
        # Moyenne par jour de semaine. strftime('%w') : 0=dimanche … 6=samedi
        # Journées terminées seulement : la journée en cours (matin seul)
        # ferait baisser la moyenne de son jour de semaine.
        cur = await db.execute(
            f"""SELECT
                   CAST(strftime('%w', date_ca) AS INTEGER) AS dow,
                   COUNT(*)               AS nb,
                   AVG(montant_ttc)       AS ca_moyen,
                   -- Moyennes par section : on ignore les jours où la section
                   -- vaut 0 (= non travaillée / non ventilée). CASE→NULL, et
                   -- AVG ignore les NULL. Ainsi le dimanche (après-midi = 0)
                   -- ne dilue pas la moyenne après-midi des autres jours, et
                   -- les anciens jours « tout en après-midi » ne plombent pas
                   -- la moyenne matin.
                   AVG(CASE WHEN montant_ttc_matin > 0 THEN montant_ttc_matin END) AS ca_moyen_matin,
                   AVG(CASE WHEN montant_ttc_soir  > 0 THEN montant_ttc_soir  END) AS ca_moyen_soir,
                   AVG({_SQL_TICKETS})    AS tickets_moyen,
                   -- Panier du jour-type = CA des sections avec tickets / leurs tickets
                   SUM({_SQL_TTC_TICKETE})  AS somme_ttc_tk,
                   SUM({_SQL_TICKETS})      AS somme_tickets,
                   SUM({_SQL_TTC_MATIN_TK}) AS somme_ttc_matin,
                   SUM({_SQL_TICKETS_MATIN}) AS somme_tickets_matin
               FROM ca_journalier
               WHERE boutique_id = 1 AND ferme = 0 AND date_ca <= ?
               GROUP BY dow""",
            (fin_complete.isoformat(),),
        )
        par_dow = {r["dow"]: dict(r) for r in await cur.fetchall()}

        # Jour analysé : celui demandé (`jour`) ou le dernier saisi par défaut.
        cols_jour = ("date_ca, montant_ttc, nb_tickets, "
                     "montant_ttc_matin, nb_tickets_matin, montant_ttc_soir, nb_tickets_soir, "
                     "ferme, CAST(strftime('%w', date_ca) AS INTEGER) AS dow")
        if jour:
            cur = await db.execute(
                f"SELECT {cols_jour} FROM ca_journalier "
                "WHERE boutique_id = 1 AND date_ca = ?",
                (jour,),
            )
            dernier = await cur.fetchone()
            dernier = dict(dernier) if dernier else None
            # Jour demandé mais non saisi → on renvoie un squelette à zéro pour
            # que l'encart s'affiche quand même (valeurs nulles, evo « — »).
            if dernier is None:
                d = date.fromisoformat(jour)
                dernier = {
                    "date_ca": jour, "montant_ttc": 0, "nb_tickets": None,
                    "montant_ttc_matin": 0, "nb_tickets_matin": None,
                    "montant_ttc_soir": 0, "nb_tickets_soir": None,
                    "dow": int(d.strftime("%w")), "ferme": 0, "_non_saisi": True,
                }
        else:
            cur = await db.execute(
                f"SELECT {cols_jour} FROM ca_journalier "
                "WHERE boutique_id = 1 AND ferme = 0 ORDER BY date_ca DESC LIMIT 1"
            )
            dernier = await cur.fetchone()
            dernier = dict(dernier) if dernier else None

        # Même jour la semaine précédente (date du dernier jour - 7)
        semaine_prec = None
        if dernier:
            ref_date = (date.fromisoformat(dernier["date_ca"]) - timedelta(days=7)).isoformat()
            cur = await db.execute(
                "SELECT montant_ttc, nb_tickets, "
                "montant_ttc_matin, nb_tickets_matin, montant_ttc_soir, nb_tickets_soir "
                "FROM ca_journalier WHERE boutique_id = 1 AND date_ca = ? AND ferme = 0",
                (ref_date,),
            )
            row = await cur.fetchone()
            semaine_prec = dict(row) if row else None

        # Moyennes glissantes : 7 et 30 derniers jours TERMINÉS (jusqu'à la
        # dernière journée complète), jours ouverts seulement
        async def _moy(jours: int):
            cur = await db.execute(
                "SELECT AVG(montant_ttc) AS m FROM ca_journalier "
                "WHERE boutique_id = 1 AND ferme = 0 AND date_ca > ? AND date_ca <= ?",
                ((fin_complete - timedelta(days=jours)).isoformat(), fin_complete.isoformat()),
            )
            row = await cur.fetchone()
            return round(row["m"], 2) if row and row["m"] is not None else None

        moy_7j  = await _moy(7)
        moy_30j = await _moy(30)

    # Ordonne lundi(1)→dimanche(0→7) pour l'affichage FR
    ordre = [1, 2, 3, 4, 5, 6, 0]
    noms = {1: "Lundi", 2: "Mardi", 3: "Mercredi", 4: "Jeudi", 5: "Vendredi", 6: "Samedi", 0: "Dimanche"}
    jours = []
    for dow in ordre:
        d = par_dow.get(dow)
        jours.append({
            "dow": dow,
            "nom": noms[dow],
            "nb": d["nb"] if d else 0,
            "ca_moyen": round(d["ca_moyen"], 2) if d and d["ca_moyen"] is not None else None,
            "ca_moyen_matin": round(d["ca_moyen_matin"], 2) if d and d["ca_moyen_matin"] is not None else None,
            "ca_moyen_soir": round(d["ca_moyen_soir"], 2) if d and d["ca_moyen_soir"] is not None else None,
            "tickets_moyen": round(d["tickets_moyen"]) if d and d["tickets_moyen"] is not None else None,
            # Panier moyen du jour-type = somme CA / somme tickets (pondéré, pas moyenne de paniers)
            "panier_moyen": _panier(d["somme_ttc_tk"], d["somme_tickets"]) if d else None,
        })

    # Analyse du dernier jour saisi : CA et panier, vs S-1 et vs moyenne jour-type.
    #
    # Comparaison à périmètre égal : si le dernier jour saisi est AUJOURD'HUI et
    # que la journée est encore « en cours » (avant l'ouverture de l'après-midi,
    # ou après-midi pas encore saisi), on ne compare pas un total partiel à une
    # journée complète → on bascule en mode MATIN : matin vs moyenne des matins
    # du jour-type, et matin vs matin S-1.
    HEURE_OUVERTURE_APREM = 16   # la boutique rouvre à 16h
    dernier_vs_dow = None
    if dernier:
        now = _maintenant_paris()
        d_info = par_dow.get(dernier["dow"], {})

        est_aujourdhui = dernier["date_ca"] == now.date().isoformat()
        aprem_saisi    = (dernier["montant_ttc_soir"] or 0) > 0
        matin_saisi    = (dernier["montant_ttc_matin"] or 0) > 0
        # Journée en cours : aujourd'hui avant 16h ou après-midi pas encore saisi.
        en_cours = est_aujourdhui and (now.hour < HEURE_OUVERTURE_APREM or not aprem_saisi)
        # Périmètre matin : journée en cours, OU jour (passé) sans après-midi mais
        # avec un matin (dimanche, jour de fermeture après-midi). Sinon journée complète.
        mode_matin = en_cours or (not aprem_saisi and matin_saisi)

        if mode_matin:
            # ── Mode MATIN (journée en cours) ───────────────────────
            valeur_ca     = dernier["montant_ttc_matin"] or 0
            moy_dow_ca    = d_info.get("ca_moyen_matin")
            ca_s1         = semaine_prec["montant_ttc_matin"] if semaine_prec else None
            panier_jour   = _panier(dernier["montant_ttc_matin"], dernier["nb_tickets_matin"])
            moy_dow_panier = _panier(d_info.get("somme_ttc_matin"), d_info.get("somme_tickets_matin"))
            panier_s1     = _panier(semaine_prec["montant_ttc_matin"], semaine_prec["nb_tickets_matin"]) if semaine_prec else None
            tickets_jour  = dernier["nb_tickets_matin"]
            tickets_s1    = semaine_prec["nb_tickets_matin"] if semaine_prec else None
            perimetre     = "matin"
        else:
            # ── Mode JOURNÉE complète ───────────────────────────────
            valeur_ca     = dernier["montant_ttc"]
            moy_dow_ca    = d_info.get("ca_moyen")
            ca_s1         = semaine_prec["montant_ttc"] if semaine_prec else None
            panier_jour   = _panier(_ttc_tickete(dernier), dernier["nb_tickets"])
            moy_dow_panier = _panier(d_info.get("somme_ttc_tk"), d_info.get("somme_tickets"))
            panier_s1     = _panier(_ttc_tickete(semaine_prec), semaine_prec["nb_tickets"]) if semaine_prec else None
            tickets_jour  = dernier["nb_tickets"]
            tickets_s1    = semaine_prec["nb_tickets"] if semaine_prec else None
            perimetre     = "journee"

        dernier_vs_dow = {
            "date_ca":   dernier["date_ca"],
            "dow":       dernier["dow"],
            "jour_nom":  noms[dernier["dow"]],
            "perimetre": perimetre,   # 'matin' | 'journee'
            "en_cours":  en_cours,    # True seulement si journée d'aujourd'hui non finie
            "non_saisi": dernier.get("_non_saisi", False),
            "ferme":     bool(dernier["ferme"]),
            "ca": {
                "valeur":            valeur_ca,
                "s1":                ca_s1,
                "moyenne_jour_type": round(moy_dow_ca, 2) if moy_dow_ca is not None else None,
                "evo_s1":            _evolution(valeur_ca, ca_s1) if ca_s1 is not None else {"delta": None, "pct": None},
                "evo_moyenne":       _evolution(valeur_ca, moy_dow_ca) if moy_dow_ca else {"delta": None, "pct": None},
            },
            "panier": {
                "valeur":            panier_jour,
                "s1":                panier_s1,
                "moyenne_jour_type": moy_dow_panier,
                "evo_s1":            _evolution(panier_jour, panier_s1) if (panier_jour is not None and panier_s1 is not None) else {"delta": None, "pct": None},
                "evo_moyenne":       _evolution(panier_jour, moy_dow_panier) if (panier_jour is not None and moy_dow_panier) else {"delta": None, "pct": None},
            },
            "tickets": {
                "valeur": tickets_jour,
                "s1":     tickets_s1,
                "evo_s1": _evolution(tickets_jour, tickets_s1) if (tickets_jour is not None and tickets_s1) else {"delta": None, "pct": None},
            },
        }

    return {
        "jours": jours,
        "moyenne_glissante_7j": moy_7j,
        "moyenne_glissante_30j": moy_30j,
        "dernier_vs_jour_type": dernier_vs_dow,
    }


_CA_FENETRE_OUBLIS = 14   # jours remontés pour retrouver une saisie oubliée


@router.get("/pilotage/ca/stats/prochain-a-saisir")
async def get_ca_prochain_a_saisir():
    """Jour sur lequel ouvrir la saisie par défaut : le plus ancien jour NON
    saisi des 14 derniers jours (jusqu'à hier, et pas avant la toute première
    saisie), sinon aujourd'hui. Jamais un jour futur.

    `oublis` = nombre de jours non saisis dans cette fenêtre (bandeau d'alerte).
    Un jour fermé enregistré compte comme saisi.
    """
    today = _aujourdhui_paris()
    async with get_db() as db:
        cur = await db.execute(
            "SELECT MIN(date_ca) AS d FROM ca_journalier WHERE boutique_id = 1"
        )
        row = await cur.fetchone()
        premiere = row["d"] if row else None
        if not premiere:
            return {"date": (today - timedelta(days=1)).isoformat(), "oublis": 0}

        debut = max(today - timedelta(days=_CA_FENETRE_OUBLIS), date.fromisoformat(premiere))
        cur = await db.execute(
            "SELECT date_ca FROM ca_journalier "
            "WHERE boutique_id = 1 AND date_ca >= ? AND date_ca < ?",
            (debut.isoformat(), today.isoformat()),
        )
        saisis = {r["date_ca"] for r in await cur.fetchall()}

    manquants = []
    d = debut
    while d < today:
        if d.isoformat() not in saisis:
            manquants.append(d.isoformat())
        d += timedelta(days=1)
    return {"date": manquants[0] if manquants else today.isoformat(),
            "oublis": len(manquants)}


@router.get("/pilotage/ca/stats/derniere-journee")
async def get_ca_derniere_journee():
    """Borne de fin des tendances : aujourd'hui si sa saisie est complète,
    sinon hier (cf. _derniere_journee_terminee)."""
    async with get_db() as db:
        return {"date": (await _derniere_journee_terminee(db)).isoformat()}


_PROJECTION_FENETRE_JOURS = 56   # 8 semaines : le niveau ACTUEL de chaque jour de semaine


def _bornes_mois(mois: str) -> tuple[date, date]:
    """'AAAA-MM' → (1er jour, dernier jour). HTTPException 400 si invalide."""
    import calendar
    try:
        annee, num = (int(x) for x in mois.split("-"))
        debut = date(annee, num, 1)
    except (ValueError, TypeError):
        raise HTTPException(400, "mois invalide (format attendu AAAA-MM)")
    return debut, debut.replace(day=calendar.monthrange(annee, num)[1])


async def _ca_attendu_par_jour_semaine(db, fin_complete: date) -> dict[int, float]:
    """CA attendu par jour de semaine (0 = lundi … 6 = dimanche) : moyenne des
    journées terminées et ouvertes des 8 dernières semaines (repli : tout
    l'historique). Un jour de semaine le plus souvent FERMÉ vaut 0 €."""
    async def _profil(depuis: Optional[str]):
        cur = await db.execute(
            "SELECT date_ca, montant_ttc, ferme FROM ca_journalier "
            "WHERE boutique_id = 1 AND date_ca <= ?" + (" AND date_ca > ?" if depuis else ""),
            (fin_complete.isoformat(), depuis) if depuis else (fin_complete.isoformat(),),
        )
        ouverts: dict[int, list] = {}
        fermes: dict[int, int] = {}
        for r in await cur.fetchall():
            dow = date.fromisoformat(r["date_ca"]).weekday()
            if r["ferme"]:
                fermes[dow] = fermes.get(dow, 0) + 1
            else:
                ouverts.setdefault(dow, []).append(r["montant_ttc"] or 0)
        return {dow: (0.0 if fermes.get(dow, 0) > len(ouverts.get(dow, []))
                      else (sum(ouverts[dow]) / len(ouverts[dow]) if ouverts.get(dow) else None))
                for dow in range(7)}

    recent = await _profil((fin_complete - timedelta(days=_PROJECTION_FENETRE_JOURS)).isoformat())
    tout = await _profil(None)
    # Jour de semaine sans donnée récente : on prend tout l'historique, sinon 0
    return {dow: (recent[dow] if recent[dow] is not None else (tout[dow] or 0.0)) for dow in range(7)}


@router.get("/pilotage/ca/objectif")
async def get_ca_objectif(mois: Optional[str] = Query(None, description="AAAA-MM (défaut : mois en cours)")):
    """Objectif du mois, réalisé, et PROJECTION de fin de mois.

    Projection = CA des journées terminées du mois + pour chaque jour restant,
    le CA moyen de son jour de semaine sur les 8 dernières semaines (0 € pour
    un jour habituellement fermé). La journée en cours, pas finie, est comptée
    à sa moyenne (pas à son matin seul).
    """
    async with get_db() as db:
        fin_complete = await _derniere_journee_terminee(db)
        mois = mois or _aujourdhui_paris().strftime("%Y-%m")
        debut, fin = _bornes_mois(mois)

        cur = await db.execute(
            "SELECT objectif_ttc FROM ca_objectifs WHERE boutique_id = 1 AND mois = ?", (mois,))
        row = await cur.fetchone()
        objectif = float(row["objectif_ttc"]) if row else None

        borne_realise = min(fin, fin_complete)
        cur = await db.execute(
            "SELECT COALESCE(SUM(montant_ttc), 0) AS ttc, COALESCE(SUM(ferme = 0), 0) AS nb "
            "FROM ca_journalier WHERE boutique_id = 1 AND date_ca >= ? AND date_ca <= ?",
            (debut.isoformat(), borne_realise.isoformat()),
        )
        r = await cur.fetchone()
        realise, nb_jours_realises = round(float(r["ttc"]), 2), r["nb"]

        attendu = await _ca_attendu_par_jour_semaine(db, fin_complete)

    # Jours restants du mois après la dernière journée terminée
    reste_attendu, jours_ouverts_restants = 0.0, 0
    d = max(debut, fin_complete + timedelta(days=1))
    while d <= fin:
        a = attendu[d.weekday()]
        reste_attendu += a
        jours_ouverts_restants += a > 0
        d += timedelta(days=1)

    projection = round(realise + reste_attendu, 2)
    res = {
        "mois": mois,
        "objectif_ttc": objectif,
        "realise_ttc": realise,
        "realise_jusqu_au": borne_realise.isoformat() if borne_realise >= debut else None,
        "nb_jours_realises": nb_jours_realises,
        "projection_ttc": projection,
        "jours_ouverts_restants": jours_ouverts_restants,
        "moyenne_jour_attendue": round(reste_attendu / jours_ouverts_restants, 2) if jours_ouverts_restants else None,
        "ecart_projection": None, "ecart_projection_pct": None,
        "reste_a_faire": None, "besoin_par_jour": None, "taux_atteinte_pct": None,
    }
    if objectif:
        reste = round(objectif - realise, 2)
        res.update(
            ecart_projection=round(projection - objectif, 2),
            ecart_projection_pct=round(100 * (projection - objectif) / objectif, 1),
            reste_a_faire=max(reste, 0.0),
            besoin_par_jour=round(reste / jours_ouverts_restants, 2) if (reste > 0 and jours_ouverts_restants) else None,
            taux_atteinte_pct=round(100 * realise / objectif, 1),
        )
    return res


_MARGE_FENETRE_JOURS = 28   # 4 semaines : lisse les gros achats ponctuels (stock non inventorié)


@router.get("/pilotage/ca/marge-achats")
async def get_ca_marge_achats(semaines: int = Query(8, ge=1, le=26, description="Points de l'historique hebdo")):
    """Marge APPARENTE sur achats, sans inventaire : CA HT − achats HT sur
    4 semaines glissantes (jusqu'à la dernière journée terminée).

    Sans inventaire on suppose le stock stable : l'erreur = variation de stock,
    faible sur 4 semaines pour une boucherie (stock de quelques jours). Mêmes
    briques que le module Marge : CA HT = (CA saisi + ajustements) / (1 + TVA),
    achats = par réception (facture validée > prix BL > catalogue).
    `historique` : la même mesure, fenêtre reculée d'une semaine à chaque point.
    """
    from src.api.routes_inventaire import _achats_reels_par_reception, _ca_periode_ht, _get_tva_pct

    async with get_db() as db:
        fin = await _derniere_journee_terminee(db)
        tva = await _get_tva_pct(db)

        async def fenetre(f: date) -> dict:
            d = f - timedelta(days=_MARGE_FENETRE_JOURS - 1)
            ca = await _ca_periode_ht(db, d.isoformat(), f.isoformat(), tva)
            achats = await _achats_reels_par_reception(db, d.isoformat(), f.isoformat())
            ca_ht, achats_ht = ca["ht"], achats["ht"]
            marge = round(ca_ht - achats_ht, 2)
            return {
                "date_debut": d.isoformat(), "date_fin": f.isoformat(),
                "ca_ht": ca_ht, "ca_ttc": ca["ttc"], "nb_jours_ca": ca["nb_jours"],
                "achats_ht": achats_ht, "marge_ht": marge,
                "taux_marge_pct": round(100 * marge / ca_ht, 1) if ca_ht else None,
                "coefficient": round(ca_ht / achats_ht, 2) if achats_ht else None,
                "nb_receptions": achats["nb_receptions"],
                "nb_source_facture": achats["nb_source_facture"],
                "nb_source_bl": achats["nb_source_bl"],
                "nb_source_catalogue": achats["nb_source_catalogue"],
                "nb_sans_facture": len(achats["anomalies_sans_facture"]),
                # Mesure exploitable seulement avec du CA ET des achats sur la fenêtre
                "exploitable": bool(ca_ht and achats_ht and ca["nb_jours"] >= 14),
            }

        courant = await fenetre(fin)
        precedent = await fenetre(fin - timedelta(days=_MARGE_FENETRE_JOURS))
        historique = [courant] + [await fenetre(fin - timedelta(days=7 * k)) for k in range(1, semaines)]

    evo_pts = (round(courant["taux_marge_pct"] - precedent["taux_marge_pct"], 1)
               if courant["exploitable"] and precedent["exploitable"] else None)
    return {
        "tva_pct": tva,
        "courant": courant,
        "precedent": precedent,
        "evolution_taux_points": evo_pts,
        "historique": [{k: h[k] for k in ("date_fin", "taux_marge_pct", "coefficient", "exploitable")}
                       for h in reversed(historique)],
    }


def _marge(ca_ht: float, achats_ht: float) -> dict:
    """Agrégat marge sur achats d'un CA HT et d'achats HT."""
    marge = round(ca_ht - achats_ht, 2)
    return {
        "ca_ht": round(ca_ht, 2), "achats_ht": round(achats_ht, 2), "marge_ht": marge,
        "taux_marge_pct": round(100 * marge / ca_ht, 1) if ca_ht else None,
        "coefficient": round(ca_ht / achats_ht, 2) if achats_ht else None,
        "exploitable": bool(ca_ht and achats_ht),
    }


@router.get("/pilotage/ca/marge-achats/periodes")
async def get_ca_marge_achats_periodes(
    granularite: str = Query("mois", description="semaine | mois | annee"),
    limit:       int = Query(12, ge=1, le=200),
    date_debut:  Optional[str] = Query(None, description="Ne garder que les périodes qui touchent [date_debut, date_fin]"),
    date_fin:    Optional[str] = Query(None, description="(dépliage : mois d'une année, semaines d'un mois)"),
):
    """Marge sur achats par semaine / mois / année, plus récente d'abord.

    Mêmes règles que les Tendances : jusqu'à la dernière journée terminée ; une
    période EN COURS est comparée au même nombre de premiers jours de la
    période d'avant. Évolution = écart du taux de marge en POINTS.
    CA HT = (CA saisi + ajustements caisse/banque) / (1 + TVA) ; achats = par
    réception (facture > BL > catalogue), datés à la réception. Sans inventaire :
    une semaine seule peut être faussée par un gros achat ponctuel.
    """
    from src.api.routes_inventaire import _achats_reels_par_reception, _get_tva_pct

    gran = granularite.lower().strip()
    if gran not in ("semaine", "mois", "annee"):
        raise HTTPException(400, "granularite doit valoir semaine, mois ou annee")

    async with get_db() as db:
        fin_complete = await _derniere_journee_terminee(db)
        tva = await _get_tva_pct(db)
        fc = fin_complete.isoformat()
        cur = await db.execute(
            "SELECT date_ca, montant_ttc FROM ca_journalier WHERE boutique_id = 1 AND date_ca <= ? "
            "UNION ALL SELECT date_ca, montant_ttc FROM ca_ajustements WHERE boutique_id = 1 AND date_ca <= ?",
            (fc, fc),
        )
        ventes = [(r["date_ca"], float(r["montant_ttc"] or 0)) for r in await cur.fetchall()]
        achats = (await _achats_reels_par_reception(db, "0000-01-01", fc))["par_reception"]

    # Montants par jour (CA HT, achats HT), puis regroupés par période calendaire
    par_jour: dict[str, list] = {}
    for d, ttc in ventes:
        par_jour.setdefault(d, [0.0, 0.0])[0] += ttc / (1 + tva / 100)
    for a in achats:
        par_jour.setdefault(a["date_reception"], [0.0, 0.0])[1] += a["montant_ht"]

    groupes: dict[str, dict] = {}
    for d, (ca, ach) in par_jour.items():
        cle, debut_cal, fin_cal = _bornes_periode(date.fromisoformat(d), gran)
        g = groupes.setdefault(cle, {"debut_cal": debut_cal, "fin_cal": fin_cal, "jours": {}})
        g["jours"][d] = (ca, ach)

    def somme(g: Optional[dict], jusqu_au: Optional[str] = None) -> Optional[dict]:
        if not g:
            return None
        jours = [v for d, v in g["jours"].items() if jusqu_au is None or d <= jusqu_au]
        return _marge(sum(v[0] for v in jours), sum(v[1] for v in jours))

    cles = sorted(groupes, reverse=True)
    if date_debut or date_fin:
        lo, hi = date_debut or "0000-01-01", date_fin or "9999-12-31"
        cles = [c for c in cles
                if groupes[c]["debut_cal"].isoformat() <= hi and groupes[c]["fin_cal"].isoformat() >= lo]

    lignes = []
    for cle in cles[:limit]:
        g = groupes[cle]
        cle_prec, debut_prec, fin_prec = _bornes_periode(g["debut_cal"] - timedelta(days=1), gran)
        en_cours = g["fin_cal"] > fin_complete
        courant = somme(g)
        if en_cours:
            n = (fin_complete - g["debut_cal"]).days
            ref = somme(groupes.get(cle_prec), min(debut_prec + timedelta(days=n), fin_prec).isoformat())
        else:
            ref = somme(groupes.get(cle_prec))
        evo = (round(courant["taux_marge_pct"] - ref["taux_marge_pct"], 1)
               if courant["exploitable"] and ref and ref["exploitable"] else None)
        lignes.append({
            "periode": cle,
            "date_debut": g["debut_cal"].isoformat(),
            "date_fin": min(g["fin_cal"], fin_complete).isoformat(),
            "en_cours": en_cours,
            **courant,
            "reference": ref,
            "evolution_taux_points": evo,
        })
    return {"granularite": gran, "tva_pct": tva, "derniere_journee": fc, "lignes": lignes}


@router.put("/pilotage/ca/objectif")
async def set_ca_objectif(body: CaObjectifBody):
    """Enregistre (ou supprime si objectif_ttc vide) l'objectif de CA d'un mois."""
    _bornes_mois(body.mois)                     # valide le format
    async with get_db() as db:
        if body.objectif_ttc is None:
            await db.execute("DELETE FROM ca_objectifs WHERE boutique_id = 1 AND mois = ?", (body.mois,))
        else:
            if body.objectif_ttc <= 0:
                raise HTTPException(400, "L'objectif doit être supérieur à 0 €")
            await db.execute(
                """INSERT INTO ca_objectifs (boutique_id, mois, objectif_ttc) VALUES (1, ?, ?)
                   ON CONFLICT(boutique_id, mois) DO UPDATE SET
                       objectif_ttc = excluded.objectif_ttc, updated_at = CURRENT_TIMESTAMP""",
                (body.mois, round(body.objectif_ttc, 2)),
            )
        await db.commit()
    return await get_ca_objectif(body.mois)


@router.get("/pilotage/ca/{date_ca}")
async def get_ca_jour(date_ca: str):
    """CA d'un jour précis, ou null si non saisi."""
    async with get_db() as db:
        cur = await db.execute(
            "SELECT * FROM ca_journalier WHERE boutique_id = 1 AND date_ca = ?",
            (date_ca,),
        )
        row = await cur.fetchone()
        return _enrichir_ca(row) if row else None


@router.post("/pilotage/ca", status_code=201)
async def upsert_ca_jour(body: CaJournalierUpsert):
    """Enregistre ou corrige le CA d'un jour, ventilé matin/soir.

    Le total du jour (montant_ttc / nb_tickets) est la somme des deux sections.
    `ferme` = boutique fermée : montants et tickets forcés à 0 / vide.
    """
    try:
        jour = date.fromisoformat(body.date_ca)
    except (TypeError, ValueError):
        raise HTTPException(400, "Date invalide (format attendu AAAA-MM-JJ)")
    if jour > _aujourdhui_paris():
        raise HTTPException(400, "Impossible de saisir le CA d'un jour qui n'est pas encore passé")
    body.date_ca = jour.isoformat()
    if body.ferme:
        body.montant_ttc_matin = body.montant_ttc_soir = 0.0
        body.nb_tickets_matin = body.nb_tickets_soir = None
    elif not (body.montant_ttc_matin or body.montant_ttc_soir):
        raise HTTPException(400, "Saisir au moins un montant, ou indiquer que la boutique était fermée")
    for nom, val in (("matin", body.montant_ttc_matin), ("soir", body.montant_ttc_soir)):
        if val < 0:
            raise HTTPException(400, f"Le montant {nom} ne peut pas être négatif")
    for nom, val in (("matin", body.nb_tickets_matin), ("soir", body.nb_tickets_soir)):
        if val is not None and val < 0:
            raise HTTPException(400, f"Le nombre de tickets {nom} ne peut pas être négatif")
    meteo = (body.meteo or "").strip().lower() or None
    if meteo is not None and meteo not in ("soleil", "pluie"):
        raise HTTPException(400, "meteo doit valoir 'soleil', 'pluie' ou être vide")

    total_ttc = round((body.montant_ttc_matin or 0) + (body.montant_ttc_soir or 0), 2)
    # Total tickets : None seulement si aucune des deux sections n'a de tickets
    tm, ts = body.nb_tickets_matin, body.nb_tickets_soir
    total_tickets = (tm or 0) + (ts or 0) if (tm is not None or ts is not None) else None

    async with get_db() as db:
        await db.execute(
            """INSERT INTO ca_journalier
                   (boutique_id, date_ca, montant_ttc, nb_tickets,
                    montant_ttc_matin, nb_tickets_matin,
                    montant_ttc_soir, nb_tickets_soir,
                    meteo, commentaire, personnel_id, ferme)
               VALUES (1, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(boutique_id, date_ca) DO UPDATE SET
                   ferme             = excluded.ferme,
                   montant_ttc       = excluded.montant_ttc,
                   nb_tickets        = excluded.nb_tickets,
                   montant_ttc_matin = excluded.montant_ttc_matin,
                   nb_tickets_matin  = excluded.nb_tickets_matin,
                   montant_ttc_soir  = excluded.montant_ttc_soir,
                   nb_tickets_soir   = excluded.nb_tickets_soir,
                   meteo             = excluded.meteo,
                   commentaire       = excluded.commentaire,
                   personnel_id      = excluded.personnel_id,
                   updated_at        = CURRENT_TIMESTAMP""",
            (body.date_ca, total_ttc, total_tickets,
             body.montant_ttc_matin, body.nb_tickets_matin,
             body.montant_ttc_soir, body.nb_tickets_soir,
             meteo, body.commentaire, body.personnel_id, int(body.ferme)),
        )
        await db.commit()
        cur = await db.execute(
            "SELECT * FROM ca_journalier WHERE boutique_id = 1 AND date_ca = ?",
            (body.date_ca,),
        )
        return _enrichir_ca(await cur.fetchone())
