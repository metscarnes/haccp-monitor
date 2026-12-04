"""
ocr_bl.py — Extraction OCR des bons de livraison (BL) via Claude vision.

Lit une ou plusieurs images de BL (JPEG déjà compressé par l'app) et renvoie
un dict structuré : fournisseur, n° BL, date, et une ligne par article avec
désignation / numéro de lot / DLC / DLUO / poids, plus un niveau de confiance.

Utilisé par l'endpoint POST /api/receptions/{id}/ocr-bl.

Garde-fou HACCP : le prompt interdit de deviner une date. Tout champ illisible
revient à null, et chaque ligne porte un niveau de confiance que l'écran de
validation côté front utilise pour signaler ce qui doit être vérifié.

Vitesse (banc chronométré du 15/10/2026 sur de vrais BL Saveurs d'Antoine,
Bourdicaud, Dipsa, Elivia) : le temps est dominé par l'ÉCRITURE de la réponse
(~0,6 s par ligne). D'où : effort bas, une page par appel en parallèle, sortie
JSON à clés courtes remise au format complet ici, et une consigne de mise en
page par fournisseur connu (sans elle la précision chute). Résultat : un BL
Saveurs de 46 lignes passe de ~107 s à ~13 s, sans perte de précision.
"""

import base64
import io
import json
import logging
import os
import unicodedata
from concurrent.futures import ThreadPoolExecutor

logger = logging.getLogger(__name__)

# Modèle et effort par défaut, retenus au banc (cf. docstring). Surchargés par
# OCR_BL_MODEL / OCR_BL_EFFORT — variables propres au BL, pour que l'ancien
# OCR_MODEL (partagé avec ocr_facture) ne ramène pas l'ancien réglage lent.
MODEL = os.environ.get("OCR_BL_MODEL", "claude-sonnet-5-5")
EFFORT = os.environ.get("OCR_BL_EFFORT", "low")

# Tarifs ($/million de tokens) pour journaliser le coût réel de chaque appel.
# Sonnet 5 : tarif intro 2/10 jusqu'au 31/08/2026, puis 3/15 (standard retenu
# ici — coût affiché légèrement surestimé pendant l'intro, jamais sous-estimé).
_PRIX = {
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-haiku-5-5":  (0.10, 0.50),
    "claude-sonnet-5":   (3.00, 15.00),
    "claude-sonnet-4-6": (3.00, 15.00),
    "claude-haiku-4-5":  (1.00, 5.00),
    "claude-opus-4-8":   (5.00, 25.00),
}

