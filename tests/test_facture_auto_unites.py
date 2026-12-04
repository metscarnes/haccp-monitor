"""
test_facture_auto_unites.py — Audit 04/12/2026 : facture auto à la clôture de réception.

Symptôme : en ouvrant la facture créée à la clôture, des lignes sont en litige
et l'écart HT est énorme alors que le total BL est juste.
Cause : le prix de la COMMANDE est enregistré dans l'unité de commande (colis,
pièce) alors que la facture compare dans l'unité du prix du BL (souvent le kg).
"""
import pytest


async def _setup(client, db, *, format_prix="kg", prix_cat=9.30, qte_par_colis=None,
                 poids_unitaire_kg=None, unite_cmd="colis", prix_cmd=None, qte_cmd=2,
                 lots=((4.592, 2),), prix_bl=9.30, unite_bl="kg"):
    await db.execute("INSERT OR IGNORE INTO personnel (id, boutique_id, prenom, actif) VALUES (1, 1, 'T', 1)")
    await db.commit()
    f = (await client.post("/api/achats/fournisseurs", json={"nom": "Saveurs d'Antoine"})).json()["id"]
    r = await client.post("/api/achats/catalogue", json={
        "fournisseur_id": f, "code_article": "000033", "designation": "Boudin blanc BQT",
        "prix_achat_ht": prix_cat, "format_prix": format_prix, "famille": "Charcuterie",
        "qte_par_colis": qte_par_colis, "poids_unitaire_kg": poids_unitaire_kg,
    })
    assert r.status_code in (200, 201), r.text
    cat = r.json()["id"]
    c = (await client.post("/api/achats/commandes", json={"fournisseur_id": f, "lignes": [{
        "catalogue_fournisseur_id": cat, "code_article": "000033", "designation": "Boudin blanc BQT",
        "prix_unitaire_ht": prix_cmd, "quantite_commandee": qte_cmd, "unite": unite_cmd}]})).json()["id"]
    cur = await db.execute(
        "INSERT INTO receptions (personnel_id, heure_reception, fournisseur_principal_id, statut) "
        "VALUES (1, '08:00', ?, 'en_cours')", (f,))
    rec = cur.lastrowid
    for poids, nb in lots:
        await db.execute(
            """INSERT INTO reception_lignes (reception_id, catalogue_fournisseur_id, poids_kg,
                   prix_unitaire_ht, unite_prix, nb_colis, statut, conforme)
               VALUES (?, ?, ?, ?, ?, ?, 'complet', 1)""", (rec, cat, poids, prix_bl, unite_bl, nb))
    await db.commit()
    await client.post("/api/achats/commande_receptions_mapping", json={"commande_id": c, "reception_id": rec})
    r = await client.put(f"/api/receptions/{rec}/cloturer", json={})
    assert r.status_code == 200, r.text
    fac_id = r.json()["facture_auto"]["facture_id"]
    return (await client.get(f"/api/achats/factures/{fac_id}")).json()


@pytest.mark.anyio
async def test_prix_kg_commande_en_colis(app_client, db):
    # 9,30 €/kg, colis de 2,25 kg → commande à 20,925 €/colis ; BL au kg, juste.
    fac = await _setup(app_client, db, qte_par_colis=1, poids_unitaire_kg=2.25, prix_cmd=20.925)
    l = fac["lignes"][0]
    assert l["statut_ligne"] == "ok", l
    assert fac["statut"] != "litige"
    assert l["montant_facture_ht"] == pytest.approx(42.71)
    assert l["prix_commande_ht"] == pytest.approx(9.30)
    assert abs(fac["ecart_total_ht"]) < 0.05, fac["ecart_total_ht"]


@pytest.mark.anyio
async def test_prix_piece_commande_en_colis_plusieurs_lots(app_client, db):
    # 4 €/pièce, colis de 6 pièces → 24 €/colis, 2 colis commandés = 12 pièces ;
    # livré en 2 lots (8 + 4 pièces), prix BL à la pièce.
    fac = await _setup(app_client, db, format_prix="piece", prix_cat=4.0, qte_par_colis=6,
                       poids_unitaire_kg=0.2, prix_cmd=24.0, lots=((1.6, 8), (0.8, 4)),
                       prix_bl=4.0, unite_bl="piece")
    assert all(l["statut_ligne"] == "ok" for l in fac["lignes"]), fac["lignes"]
    assert sum(l["montant_facture_ht"] for l in fac["lignes"]) == pytest.approx(48.0)
    assert abs(fac["ecart_total_ht"]) < 0.05, fac["ecart_total_ht"]


@pytest.mark.anyio
async def test_vraie_hausse_de_prix_reste_visible(app_client, db):
    # BL à 10,50 €/kg alors que la commande était à 9,30 €/kg (en colis) : écart réel.
    fac = await _setup(app_client, db, qte_par_colis=1, poids_unitaire_kg=2.25, prix_cmd=20.925,
                       prix_bl=10.50)
    l = fac["lignes"][0]
    assert l["prix_commande_ht"] == pytest.approx(9.30)
    assert l["ecart_montant_ht"] == pytest.approx(round(4.592 * 10.5, 2) - round(4.592 * 9.3, 2))


@pytest.mark.anyio
async def test_article_hors_commande_sans_faux_ecart(app_client, db):
    # Réception SANS commande : aucun prix de référence → pas d'écart HT
    # (avant : écart = tout le montant de chaque ligne).
    await db.execute("INSERT OR IGNORE INTO personnel (id, boutique_id, prenom, actif) VALUES (1, 1, 'T', 1)")
    await db.commit()
    f = (await app_client.post("/api/achats/fournisseurs", json={"nom": "Dipsa"})).json()["id"]
    cat = (await app_client.post("/api/achats/catalogue", json={
        "fournisseur_id": f, "code_article": "070113", "designation": "Jambon serrano",
        "prix_achat_ht": 10.0, "format_prix": "kg", "famille": "Charcuterie"})).json()["id"]
    cur = await db.execute(
        "INSERT INTO receptions (personnel_id, heure_reception, fournisseur_principal_id, statut) "
        "VALUES (1, '08:00', ?, 'en_cours')", (f,))
    rec = cur.lastrowid
    await db.execute(
        """INSERT INTO reception_lignes (reception_id, catalogue_fournisseur_id, poids_kg,
               prix_unitaire_ht, unite_prix, statut, conforme)
           VALUES (?, ?, 4.89, 10.0, 'kg', 'complet', 1)""", (rec, cat))
    await db.commit()
    r = await app_client.put(f"/api/receptions/{rec}/cloturer", json={})
    fac = (await app_client.get(f"/api/achats/factures/{r.json()['facture_auto']['facture_id']}")).json()
    l = fac["lignes"][0]
    assert l["montant_facture_ht"] == pytest.approx(48.90)
    assert l["ecart_montant_ht"] == 0 and l["statut_ligne"] == "ok"
    assert fac["ecart_total_ht"] == 0
    # une modification de la ligne ne fait pas revenir le faux écart
    r = await app_client.put(f"/api/achats/factures/{fac['id']}/lignes/{l['id']}",
                             json={"poids_facture_kg": 5.0})
    assert r.status_code == 200, r.text
    assert r.json()["ecart_montant_ht"] == 0
