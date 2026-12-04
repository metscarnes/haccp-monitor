"""
test_ocr_bl.py — OCR des BL : réglages issus du banc chronométré (15/10/2026).

Couvre, sans appel réseau (client Anthropic simulé) :
- reconnaissance du fournisseur par son nom → consigne de mise en page ;
- une page = un appel, en parallèle, puis fusion (« (suite) » rattachée à
  l'article de la page précédente) ;
- sortie compacte remise au format complet attendu par le front ;
- redressement des BL Elivia (toujours reçus à l'horizontale) ;
- effort bas + modèle Sonnet 5.5 par défaut, post-traitement des dates conservé.
"""
import io
import json
import re
import sys
import threading
import types

import pytest
from PIL import Image

import src.ocr_bl as ocr_bl


def _jpeg(w=40, h=20):
    buf = io.BytesIO()
    Image.new("RGB", (w, h), "white").save(buf, format="JPEG")
    return buf.getvalue()


class _FauxAnthropic:
    """Remplace le module anthropic : chaque appel renvoie les lignes de sa page."""

    def __init__(self, pages):
        self.pages = pages          # {numéro de page (1-based): réponse compacte}
        self.appels = []
        self._verrou = threading.Lock()
        faux = self

        class APIError(Exception):
            pass

        class _Flux:
            def __init__(self, kwargs):
                self.kwargs = kwargs

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def get_final_message(self):
                contenu = self.kwargs["messages"][0]["content"]
                texte = contenu[-1]["text"]
                m = re.search(r"PAGE (\d+)/\d+", texte)
                page = int(m.group(1)) if m else 1
                images = [c for c in contenu if c["type"] == "image"]
                with faux._verrou:
                    faux.appels.append({"page": page, "texte": texte, "images": images, **self.kwargs})
                bloc = types.SimpleNamespace(type="text", text=json.dumps(faux.pages[page]))
                return types.SimpleNamespace(
                    content=[bloc], stop_reason="end_turn",
                    usage=types.SimpleNamespace(input_tokens=1000, output_tokens=500),
                )

        class _Messages:
            def stream(self, **kwargs):
                return _Flux(kwargs)

        class Anthropic:
            def __init__(self, **kwargs):
                self.messages = _Messages()

        self.module = types.SimpleNamespace(Anthropic=Anthropic, APIError=APIError)


def _ligne(d, dlc, kg, l=None, pu=10.0, mt=None):
    return {"d": d, "r": None, "l": l, "dlc": dlc, "dluo": None, "kg": kg, "q": 1,
            "pu": pu, "u": "kg", "mt": mt, "c": "h"}