_SCHEMA = {
    "type": "object",
    "properties": {
        "fournisseur":  {"type": ["string", "null"]},
        "numero_bl":    {"type": ["string", "null"]},
        "date_bl_brut": {"type": ["string", "null"]},
        "lignes": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "designation":   {"type": "string"},
                    "reference":     {"type": ["string", "null"]},
                    "numero_lot":    {"type": ["string", "null"]},
                    "dlc_brut":      {"type": ["string", "null"]},
                    "dluo_brut":     {"type": ["string", "null"]},
                    "poids_kg":      {"type": ["number", "null"]},
                    "quantite":      {"type": ["number", "null"]},
                    "prix_unitaire": {"type": ["number", "null"]},
                    # Valeurs attendues 'kg'|'piece'|'colis' (cadrées par l'instruction).
                    # Pas d'enum dans le schéma : éviter qu'un enum mêlant string+null soit
                    # refusé par la validation stricte des structured outputs. Normalisé en Python.
                    "unite_prix":    {"type": ["string", "null"]},
                    "montant_ligne": {"type": ["number", "null"]},
                    # Poids écrit sur la sous-ligne lot/DLC (quand elle est séparée de
                    # l'article) : sert à vérifier en Python que la DLC est rattachée
                    # au bon article (cf. _realigner_dlc_page).
                    "poids_dlc_kg":  {"type": ["number", "null"]},
                    "confiance":     {"type": "string", "enum": ["haute", "moyenne", "basse"]},
                },
                "required": ["designation", "reference", "numero_lot", "dlc_brut",
                             "dluo_brut", "poids_kg", "quantite",
                             "prix_unitaire", "unite_prix", "montant_ligne", "poids_dlc_kg",
                             "confiance"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["fournisseur", "numero_bl", "date_bl_brut", "lignes"],
    "additionalProperties": False,
}

_INSTRUCTIONS = """Tu es un assistant de saisie pour une boucherie. On te donne la ou les photo(s) d'un bon de livraison (BL) d'un fournisseur de viande. Chaque fournisseur a sa propre mise en page : n'en présume aucune, lis ce que tu vois.

Extrais, article par article, les informations de traçabilité. Pour chaque article du BL, donne un objet dans "lignes" avec :
- designation : le libellé de l'article
- numero_lot : le numéro de lot s'il est indiqué pour cet article
- dlc_brut / dluo_brut : la DLC / la DLUO (DDM) de cet article
- poids_kg : le poids livré (en kg) de cet article
- quantite : le nombre d'unités/pièces livrées
- prix_unitaire : le prix unitaire HORS TAXES de cet article (un seul nombre, sans le symbole €)
- unite_prix : l'unité à laquelle se rapporte ce prix unitaire — "kg" si c'est un prix au kilo, "piece" si c'est un prix à la pièce/à l'unité, "colis" si c'est un prix au colis/carton. C'est l'information qui dit "ce prix, c'est par quoi". Si tu ne peux pas la déterminer avec certitude, mets null.
- montant_ligne : le montant total HORS TAXES de la ligne (prix × quantité/poids), tel qu'écrit sur le BL
- poids_dlc_kg : si le lot/la DLC de l'article est sur une SOUS-LIGNE séparée qui porte aussi un poids (ex. « lot dlc 11/12/26  2 p. 4,592 kg »), recopie ce poids-là, tel qu'écrit sur la sous-ligne dont tu as pris la DLC ; sinon null

POINT CRITIQUE — appariement DLC ↔ article :
Sur certains BL, le lot et la DLC d'un article sont écrits sur une LIGNE SÉPARÉE (souvent juste en dessous de l'article, parfois préfixée "lot"). Cette DLC/ce lot appartiennent à l'article AUQUEL ILS SE RAPPORTENT visuellement (le plus proche, en général juste au-dessus) — surtout PAS à l'article suivant. Vérifie l'alignement avant d'associer : ne décale jamais une DLC d'un article à l'autre. En cas de doute sur l'appariement, baisse la "confiance" de la ligne plutôt que de risquer une erreur.

POINT CRITIQUE — plusieurs lots / DLC pour un même article :
Un même article peut être livré en PLUSIEURS lots, chacun avec son propre numéro de lot et parfois sa propre DLC (par ex. "Côte de bœuf" avec lot A DLC 12/07 et lot B DLC 15/07). Dans ce cas, produis UNE LIGNE PAR COUPLE (lot, DLC) : répète la même "designation", mais mets le bon "numero_lot" et la bonne "dlc_brut"/"dluo_brut" sur chacune. Répartis aussi le poids/la quantité par lot si le BL les distingue, sinon laisse null sur les lignes où ce n'est pas précisé. Ne fusionne JAMAIS plusieurs lots dans une seule ligne et n'invente pas de lot qui n'est pas écrit.

POINT CRITIQUE — PRIX D'ACHAT (à extraire systématiquement) :
Un bon de livraison de viande comporte presque toujours un PRIX par article — c'est une information aussi importante que le lot et la DLC, NE L'OUBLIE PAS. Pour CHAQUE ligne, cherche activement dans le tableau la colonne du prix unitaire (souvent intitulée "P.U.", "Prix U.", "Prix unitaire", "Prix HT", "P.U. HT", "€/kg", "Tarif") et la colonne du montant total de la ligne ("Montant", "Total", "Total HT", "Montant HT").
- prix_unitaire : le prix d'UNE unité (un kilo, une pièce ou un colis selon le BL), tel qu'écrit, sans le symbole €.
- unite_prix : à quoi se rapporte ce prix unitaire → "kg" (prix au kilo, le cas le plus fréquent en boucherie), "piece" (prix à la pièce/unité) ou "colis" (prix au colis/carton).
- montant_ligne : le montant total HT de la ligne.
Exemple : une ligne "ENTRECOTE VBF   12,340 kg   18,50 €/kg   228,29 €" donne prix_unitaire=18.50, unite_prix="kg", poids_kg=12.34, montant_ligne=228.29.
Si VRAIMENT aucun prix n'est écrit pour un article (ça arrive sur certains BL), alors et seulement alors mets prix_unitaire, unite_prix et montant_ligne à null. Mais ne te contente pas de mettre null par facilité : regarde bien tout le tableau, le prix y est presque toujours.

Règles générales :
- Un couple (article, lot) = un objet dans "lignes". Un article à lot unique = une seule ligne ; un article à plusieurs lots = une ligne par lot. N'invente jamais de ligne, n'en oublie aucune.
- DATES — recopie chaque date EXACTEMENT comme écrite, caractère pour caractère, dans "dlc_brut" / "dluo_brut" / "date_bl_brut". NE CONVERTIS RIEN, ne réordonne pas jour/mois. "07/12/26" → mets exactement "07/12/26". La conversion est faite ensuite par le programme.
- Distingue DLC (consommer jusqu'au) et DLUO/DDM (à consommer de préférence avant) : ne mets jamais une DLUO dans dlc_brut.
- PRIX — recopie le prix unitaire et le montant TELS QU'ÉCRITS, en HORS TAXES quand le BL distingue HT et TTC (les BL de viande sont en général en HT). N'additionne pas, ne recalcule pas un prix : si seul le montant total est écrit, mets-le dans montant_ligne et laisse prix_unitaire à null. Utilise le point comme séparateur décimal (18,50 → 18.50). N'invente JAMAIS un prix : si le prix d'un article n'est pas écrit, mets prix_unitaire, unite_prix et montant_ligne à null.
- PRIX & lots multiples — quand un même article est livré en plusieurs lots (donc plusieurs lignes), le prix unitaire est en général le même pour tous ces lots : reporte-le sur chaque ligne. Ne répartis le montant_ligne par lot que si le BL le détaille, sinon laisse-le sur la ligne qui le porte et null ailleurs.
- Si une information est illisible ou absente, mets null. Ne devine pas.
- "confiance" (haute/moyenne/basse) sur la lecture du lot, de la DLC ET du prix de la ligne. Si l'un des trois est douteux, baisse la confiance. Sois honnête : une saisie erronée (traçabilité ou prix) est pire qu'un champ signalé à vérifier.
- Plusieurs images = pages d'un même BL : fusionne en une seule liste d'articles.
- Ignore les totaux, conditions de vente, mentions légales.

Réponds uniquement via le format structuré demandé."""


# ---------------------------------------------------------------------------
# Consignes par fournisseur (mise en page connue) — sans elles, la précision
# chute nettement au banc (lots/DLC décalés, lignes manquées).
# ---------------------------------------------------------------------------

_CONSIGNES_FOURNISSEUR = {
    # Deux mises en page : « BON DE LIVRAISON » (NB COL / NB PIECES / POIDS NET /
    # UF, depuis mi-octobre 2026) et l'ancienne « FACTURE LIVRAISON ». Le poids
    # se lit sur la LIGNE DE L'ARTICLE (même ligne que prix et montant) : le lire
    # sur la sous-ligne « lot dlc … N p. X kg » décalait tout d'un cran dès
    # qu'une sous-ligne orpheline ouvrait la page (banc 04/12/2026).
    "saveurs": """Document SAVEURS D'ANTOINE (traiteur / charcuterie), souvent sur 2 ou 3 pages.
Mise en page actuelle « BON DE LIVRAISON » : n° de BL = « N° Pièce » (7 chiffres), date = « Date » de l'en-tête.
Colonnes : DESIGNATION PRODUIT | QTE CDE | PCB | NB COL | NB PIECES | POIDS NET | UF | PRIX | REMISE | PRIX NET | Montant H.T | TVA.
(Ancienne mise en page « FACTURE LIVRAISON » : n° sur « BL n° : … », colonnes QTE CMD | QTE LIVREE en UCde | QTE LIVREE en UF | UF | PRIX BRUT | REMISES | PRIX NET | Montant H.T ; là, NB PIECES = QTE LIVREE en UCde et POIDS NET = QTE LIVREE en UF.)
UN ARTICLE COMMENCE TOUJOURS PAR UN CODE À 6 CHIFFRES (ex. 000033). Son libellé peut continuer sur la ligne d'en dessous (sans code) : ce n'est pas un nouvel article.
Tout se lit sur LA LIGNE DE L'ARTICLE : quantite = NB PIECES, poids_kg = POIDS NET, prix_unitaire = PRIX NET (un « P » à côté signale une promo, ignore-le), unite_prix = colonne UF (KG → "kg" ; BQT/PCH/PIECE/SCHT/SEAU/COL/TER/PLAT… → "piece"), montant_ligne = Montant H.T.
Sous l'article, une sous-ligne « lot  dlc jj/mm/aa  N p. X,XXX kg » donne la DLC de CET article (celui juste AU-DESSUS) : dlc_brut = sa dlc, poids_dlc_kg = son « X kg ». Le numéro de lot est VIDE (seul le mot « lot » est imprimé) → numero_lot null ; ne prends jamais le code article ni un autre nombre pour un lot.
Cas rare : un article avec PLUSIEURS sous-lignes dlc → une ligne par sous-ligne, avec quantite = N et poids_kg = X de CETTE sous-ligne, prix_unitaire sur chacune, montant_ligne sur la première seulement.
PIÈGE DE CHANGEMENT DE PAGE : une page peut COMMENCER par une sous-ligne « lot dlc … » placée AVANT le premier code article : elle appartient au DERNIER article de la page précédente, JAMAIS au premier article de la page. Ne l'oublie pas : produis-la comme une ligne à part (designation "(suite)", sa dlc, son poids en poids_kg et poids_dlc_kg, prix et montant null). De même, le dernier article d'une page peut n'avoir sa sous-ligne dlc qu'en haut de la page suivante (laisse alors dlc_brut à null).
Contrôle avant de répondre : PRIX NET × POIDS NET (UF = KG) ou PRIX NET × NB PIECES (autre UF) ≈ Montant H.T, et le « X kg » de la sous-ligne dlc = POIDS NET de l'article au-dessus. Sinon tu as décalé une ligne : relis.
Ignore « Total Colis », « Total Poids Net », « Poids : … - Pièces : … », les bases TVA, conditions et mentions.""",
    "bourdicaud": """Document BOURDICAUD (volailles). C'est souvent la FACTURE qui sert de BL ; le n° de BL est sur la ligne "BL N° xxxxxxxx du jj/mm/aaaa" au-dessus des articles.
Colonnes : CODE | DESIGNATION | EAN13 | QTE | POIDS | COLIS | PRIX BASE | UN | P.U. H.T. | MONTANT H.T.
Sous chaque article, une ligne en italique "LOT <numéro>   DLC <jj/mm/aaaa>" (suivie de qte/poids/colis répétés) : ce lot et cette DLC appartiennent à l'article JUSTE AU-DESSUS.
Les lignes "Né, élevé, abattu…", "Produit …", "Poulet JA …" sont des mentions, pas des articles. Le code EAN13 (13 chiffres) n'est PAS un lot.
prix_unitaire = P.U. H.T. ; unite_prix = colonne UN (KG → "kg"). Ignore les annotations manuscrites.""",
    "dipsa": """Document DIPSA (charcuterie / traiteur). Le fichier peut contenir plusieurs BL ("Bon de livraison 0165xxxx").
Colonnes : Article (code 6 chiffres) | DESIGNATION | T | NOMBRE | Quantité | LOT | D.L.C. | P.U. Net | MT NET. Tout tient sur UNE ligne par article :
NOMBRE "1 P" = quantité (pièces) ; Quantité "4,288 K" = poids en kg ; LOT = 7 chiffres (parfois une lettre + chiffres, ex. A024217) ; D.L.C. au format jj/mm/aa ; P.U. Net "x,xxxx /K" = prix au kg (prix_unitaire).
REMISE : quand l'article est suivi d'une ligne « -14,0000 % Base : 140,72 EUR -19,70 », le MONT. de l'article est AVANT remise ; montant_ligne = MONT. − remise (ici 140,72 − 19,70 = 121,02), qui doit égaler P.U. Net × Quantité.
Une ligne de type T = "M" (manquant) n'a ni lot ni poids : ne la produis pas. Ignore "Date de commande", "Préparé pour", "01 FRAIS/SEC", les totaux et récapitulatifs.""",
    "elivia": """Document ELIVIA / SELVI (viande).
Chaque article = une ligne en gras (désignation, code "Produit VL" ex. 07991-07, Colis, Pièces, Poids net, Poids fact, PU base, PU net "13.3500K" = €/kg, Montant HT), puis un sous-tableau avec UN LOT PAR LIGNE : "N° lot" (ex. AL60046992 ; "N° tuerie" pour les carcasses), "Poids" du lot, et "DLC / DLUO" (jj/mm/aaaa).
Si la colonne s'appelle "Date abattage", ce n'est PAS une DLC → dlc_brut null. Article à plusieurs lots → une ligne par lot avec le poids DU LOT, prix_unitaire = PU net sur chaque ligne, montant_ligne sur la première seulement.
Ignore la section Atelier (Interbev, redevances, prestations), Emballage et Support.""",
}

# Mots-clés (nom fournisseur normalisé) → clé de consigne.
_MOTS_FOURNISSEUR = {
    "saveurs": ("saveur", "antoine", "yvas"),
    "bourdicaud": ("bourdicaud",),
    "dipsa": ("dipsa",),
    "elivia": ("elivia", "selvi"),
}

# Les BL Elivia arrivent toujours à l'horizontale : on les redresse avant l'OCR
# (sans redressement, lots/DLC mal lus sur ~15 % des lignes au banc).
_ROTATION_FOURNISSEUR = {"elivia": 90}


def _sans_accents(texte: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", texte) if unicodedata.category(c) != "Mn")


def cle_fournisseur(nom: str | None) -> str | None:
    """Reconnaît un fournisseur à mise en page connue d'après son nom (None sinon)."""
    if not nom:
        return None
    n = _sans_accents(nom).lower()
    for cle, mots in _MOTS_FOURNISSEUR.items():
        if any(m in n for m in mots):
            return cle
    return None


def _pivoter_jpeg(jpeg: bytes, angle: int) -> bytes:
    """Pivote une image JPEG (sens anti-horaire, comme PIL) et la ré-encode."""
    from PIL import Image
    img = Image.open(io.BytesIO(jpeg)).convert("RGB").rotate(angle, expand=True)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=85, optimize=True)
    return buf.getvalue()


# ---------------------------------------------------------------------------
# Sortie compacte : le modèle écrit des clés courtes (moins de tokens à générer,
# donc plus rapide), remises ensuite au format complet de _SCHEMA.
# ---------------------------------------------------------------------------

_CLES_COURTES = {
    "d": "designation", "r": "reference", "l": "numero_lot", "dlc": "dlc_brut", "dluo": "dluo_brut",
    "kg": "poids_kg", "q": "quantite", "pu": "prix_unitaire", "u": "unite_prix",
    "mt": "montant_ligne", "kd": "poids_dlc_kg", "c": "confiance",
}
_CONFIANCE_COURTE = {"h": "haute", "m": "moyenne", "b": "basse"}
_PROPS_LIGNE = _SCHEMA["properties"]["lignes"]["items"]["properties"]

_SCHEMA_COMPACT = {
    "type": "object",
    "properties": {
        "f": {"type": ["string", "null"]},
        "bl": {"type": ["string", "null"]},
        "date": {"type": ["string", "null"]},
        "L": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    court: ({"type": "string", "enum": ["h", "m", "b"]} if court == "c" else _PROPS_LIGNE[long])
                    for court, long in _CLES_COURTES.items()
                },
                "required": list(_CLES_COURTES),
                "additionalProperties": False,
            },
        },
    },
    "required": ["f", "bl", "date", "L"],
    "additionalProperties": False,
}

