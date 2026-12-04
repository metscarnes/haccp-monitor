"""
test_unite_bl_catalogue.py — Unité du BL ≠ configuration du catalogue (04/12/2026).

Ex. Cordon bleu configuré au kg au catalogue, facturé par Saveurs à la barquette
(3 × 14,95 € = 44,85 €). À la fin de la réception on PROPOSE de passer l'article
à la pièce, seulement si le montant imprimé sur le BL le prouve.
"""
import pytest


async def _reception(client, db, *, format_prix="kg", prix_cat=30.10, poids_unitaire_kg=None,
                     prix_bl=14.95, unite_bl="piece", nb=3, poids=2.7, montant_bl=44.85):
    await db.execute("INSERT OR IGNORE INTO personnel (id, boutique_id, prenom, actif) VALUES (1, 1, 'T', 1)")
    await db.commit()
    f = (await client.post("/api/achats/fournisseurs", json={"nom": "Saveurs d'Antoine"})).json()["id"]
    cat = (await client.post("/api/achats/catalogue", json={
        "fournisseur_id": f, "code_article": "009300", "designation": "Cordon bleu comte",
        "prix_achat_ht": prix_cat, "format_prix": format_prix, "famille": "Traiteur",
        "poids_unitaire_kg": poids_unitaire_kg})).json()["id"]
    cur = await db.execute(
        "INSERT INTO receptions (personnel_id, heure_reception, fournisseur_principal_id, statut) "
        "VALUES (1, '08:00', ?, 'en_cours')", (f,))
    rec = cur.lastrowid
    await db.commit()
    # Ligne créée par l'API, comme l'écran de réception (montant_bl_ht compris)
    r = await client.post(f"/api/receptions/{rec}/lignes", json={
        "catalogue_fournisseur_id": cat, "designation_libre": "Cordon bleu comte",
        "numero_lot": "L1", "dlc": "2026-12-16", "poids_kg": poids,
        "prix_unitaire_ht": prix_bl, "unite_prix": unite_bl, "nb_colis": nb,
        "montant_bl_ht": montant_bl, "temperature_reception": 2.0})
    assert r.status_code in (200, 201), r.text
    r = await client.put(f"/api/receptions/{rec}/cloturer", json={})
    assert r.status_code == 200, r.text
    return rec, cat


@pytest.mark.anyio
async def test_proposition_prouvee_puis_changement(app_client, db):
    rec, cat = await _reception(app_client, db)
    props = (await app_client.get(f"/api/achats/catalogue/ecarts-unite/{rec}")).json()["propositions"]
    assert len(props) == 1
    p = props[0]
    assert (p["format_actuel"], p["unite_bl"], p["prix_bl"]) == ("kg", "piece", 14.95)
    assert "3 × 14.95 € = 44.85 €" in p["preuve"]
    assert p["poids_piece_constate"] == 0.9           # 2,7 kg / 3 barquettes
    # Aucune fausse « hausse à 14,95 €/kg » dans le bandeau des prix
    ecarts = (await app_client.get(f"/api/achats/catalogue/ecarts-prix/{rec}")).json()["ecarts"]
    assert all(e["prix_constate"] != 14.95 for e in ecarts)

    # Passer à la pièce sans poids d'une pièce : refusé (le €/kg serait perdu)
    r = await app_client.post(f"/api/achats/catalogue/{cat}/changer-unite",
                              json={"format_prix": "piece", "prix_achat_ht": 14.95, "reception_id": rec})
    assert r.status_code == 400
    r = await app_client.post(f"/api/achats/catalogue/{cat}/changer-unite",
                              json={"format_prix": "piece", "prix_achat_ht": 14.95,
                                    "poids_unitaire_kg": 0.9, "reception_id": rec})
    assert r.status_code == 200, r.text
    art = (await db.execute_fetchall(
        "SELECT format_prix, prix_achat_ht, poids_unitaire_kg FROM catalogue_fournisseur WHERE id = ?", (cat,)))[0]
    assert tuple(art) == ("piece", 14.95, 0.9)
    # Plus rien à proposer
    props = (await app_client.get(f"/api/achats/catalogue/ecarts-unite/{rec}")).json()["propositions"]
    assert props == []


@pytest.mark.anyio
async def test_pas_de_proposition_si_le_bl_ne_le_prouve_pas(app_client, db):
    # L'OCR a lu « pièce » mais le montant colle avec prix × POIDS : erreur de lecture.
    rec, _ = await _reception(app_client, db, prix_bl=14.95, montant_bl=round(2.7 * 14.95, 2))
    assert (await app_client.get(f"/api/achats/catalogue/ecarts-unite/{rec}")).json()["propositions"] == []


@pytest.mark.anyio
async def test_ne_plus_me_demander(app_client, db):
    rec, cat = await _reception(app_client, db)
    r = await app_client.post(f"/api/achats/catalogue/{cat}/ignorer-unite", json={"unite": "piece"})
    assert r.status_code == 200
    assert (await app_client.get(f"/api/achats/catalogue/ecarts-unite/{rec}")).json()["propositions"] == []


@pytest.mark.anyio
async def test_hausse_reelle_lue_a_la_piece_convertie_au_kg(app_client, db):
    # Catalogue 9,30 €/kg, pièce de 0,9 kg ; BL 10,00 €/pièce = 11,11 €/kg :
    # la hausse est proposée EN €/kg (unité du catalogue), pas 10,00 €/kg.
    rec, cat = await _reception(app_client, db, prix_cat=9.30, poids_unitaire_kg=0.9,
                                prix_bl=10.0, nb=3, poids=2.7, montant_bl=30.0)
    r = await app_client.post(f"/api/achats/catalogue/{cat}/ignorer-unite", json={"unite": "piece"})
    ecarts = (await app_client.get(f"/api/achats/catalogue/ecarts-prix/{rec}")).json()["ecarts"]
    assert len(ecarts) == 1
    assert ecarts[0]["prix_constate"] == pytest.approx(11.1111, abs=1e-3)
    assert ecarts[0]["prix_kg_constate"] == pytest.approx(11.1111, abs=1e-3)