@pytest.fixture
def faux(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")

    def installer(pages):
        f = _FauxAnthropic(pages)
        monkeypatch.setitem(sys.modules, "anthropic", f.module)
        return f
    return installer


@pytest.mark.parametrize("nom, cle", [
    ("Saveurs d'Antoine", "saveurs"),
    ("SAVEURS D'ANTOINE - YVAS", "saveurs"),
    ("Ets Bourdicaud", "bourdicaud"),
    ("DIPSA", "dipsa"),
    ("Elivia Selvi", "elivia"),
    ("Cooperl (Harang)", None),
    (None, None),
])
def test_cle_fournisseur(nom, cle):
    assert ocr_bl.cle_fournisseur(nom) == cle


def test_saveurs_multipage_parallele_et_fusion(faux):
    f = faux({
        1: {"f": "Saveurs d'Antoine", "bl": "0745721", "date": "11/06/26", "L": [
            _ligne("001295 Merguez veritable", "18/06/26", 4.56, mt=238.0),
        ]},
        2: {"f": None, "bl": None, "date": None, "L": [
            _ligne("(suite)", "25/06/26", 13.47),
            _ligne("001296 Saucisse cocktail", "02/07/26", 2.78, mt=40.31),
        ]},
    })
    data = ocr_bl.extraire_bl([_jpeg(), _jpeg()], "Saveurs d'Antoine")

    # une page = un appel, chacun avec la consigne Saveurs et une seule image
    assert sorted(a["page"] for a in f.appels) == [1, 2]
    for a in f.appels:
        assert len(a["images"]) == 1
        assert "SAVEURS D'ANTOINE" in a["texte"]
        assert a["model"] == "claude-sonnet-5-5"
        assert a["output_config"]["effort"] == "low"
        assert a["output_config"]["format"]["schema"] is ocr_bl._SCHEMA_COMPACT

    # fusion : en-tête de la page 1, « (suite) » rattachée à la merguez
    assert data["fournisseur"] == "Saveurs d'Antoine"
    assert data["numero_bl"] == "0745721"
    assert [l["designation"] for l in data["lignes"]] == [
        "001295 Merguez veritable", "001295 Merguez veritable", "001296 Saucisse cocktail"]

    # format complet restauré + post-traitement des dates conservé
    l0 = data["lignes"][0]
    assert set(ocr_bl._SCHEMA["properties"]["lignes"]["items"]["required"]) <= set(l0)
    assert l0["confiance"] == "haute"
    assert l0["dlc"] == "2026-06-18"
    assert data["lignes"][1]["dlc"] == "2026-06-25"
    assert data["_meta"]["pages"] == 2
    assert data["_meta"]["consigne_fournisseur"] == "saveurs"
    assert data["_meta"]["tokens_sortie"] == 1000


def test_elivia_redresse_et_page_unique(faux):
    f = faux({1: {"f": "Elivia", "bl": "01456458", "date": "03/08/2026", "L": [
        _ligne("BATEAU PAD BOVIN L", "26/08/2026", 8.253, l="AL60046992", pu=13.35),
    ]}})
    data = ocr_bl.extraire_bl([_jpeg(40, 20)], "ELIVIA SELVI ALENCON")

    assert len(f.appels) == 1
    assert "PAGE" not in f.appels[0]["texte"]          # pas de découpage pour 1 page
    assert "ELIVIA / SELVI" in f.appels[0]["texte"]
    import base64
    img = Image.open(io.BytesIO(base64.b64decode(f.appels[0]["images"][0]["source"]["data"])))
    assert img.size == (20, 40)                         # pivotée de 90°
    assert data["lignes"][0]["numero_lot"] == "AL60046992"


def test_fournisseur_inconnu_sans_consigne_ni_rotation(faux):
    f = faux({1: {"f": None, "bl": None, "date": None, "L": [_ligne("LONGE PORC", "16/07/26", 26.39)]}})
    ocr_bl.extraire_bl([_jpeg(40, 20)], "Cooperl")

    texte = f.appels[0]["texte"]
    assert "CONSIGNES SPÉCIFIQUES" not in texte
    import base64
    img = Image.open(io.BytesIO(base64.b64decode(f.appels[0]["images"][0]["source"]["data"])))
    assert img.size == (40, 20)


# ---------------------------------------------------------------------------
# Décalage de lignes en changement de page + corrections prix (banc 04/12/2026,
# BL Saveurs 0777668 photographié : la sous-ligne « lot dlc » orpheline en haut
# de la page 2 était donnée au 1er article, puis tout glissait d'un cran).
# ---------------------------------------------------------------------------

def _art(d, kg, pu, mt, dlc=None, kd=None, q=1, u="kg"):
    return {"d": d, "r": None, "l": None, "dlc": dlc, "dluo": None, "kg": kg, "q": q,
            "pu": pu, "u": u, "mt": mt, "kd": kd, "c": "h"}


def test_dlc_decalees_en_haut_de_page_sont_realignees(faux):
    faux({
        1: {"f": "Saveurs", "bl": "0777668", "date": "04/12/2026", "L": [
            _art("005139 Quiche lorraine", 1.44, 14.9, 14.9, u="piece"),   # dlc en page 2
        ]},
        2: {"f": None, "bl": None, "date": None, "L": [
            # le modèle a donné la sous-ligne orpheline (1,440 kg) au pâté, etc.
            _art("006659 Pate tete", 2.5, 8.95, 22.38, dlc="19/12/26", kd=1.44),
            _art("006836 Puree", 14.328, 7.85, 112.47, dlc="17/12/26", kd=2.5, q=4),
            _art("011920 Francfort", 8.232, 10.12, 83.31, dlc="14/12/26", kd=14.328, q=4),
        ]},
    })
    data = ocr_bl.extraire_bl([_jpeg(), _jpeg()], "Saveurs d'Antoine")
    dlc = {l["designation"]: l["dlc"] for l in data["lignes"]}
    assert len(data["lignes"]) == 4
    assert dlc["005139 Quiche lorraine"] == "2026-12-19"     # orpheline rendue à la quiche
    assert dlc["006659 Pate tete"] == "2026-12-17"
    assert dlc["006836 Puree"] == "2026-12-14"
    francfort = data["lignes"][-1]
    assert francfort["dlc"] is None and francfort["dlc_suspecte"]  # sa DLC n'a pas été lue
    assert data["lignes"][1]["dlc_suspecte"] and "réalignée" in data["lignes"][1]["alerte"]
    # poids et prix (lus sur la ligne de l'article) intacts
    assert [l["poids_kg"] for l in data["lignes"]] == [1.44, 2.5, 14.328, 8.232]
    assert not any(l["prix_suspect"] for l in data["lignes"])


def test_suite_sans_prix_completee_sur_article_precedent(faux):
    faux({
        1: {"f": "Saveurs", "bl": "1", "date": "04/12/2026", "L": [
            _art("005139 Quiche lorraine", 1.44, 14.9, 14.9, u="piece")]},
        2: {"f": None, "bl": None, "date": None, "L": [
            _art("(suite)", 1.44, None, None, dlc="19/12/26", kd=1.44),
            _art("006659 Pate tete", 2.5, 8.95, 22.38, dlc="17/12/26", kd=2.5)]},
    })
    data = ocr_bl.extraire_bl([_jpeg(), _jpeg()], "Saveurs d'Antoine")
    assert [(l["designation"], l["dlc"]) for l in data["lignes"]] == [
        ("005139 Quiche lorraine", "2026-12-19"), ("006659 Pate tete", "2026-12-17")]


def _controle(*lignes):
    groupe = [ocr_bl._depuis_compact({"L": [l]})["lignes"][0] for l in lignes]
    ocr_bl._controler_prix_article(groupe)
    return groupe


def test_correction_unite_piece():
    l, = _controle(_art("Cordon bleu", 2.7, 14.95, 44.85, q=3, u="kg"))
    assert (l["unite_prix"], l["prix_suspect"]) == ("piece", False)
    assert "pièce" in l["alerte_prix"]


def test_correction_poids_depuis_montant():
    l, = _controle(_art("Boudin blanc", 4.529, 9.3, 42.71, kd=4.592))  # chiffres inversés
    assert (l["poids_kg"], l["prix_suspect"]) == (4.592, False)
    assert "4.529" in l["alerte_prix"]
    l, = _controle(_art("Boudin blanc", 4.529, 9.3, 42.71))           # sans sous-ligne
    assert l["poids_kg"] == 4.592


def test_pas_de_correction_si_poids_sans_rapport():
    l, = _controle(_art("Boudin blanc", 1.2, 9.3, 42.71))
    assert l["poids_kg"] == 1.2 and l["prix_suspect"] is True


def test_lots_multiples_controles_sur_le_cumul():
    g = _controle(_art("Merguez", 2.0, 10.0, 45.0, kd=2.0),
                  _art("Merguez", 2.5, 10.0, None, kd=2.5))
    assert not any(l["prix_suspect"] or l["alerte_prix"] for l in g)


def test_ligne_coherente_inchangee():
    l, = _controle(_art("Merguez", 2.32, 13.2, 30.62, kd=2.32))
    assert (l["poids_kg"], l["prix_suspect"], l["alerte_prix"]) == (2.32, False, None)


def test_article_coupe_par_la_page_sans_dlc_signale(faux):
    faux({
        1: {"f": "Saveurs", "bl": "1", "date": "04/12/2026", "L": [
            _art("004705 Confit canard", 1.25, 5.35, 26.75, dlc="24/03/27", kd=1.25, q=5, u="piece"),
            _art("005139 Quiche lorraine", 1.44, 14.9, 14.9, u="piece")]},
        2: {"f": None, "bl": None, "date": None, "L": [   # sous-ligne orpheline non lue
            _art("006659 Pate tete", 2.5, 8.95, 22.38, dlc="17/12/26", kd=2.5)]},
    })
    data = ocr_bl.extraire_bl([_jpeg(), _jpeg()], "Saveurs d'Antoine")
    quiche = data["lignes"][1]
    assert quiche["dlc"] is None and quiche["dlc_suspecte"] and "à saisir" in quiche["alerte"]
    assert not data["lignes"][2]["dlc_suspecte"]


def test_ligne_repetee_vide_retiree():
    a = ocr_bl._depuis_compact({"L": [
        _art("006224 Museau", 1.834, 6.99, 12.82, dlc="24/12/26", kd=1.834),
        _art("006224 Museau", 1.834, None, None)]})["lignes"]
    assert len(ocr_bl._retirer_doublons(a)) == 1


def test_derniere_sous_ligne_sur_ligne_en_trop(faux):
    faux({1: {"f": "Saveurs", "bl": "1", "date": "04/12/2026", "L": [
        _art("018384 Pyramide", 1.993, 21.65, 43.15, dlc="11/12/26", kd=1.2),
        _art("006224 Museau", 1.834, 6.99, 12.82, dlc="18/12/26", kd=1.993),
        _art("(suite)", 1.834, None, None, dlc="24/12/26", kd=1.834)]}})
    data = ocr_bl.extraire_bl([_jpeg()], "Saveurs d'Antoine")
    assert [(l["designation"], l["dlc"]) for l in data["lignes"]] == [
        ("018384 Pyramide", "2026-12-18"), ("006224 Museau", "2026-12-24")]


def test_ecart_qui_n_est_pas_une_faute_de_lecture_non_corrige():
    # Dipsa : montant avant remise (140,72) vs P.U. Net 13,9488 × 8,676 kg
    l, = _controle(_art("JAMBON ROSTELLO", 8.676, 13.9488, 140.72))
    assert l["poids_kg"] == 8.676 and l["prix_suspect"] is True