_NOTE_COMPACT = (
    "\n\nFORMAT DE SORTIE COMPACT (clés courtes) : f=fournisseur, bl=numero_bl, date=date_bl_brut, L=lignes ; "
    "dans chaque ligne : d=designation, r=reference, l=numero_lot, dlc=dlc_brut, dluo=dluo_brut, kg=poids_kg, "
    "q=quantite, pu=prix_unitaire, u=unite_prix, mt=montant_ligne, kd=poids_dlc_kg, "
    "c=confiance (h=haute, m=moyenne, b=basse)."
)

_DESIGNATION_SUITE = "(suite)"


def _depuis_compact(d: dict) -> dict:
    """Remet une réponse compacte au format complet de _SCHEMA."""
    lignes = []
    for l in d.get("L", []):
        ligne = {long: l.get(court) for court, long in _CLES_COURTES.items()}
        ligne["confiance"] = _CONFIANCE_COURTE.get(l.get("c"), "basse")
        lignes.append(ligne)
    return {"fournisseur": d.get("f"), "numero_bl": d.get("bl"), "date_bl_brut": d.get("date"), "lignes": lignes}


_TOL_KG = 0.0015  # deux poids lus « égaux » (arrondi au gramme près)
_CHAMPS_DLC = ("numero_lot", "dlc_brut", "dluo_brut", "poids_dlc_kg")


def _meme_poids(a, b) -> bool:
    return a is not None and b is not None and abs(float(a) - float(b)) <= _TOL_KG


def _sans_dlc(ligne: dict) -> bool:
    return not (ligne.get("dlc_brut") or ligne.get("dluo_brut") or ligne.get("numero_lot"))


def _retirer_doublons(lignes: list[dict]) -> list[dict]:
    """Retire une ligne vide répétée (même article, même poids, sans prix,
    montant, lot ni DLC) — le modèle double parfois la dernière ligne d'une page."""
    garde: list[dict] = []
    for l in lignes:
        p = garde[-1] if garde else None
        meme = p and (l.get("designation") == p.get("designation")
                      or (l.get("designation") or "").strip().lower() == _DESIGNATION_SUITE)
        if (meme and _sans_dlc(l)
                and l.get("prix_unitaire") is None and l.get("montant_ligne") is None
                and _meme_poids(l.get("poids_kg"), p.get("poids_kg"))):
            continue
        garde.append(l)
    return garde


def _realigner_dlc_page(lignes: list[dict]) -> dict | None:
    """Rattache chaque sous-ligne lot/DLC au bon article d'UNE page.

    Quand le lot/la DLC est imprimé sur une sous-ligne qui répète le poids
    (Saveurs : « lot dlc 11/12/26  2 p. 4,592 kg »), le modèle recopie ce poids
    dans poids_dlc_kg. Il doit égaler le poids de l'article. Si ce n'est pas le
    cas, le modèle a décalé les sous-lignes d'un cran (typiquement : sous-ligne
    orpheline en haut de page, rattachée à tort au premier article, puis tout
    glisse). On réapparie alors dans l'ordre de la page, au poids :
      - une sous-ligne qui ne colle à aucun article est « orpheline » : elle est
        renvoyée pour être rattachée au dernier article de la page précédente ;
      - un article sans sous-ligne retrouvée perd sa DLC (vide + alerte) plutôt
        que d'en garder une fausse.

    Modifie `lignes` sur place. Returns: la sous-ligne orpheline de tête de page
    (dict des _CHAMPS_DLC) ou None.
    """
    if not any(l.get("poids_dlc_kg") is not None and l.get("poids_kg") is not None
               and not _meme_poids(l["poids_dlc_kg"], l["poids_kg"]) for l in lignes):
        return None  # tout est cohérent (ou rien à vérifier)

    subs = [{k: l.get(k) for k in _CHAMPS_DLC} for l in lignes]
    n = len(lignes)
    affecte: dict[int, int | None] = {}
    orpheline = None
    i = j = 0
    while i < n:
        if j >= n:
            affecte[i] = None
            i += 1
        elif _meme_poids(subs[j]["poids_dlc_kg"], lignes[i].get("poids_kg")):
            affecte[i] = j
            i += 1
            j += 1
        elif j + 1 < n and _meme_poids(subs[j + 1]["poids_dlc_kg"], lignes[i].get("poids_kg")):
            # sous-ligne j sans article ici : orpheline de tête de page si c'est la 1re
            if j == 0:
                orpheline = subs[0]
            j += 1
        elif i + 1 < n and _meme_poids(subs[j]["poids_dlc_kg"], lignes[i + 1].get("poids_kg")):
            affecte[i] = None  # article dont la sous-ligne n'a pas été vue
            i += 1
        else:
            affecte[i] = None if subs[j]["poids_dlc_kg"] is not None else j
            i += 1
            j += 1

    for i, ligne in enumerate(lignes):
        j = affecte.get(i)
        if j == i:
            continue
        src = subs[j] if j is not None else {k: None for k in _CHAMPS_DLC}
        for k in _CHAMPS_DLC:
            ligne[k] = src[k]
        if j is None:
            ligne["alerte_dlc_ocr"] = "DLC non retrouvée sur le BL (lignes décalées) : à saisir"
            ligne["confiance"] = "basse"
        else:
            ligne["alerte_dlc_ocr"] = "DLC réalignée sur le bon article (lecture décalée corrigée)"
            if ligne.get("confiance") == "haute":
                ligne["confiance"] = "moyenne"
    return orpheline


def _fusionner_pages(pages: list[dict], orphelines: list[dict | None] | None = None) -> dict:
    """Fusionne les résultats page par page en un seul BL.

    En-tête : première valeur non vide. Une sous-ligne en haut de page qui
    prolonge l'article de la page précédente arrive avec la désignation
    « (suite) » (ou a été détachée par _realigner_dlc_page → `orphelines`) :
    si le dernier article n'a pas encore de lot/DLC, elle les lui donne (même
    article, même lot) ; sinon c'est un lot de plus de cet article.
    """
    orphelines = orphelines or [None] * len(pages)
    data = {k: next((p.get(k) for p in pages if p.get(k)), None)
            for k in ("fournisseur", "numero_bl", "date_bl_brut")}
    lignes: list[dict] = []
    fins_de_page: list[dict] = []   # dernier article de chaque page sauf la dernière
    for num, (p, orph) in enumerate(zip(pages, orphelines)):
        if num and lignes:
            fins_de_page.append(lignes[-1])
        if orph and lignes and _sans_dlc(lignes[-1]) and (
                orph.get("poids_dlc_kg") is None or _meme_poids(orph["poids_dlc_kg"], lignes[-1].get("poids_kg"))):
            for k in _CHAMPS_DLC:
                lignes[-1][k] = orph[k]
        for ligne in p.get("lignes", []):
            if (ligne.get("designation") or "").strip().lower() == _DESIGNATION_SUITE and lignes:
                prec = lignes[-1]
                if _sans_dlc(prec) and ligne.get("prix_unitaire") is None and ligne.get("montant_ligne") is None:
                    for k in _CHAMPS_DLC:
                        prec[k] = ligne.get(k)
                    continue
                ligne["designation"] = prec["designation"]
                ligne["reference"] = ligne.get("reference") or prec.get("reference")
            lignes.append(ligne)
    # Article coupé par le changement de page et resté sans lot/DLC (sous-ligne
    # du haut de la page suivante non lue) alors que le BL en imprime : à saisir.
    if sum(not _sans_dlc(l) for l in lignes) * 2 >= len(lignes):
        for l in fins_de_page:
            if _sans_dlc(l):
                l["alerte_dlc_ocr"] = "DLC non lue (article coupé par le changement de page) : à saisir"
    data["lignes"] = lignes
    return data


class OCRError(Exception):
    """Erreur fonctionnelle d'OCR (clé absente, appel API échoué, etc.)."""


import re
from datetime import date

# Sépare une date écrite en chiffres : 07/12/26, 07-12-2026, 07.12.26, 7/12...
_SEP = re.compile(r"[/\-.\s]+")


def _parse_date_fr(brut: str | None, annee_defaut: int | None = None) -> tuple[str | None, str | None]:
    """Convertit une date française BRUTE (jour en premier) en (iso, fr).

    Le jour est TOUJOURS le premier nombre (convention française), donc plus
    aucune inversion jour/mois possible — c'est tout l'intérêt par rapport à
    laisser le modèle convertir.

    Args:
        brut: la date telle qu'écrite sur le BL ("07/12/26", "7 déc", ...).
        annee_defaut: année à utiliser si le BL n'écrit pas l'année (jj/mm seul).

    Returns:
        (iso, fr) = ("2026-12-07", "07/12/2026"), ou (None, None) si illisible.
    """
    if not brut:
        return None, None

    nums = [int(n) for n in re.findall(r"\d+", brut)]
    # On attend jour, mois, [année]. Sans au moins jour+mois, on ne devine pas.
    if len(nums) < 2:
        return None, None

    jour, mois = nums[0], nums[1]
    if len(nums) >= 3:
        annee = nums[2]
        if annee < 100:           # "26" -> 2026
            annee += 2000
    elif annee_defaut:
        annee = annee_defaut
    else:
        return None, None         # année absente et pas de défaut : on s'abstient

    try:
        d = date(annee, mois, jour)
    except ValueError:
        return None, None         # 31/02, mois=13, etc. : date impossible
    return d.isoformat(), f"{d.day:02d}/{d.month:02d}/{d.year}"


def _normaliser_unite_prix(valeur) -> str | None:
    """Ramène l'unité de prix lue par l'OCR vers 'kg' | 'piece' | 'colis' | None.

    L'enum n'est plus dans le schéma (cf. _SCHEMA) : on cadre ici les variantes que
    le modèle pourrait écrire malgré l'instruction. None si vide ou non reconnu.
    """
    if not valeur:
        return None
    v = str(valeur).strip().lower()
    import unicodedata
    v = "".join(c for c in unicodedata.normalize("NFD", v) if unicodedata.category(c) != "Mn")
    if v in ("kg", "kilo", "kilos", "kilogramme", "kilogrammes", "/kg", "le kg", "au kg"):
        return "kg"
    if v in ("piece", "pieces", "u", "unite", "unites", "pc", "pce", "/piece", "la piece"):
        return "piece"
    if v in ("colis", "carton", "cartons", "caisse", "caisses", "/colis", "le colis"):
        return "colis"
    return None


def _verifier_coherence_prix(prix_unitaire, unite_prix, poids_kg, quantite, montant_ligne):
    """Contrôle générique prix × base ≈ montant, indépendant du fournisseur.

    Ne corrige rien : signale une ligne dont le prix unitaire et le montant ne se
    recoupent pas (lecture probablement erronée), comme `dlc_suspecte` pour les dates.
    La conversion en €/kg et la comparaison au catalogue se font plus tard (côté Achats),
    car elles dépendent du poids_colis_kg du catalogue, inconnu du BL.

    Returns:
        (prix_suspect: bool, alerte_prix: str | None)
    """
    if prix_unitaire is None or montant_ligne is None:
        return False, None
    # Base = ce que multiplie le prix unitaire : le poids si prix au kg, sinon la quantité.
    base = poids_kg if unite_prix == "kg" else quantite
    if not base:
        return False, None  # pas de quoi recouper sans inventer
    attendu = prix_unitaire * base
    if attendu <= 0:
        return False, None
    ecart_rel = abs(montant_ligne - attendu) / attendu
    if ecart_rel > 0.02:  # tolérance 2 % (arrondis BL)
        return True, "Prix × quantité ne correspond pas au montant — à vérifier"
    return False, None


def _proche(montant, attendu) -> bool:
    """montant ≈ attendu, à l'arrondi du centime près (ou 1 %)."""
    return attendu > 0 and abs(montant - attendu) <= max(0.02, 0.01 * attendu)


def _faute_de_lecture(lu: float, juste: float) -> bool:
    """Vrai si `lu` ressemble à une mauvaise lecture de `juste` : mêmes chiffres
    dans un autre ordre, ou au plus 2 chiffres différents (au gramme près)."""
    a, b = f"{lu:.3f}", f"{juste:.3f}"
    if len(a) != len(b):
        return False
    return sorted(a) == sorted(b) or sum(x != y for x, y in zip(a, b)) <= 2


def _controler_prix_article(groupe: list[dict]) -> None:
    """Contrôle — et CORRIGE quand c'est démontrable — prix × base = montant.

    `groupe` = les lignes d'un même article (1re ligne = celle qui porte le
    montant, suivantes = autres lots du même article, montant null). La base
    est la somme des poids (prix au kg) ou des quantités (sinon).

    Corrections, dans l'ordre (chacune signalée par une note « ℹ » à l'écran) :
      1. unité inversée : le montant colle avec l'autre base (kg ↔ pièce) ;
      2. poids mal lu (article à lot unique, prix au kg) : le poids de la
         sous-ligne DLC colle avec le montant → on le prend ; sinon on recalcule
         montant ÷ prix (arrondi au gramme).
    Si rien ne recoupe : prix_suspect=True (à vérifier), on ne touche à rien.
    Ajoute 'prix_suspect' et 'alerte_prix' sur chaque ligne du groupe.
    """
    for l in groupe:
        l["prix_suspect"] = False
        l["alerte_prix"] = None
    tete = groupe[0]
    pu, mt = tete.get("prix_unitaire"), tete.get("montant_ligne")
    if pu is None or mt is None or pu <= 0 or mt <= 0:
        return
    unite = tete.get("unite_prix")
    poids = sum(l.get("poids_kg") or 0 for l in groupe)
    qte = sum(l.get("quantite") or 0 for l in groupe)

    def base(u):
        return poids if u == "kg" else qte

    if unite in ("kg", "piece", "colis") and base(unite) and _proche(mt, pu * base(unite)):
        return  # cohérent

    # 1. Unité inversée (ex. barquette « 2,700 BQT » lue au kg alors que le prix est à la pièce)
    autre = "piece" if unite == "kg" else "kg"
    if base(autre) and _proche(mt, pu * base(autre)):
        for l in groupe:
            l["unite_prix"] = autre
        tete["alerte_prix"] = ("Unité corrigée en kg (prix × poids = montant du BL)" if autre == "kg"
                               else "Unité corrigée en pièce (prix × nb de pièces = montant du BL)")
        return

    # 2. Poids mal lu : un seul lot, prix au kg → le montant donne le poids.
    if unite == "kg" and len(groupe) == 1:
        lu = tete.get("poids_kg")
        kd = tete.get("poids_dlc_kg")
        nouveau = kd if kd and _proche(mt, pu * kd) else round(mt / pu, 3)
        # Garde-fou : on ne corrige que ce qui ressemble à une FAUTE DE LECTURE du
        # poids (chiffres inversés, 1-2 chiffres mal lus) ou ce que la sous-ligne
        # DLC confirme. Un écart d'une autre nature (remise non déduite du
        # montant, prix mal lu…) est seulement signalé.
        confirme = kd is not None and _meme_poids(kd, nouveau)
        if lu and not confirme and not _faute_de_lecture(lu, nouveau):
            tete["prix_suspect"] = True
            tete["alerte_prix"] = "Prix × poids ne correspond pas au montant — à vérifier"
            return
        tete["poids_kg"] = nouveau
        tete["alerte_prix"] = (f"Poids corrigé d'après le montant du BL : {nouveau:g} kg "
                               f"(lu : {lu:g} kg) — à vérifier" if lu is not None else
                               f"Poids déduit du montant du BL : {nouveau:g} kg — à vérifier")
        return

    tete["prix_suspect"] = True
    tete["alerte_prix"] = "Prix × quantité ne correspond pas au montant — à vérifier"


def _grouper_articles(lignes: list[dict]) -> list[list[dict]]:
    """Regroupe les lignes d'un même article (lots multiples) : une ligne qui porte
    un montant ouvre un groupe, les lignes suivantes de même désignation sans
    montant (autres lots) s'y rattachent."""
    groupes: list[list[dict]] = []
    for l in lignes:
        if (groupes and l.get("montant_ligne") is None
                and l.get("designation") == groupes[-1][0].get("designation")):
            groupes[-1].append(l)
        else:
            groupes.append([l])
    return groupes


def _appel_page(client, anthropic, images: list[bytes], texte: str) -> tuple[dict, int, int]:
    """Un appel Claude (sortie compacte) → (données au format complet, tokens entrée, tokens sortie)."""
    contenu = [{
        "type": "image",
        "source": {"type": "base64", "media_type": "image/jpeg",
                   "data": base64.standard_b64encode(jpeg).decode()},
    } for jpeg in images]
    contenu.append({"type": "text", "text": texte + _NOTE_COMPACT})

    output_config = {"format": {"type": "json_schema", "schema": _SCHEMA_COMPACT}}
    if EFFORT:
        output_config["effort"] = EFFORT
    try:
        with client.messages.stream(
            model=MODEL,
            max_tokens=16000,
            messages=[{"role": "user", "content": contenu}],
            output_config=output_config,
        ) as stream:
            resp = stream.get_final_message()
    except anthropic.APIError as e:
        logger.error("Appel OCR échoué : %s", e)
        raise OCRError(f"Appel à l'API Claude échoué : {e}")

    brut = None
    try:
        brut = next(b.text for b in resp.content if b.type == "text")
        data = _depuis_compact(json.loads(brut))
    except (StopIteration, json.JSONDecodeError) as e:
        logger.error(
            "Réponse OCR illisible : %s | stop_reason=%s | extrait=%r",
            e, resp.stop_reason, brut[-300:] if brut else None,
        )
        if resp.stop_reason == "max_tokens":
            raise OCRError(
                "Le BL est trop volumineux pour l'OCR (réponse tronquée). "
                "Essaie de le scinder ou de saisir ce BL manuellement."
            )
        raise OCRError("Réponse de l'OCR illisible.")
    return data, resp.usage.input_tokens, resp.usage.output_tokens


def extraire_bl(images_jpeg: list[bytes], fournisseur: str | None = None) -> dict:
    """Envoie les images du BL à Claude et renvoie le dict structuré.

    Une page = un appel, lancés en parallèle (le temps est celui de la page la
    plus longue, pas la somme). Si le fournisseur est reconnu, sa consigne de
    mise en page est ajoutée et ses photos sont redressées si besoin (Elivia).

    Args:
        images_jpeg: liste d'images JPEG (bytes), une par page de BL.
        fournisseur: nom du fournisseur de la réception (facultatif).

    Returns:
        dict conforme à _SCHEMA, enrichi d'un bloc "_meta" (modèle, coût, tokens).

    Raises:
        OCRError: si la clé API est absente, ou si l'appel/réponse échoue.
    """
    if not images_jpeg:
        raise OCRError("Aucune image de BL à analyser.")

    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key or api_key == "sk-ant-REMPLACE-MOI":
        raise OCRError(
            "Clé API Anthropic non configurée. Renseigne ANTHROPIC_API_KEY dans le fichier .env."
        )

    try:
        import anthropic
    except ImportError:
        raise OCRError("Le paquet 'anthropic' n'est pas installé (pip install anthropic).")

    cle = cle_fournisseur(fournisseur)
    angle = _ROTATION_FOURNISSEUR.get(cle)
    if angle:
        images_jpeg = [_pivoter_jpeg(j, angle) for j in images_jpeg]

    texte = _INSTRUCTIONS
    if cle:
        texte += ("\n\nCONSIGNES SPÉCIFIQUES À CE FOURNISSEUR (mise en page connue) :\n"
                  + _CONSIGNES_FOURNISSEUR[cle])

    # Timeout borné (le défaut du SDK est ~10 min) : sur la connexion du Pi, un
    # incident réseau doit échouer proprement (message clair, HTTP 502) plutôt que
    # de laisser la requête pendre — c'est ça qui, côté navigateur, finit par
    # remonter en "Failed to fetch" sans explication après une longue attente.
    # En streaming, ce timeout borne le SILENCE entre deux morceaux et non la durée
    # totale : un BL long (beaucoup de lignes à générer, > 90 s) va au bout, alors
    # qu'en appel simple il était coupé ("Request timed out").
    client = anthropic.Anthropic(api_key=api_key, timeout=90.0, max_retries=1)

    n = len(images_jpeg)
    if n == 1:
        resultats = [_appel_page(client, anthropic, images_jpeg, texte)]
    else:
        textes = [
            texte + f"\n\nIMPORTANT : cette image est la PAGE {k + 1}/{n} du BL. Extrais UNIQUEMENT les "
            "articles imprimés sur cette page. Si des sous-lignes (lot/DLC) en haut de page appartiennent à "
            "un article commencé à la page précédente, produis-les avec la désignation de cet article si "
            f"elle est visible, sinon \"{_DESIGNATION_SUITE}\"."
            for k in range(n)
        ]
        with ThreadPoolExecutor(max_workers=min(n, 6)) as pool:
            resultats = list(pool.map(
                lambda a: _appel_page(client, anthropic, [a[0]], a[1]), zip(images_jpeg, textes)
            ))
    pages = [r[0] for r in resultats]
    for p in pages:
        p["lignes"] = _retirer_doublons(p.get("lignes", []))
    orphelines = [_realigner_dlc_page(p.get("lignes", [])) for p in pages]
    for p in pages:  # le réalignement peut vider une ligne en trop : on la retire
        p["lignes"] = _retirer_doublons(p["lignes"])
    data = _fusionner_pages(pages, orphelines)
    tokens_in = sum(r[1] for r in resultats)
    tokens_out = sum(r[2] for r in resultats)

    # Coût réel, pour journalisation et suivi
    prix_in, prix_out = _PRIX.get(MODEL, (3.00, 15.00))
    cout = (tokens_in * prix_in + tokens_out * prix_out) / 1_000_000
    logger.info(
        "OCR BL : %d ligne(s), %d page(s), fournisseur=%s, modèle=%s, %d+%d tokens, coût≈$%.4f",
        len(data.get("lignes", [])), n, cle or "générique", MODEL, tokens_in, tokens_out, cout,
    )
    # Suivi qualité : combien de lignes ont un prix extrait (signale un BL/fournisseur
    # sans prix lisible si le ratio tombe à 0 sur un BL qui devrait en avoir).
    _lignes = data.get("lignes", [])
    _avec_prix = sum(1 for l in _lignes if l.get("prix_unitaire") is not None)
    logger.info("OCR BL : prix extrait sur %d/%d ligne(s)", _avec_prix, len(_lignes))

    # Conversion des dates côté Python (jour en premier = convention française),
    # pour éliminer toute inversion jour/mois que le modèle pourrait faire.
    # On ajoute aussi un drapeau "dlc_suspecte" : une DLC antérieure à la date du
    # BL est forcément une erreur de lecture → à vérifier à l'écran de validation.
    date_bl_iso, date_bl_fr = _parse_date_fr(data.get("date_bl_brut"))
    data["date_bl"] = date_bl_iso
    data["date_bl_fr"] = date_bl_fr
    annee_bl = int(date_bl_iso[:4]) if date_bl_iso else None
    jour_bl = date.fromisoformat(date_bl_iso) if date_bl_iso else None

    for ligne in data.get("lignes", []):
        dlc_iso, dlc_fr = _parse_date_fr(ligne.get("dlc_brut"), annee_bl)
        dluo_iso, dluo_fr = _parse_date_fr(ligne.get("dluo_brut"), annee_bl)
        ligne["dlc"] = dlc_iso
        ligne["dlc_fr"] = dlc_fr
        ligne["dluo"] = dluo_iso
        ligne["dluo_fr"] = dluo_fr

        # Vérifs GÉNÉRIQUES de cohérence (valables pour TOUS les fournisseurs,
        # indépendantes de la mise en page). Elles ne corrigent pas la DLC : elles
        # signalent les lignes à revérifier à l'écran de validation.
        alerte = None
        if dlc_iso and jour_bl:
            d = date.fromisoformat(dlc_iso)
            if d < jour_bl:
                alerte = "DLC antérieure à la livraison"
            elif (d - jour_bl).days > 730:
                alerte = "DLC très lointaine (> 2 ans) — à vérifier"

        ligne["dlc_suspecte"] = alerte is not None
        ligne["alerte"] = alerte

        # Normalise l'unité de prix vers le vocabulaire attendu ('kg'|'piece'|'colis'),
        # pour que l'étape de rapprochement (€/kg via _calc_prix_kg) reçoive une valeur propre.
        ligne["unite_prix"] = _normaliser_unite_prix(ligne.get("unite_prix"))

        # DLC réalignée / perdue par _realigner_dlc_page : à revérifier à l'écran.
        if ligne.get("alerte_dlc_ocr") and not alerte:
            ligne["dlc_suspecte"] = True
            ligne["alerte"] = ligne["alerte_dlc_ocr"]

    # Contrôle prix × base = montant par ARTICLE (lots multiples cumulés), avec
    # correction automatique quand elle est démontrable (unité, poids).
    for groupe in _grouper_articles(data.get("lignes", [])):
        _controler_prix_article(groupe)

    data["_meta"] = {
        "modele": MODEL,
        "tokens_entree": tokens_in,
        "tokens_sortie": tokens_out,
        "cout_usd": round(cout, 4),
        "pages": n,
        "consigne_fournisseur": cle,
    }
    return data
