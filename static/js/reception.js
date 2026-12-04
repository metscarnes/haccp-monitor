'use strict';
/* ============================================================
   reception.js — Module Réception marchandises (wizard v2)
   Au Comptoir des Lilas — Mets Carnés Holding

   Flux : Personnel → Camion → Photo BL / Fournisseur
          → Produits (boucle) → Récap & Clôture → Confirmation
   ============================================================ */

// ── Références DOM ─────────────────────────────────────────
const elHorloge        = document.getElementById('rec-horloge');
const elBtnRetour      = document.getElementById('rec-btn-retour');
const elProgress       = document.getElementById('rec-progress');
const elBandeau        = document.getElementById('rec-bandeau');
const DOTS             = [0,1,2,3,4].map(i => document.getElementById(`dot-${i}`));

const elStep0          = document.getElementById('rec-step-0');
const elStep1          = document.getElementById('rec-step-1');
const elStep2          = document.getElementById('rec-step-2');
const elStep3          = document.getElementById('rec-step-3');
const elStep4          = document.getElementById('rec-step-4');
const elStepConfirm    = document.getElementById('rec-step-confirm');
const STEPS            = [elStep0, elStep1, elStep2, elStep3, elStep4, elStepConfirm];

// Si retour depuis pcr01.html, masquer step-0 immédiatement pour éviter le
// flash de l'écran sélection opérateur avant que restaurerDepuisPcr01()
// ne saute à l'étape 4 (init() awaite plusieurs référentiels avant).
if (sessionStorage.getItem('haccp_rec_state') && elStep0) {
  elStep0.classList.remove('actif');
}

// Étape 0
const elPersonnelGrille   = document.getElementById('rec-personnel-grille');
const elChargementPerso   = document.getElementById('rec-chargement-personnel');
// Bandeau « réception non terminée »
const elRepriseBandeau    = document.getElementById('rec-reprise-bandeau');

// Étape 1
const elDateReception     = document.getElementById('rec-date-reception');
const elHeure             = document.getElementById('rec-heure');
const elTempCamion        = document.getElementById('rec-temp-camion');
const elPropreteOk        = document.getElementById('rec-proprete-ok');
const elPropreteNc        = document.getElementById('rec-proprete-nc');
const elCamionBadge       = document.getElementById('rec-camion-badge');
const elBtnCamionSuivant  = document.getElementById('rec-btn-camion-suivant');

// Overlay aperçu photo BL
const elPhotoPreviewOverlay = document.getElementById('rec-photo-preview-overlay');
const elPhotoPreviewImg     = document.getElementById('rec-photo-preview-img');
const elPhotoPreviewClose   = document.getElementById('rec-photo-preview-close');
if (elPhotoPreviewClose) {
  elPhotoPreviewClose.addEventListener('click', () => { elPhotoPreviewOverlay.hidden = true; });
}
if (elPhotoPreviewOverlay) {
  elPhotoPreviewOverlay.addEventListener('click', e => {
    if (e.target === elPhotoPreviewOverlay) elPhotoPreviewOverlay.hidden = true;
  });
}
function ouvrirApercuPhoto(url) {
  elPhotoPreviewImg.src = url;
  elPhotoPreviewOverlay.hidden = false;
}

// ── Fenêtre flottante BL (non-modale, déplaçable / zoomable / redimensionnable) ──
const elBlFlottant       = document.getElementById('rec-bl-flottant');
const elBlBarre          = document.getElementById('rec-bl-flottant-barre');
const elBlImg            = document.getElementById('rec-bl-flottant-img');
const elBlFermer         = document.getElementById('rec-bl-flottant-fermer');
const elBlZoomPlus       = document.getElementById('rec-bl-zoom-plus');
const elBlZoomMoins      = document.getElementById('rec-bl-zoom-moins');
const elBlResize         = document.getElementById('rec-bl-flottant-resize');
const elBlTourner        = document.getElementById('rec-bl-tourner');
let blZoom = 1;
let blRotation = 0;
let blPages = [];
let blPageIdx = 0;

function majNavBl() {
  const nav = document.getElementById('rec-bl-nav');
  if (!nav) return;
  if (blPages.length <= 1) { nav.hidden = true; return; }
  nav.hidden = false;
  const label = nav.querySelector('#rec-bl-nav-label');
  const prev  = nav.querySelector('#rec-bl-nav-prev');
  const next  = nav.querySelector('#rec-bl-nav-next');
  if (label) label.textContent = `${blPageIdx + 1} / ${blPages.length}`;
  if (prev)  prev.disabled  = blPageIdx === 0;
  if (next)  next.disabled  = blPageIdx === blPages.length - 1;
}

function ouvrirBlFlottant(url, allUrls) {
  if (!elBlFlottant) return;
  blPages   = allUrls && allUrls.length ? allUrls : [url];
  blPageIdx = 0;
  elBlImg.src = blPages[0];
  blZoom = 1;
  blRotation = 0;
  appliquerZoomBl();
  appliquerRotationBl();
  majNavBl();
  elBlFlottant.style.left = Math.max(8, (window.innerWidth - elBlFlottant.offsetWidth) / 2) + 'px';
  elBlFlottant.hidden = false;
}
function appliquerZoomBl() {
  // Zoom = largeur de l'image relative au corps (overflow auto permet de naviguer)
  elBlImg.style.width = (blZoom * 100) + '%';
}
function appliquerRotationBl() {
  elBlImg.style.transform = blRotation ? `rotate(${blRotation}deg)` : '';
}
if (elBlFermer)    elBlFermer.addEventListener('click', () => { elBlFlottant.hidden = true; });
if (elBlTourner)   elBlTourner.addEventListener('click', () => { blRotation = (blRotation + 90) % 360; appliquerRotationBl(); });
if (elBlZoomPlus)  elBlZoomPlus.addEventListener('click', () => { blZoom = Math.min(5, blZoom + 0.25); appliquerZoomBl(); });
if (elBlZoomMoins) elBlZoomMoins.addEventListener('click', () => { blZoom = Math.max(0.5, blZoom - 0.25); appliquerZoomBl(); });
document.getElementById('rec-bl-nav-prev')?.addEventListener('click', () => {
  if (blPageIdx > 0) { blPageIdx--; elBlImg.src = blPages[blPageIdx]; blRotation = 0; appliquerRotationBl(); majNavBl(); }
});
document.getElementById('rec-bl-nav-next')?.addEventListener('click', () => {
  if (blPageIdx < blPages.length - 1) { blPageIdx++; elBlImg.src = blPages[blPageIdx]; blRotation = 0; appliquerRotationBl(); majNavBl(); }
});

// Déplacement de la fenêtre via la barre de titre (souris + tactile)
function initDragBl() {
  if (!elBlBarre || !elBlFlottant) return;
  let startX, startY, startLeft, startTop, dragging = false;
  const onDown = (e) => {
    // ne pas déclencher le drag depuis les boutons d'action
    if (e.target.closest('.rec-bl-flottant-actions')) return;
    dragging = true;
    const p = e.touches ? e.touches[0] : e;
    startX = p.clientX; startY = p.clientY;
    const r = elBlFlottant.getBoundingClientRect();
    startLeft = r.left; startTop = r.top;
    e.preventDefault();
  };
  const onMove = (e) => {
    if (!dragging) return;
    const p = e.touches ? e.touches[0] : e;
    let nl = startLeft + (p.clientX - startX);
    let nt = startTop  + (p.clientY - startY);
    // garder la fenêtre dans le viewport
    nl = Math.max(0, Math.min(nl, window.innerWidth  - 60));
    nt = Math.max(0, Math.min(nt, window.innerHeight - 40));
    elBlFlottant.style.left = nl + 'px';
    elBlFlottant.style.top  = nt + 'px';
    e.preventDefault();
  };
  const onUp = () => { dragging = false; };
  elBlBarre.addEventListener('mousedown', onDown);
  elBlBarre.addEventListener('touchstart', onDown, { passive: false });
  document.addEventListener('mousemove', onMove);
  document.addEventListener('touchmove', onMove, { passive: false });
  document.addEventListener('mouseup', onUp);
  document.addEventListener('touchend', onUp);
}
// Redimensionnement via la poignée coin bas-droit
function initResizeBl() {
  if (!elBlResize || !elBlFlottant) return;
  let startX, startY, startW, startH, resizing = false;
  const onDown = (e) => {
    resizing = true;
    const p = e.touches ? e.touches[0] : e;
    startX = p.clientX; startY = p.clientY;
    const r = elBlFlottant.getBoundingClientRect();
    startW = r.width; startH = r.height;
    e.preventDefault(); e.stopPropagation();
  };
  const onMove = (e) => {
    if (!resizing) return;
    const p = e.touches ? e.touches[0] : e;
    elBlFlottant.style.width  = Math.max(240, startW + (p.clientX - startX)) + 'px';
    elBlFlottant.style.height = Math.max(220, startH + (p.clientY - startY)) + 'px';
    e.preventDefault();
  };
  const onUp = () => { resizing = false; };
  elBlResize.addEventListener('mousedown', onDown);
  elBlResize.addEventListener('touchstart', onDown, { passive: false });
  document.addEventListener('mousemove', onMove);
  document.addEventListener('touchmove', onMove, { passive: false });
  document.addEventListener('mouseup', onUp);
  document.addEventListener('touchend', onUp);
}
initDragBl();
initResizeBl();

// Étape 2
const elFournUnBtn        = document.getElementById('rec-fourn-un-btn');
const elFournMultiBtn     = document.getElementById('rec-fourn-multi-btn');
const elFournListe        = document.getElementById('rec-fourn-liste');
const elBtnAddFourn       = document.getElementById('rec-btn-add-fourn');
const elErreur2           = document.getElementById('rec-erreur-2');
const elBtnCreerFiche     = document.getElementById('rec-btn-creer-fiche');
// Legacy refs (kept pour compatibilité, pointent vers éléments vides)
const elFournResults      = document.getElementById('rec-fourn-results');
const elFournSelWrap      = document.getElementById('rec-fourn-sel-wrap');
const elFournSearchWrap   = document.getElementById('rec-fourn-search-wrap');

// Étape 3
const elFournProduitGroupe = document.getElementById('rec-fourn-produit-groupe');
const elFournProduitSel = document.getElementById('rec-fourn-produit-sel');
const elNbProduits        = document.getElementById('rec-nb-produits');
const elTotalBar          = document.getElementById('rec-total-bar');
const elTotalHt           = document.getElementById('rec-total-ht');
const elBtnAjouterBatch   = document.getElementById('rec-btn-ajouter-batch');
const elBatchAjoutWrap    = document.getElementById('rec-batch-ajout-wrap');
const elBatchAjoutSearch  = document.getElementById('rec-batch-ajout-search');
const elBatchAjoutResults = document.getElementById('rec-batch-ajout-results');
const elBtnLotsCommandeBatch  = document.getElementById('rec-btn-lots-commande-batch');
const elLotsCommandeHintBatch = document.getElementById('rec-lots-commande-hint-batch');
const elLignesListe       = document.getElementById('rec-lignes-liste');
const elProdSel           = document.getElementById('rec-produit-selectionne-wrap');
const elProdSelNom        = document.getElementById('rec-prod-sel-nom');
const elProdSelCode       = document.getElementById('rec-prod-sel-code');
const elBtnChangerProduit = document.getElementById('rec-btn-changer-produit');
const elProdSearchWrap    = document.getElementById('rec-produit-search-wrap');
const elProdSearch        = document.getElementById('rec-prod-search');
const elProdAutoComplete  = document.getElementById('rec-prod-autocomplete');
const elLot               = document.getElementById('rec-lot');
const elNumeroBl          = document.getElementById('rec-numero-bl');
const elBtnBlValider      = document.getElementById('rec-btn-bl-valider');
const elNumeroBlHint      = document.getElementById('rec-numero-bl-hint');
const elBtnPasLot         = document.getElementById('rec-btn-pas-lot');
const elBtnAnnulerLot     = document.getElementById('rec-btn-annuler-lot');
const elLotGenere         = document.getElementById('rec-lot-genere');
const elLotsSupp          = document.getElementById('rec-lots-supp');
const elBtnAddLot         = document.getElementById('rec-btn-add-lot');
const elLotsSuppHint      = document.getElementById('rec-lots-supp-hint');
const elBtnLotsCommande   = document.getElementById('rec-btn-lots-commande');
const elLotsCommandeHint  = document.getElementById('rec-lots-commande-hint');
const elOrigine           = document.getElementById('rec-origine');
const elOrigineToggle     = document.getElementById('rec-origine-toggle');
const elOrigineList       = document.getElementById('rec-origine-suggestions-list');
const elDlc               = document.getElementById('rec-dlc');
const elDlcBtn            = document.getElementById('rec-dlc-btn');
const elDluoBtn           = document.getElementById('rec-dluo-btn');
const elDlcLabelText      = document.getElementById('rec-dlc-label-text');
const elPh                = document.getElementById('rec-ph');
const elPhPlage           = document.getElementById('rec-ph-plage');
const elBtnAjouter        = document.getElementById('rec-btn-ajouter');
const elBtnEnregistrer    = document.getElementById('rec-btn-enregistrer');
const elBtnTerminer       = document.getElementById('rec-btn-terminer');

// Critères visuels
const CRITERES = ['couleur', 'consistance', 'exsudat', 'odeur'];

// Étape 4 — Récap
const elRecapCamionInfo   = document.getElementById('rec-recap-camion-info');
const elRecapCamionBadge  = document.getElementById('rec-recap-camion-badge');
const elConformiteGlobale = document.getElementById('rec-conformite-globale');
const elRecapLignes       = document.getElementById('rec-recap-lignes');
const elCommentaireNc     = document.getElementById('rec-commentaire-nc');
const elErreur4           = document.getElementById('rec-erreur-4');
const elBtnCloturer       = document.getElementById('rec-btn-cloturer');
const elBlocCreerCommande = document.getElementById('rec-bloc-creer-commande');
const elBtnCreerCommande  = document.getElementById('rec-btn-creer-commande');
const elCreerCmdStatut    = document.getElementById('rec-creer-cmd-statut');

// Substitution
const elSubstitutionCheck   = document.getElementById('rec-substitution-check');
const elSubstitutionWrap    = document.getElementById('rec-substitution-wrap');
const elSubstitutionSearch  = document.getElementById('rec-substitution-search');
const elSubstitutionResults = document.getElementById('rec-substitution-results');
const elSubstitutionSel     = document.getElementById('rec-substitution-sel');
const elSubstitutionSelNom  = document.getElementById('rec-substitution-sel-nom');
const elSubstitutionClear   = document.getElementById('rec-substitution-clear');

// Étape 4 — Procédure NC
const elNcProcedure       = document.getElementById('rec-nc-procedure');
const elNcStepA           = document.getElementById('rec-nc-step-a');
const elNcStepB           = document.getElementById('rec-nc-step-b');
const elNcProduitsCoeur   = document.getElementById('rec-nc-produits-coeur');
const elNcTousConformes   = document.getElementById('rec-nc-tous-conformes');
const elNcBtnASuivant     = document.getElementById('rec-nc-btn-a-suivant');
const elLivreurOui        = document.getElementById('rec-livreur-oui');
const elLivreurNon        = document.getElementById('rec-livreur-non');
const elNcBtnBSuivant     = document.getElementById('rec-nc-btn-b-suivant');
const elPcrDoneBadge      = document.getElementById('rec-pcr-done-badge');

// Confirmation
const elConfirmDetail     = document.getElementById('rec-confirm-detail');
const elConfirmBadge      = document.getElementById('rec-confirm-badge');
const elConfirmCountdown  = document.getElementById('rec-confirm-countdown');
const elBtnHub            = document.getElementById('rec-btn-hub');

// Dialog inactivité
const elDialogInactivite  = document.getElementById('rec-dialog-inactivite');
const elDialogContinuer   = document.getElementById('rec-dialog-continuer');
const elDialogQuitter     = document.getElementById('rec-dialog-quitter');

// Dialog "Même fournisseur ?"
const elDialogFourn       = document.getElementById('rec-dialog-fourn');
const elDialogFournTexte  = document.getElementById('rec-dlg-fourn-texte');
const elDialogFournOui    = document.getElementById('rec-dialog-fourn-oui');
const elDialogFournNon    = document.getElementById('rec-dialog-fourn-non');

// NC propreté camion — détails + photo
const elPropreteNcDetails    = document.getElementById('rec-proprete-nc-details');
const elPropreteCheckboxes   = document.querySelectorAll('#rec-proprete-nc-details input[type="checkbox"]');
const elPropretePhotoZone    = document.getElementById('rec-proprete-photo-zone');
const elPropretePhotoInput   = document.getElementById('rec-proprete-photo-input');
const elPropretePhotoIcone   = document.getElementById('rec-proprete-photo-icone');
const elPropretePhotoSous    = document.getElementById('rec-proprete-photo-sous');
const elPropretePhotoVignette = document.getElementById('rec-proprete-photo-vignette');

// Dialog "Accepter la livraison ?"
const elDialogLivraison      = document.getElementById('rec-dialog-livraison');
const elDialogLivraisonOui   = document.getElementById('rec-dialog-livraison-oui');
const elDialogLivraisonNon   = document.getElementById('rec-dialog-livraison-non');

// Dialog "Refus BL" (multi-BL : 1 photo + 1 fournisseur par BL)
const elDialogRefusBl        = document.getElementById('rec-dialog-refus-bl');
const elRefusBlListe         = document.getElementById('rec-refus-bl-liste');
const elRefusBlAdd           = document.getElementById('rec-refus-bl-add');
const elErreurRefusBl        = document.getElementById('rec-erreur-refus-bl');
const elDialogRefusAnnuler   = document.getElementById('rec-dialog-refus-annuler');
const elDialogRefusValider   = document.getElementById('rec-dialog-refus-valider');

// Badge verdict température temps réel (étape 3)
const elTempVerdict       = document.getElementById('rec-temp-verdict');


// ── État ───────────────────────────────────────────────────
let etape              = 0;
let personnelId        = null;
let personnelPrenom    = null;
let propreteCamion     = 'satisfaisant';
let photoBlFile        = null;
let photoBlObjectUrl   = null;
let fournisseurId      = null;
let receptionId        = null;
let dernierTempCamionEnvoye = null; // dernière temp camion envoyée au serveur
let lignesAjoutees     = [];      // [{id, produit_nom, conforme, motifs, temp, lot, produit_id, fournisseur_id}]
let produitSelectionne = null;    // objet produit complet
let criteres           = {};      // {couleur:1, consistance:1, exsudat:1, odeur:1}
let timerInactivite    = null;
let timerConfirmation  = null;
let debounceTimer      = null;
let tousProduits       = [];
let tousFournisseurs   = [];
let textesAide         = {};

// NC propreté camion state
let propreteProblemes  = [];      // labels des cases cochées
let propretePhotoFile  = null;    // photo du problème de propreté
// Refus livraison : liste des BL refusés (1 par fournisseur)
// [{photoFile, photoUrl, fournisseurId, fournisseurNom}]
let refusBlList        = [];

// NC procedure state
let ncProduits         = [];      // produits NC confirmés (après contrôle à cœur)
let ncProduitsInitiaux = [];      // produits NC initiaux (avant contrôle à cœur)
let ncCoeurResultats   = {};      // {ligne_id: {temp_coeur, conforme_apres_coeur}}
let livreurPresent     = null;    // true | false
let ncFicheIndex       = 0;       // index dans ncProduits pour PCR01

// Mode liste commande (étape 3 batch) : 1 carte par ligne de commande
let modeBatch          = false;   // true quand l'étape 3 affiche la liste commande
let batchLignes        = [];      // [{produit, dlcType, fournisseur, lotInterne, el, criteres, observations}]

// État formulaire produit
let dlcMode            = 'dlc';   // 'dlc' ou 'dluo'
let lotInterneGenere   = false;   // true quand lot interne auto-généré
let numeroBlValide     = '';      // n° BL enregistré sur la réception (préfixe lot interne)
let ligneEnEdition     = null;    // {id, index} — null = mode ajout
let fournisseurProduitSelected = null; // {id, nom} fournisseur sélectionné pour le produit courant
let dernierFournisseurProduit = null; // {id, nom} dernier fournisseur utilisé pour dialog
let substitutionArticle = null;       // {id, designation} article commandé livré en substitut (ou null)

// Lien commande
let commandeIds        = [];      // IDs des commandes liées (tableau)
let commandeLignes     = [];      // lignes de toutes les commandes liées pour pré-remplissage
let commandeLigneIdx   = 0;       // index de la ligne en cours de réception
let catalogueIdPrefill = null;    // catalogue_fournisseur_id de la ligne de commande pré-remplie
                                  // (propagé vers reception_lignes pour le suivi de stock par référence)
let dlcTypePrefill     = null;    // dlc_type du catalogue ('dlc'|'date_abattage'|'no_dlc')
let toutesCommandes    = [];      // cache de toutes les commandes disponibles
let catalogueBl        = [];      // articles catalogue du fournisseur BL (sans commande)


// ── Références DOM — Commande ──────────────────────────────
const elCmdNonBtn       = document.getElementById('rec-cmd-non-btn');
const elCmdOuiBtn       = document.getElementById('rec-cmd-oui-btn');
const elCmdSelZone      = document.getElementById('rec-commande-sel-zone');
const elCmdSelect       = null; // legacy — remplacé par la liste dynamique
const elCmdResume       = null; // legacy — remplacé par les résumés inline
const elCommandesListe  = document.getElementById('rec-commandes-liste');
const elBtnAddCommande  = document.getElementById('rec-btn-add-commande');

// ── Toggle "Lier à une commande" ───────────────────────────
if (elCmdNonBtn && elCmdOuiBtn) {
  elCmdNonBtn.addEventListener('click', () => {
    elCmdNonBtn.classList.add('ok-sel');
    elCmdOuiBtn.classList.remove('ok-sel');
    elCmdNonBtn.setAttribute('aria-pressed', 'true');
    elCmdOuiBtn.setAttribute('aria-pressed', 'false');
    elCmdSelZone.hidden = true;
    commandeIds = [];
    commandeLignes = [];
    if (elCommandesListe) elCommandesListe.innerHTML = '';
  });

  elCmdOuiBtn.addEventListener('click', async () => {
    elCmdOuiBtn.classList.add('ok-sel');
    elCmdNonBtn.classList.remove('ok-sel');
    elCmdOuiBtn.setAttribute('aria-pressed', 'true');
    elCmdNonBtn.setAttribute('aria-pressed', 'false');
    elCmdSelZone.hidden = false;
    await chargerCommandesDisponibles();
    if (elCommandesListe && elCommandesListe.children.length === 0) {
      ajouterLigneCommande();
    }
  });
}

if (elBtnAddCommande) {
  elBtnAddCommande.addEventListener('click', ajouterLigneCommande);
}

async function chargerCommandesDisponibles() {
  if (toutesCommandes.length) return; // déjà chargées
  try {
    const cmds = await apiFetch('/api/achats/commandes?statut=confirmee&limit=50&non_liee=true');
    const brouillons = await apiFetch('/api/achats/commandes?statut=brouillon&limit=50&non_liee=true');
    toutesCommandes = [...cmds, ...brouillons];
  } catch (e) {
    toutesCommandes = [];
  }
}

function ajouterLigneCommande() {
  if (!elCommandesListe) return;
  const rowIdx = elCommandesListe.children.length;
  const row = document.createElement('div');
  row.className = 'rec-commande-row';
  row.dataset.rowIdx = rowIdx;

  const selectEl = document.createElement('select');
  selectEl.className = 'rec-input rec-commande-row-select';
  selectEl.innerHTML = '<option value="">-- Sélectionnez une commande --</option>';
  const dejaChoisis = new Set(commandeIds.filter(Boolean));
  toutesCommandes.forEach(c => {
    if (dejaChoisis.has(c.id)) return;
    const opt = document.createElement('option');
    opt.value = c.id;
    opt.textContent = `${c.numero_commande} — ${c.fournisseur_nom} — ${fmtDate(c.date_commande)}`;
    selectEl.appendChild(opt);
  });
  if (!toutesCommandes.length) {
    selectEl.innerHTML = '<option value="">Aucune commande disponible</option>';
  }

  const resumeEl = document.createElement('div');
  resumeEl.className = 'rec-commande-resume';
  resumeEl.hidden = true;

  const removeBtn = document.createElement('button');
  removeBtn.type = 'button';
  removeBtn.className = 'rec-fourn-clear';
  removeBtn.setAttribute('aria-label', 'Supprimer cette commande');
  removeBtn.textContent = '✕';
  removeBtn.style.cssText = 'margin-left:.5rem;flex-shrink:0;';

  const selectWrap = document.createElement('div');
  selectWrap.style.cssText = 'display:flex;align-items:center;gap:.5rem;';
  selectWrap.appendChild(selectEl);
  selectWrap.appendChild(removeBtn);

  row.appendChild(selectWrap);
  row.appendChild(resumeEl);
  elCommandesListe.appendChild(row);

  selectEl.addEventListener('change', async () => {
    const id = parseInt(selectEl.value);
    if (!id) {
      commandeIds[rowIdx] = null;
      commandeLignes = construireLignesCommandes();
      resumeEl.hidden = true;
      resumeEl.innerHTML = '';
      // Vider le fournisseur du bloc BL correspondant
      viderFournisseurBloc(rowIdx);
      return;
    }
    commandeIds[rowIdx] = id;
    await afficherResumeCommande(id, resumeEl, rowIdx);
    commandeLignes = construireLignesCommandes();
  });

  removeBtn.addEventListener('click', () => {
    const idx = parseInt(row.dataset.rowIdx);
    commandeIds.splice(idx, 1);
    row.remove();
    // Renuméroter les rowIdx restants
    Array.from(elCommandesListe.children).forEach((r, i) => {
      r.dataset.rowIdx = i;
    });
    commandeLignes = construireLignesCommandes();
    // Supprimer le bloc BL correspondant (si ce n'est pas le bloc 0)
    if (idx > 0) {
      const bloc = document.getElementById(`rec-fourn-bloc-${idx}`);
      if (bloc) {
        fournisseursListe.splice(idx, 1);
        bloc.remove();
      }
    } else {
      // Pour le bloc 0, juste vider le fournisseur
      viderFournisseurBloc(0);
    }
    recalculerCatalogueBl();
    syncModeFournisseur();
    majSelectorFournisseur();
  });
}

// Reconstruit commandeLignes depuis toutes les commandes choisies.
// Chaque ligne porte le fournisseur de sa commande (pour rattacher le bon
// fournisseur au produit en mode multi-commandes).
function construireLignesCommandes() {
  const lignes = [];
  commandeIds.forEach(cid => {
    if (!cid) return;
    const cmd = toutesCommandes.find(c => c.id === cid);
    if (cmd && cmd.lignes) {
      cmd.lignes.forEach(l => {
        lignes.push({
          ...l,
          _fournisseur_id:  cmd.fournisseur_id || null,
          _fournisseur_nom: cmd.fournisseur_nom || null,
        });
      });
    }
  });
  return lignes;
}

async function afficherResumeCommande(id, resumeEl, rowIdx) {
  try {
    const cmd = await apiFetch(`/api/achats/commandes/${id}`);
    // Mettre à jour le cache de lignes sur l'objet commande
    const cached = toutesCommandes.find(c => c.id === id);
    if (cached) cached.lignes = cmd.lignes || [];
    commandeLignes = construireLignesCommandes();

    resumeEl.hidden = false;
    resumeEl.innerHTML = `
      <div class="rec-commande-resume-titre">
        📝 ${escHtml(cmd.numero_commande)} — ${escHtml(cmd.fournisseur_nom)}
        <span class="rec-commande-prefill-badge">Auto-remplissage activé</span>
        <button type="button" class="rec-cmd-delete-btn" data-cmd-id="${cmd.id}"
          data-cmd-num="${escHtml(cmd.numero_commande)}" data-cmd-fourn="${escHtml(cmd.fournisseur_nom)}"
          data-cmd-nb-lignes="${(cmd.lignes || []).length}"
          aria-label="Supprimer définitivement cette commande"
          title="Supprimer définitivement">🗑</button>
      </div>
      ${(cmd.lignes || []).map(l => `
        <div class="rec-commande-resume-ligne">
          <span><strong>${escHtml(l.code_article)}</strong> — ${escHtml(l.designation)}</span>
          <span>${l.quantite_commandee} ${l.unite}</span>
        </div>
      `).join('')}
    `;
    resumeEl.querySelector('.rec-cmd-delete-btn')?.addEventListener('click', (e) => {
      const btn = e.currentTarget;
      const rowEl = elCommandesListe?.children[rowIdx] || null;
      supprimerCommandeDefinitivement(
        parseInt(btn.dataset.cmdId),
        btn.dataset.cmdNum,
        btn.dataset.cmdFourn,
        parseInt(btn.dataset.cmdNbLignes),
        rowIdx,
        rowEl
      );
    });

    // Créer le bloc BL si nécessaire (rowIdx > 0 = nouveau bloc à injecter)
    if (rowIdx > 0 && !document.getElementById(`rec-fourn-bloc-${rowIdx}`)) {
      // S'assurer que fournisseursListe a l'entrée pour cet index
      while (fournisseursListe.length <= rowIdx) {
        fournisseursListe.push({ id: null, nom: '', photos: [] });
      }
      creerBlocFourn(rowIdx, false); // pas de bouton ✕ (géré par la liste commandes)
    }

    // Activer le mode multi-fournisseurs si plusieurs commandes
    syncModeFournisseur();

    // Auto-remplir le fournisseur du bloc BL correspondant
    if (cmd.fournisseur_id) {
      preRemplirFournisseurBloc(rowIdx, { id: cmd.fournisseur_id, nom: cmd.fournisseur_nom });
    }
  } catch(e) {
    resumeEl.innerHTML = '<div style="color:#991b1b;">Erreur de chargement de la commande</div>';
    resumeEl.hidden = false;
  }
}

// Fenêtre « mot de passe administrateur » (champ masqué) pour confirmer une
// action irréversible. `valider(motDePasse)` doit lever une Error dont le message
// s'affiche (ex. mot de passe incorrect) ; la fenêtre reste alors ouverte.
// Résout true si l'action a été validée, false si annulée.
function demanderMotDePasseAdmin(titre, texte, valider) {
  return new Promise(resolve => {
    const overlay = document.createElement('div');
    overlay.className = 'rec-dialog-overlay';
    overlay.setAttribute('role', 'dialog');
    overlay.setAttribute('aria-modal', 'true');
    overlay.innerHTML = `
      <div class="rec-dialog">
        <div class="rec-dialog-titre"></div>
        <div class="rec-dialog-texte" style="white-space:pre-line;"></div>
        <input type="password" class="rec-input" autocomplete="current-password"
               placeholder="Mot de passe administrateur" style="margin-top:.75rem;width:100%;">
        <div class="rec-erreur" hidden role="alert" style="margin-top:.5rem;"></div>
        <div class="rec-dialog-actions">
          <button type="button" class="rec-dialog-btn rec-dialog-btn-quitter">Annuler</button>
          <button type="button" class="rec-dialog-btn rec-dialog-btn-continuer">Supprimer</button>
        </div>
      </div>`;
    overlay.querySelector('.rec-dialog-titre').textContent = titre;
    overlay.querySelector('.rec-dialog-texte').textContent = texte;
    const inp    = overlay.querySelector('input');
    const err    = overlay.querySelector('.rec-erreur');
    const btnOk  = overlay.querySelector('.rec-dialog-btn-continuer');
    const btnNon = overlay.querySelector('.rec-dialog-btn-quitter');
    const fermer = (ok) => { overlay.remove(); resolve(ok); };

    btnNon.addEventListener('click', () => fermer(false));
    const confirmer = async () => {
      if (!inp.value) { inp.focus(); return; }
      btnOk.disabled = true; btnOk.textContent = '⏳';
      try {
        await valider(inp.value);
        fermer(true);
      } catch (e) {
        err.textContent = e.message;
        err.hidden = false;
        inp.value = '';
        inp.focus();
        btnOk.disabled = false; btnOk.textContent = 'Supprimer';
      }
    };
    btnOk.addEventListener('click', confirmer);
    inp.addEventListener('keydown', e => { if (e.key === 'Enter') confirmer(); });
    document.body.appendChild(overlay);
    inp.focus();
  });
}

async function supprimerCommandeDefinitivement(cmdId, cmdNum, cmdFourn, nbLignes, rowIdx, rowEl) {
  // Suppression irréversible depuis une tablette partagée : confirmée par le mot
  // de passe administrateur, vérifié par le serveur.
  const texte = `Supprimer définitivement la commande ${cmdNum} (${cmdFourn}) ?\n`
    + `${nbLignes} ligne${nbLignes > 1 ? 's seront supprimées' : ' sera supprimée'}. `
    + `Cette action est irréversible.\n\n`
    + `Pour simplement retirer la commande de cette réception, utilisez plutôt ✕.`;

  try {
    const ok = await demanderMotDePasseAdmin('Supprimer la commande', texte, async (mdp) => {
      const res = await fetch(`/api/achats/commandes/${cmdId}/supprimer-protege`, {
        method: 'POST',
        cache: 'no-store',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ password: mdp }),
      });
      if (!res.ok) {
        let detail = '';
        try { detail = (await res.json())?.detail || ''; } catch (_) {}
        throw new Error(detail || `Erreur ${res.status}`);
      }
    });
    if (!ok) return;

    // Retirer du state local
    commandeIds.splice(rowIdx, 1);
    // Retirer du cache
    const cacheIdx = toutesCommandes.findIndex(c => c.id === cmdId);
    if (cacheIdx !== -1) toutesCommandes.splice(cacheIdx, 1);

    // Supprimer la ligne DOM + renuméroter
    if (rowEl) {
      rowEl.remove();
      Array.from(elCommandesListe?.children || []).forEach((r, i) => { r.dataset.rowIdx = i; });
    }

    // Supprimer le bloc fournisseur correspondant
    if (rowIdx > 0) {
      const bloc = document.getElementById(`rec-fourn-bloc-${rowIdx}`);
      if (bloc) { fournisseursListe.splice(rowIdx, 1); bloc.remove(); }
    } else {
      viderFournisseurBloc(0);
    }

    commandeLignes = construireLignesCommandes();
    recalculerCatalogueBl();
    syncModeFournisseur();
    majSelectorFournisseur();

    // Toast discret
    const toast = document.createElement('div');
    toast.textContent = `Commande ${cmdNum} supprimée.`;
    toast.style.cssText = 'position:fixed;bottom:1.5rem;left:50%;transform:translateX(-50%);background:#1f2937;color:#fff;padding:.6rem 1.2rem;border-radius:.5rem;font-size:.875rem;z-index:9999;';
    document.body.appendChild(toast);
    setTimeout(() => toast.remove(), 3000);
  } catch(e) {
    const detail = e?.detail || e?.message || 'Erreur inconnue';
    alert(`Impossible de supprimer la commande : ${detail}`);
  }
}

// Pré-remplir le bloc fournisseur d'index idx avec les données {id, nom}
function preRemplirFournisseurBloc(idx, fourn) {
  fournisseursListe[idx] = fournisseursListe[idx] || { id: null, nom: '', photos: [] };
  fournisseursListe[idx].id  = fourn.id;
  fournisseursListe[idx].nom = fourn.nom;
  if (idx === 0) fournisseurId = fourn.id;
  if (fourn.id) chargerCatalogueBl(fourn.id);

  const selWrap    = document.getElementById(`rec-fourn-sel-wrap-${idx}`);
  const selNom     = document.getElementById(`rec-fourn-sel-nom-${idx}`);
  const searchWrap = document.getElementById(`rec-fourn-search-wrap-${idx}`);
  if (selWrap && selNom && searchWrap) {
    selNom.textContent = fourn.nom;
    selWrap.hidden     = false;
    searchWrap.hidden  = true;
  }
  majSelectorFournisseur();
}

// Vider le fournisseur d'un bloc BL
function viderFournisseurBloc(idx) {
  if (!fournisseursListe[idx]) return;
  fournisseursListe[idx].id  = null;
  fournisseursListe[idx].nom = '';
  if (idx === 0) fournisseurId = null;

  const selWrap    = document.getElementById(`rec-fourn-sel-wrap-${idx}`);
  const searchWrap = document.getElementById(`rec-fourn-search-wrap-${idx}`);
  const searchInp  = document.getElementById(`rec-fourn-search-${idx}`);
  if (selWrap) selWrap.hidden = true;
  if (searchWrap) searchWrap.hidden = false;
  if (searchInp) searchInp.value = '';
  majSelectorFournisseur();
}

// Synchronise le mode multi-fournisseurs selon le nombre de commandes liées
function syncModeFournisseur() {
  const nbCommandes = commandeIds.filter(Boolean).length;
  if (nbCommandes > 1 && !modeMultiFourn) {
    // Basculer en mode multi silencieusement
    modeMultiFourn = true;
    elFournMultiBtn.classList.add('ok-sel');
    elFournUnBtn.classList.remove('ok-sel');
    elFournMultiBtn.setAttribute('aria-pressed', 'true');
    elFournUnBtn.setAttribute('aria-pressed', 'false');
    elBtnAddFourn.hidden = false;
    const titre0 = document.getElementById('rec-fourn-bloc-titre-0');
    if (titre0) titre0.hidden = false;
    majSelectorFournisseur();
  } else if (nbCommandes <= 1 && modeMultiFourn) {
    // Repasser en mode simple si on revient à 1 commande
    modeMultiFourn = false;
    elFournUnBtn.classList.add('ok-sel');
    elFournMultiBtn.classList.remove('ok-sel');
    elFournUnBtn.setAttribute('aria-pressed', 'true');
    elFournMultiBtn.setAttribute('aria-pressed', 'false');
    elBtnAddFourn.hidden = true;
    const titre0 = document.getElementById('rec-fourn-bloc-titre-0');
    if (titre0) titre0.hidden = true;
    majSelectorFournisseur();
  }
}

function fmtDate(d) {
  if (!d) return '';
  return d.split('-').reverse().join('/');
}

function escHtml(s) {
  if (!s) return '';
  return String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');
}

// ── Horloge ────────────────────────────────────────────────
function majHorloge() {
  if (!elHorloge) return;
  elHorloge.textContent = new Date().toLocaleTimeString('fr-FR', {
    hour: '2-digit', minute: '2-digit',
  });
}
setInterval(majHorloge, 1000);
majHorloge();


// ── Inactivité ─────────────────────────────────────────────
const DELAI_INACTIVITE = 5 * 60 * 1000;

function resetInactivite() {
  if (elDialogInactivite && !elDialogInactivite.hidden) return;
  clearTimeout(timerInactivite);
  timerInactivite = setTimeout(() => {
    // En mode batch (commande liée / OCR), les cartes saisies (dont les articles
    // ajoutés hors commande) ne rejoignent lignesAjoutees qu'après le POST réussi
    // à la validation — avant ça elles n'existent qu'en mémoire dans batchLignes.
    // Ignorer ce cas ferait disparaître l'alerte d'inactivité pile quand il y a le
    // plus à perdre (toute une commande saisie mais jamais enregistrée).
    const travailEnCours = lignesAjoutees.length > 0 || (modeBatch && batchLignes.length > 0);
    if (travailEnCours && etape < 5) {
      elDialogInactivite.hidden = false;
    }
  }, DELAI_INACTIVITE);
}

document.addEventListener('click',      resetInactivite, true);
document.addEventListener('touchstart', resetInactivite, { passive: true, capture: true });
document.addEventListener('input',      resetInactivite, true);
resetInactivite();

// ── Compression photo navigateur ───────────────────────────
// Redimensionne à PHOTO_MAX_SIDE et ré-encode en JPEG avant l'upload.
// On envoie ~150-300 Ko au lieu de 3 Mo → upload quasi instantané sur la
// connexion distante (BL de réception : 1 à plusieurs photos par livraison).
const PHOTO_MAX_SIDE = 1280;
const PHOTO_QUALITE  = 0.8;
// BL : plus de définition, car la photo est lue par l'OCR (n° de lot, DLC en
// petits caractères) — même plafond que le serveur (BL_MAX_SIDE = 1920).
const BL_MAX_SIDE    = 1920;
const BL_QUALITE     = 0.85;

function compresserImage(file, maxSide = PHOTO_MAX_SIDE, qualite = PHOTO_QUALITE) {
  if (file.type === 'application/pdf' || file.name?.toLowerCase().endsWith('.pdf')) {
    return Promise.resolve(file);
  }
  return new Promise((resolve) => {
    const url = URL.createObjectURL(file);
    const img = new Image();
    img.onload = () => {
      URL.revokeObjectURL(url);
      let { width: w, height: h } = img;
      if (Math.max(w, h) > maxSide) {
        if (w >= h) { h = Math.round(h * maxSide / w); w = maxSide; }
        else        { w = Math.round(w * maxSide / h); h = maxSide; }
      }
      const canvas = document.createElement('canvas');
      canvas.width = w;
      canvas.height = h;
      canvas.getContext('2d').drawImage(img, 0, 0, w, h);
      canvas.toBlob(
        (blob) => resolve(blob
          ? new File([blob], (file.name || 'photo').replace(/\.[^.]+$/, '') + '.jpg',
                     { type: 'image/jpeg' })
          : file),               // fallback : si toBlob échoue, on garde l'original
        'image/jpeg',
        qualite,
      );
    };
    img.onerror = () => { URL.revokeObjectURL(url); resolve(file); };
    img.src = url;
  });
}

elDialogContinuer.addEventListener('click', () => {
  elDialogInactivite.hidden = true;
  resetInactivite();
});
elDialogQuitter.addEventListener('click', () => {
  window.location.href = '/hub.html';
});

// Dialog "Même fournisseur ?"
elDialogFournOui.addEventListener('click', () => {
  elDialogFourn.hidden = true;
  if (dernierFournisseurProduit) {
    fournisseurProduitSelected = { ...dernierFournisseurProduit };
    // Mettre à jour le sélecteur visible (mode multi) : match par id si dispo, sinon par nom
    if (modeMultiFourn && elFournProduitSel) {
      let idx = -1;
      if (dernierFournisseurProduit.id) {
        idx = fournisseursListe.findIndex(f => f.id === dernierFournisseurProduit.id);
      }
      if (idx < 0 && dernierFournisseurProduit.nom) {
        idx = fournisseursListe.findIndex(f => (f.nom || '') === dernierFournisseurProduit.nom);
      }
      if (idx >= 0) elFournProduitSel.value = idx;
    }
  }
});
elDialogFournNon.addEventListener('click', () => {
  elDialogFourn.hidden = true;
  fournisseurProduitSelected = null;
  if (elFournProduitSel) elFournProduitSel.value = '';
});


// ── Fetch helper ───────────────────────────────────────────
async function apiFetch(url, options = {}) {
  const res = await fetch(url, { cache: 'no-store', ...options });
  if (!res.ok) {
    const txt = await res.text().catch(() => '');
    throw new Error(`HTTP ${res.status} — ${txt || url}`);
  }
  return res.json();
}


// ── Navigation wizard ──────────────────────────────────────
function allerEtape(cible) {
  etape = cible;

  // STEPS: [step0, step1, step2, step3, step4, confirm] — indices 0..5
  // "confirm" est l'index 5 mais la numérotation logique est aussi 5
  const idx = Math.min(cible, STEPS.length - 1);

  STEPS.forEach((el, i) => {
    el.classList.remove('actif', 'gauche');
    if (i < idx)      el.classList.add('gauche');
    else if (i === idx) el.classList.add('actif');
  });

  // Progress dots : étapes 0-4 (cible 5 = confirm → cacher dots)
  const estConfirm = (cible >= 5);
  elProgress.hidden = estConfirm;
  if (!estConfirm) {
    DOTS.forEach((dot, i) => {
      dot.classList.remove('actif', 'complet');
      if (i < cible)      dot.classList.add('complet');
      else if (i === cible) dot.classList.add('actif');
    });
  }

  // Bandeau personnel
  elBandeau.hidden = (cible === 0 || estConfirm);
  if (cible > 0 && !estConfirm && personnelPrenom) {
    elBandeau.textContent = `👤 ${personnelPrenom}`;
  }

  // Bouton retour
  elBtnRetour.hidden = estConfirm;
}


// ── Retour ─────────────────────────────────────────────────
elBtnRetour.addEventListener('click', () => {
  if (etape === 0) {
    window.location.href = '/hub.html';
  } else if (etape === 3) {
    // Retour depuis produits : pas possible si fiche déjà créée → aller à étape 2
    allerEtape(2);
  } else if (etape <= 4) {
    allerEtape(etape - 1);
  }
});


// ── ÉTAPE 0 : Personnel ────────────────────────────────────
async function chargerPersonnel() {
  try {
    const liste = await apiFetch('/api/admin/personnel');
    elChargementPerso.remove();
    liste.forEach(p => {
      const nomComplet = [p.prenom, p.nom].filter(Boolean).join(' ');
      const btn = document.createElement('button');
      btn.className    = 'rec-btn-prenom';
      btn.textContent  = nomComplet;
      btn.dataset.id   = p.id;
      btn.dataset.prenom = nomComplet;
      btn.addEventListener('click', () => {
        personnelId     = p.id;
        personnelPrenom = nomComplet;
        // Initialiser date à aujourd'hui, heure par défaut 7h30
        const now = new Date();
        if (!elHeure.value) elHeure.value = '07:30';
        if (!elDateReception.value) {
          elDateReception.value = now.toISOString().slice(0, 10);
        }
        allerEtape(1);
      });
      elPersonnelGrille.appendChild(btn);
    });
    if (!liste.length) {
      elPersonnelGrille.innerHTML = '<div class="rec-chargement">Aucun personnel enregistré.</div>';
    }
  } catch {
    elChargementPerso.textContent = 'Impossible de charger le personnel.';
  }
}


// ── Reprise d'une réception non terminée ───────────────────
// Une fiche créée puis quittée sans clôture reste 'en_cours' : elle n'apparaît
// nulle part (ni stock, ni produits en attente) et piège la commande liée.
// Au chargement, on les liste TOUTES (pas seulement la plus récente) avec, pour
// chacune, « Reprendre » et « Abandonner ».
let receptionEnCours = null;   // fiche en cours de reprise {id, personnel_id, personnel_prenom, ...}

async function detecterReceptionEnCours() {
  let fiches = [];
  try {
    fiches = await apiFetch('/api/receptions/non-terminees');
  } catch {
    fiches = [];
  }
  if (!elRepriseBandeau) return;
  elRepriseBandeau.innerHTML = '';
  elRepriseBandeau.hidden = !fiches.length;
  fiches.forEach(f => elRepriseBandeau.appendChild(blocRepriseFiche(f)));
}

// Un bloc d'avertissement + boutons pour UNE fiche non terminée.
function blocRepriseFiche(fiche) {
  const bloc = document.createElement('div');
  bloc.className = 'rec-reprise';
  const dateTxt  = fmtDate(fiche.date_reception || '');
  const heureTxt = (fiche.heure_reception || '').slice(0, 5);
  const fourn    = fiche.fournisseur_nom ? ` — ${fiche.fournisseur_nom}` : '';
  const qui      = fiche.personnel_prenom ? ` (par ${fiche.personnel_prenom})` : '';
  const nb       = fiche.nb_lignes || 0;
  const nbBr     = fiche.nb_brouillon || 0;   // produits saisis pas encore validés

  const txt = document.createElement('div');
  txt.className = 'rec-reprise-txt';
  const quand = `⚠️ Réception du ${dateTxt}${heureTxt ? ' à ' + heureTxt : ''}${fourn}${qui}`;
  const detail = [];
  if (nb)   detail.push(`${nb} produit${nb > 1 ? 's' : ''} enregistré${nb > 1 ? 's' : ''}`);
  if (nbBr) detail.push(`${nbBr} produit${nbBr > 1 ? 's' : ''} en cours de saisie`);
  txt.textContent = detail.length
    ? `${quand} : non clôturée (${detail.join(', ')}). Reprenez-la pour la terminer : `
      + `rien n'entre au stock tant qu'elle n'est pas clôturée.`
    : `${quand} : démarrée mais aucun produit saisi. Reprenez-la pour continuer, `
      + `ou abandonnez-la pour débloquer la commande liée.`;

  const actions = document.createElement('div');
  actions.className = 'rec-reprise-actions';
  const btnRep = document.createElement('button');
  btnRep.type = 'button';
  btnRep.className = 'rec-toggle-btn ok-sel';
  btnRep.textContent = '↩︎ Reprendre la saisie';
  btnRep.addEventListener('click', () => reprendreReceptionEnCours(fiche, btnRep));
  actions.appendChild(btnRep);
  const btnAb = document.createElement('button');
  btnAb.type = 'button';
  btnAb.className = 'rec-toggle-btn';
  btnAb.textContent = '🗑 Abandonner';
  btnAb.addEventListener('click', () => abandonnerReceptionEnCours(fiche, bloc, btnAb));
  actions.appendChild(btnAb);

  bloc.appendChild(txt);
  bloc.appendChild(actions);
  return bloc;
}

async function reprendreReceptionEnCours(fiche, btn) {
  receptionEnCours = fiche;
  btn.disabled = true;
  try {
    const rec = await apiFetch(`/api/receptions/${receptionEnCours.id}`);

    // Restaurer l'état minimal du wizard pour pouvoir compléter + clôturer.
    receptionId     = rec.id;
    // Restaurer le n° BL déjà enregistré (préfixe des lots internes).
    if (rec.numero_bon_livraison && elNumeroBl) {
      elNumeroBl.value = rec.numero_bon_livraison;
      numeroBlValide   = rec.numero_bon_livraison;
      afficherHintBl(`✔ BL enregistré : ${rec.numero_bon_livraison}`, false);
    }
    personnelId     = rec.personnel_id || receptionEnCours.personnel_id;
    personnelPrenom = receptionEnCours.personnel_prenom || null;
    if (rec.temperature_camion !== null && rec.temperature_camion !== undefined) {
      elTempCamion.value = rec.temperature_camion;
      dernierTempCamionEnvoye = rec.temperature_camion;
    }
    propreteCamion = rec.proprete_camion || 'satisfaisant';
    if (rec.date_reception)  elDateReception.value = rec.date_reception;
    if (rec.heure_reception) elHeure.value = String(rec.heure_reception).slice(0, 5);

    // Fournisseur principal (+ son catalogue achats pour la recherche produit),
    // BL déjà enregistré (marqué envoyé), commandes liées.
    if (rec.fournisseur_principal_id || rec.fournisseur_nom) {
      preRemplirFournisseurBloc(0, {
        id:  rec.fournisseur_principal_id || null,
        nom: rec.fournisseur_nom || '',
      });
      if (rec.fournisseur_principal_id) await chargerCatalogueBl(rec.fournisseur_principal_id);
    }
    (rec.bls_supplementaires || []).forEach((b, i) => {
      fournisseursListe[i + 1] = { id: b.fournisseur_id || null, nom: b.fournisseur_nom || '', photos: [], envoye: true };
      if (b.fournisseur_id) chargerCatalogueBl(b.fournisseur_id);
    });
    commandeIds    = [...(rec.commande_ids || [])];
    commandesLiees = new Set(commandeIds);

    // Restaurer les lignes déjà saisies (avec leurs motifs de NC : la procédure
    // NC du récap en a besoin).
    lignesAjoutees = (rec.lignes || []).map(l => _ligneToLocal(l));

    elRepriseBandeau.hidden = true;

    // Fournisseur rattaché par défaut aux produits ajoutés (comme à la création).
    const f0 = fournisseursListe[0];
    if (f0 && (f0.id || (f0.nom || '').trim())) {
      fournisseurProduitSelected = { id: f0.id || null, nom: (f0.nom || '').trim() || null };
    }
    reinitFormProduit();
    majListeLignes();
    majSelectorFournisseur();
    majBlocOcr();

    const brouillon = rec.brouillon;
    if (brouillon && (brouillon.cartes || []).length) {
      // Liste commande / BL lu : on retrouve les cartes telles qu'elles étaient.
      restaurerBrouillonBatch(brouillon);
      if (brouillon.ocrFait && elOcrBloc) elOcrBloc.hidden = true;
    } else if (!lignesAjoutees.length && commandeIds.length) {
      // Rien de saisi mais une commande liée : on reconstruit la liste commande.
      commandeLignes = await chargerLignesCommandes(commandeIds);
      if (commandeLignes.length) entrerModeBatch(); else sortirModeBatch();
    } else {
      // Produits déjà validés : formulaire unitaire pour compléter puis clôturer.
      sortirModeBatch();
    }
    allerEtape(3);
    if (modeBatch) planifierSauvegardeBrouillon();
  } catch (e) {
    alert('Impossible de reprendre la réception : ' + e.message);
    receptionEnCours = null;
    btn.disabled = false;
  }
}

// Lignes des commandes liées (même forme que construireLignesCommandes), lues
// directement : à la reprise, la commande n'est plus dans la liste des
// commandes disponibles puisqu'elle est déjà rattachée à cette fiche.
async function chargerLignesCommandes(ids) {
  const lignes = [];
  for (const cid of ids.filter(Boolean)) {
    try {
      const cmd = await apiFetch(`/api/achats/commandes/${cid}`);
      if (!toutesCommandes.some(c => c.id === cid)) toutesCommandes.push(cmd);
      (cmd.lignes || []).forEach(l => lignes.push({
        ...l,
        _fournisseur_id:  cmd.fournisseur_id || null,
        _fournisseur_nom: cmd.fournisseur_nom || null,
      }));
      if (cmd.fournisseur_id) await chargerCatalogueBl(cmd.fournisseur_id);
    } catch (e) {
      console.warn('[haccp] Commande liée illisible :', cid, e);
    }
  }
  return lignes;
}

async function abandonnerReceptionEnCours(fiche, bloc, btn) {
  if (!confirm('Abandonner définitivement cette réception non terminée ? '
    + 'Les produits saisis seront supprimés et la commande liée redeviendra '
    + 'sélectionnable.')) return;
  btn.disabled = true;
  try {
    await apiFetch(`/api/receptions/${fiche.id}`, { method: 'DELETE' });
    bloc.remove();
    if (!elRepriseBandeau.children.length) elRepriseBandeau.hidden = true;
  } catch (e) {
    alert('Abandon impossible : ' + e.message);
    btn.disabled = false;
  }
}



// ── ÉTAPE 1 : Camion ───────────────────────────────────────
function camionEstChaud(tempMax) {
  // Si tempMax fourni : hors norme si temp camion > temp cible produit
  // Sinon (contexte global) : hors norme si >= 2°C (approximation)
  const t = parseFloat(elTempCamion.value);
  if (isNaN(t)) return false;
  if (tempMax !== undefined) return t > tempMax;
  return t >= 2;
}

function majBadgeCamion() {
  const temp = parseFloat(elTempCamion.value);
  const propreteOk = propreteCamion === 'satisfaisant';

  if (isNaN(temp)) {
    elCamionBadge.className = 'rec-badge neutre';
    elCamionBadge.textContent = '— Non évalué';
  } else if (!propreteOk) {
    elCamionBadge.className = 'rec-badge nc';
    elCamionBadge.textContent = '✗ Propreté non satisfaisante';
  } else {
    // La température camion ne crée PAS de NC à cette étape
    elCamionBadge.className = 'rec-badge conforme';
    elCamionBadge.textContent = '✓ Conforme';
  }
}

elTempCamion.addEventListener('input', majBadgeCamion);

elPropreteOk.addEventListener('click', () => {
  propreteCamion = 'satisfaisant';
  elPropreteOk.classList.add('ok-sel');
  elPropreteNc.classList.remove('nc-sel');
  elPropreteOk.setAttribute('aria-pressed', 'true');
  elPropreteNc.setAttribute('aria-pressed', 'false');
  if (elPropreteNcDetails) elPropreteNcDetails.hidden = true;
  majBadgeCamion();
});

elPropreteNc.addEventListener('click', () => {
  propreteCamion = 'non_satisfaisant';
  elPropreteNc.classList.add('nc-sel');
  elPropreteOk.classList.remove('ok-sel');
  elPropreteNc.setAttribute('aria-pressed', 'true');
  elPropreteOk.setAttribute('aria-pressed', 'false');
  if (elPropreteNcDetails) elPropreteNcDetails.hidden = false;
  majBadgeCamion();
});

elDateReception.addEventListener('input', () => {
  if (elDateReception.value) {
    elDateReception.classList.remove('rec-champ-invalide');
  }
});

elBtnCamionSuivant.addEventListener('click', async () => {
  if (!elDateReception.value) {
    elDateReception.classList.add('rec-champ-invalide');
    elDateReception.focus();
    return;
  }
  if (elTempCamion.value.trim() === '') {
    elTempCamion.focus();
    elTempCamion.reportValidity();
    return;
  }

  // NC propreté → valider le sous-formulaire puis afficher popup livraison
  if (propreteCamion === 'non_satisfaisant') {
    propreteProblemes = [...elPropreteCheckboxes]
      .filter(cb => cb.checked)
      .map(cb => cb.value);

    // Si rien n'est coché, la photo est obligatoire
    if (propreteProblemes.length === 0 && !propretePhotoFile) {
      elPropretePhotoZone.classList.add('photo-requise');
      elPropretePhotoZone.scrollIntoView({ behavior: 'smooth', block: 'center' });
      return;
    }
    elDialogLivraison.hidden = false;
    return;
  }

  // Si la fiche existe déjà et la temp a changé : propager aux lignes (recalcul conformité)
  await propagerTempCamionSiModifiee();

  allerEtape(2);
});

/**
 * Si une fiche est en cours et que la température camion a été modifiée
 * depuis la dernière sauvegarde serveur, propager le changement à toutes
 * les lignes pour recalculer leur conformité.
 */
async function propagerTempCamionSiModifiee() {
  if (!receptionId) return;
  const tempCourante = parseFloat(elTempCamion.value);
  const tempEffective = isNaN(tempCourante) ? null : tempCourante;
  if (tempEffective === dernierTempCamionEnvoye) return;

  try {
    const res = await apiFetch(`/api/receptions/${receptionId}/temperature-camion`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ temperature_camion: tempEffective }),
    });
    dernierTempCamionEnvoye = tempEffective;

    // Rafraîchir lignesAjoutees avec les nouveaux flags de conformité
    // (on patche en place pour préserver fournisseur_nom etc. côté local)
    if (res && Array.isArray(res.lignes)) {
      const parId = new Map(res.lignes.map(l => [l.id, l]));
      lignesAjoutees.forEach(local => {
        const fresh = parId.get(local.id);
        if (!fresh) return;
        local.conforme              = fresh.conforme;
        local.temperature_reception = fresh.temperature_reception;
        const motifs = [];
        if (fresh.temperature_conforme === 0) motifs.push('température');
        if (fresh.couleur_conforme     === 0) motifs.push('couleur');
        if (fresh.consistance_conforme === 0) motifs.push('consistance');
        if (fresh.exsudat_conforme     === 0) motifs.push('exsudat');
        if (fresh.odeur_conforme       === 0) motifs.push('odeur');
        if (fresh.ph_conforme          === 0) motifs.push('pH');
        local.motifs = motifs;
      });
      majListeLignes();
    }
  } catch (err) {
    console.error('[haccp] Propagation temp camion échouée :', err);
  }
}

// ── Checkboxes NC propreté ──────────────────────────────────
elPropreteCheckboxes.forEach(cb => {
  cb.addEventListener('change', () => {
    propreteProblemes = [...elPropreteCheckboxes].filter(c => c.checked).map(c => c.value);
    const photoRequise = propreteProblemes.length === 0;
    if (elPropretePhotoSous) {
      elPropretePhotoSous.textContent = photoRequise
        ? 'Obligatoire si rien n\'est coché'
        : 'Optionnel';
    }
    if (!photoRequise) elPropretePhotoZone.classList.remove('photo-requise');
  });
});

// Photo propreté NC
if (elPropretePhotoZone) {
  elPropretePhotoZone.addEventListener('click', () => ouvrirChoixPhoto(elPropretePhotoInput));
  elPropretePhotoZone.addEventListener('keydown', e => {
    if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); ouvrirChoixPhoto(elPropretePhotoInput); }
  });
}
if (elPropretePhotoInput) {
  elPropretePhotoInput.addEventListener('change', async () => {
    const file = elPropretePhotoInput.files[0];
    if (!file) return;
    propretePhotoFile = file; // repli avant fin de compression
    const url = URL.createObjectURL(file);
    elPropretePhotoVignette.src = url;
    elPropretePhotoVignette.hidden = false;
    elPropretePhotoIcone.textContent = '✅';
    elPropretePhotoZone.classList.remove('photo-requise');
    propretePhotoFile = await compresserImage(file);
  });
}

// ── Dialog "Accepter la livraison ?" ───────────────────────
elDialogLivraisonOui.addEventListener('click', () => {
  elDialogLivraison.hidden = true;
  allerEtape(2);
});

elDialogLivraisonNon.addEventListener('click', () => {
  elDialogLivraison.hidden = true;
  if (receptionId) {
    // Le refus crée sa propre fiche : en créer une 2ᵉ laisserait celle-ci orpheline.
    alert('La fiche de cette réception est déjà créée. Pour refuser la livraison, '
      + 'quittez la réception puis, à l\'accueil Réception, « Abandonner » cette fiche '
      + 'et recommencez en choisissant « Refuser ».');
    return;
  }
  // Réinitialiser la liste des BL refusés
  refusBlList.forEach(b => { if (b.photoUrl) URL.revokeObjectURL(b.photoUrl); });
  refusBlList = [];
  elRefusBlListe.innerHTML = '';
  ajouterBlocRefusBl();   // toujours au moins 1 bloc
  elDialogRefusValider.disabled = false;   // validation à la soumission
  if (elErreurRefusBl) elErreurRefusBl.hidden = true;
  elDialogRefusBl.hidden = false;
});

// ── Dialog "Refus BL — photo + fournisseur obligatoires" ──
elDialogRefusAnnuler.addEventListener('click', () => {
  elDialogRefusBl.hidden = true;
});

function majBoutonRefusValider() {
  // Bouton toujours actif : la validation se fait au clic, avec retour visuel
  // sur les blocs incomplets.
  elDialogRefusValider.disabled = false;
}

function ajouterBlocRefusBl() {
  const idx = refusBlList.length;
  refusBlList.push({ photoFile: null, photoUrl: null, fournisseurId: null, fournisseurNom: '' });

  const bloc = document.createElement('div');
  bloc.className = 'rec-refus-bl-bloc';
  bloc.dataset.idx = String(idx);
  bloc.innerHTML = `
    <div class="rec-fourn-bloc-titre" id="rec-refus-bl-titre-${idx}">
      Bon de livraison ${idx + 1}
      <button class="rec-fourn-sup-btn" type="button" data-sup="${idx}" aria-label="Supprimer ce BL"
              ${idx === 0 ? 'hidden' : ''}>✕</button>
    </div>
    <div class="rec-photo-zone" id="rec-refus-bl-photo-zone-${idx}" role="button" tabindex="0"
         aria-label="Photo obligatoire du bon de livraison" style="margin:.5rem 0;">
      <span class="rec-photo-icone" id="rec-refus-bl-photo-icone-${idx}">📋</span>
      <div class="rec-photo-texte">
        <div class="rec-photo-texte-titre" id="rec-refus-bl-photo-titre-${idx}">Photo du bon de livraison</div>
        <div class="rec-photo-texte-sous">Obligatoire</div>
      </div>
      <img id="rec-refus-bl-photo-vignette-${idx}" class="rec-photo-vignette" alt="Aperçu BL" hidden>
    </div>
    <input type="file" accept="image/*,application/pdf"
           id="rec-refus-bl-photo-input-${idx}" hidden aria-hidden="true">

    <div class="rec-fourn-search-group">
      <div id="rec-refus-bl-fourn-sel-wrap-${idx}" hidden>
        <div class="rec-fourn-sel">
          <span>✓</span>
          <span id="rec-refus-bl-fourn-sel-nom-${idx}"></span>
          <button class="rec-fourn-clear" id="rec-refus-bl-fourn-clear-${idx}" type="button"
                  aria-label="Effacer le fournisseur">✕</button>
        </div>
      </div>
      <div id="rec-refus-bl-fourn-search-wrap-${idx}">
        <input type="search" id="rec-refus-bl-fourn-search-${idx}" class="rec-input"
               placeholder="Nom du fournisseur (obligatoire)…"
               autocomplete="off" aria-label="Fournisseur du BL">
        <div class="rec-fourn-results" id="rec-refus-bl-fourn-results-${idx}" hidden></div>
      </div>
    </div>
  `;
  elRefusBlListe.appendChild(bloc);
  initBlocRefusBl(idx);

  // Bouton suppression
  const supBtn = bloc.querySelector('.rec-fourn-sup-btn');
  if (supBtn) {
    supBtn.addEventListener('click', () => {
      const i = Number(supBtn.dataset.sup);
      const item = refusBlList[i];
      if (item && item.photoUrl) URL.revokeObjectURL(item.photoUrl);
      refusBlList.splice(i, 1);
      // Reconstruire entièrement la liste pour réindexer proprement
      const snapshot = refusBlList.slice();
      refusBlList = [];
      elRefusBlListe.innerHTML = '';
      snapshot.forEach(item => {
        ajouterBlocRefusBl();
        const newIdx = refusBlList.length - 1;
        refusBlList[newIdx] = item;
        // Restaurer la photo
        if (item.photoFile) {
          const z = document.getElementById(`rec-refus-bl-photo-zone-${newIdx}`);
          const v = document.getElementById(`rec-refus-bl-photo-vignette-${newIdx}`);
          const ic = document.getElementById(`rec-refus-bl-photo-icone-${newIdx}`);
          const tt = document.getElementById(`rec-refus-bl-photo-titre-${newIdx}`);
          if (v && item.photoUrl) { v.src = item.photoUrl; v.hidden = false; }
          if (ic) ic.textContent = '✅';
          if (tt) tt.textContent = 'Photo prise';
        }
        // Restaurer le fournisseur
        if (item.fournisseurNom) {
          const selWrap   = document.getElementById(`rec-refus-bl-fourn-sel-wrap-${newIdx}`);
          const selNom    = document.getElementById(`rec-refus-bl-fourn-sel-nom-${newIdx}`);
          const searchWrap = document.getElementById(`rec-refus-bl-fourn-search-wrap-${newIdx}`);
          if (selNom) selNom.textContent = item.fournisseurNom;
          if (selWrap) selWrap.hidden = false;
          if (searchWrap) searchWrap.hidden = true;
        }
      });
      majBoutonRefusValider();
    });
  }

  majBoutonRefusValider();
}

function initBlocRefusBl(idx) {
  const photoZone  = document.getElementById(`rec-refus-bl-photo-zone-${idx}`);
  const photoInput = document.getElementById(`rec-refus-bl-photo-input-${idx}`);
  const photoIcone = document.getElementById(`rec-refus-bl-photo-icone-${idx}`);
  const photoTitre = document.getElementById(`rec-refus-bl-photo-titre-${idx}`);
  const photoVign  = document.getElementById(`rec-refus-bl-photo-vignette-${idx}`);
  const selWrap    = document.getElementById(`rec-refus-bl-fourn-sel-wrap-${idx}`);
  const selNom     = document.getElementById(`rec-refus-bl-fourn-sel-nom-${idx}`);
  const searchWrap = document.getElementById(`rec-refus-bl-fourn-search-wrap-${idx}`);
  const searchInp  = document.getElementById(`rec-refus-bl-fourn-search-${idx}`);
  const results    = document.getElementById(`rec-refus-bl-fourn-results-${idx}`);
  const clearBtn   = document.getElementById(`rec-refus-bl-fourn-clear-${idx}`);

  // Photo
  photoZone.addEventListener('click', () => ouvrirChoixPhoto(photoInput));
  photoZone.addEventListener('keydown', e => {
    if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); ouvrirChoixPhoto(photoInput); }
  });
  photoInput.addEventListener('change', async () => {
    const file = photoInput.files[0];
    if (!file) return;
    if (refusBlList[idx].photoUrl) URL.revokeObjectURL(refusBlList[idx].photoUrl);
    refusBlList[idx].photoFile = file;
    refusBlList[idx].photoUrl  = URL.createObjectURL(file);
    const isPdf = file.type === 'application/pdf' || file.name?.toLowerCase().endsWith('.pdf');
    if (isPdf) {
      photoVign.hidden = true;
      photoIcone.textContent = '✅';
      photoTitre.textContent = '📄 PDF';
    } else {
      photoVign.src = refusBlList[idx].photoUrl;
      photoVign.hidden = false;
      photoIcone.textContent = '✅';
      photoTitre.textContent = 'Photo prise';
    }
    photoZone.classList.remove('photo-requise');
    if (elErreurRefusBl) elErreurRefusBl.hidden = true;
    refusBlList[idx].photoFile = await compresserImage(file, BL_MAX_SIDE, BL_QUALITE);
    majBoutonRefusValider();
  });

  // Fournisseur — recherche
  function afficherResultats(liste) {
    results.innerHTML = '';
    if (!liste.length) { results.hidden = true; return; }
    liste.slice(0, 10).forEach(f => {
      const div = document.createElement('div');
      div.className = 'rec-fourn-item';
      div.textContent = f.nom;
      div.addEventListener('click', () => {
        refusBlList[idx].fournisseurId  = f.id;
        refusBlList[idx].fournisseurNom = f.nom;
        selNom.textContent = f.nom;
        selWrap.hidden     = false;
        searchWrap.hidden  = true;
        results.hidden     = true;
        majBoutonRefusValider();
      });
      results.appendChild(div);
    });
    results.hidden = false;
  }

  if (clearBtn) {
    clearBtn.addEventListener('click', () => {
      refusBlList[idx].fournisseurId  = null;
      refusBlList[idx].fournisseurNom = '';
      selWrap.hidden     = true;
      searchWrap.hidden  = false;
      searchInp.value    = '';
      results.hidden     = true;
      majBoutonRefusValider();
    });
  }

  searchInp.addEventListener('input', () => {
    const q = searchInp.value.trim().toLowerCase();
    refusBlList[idx].fournisseurNom = searchInp.value.trim();
    refusBlList[idx].fournisseurId  = null; // saisie libre, plus d'ID tant que pas re-sélectionné
    if (q) searchInp.classList.remove('rec-champ-invalide');
    if (elErreurRefusBl) elErreurRefusBl.hidden = true;
    if (!q) { results.hidden = true; majBoutonRefusValider(); return; }
    afficherResultats((tousFournisseurs || []).filter(f => f.nom.toLowerCase().includes(q)));
    majBoutonRefusValider();
  });

  document.addEventListener('click', e => {
    if (!results.contains(e.target) && e.target !== searchInp) results.hidden = true;
  }, true);
}

if (elRefusBlAdd) elRefusBlAdd.addEventListener('click', () => ajouterBlocRefusBl());

elDialogRefusValider.addEventListener('click', allerVersPcr01Camion);

async function allerVersPcr01Camion() {
  // Validation finale avec retour visuel : highlight bloc(s) incomplet(s)
  if (!refusBlList.length) return;

  // Reset des marqueurs avant validation
  refusBlList.forEach((_, idx) => {
    document.getElementById(`rec-refus-bl-photo-zone-${idx}`)?.classList.remove('photo-requise');
    document.getElementById(`rec-refus-bl-fourn-search-${idx}`)?.classList.remove('rec-champ-invalide');
  });

  let firstError = null;
  let manquePhoto = false, manqueFourn = false;
  refusBlList.forEach((b, idx) => {
    if (!b.photoFile && !(b.photos && b.photos.length)) {
      manquePhoto = true;
      const z = document.getElementById(`rec-refus-bl-photo-zone-${idx}`);
      if (z) {
        z.classList.add('photo-requise');
        if (!firstError) firstError = z;
      }
    }
    if (!b.fournisseurId && !(b.fournisseurNom && b.fournisseurNom.trim())) {
      manqueFourn = true;
      const s = document.getElementById(`rec-refus-bl-fourn-search-${idx}`);
      if (s) {
        s.classList.add('rec-champ-invalide');
        if (!firstError) firstError = s;
      }
    }
  });

  if (firstError) {
    if (elErreurRefusBl) {
      const parts = [];
      if (manquePhoto) parts.push('photo du bon de livraison');
      if (manqueFourn) parts.push('nom du fournisseur');
      elErreurRefusBl.textContent =
        `⚠️ Manquant : ${parts.join(' et ')}. Chaque BL doit avoir une photo ET un fournisseur.`;
      elErreurRefusBl.hidden = false;
    }
    firstError.scrollIntoView({ behavior: 'smooth', block: 'center' });
    return;
  }

  elDialogRefusValider.disabled = true;
  elDialogRefusValider.textContent = 'Création…';
  if (elErreurRefusBl) elErreurRefusBl.hidden = true;

  try {
    // Créer une réception minimale (sans produits — livraison refusée)
    // Le 1er BL renseigne fournisseur principal + photo BL principale.
    const premier = refusBlList[0];

    const fd = new FormData();
    fd.append('personnel_id',    personnelId);
    fd.append('heure_reception', elHeure.value || new Date().toTimeString().slice(0, 5));
    if (elDateReception.value) fd.append('date_reception', elDateReception.value);
    if (elTempCamion.value !== '') fd.append('temperature_camion', elTempCamion.value);
    fd.append('proprete_camion', 'non_satisfaisant');
    if (propreteProblemes.length) fd.append('proprete_problemes', propreteProblemes.join(', '));
    if (propretePhotoFile) {
      fd.append('photo_proprete', propretePhotoFile, propretePhotoFile.name);
    }
    if (premier.fournisseurId)  fd.append('fournisseur_principal_id', premier.fournisseurId);
    else if (premier.fournisseurNom) fd.append('fournisseur_nom', premier.fournisseurNom);
    fd.append('photo_bl', premier.photoFile, premier.photoFile.name);

    // Réessai après un échec : la fiche existe déjà, ne pas en créer une 2ᵉ.
    const rec = receptionId
      ? { id: receptionId }
      : await apiFetch('/api/receptions', { method: 'POST', body: fd });
    receptionId = rec.id;
    const tempEnvoyeeRefus = parseFloat(elTempCamion.value);
    dernierTempCamionEnvoye = isNaN(tempEnvoyeeRefus) ? null : tempEnvoyeeRefus;

    // BLs supplémentaires (idx >= 1)
    const echecsRefus = [];
    for (let i = 1; i < refusBlList.length; i++) {
      const b = refusBlList[i];
      if (b.envoye) continue;
      const fd2 = new FormData();
      if (b.fournisseurId)  fd2.append('fournisseur_id',  b.fournisseurId);
      if (b.fournisseurNom) fd2.append('fournisseur_nom', b.fournisseurNom);
      fd2.append('photo', b.photoFile, b.photoFile.name);
      try {
        await apiFetch(`/api/receptions/${rec.id}/bls-supplementaires`, { method: 'POST', body: fd2 });
        b.envoye = true;
      } catch (e) {
        console.warn('BL supplémentaire échoué :', e);
        echecsRefus.push(b.fournisseurNom || `BL ${i + 1}`);
      }
    }
    if (echecsRefus.length) {
      throw new Error(`BL non enregistré(s) : ${echecsRefus.join(', ')}. Réessayez.`);
    }

    // Données PCR01 : 1 fiche par fournisseur concerné
    const fournisseursRefus = refusBlList.map(b => ({
      fournisseurId:  b.fournisseurId  || null,
      fournisseurNom: b.fournisseurNom || null,
    }));

    const pcrData = {
      modeCamion:            true,
      receptionId:           rec.id,
      personnelPrenom,
      livreurPresent:        null,
      problemesPropreteList: propreteProblemes,
      photoBlPrise:          true,
      tempCamion:            parseFloat(elTempCamion.value) || null,
      heureReception:        elHeure.value,
      fournisseursRefus,
      ncFicheIndex:          0,
    };
    sessionStorage.setItem('haccp_pcr01_data', JSON.stringify(pcrData));
    sessionStorage.removeItem('haccp_pcr01_signature');

    window.location.href = '/pcr01.html';
  } catch (err) {
    if (elErreurRefusBl) {
      elErreurRefusBl.textContent = `Erreur : ${err.message}`;
      elErreurRefusBl.hidden = false;
    }
    elDialogRefusValider.disabled = false;
    elDialogRefusValider.textContent = 'Aller à PCR01 →';
  }
}


// ── ÉTAPE 2 : Photo BL + Fournisseur(s) ───────────────────
// État fournisseurs multiples : [{id, nom, photos: [{file, url}]}]
let fournisseursListe = [{ id: null, nom: '', photos: [] }];
let modeMultiFourn    = false;

async function chargerFournisseurs() {
  try {
    tousFournisseurs = await apiFetch('/api/fournisseurs');
  } catch {
    tousFournisseurs = [];
  }
}

function majVignettesBloc(idx) {
  const fourn = fournisseursListe[idx];
  const photoZone  = document.getElementById(`rec-photo-zone-${idx}`);
  const photoIcone = document.getElementById(`rec-photo-icone-${idx}`);
  const photoTitre = document.getElementById(`rec-photo-titre-${idx}`);
  const vignRow    = document.getElementById(`rec-photo-vign-row-${idx}`);
  const btnPage    = document.getElementById(`rec-photo-add-page-${idx}`);

  if (!fourn.photos.length) {
    photoIcone.textContent = '📋';
    photoTitre.textContent = 'Photo du bon de livraison';
    photoZone.classList.remove('photo-ok');
    if (btnPage) btnPage.hidden = true;
  } else {
    photoIcone.textContent = '✅';
    photoTitre.textContent = fourn.photos.length === 1 ? '1 page' : `${fourn.photos.length} pages`;
    photoZone.classList.remove('photo-requise');
    photoZone.classList.add('photo-ok');
    if (btnPage) btnPage.hidden = false;
  }

  if (vignRow) {
    vignRow.innerHTML = '';
    fourn.photos.forEach((p, pi) => {
      const wrap = document.createElement('div');
      wrap.className = 'rec-bl-vign-wrap';
      if (p.isPdf) {
        const vign = document.createElement('div');
        vign.className = 'rec-photo-vignette rec-bl-vign rec-bl-vign-pdf';
        vign.title = p.file?.name || 'PDF';
        vign.textContent = '📄 PDF';
        vign.addEventListener('click', e => { e.stopPropagation(); window.open(p.url, '_blank'); });
        wrap.appendChild(vign);
      } else {
        const img = document.createElement('img');
        img.src = p.url;
        img.className = 'rec-photo-vignette rec-bl-vign';
        img.alt = `Page ${pi + 1}`;
        img.addEventListener('click', e => { e.stopPropagation(); ouvrirApercuPhoto(p.url); });
        wrap.appendChild(img);
      }
      const del = document.createElement('button');
      del.type = 'button';
      del.className = 'rec-bl-vign-del';
      del.title = 'Supprimer cette page';
      del.textContent = '✕';
      del.addEventListener('click', e => {
        e.stopPropagation();
        URL.revokeObjectURL(fourn.photos[pi].url);
        fourn.photos.splice(pi, 1);
        majVignettesBloc(idx);
      });
      wrap.appendChild(del);
      vignRow.appendChild(wrap);
    });
  }
}

function initBlocFourn(idx) {
  const photoZone  = document.getElementById(`rec-photo-zone-${idx}`);
  const inputPhoto = document.getElementById(`rec-input-photo-${idx}`);
  const btnPage    = document.getElementById(`rec-photo-add-page-${idx}`);
  const selWrap    = document.getElementById(`rec-fourn-sel-wrap-${idx}`);
  const selNom     = document.getElementById(`rec-fourn-sel-nom-${idx}`);
  const searchWrap = document.getElementById(`rec-fourn-search-wrap-${idx}`);
  const searchInp  = document.getElementById(`rec-fourn-search-${idx}`);
  const results    = document.getElementById(`rec-fourn-results-${idx}`);
  const clearBtn   = document.getElementById(`rec-fourn-clear-${idx}`);

  photoZone.addEventListener('click', () => ouvrirChoixPhoto(inputPhoto));
  photoZone.addEventListener('keydown', e => {
    if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); ouvrirChoixPhoto(inputPhoto); }
  });

  if (btnPage) {
    btnPage.addEventListener('click', e => { e.stopPropagation(); ouvrirChoixPhoto(inputPhoto); });
  }

  inputPhoto.addEventListener('change', async () => {
    const file = inputPhoto.files[0];
    if (!file) return;
    inputPhoto.value = '';
    const isPdf = file.type === 'application/pdf' || file.name?.toLowerCase().endsWith('.pdf');
    const url = URL.createObjectURL(file);
    fournisseursListe[idx].photos.push({ file, url, isPdf });
    majVignettesBloc(idx);
    const compressed = await compresserImage(file, BL_MAX_SIDE, BL_QUALITE);
    const last = fournisseursListe[idx].photos.length - 1;
    if (fournisseursListe[idx].photos[last]?.file === file) {
      fournisseursListe[idx].photos[last].file = compressed;
    }
  });

  function afficherResultats(liste) {
    results.innerHTML = '';
    if (!liste.length) { results.hidden = true; return; }
    liste.slice(0, 10).forEach(f => {
      const div = document.createElement('div');
      div.className = 'rec-fourn-item';
      div.textContent = f.nom;
      div.addEventListener('click', () => {
        fournisseursListe[idx].id  = f.id;
        fournisseursListe[idx].nom = f.nom;
        selNom.textContent = f.nom;
        selWrap.hidden     = false;
        searchWrap.hidden  = true;
        results.hidden     = true;
        searchInp.classList.remove('rec-champ-invalide');
        searchInp.title = '';
        if (idx === 0) fournisseurId = f.id;
        chargerCatalogueBl(f.id);
        if (elErreur2 && !elErreur2.hidden && fournisseursListe[0].id) elErreur2.hidden = true;
        majSelectorFournisseur();
      });
      results.appendChild(div);
    });
    results.hidden = false;
  }

  clearBtn.addEventListener('click', () => {
    fournisseursListe[idx].id  = null;
    fournisseursListe[idx].nom = '';
    selWrap.hidden     = true;
    searchWrap.hidden  = false;
    searchInp.value    = '';
    results.hidden     = true;
    if (idx === 0) fournisseurId = null;
    recalculerCatalogueBl();
    majSelectorFournisseur();
  });

  searchInp.addEventListener('input', () => {
    const q = searchInp.value.trim().toLowerCase();
    if (!q) { results.hidden = true; return; }
    afficherResultats(tousFournisseurs.filter(f => f.nom.toLowerCase().includes(q)));
  });

  document.addEventListener('click', e => {
    if (!results.contains(e.target) && e.target !== searchInp) results.hidden = true;
  }, true);
}

// Initialiser le premier bloc
initBlocFourn(0);

// ── Sélecteur fournisseur pour produits (écran 4) ────────────
function majSelectorFournisseur() {
  if (!elFournProduitSel) return;
  const visible = modeMultiFourn && fournisseursListe.length > 1;
  elFournProduitGroupe.hidden = !visible;

  if (visible) {
    elFournProduitSel.innerHTML = '<option value="">-- Sélectionnez --</option>';
    fournisseursListe.forEach((f, idx) => {
      const opt = document.createElement('option');
      opt.value = idx;
      opt.textContent = f.nom || `Fournisseur ${idx + 1}`;
      elFournProduitSel.appendChild(opt);
    });
  }
}

// Quand on sélectionne un fournisseur pour un produit
if (elFournProduitSel) {
  elFournProduitSel.addEventListener('change', () => {
    const idx = parseInt(elFournProduitSel.value, 10);
    if (!isNaN(idx) && fournisseursListe[idx]) {
      const f = fournisseursListe[idx];
      fournisseurProduitSelected = { id: f.id || null, nom: (f.nom || '').trim() || null };
    } else {
      fournisseurProduitSelected = null;
    }
  });
}

// Toggle un/plusieurs fournisseurs
elFournUnBtn.addEventListener('click', () => {
  modeMultiFourn = false;
  elFournUnBtn.classList.add('ok-sel');
  elFournMultiBtn.classList.remove('ok-sel');
  elFournUnBtn.setAttribute('aria-pressed', 'true');
  elFournMultiBtn.setAttribute('aria-pressed', 'false');
  elBtnAddFourn.hidden = true;
  // Supprimer les blocs supplémentaires
  while (fournisseursListe.length > 1) {
    fournisseursListe.pop();
    const bloc = elFournListe.querySelector(`[id^="rec-fourn-bloc-"]:last-child`);
    if (bloc && bloc.id !== 'rec-fourn-bloc-0') bloc.remove();
  }
  document.getElementById('rec-fourn-bloc-titre-0').hidden = true;
});

elFournMultiBtn.addEventListener('click', () => {
  modeMultiFourn = true;
  elFournMultiBtn.classList.add('ok-sel');
  elFournUnBtn.classList.remove('ok-sel');
  elFournMultiBtn.setAttribute('aria-pressed', 'true');
  elFournUnBtn.setAttribute('aria-pressed', 'false');
  elBtnAddFourn.hidden = false;
  document.getElementById('rec-fourn-bloc-titre-0').hidden = false;
  // Afficher le sélecteur fournisseur pour écran 4
  majSelectorFournisseur();
});

// Crée le HTML + init d'un bloc BL/fournisseur à l'index idx
// suppressible : affiche le bouton ✕ (mode manuel multi-fourn)
function creerBlocFourn(idx, suppressible = true) {
  if (!fournisseursListe[idx]) {
    fournisseursListe[idx] = { id: null, nom: '', photos: [] };
  }

  const bloc = document.createElement('div');
  bloc.className = 'rec-fourn-bloc';
  bloc.id = `rec-fourn-bloc-${idx}`;
  const supBtnHtml = suppressible
    ? `<button class="rec-fourn-sup-btn" data-idx="${idx}" type="button" aria-label="Supprimer">✕</button>`
    : '';
  bloc.innerHTML = `
    <div class="rec-fourn-bloc-titre">Fournisseur ${idx + 1}
      ${supBtnHtml}
    </div>
    <div class="rec-photo-zone" id="rec-photo-zone-${idx}" role="button" tabindex="0"
         aria-label="Photo BL obligatoire">
      <span class="rec-photo-icone" id="rec-photo-icone-${idx}">📋</span>
      <div class="rec-photo-texte">
        <div class="rec-photo-texte-titre" id="rec-photo-titre-${idx}">Photo du bon de livraison</div>
        <div class="rec-photo-texte-sous">Obligatoire</div>
      </div>
    </div>
    <div class="rec-bl-vign-row" id="rec-photo-vign-row-${idx}"></div>
    <button class="rec-photo-add-page-btn" id="rec-photo-add-page-${idx}" type="button" hidden>
      + Page
    </button>
    <input type="file" accept="image/*,application/pdf"
           id="rec-input-photo-${idx}" hidden aria-hidden="true">
    <div class="rec-fourn-search-group">
      <div id="rec-fourn-sel-wrap-${idx}" hidden>
        <div class="rec-fourn-sel">
          <span>✓</span>
          <span id="rec-fourn-sel-nom-${idx}"></span>
          <button class="rec-fourn-clear" id="rec-fourn-clear-${idx}" type="button">✕</button>
        </div>
      </div>
      <div id="rec-fourn-search-wrap-${idx}">
        <input type="search" id="rec-fourn-search-${idx}" class="rec-input"
               placeholder="Nom du fournisseur…" autocomplete="off">
        <div class="rec-fourn-results" id="rec-fourn-results-${idx}" hidden></div>
      </div>
    </div>`;
  elFournListe.appendChild(bloc);
  initBlocFourn(idx);
  majSelectorFournisseur();

  if (suppressible) {
    const supBtn = bloc.querySelector('.rec-fourn-sup-btn');
    if (supBtn) {
      supBtn.addEventListener('click', () => {
        fournisseursListe.splice(idx, 1);
        bloc.remove();
        recalculerCatalogueBl();
        majSelectorFournisseur();
        // Renuméroter les titres
        elFournListe.querySelectorAll('.rec-fourn-bloc-titre').forEach((el, i) => {
          if (el.id !== 'rec-fourn-bloc-titre-0') {
            const btnSup = el.querySelector('.rec-fourn-sup-btn');
            el.firstChild.textContent = `Fournisseur ${i + 1} `;
            if (btnSup) el.appendChild(btnSup);
          }
        });
      });
    }
  }

  return bloc;
}

elBtnAddFourn.addEventListener('click', () => {
  const idx = fournisseursListe.length;
  fournisseursListe.push({ id: null, nom: '', photos: [] });
  creerBlocFourn(idx, true);
});

// Créer la fiche
elBtnCreerFiche.addEventListener('click', creerFiche);

async function creerFiche() {
  elErreur2.hidden = true;

  // Fiche déjà créée (retour arrière puis avant) : ne pas re-POSTer, mais
  // enregistrer ce qui a changé aux étapes camion / BL.
  if (receptionId) {
    elBtnCreerFiche.disabled = true;
    elBtnCreerFiche.textContent = 'Enregistrement…';
    try {
      await synchroniserFicheExistante();
    } finally {
      elBtnCreerFiche.disabled = false;
      elBtnCreerFiche.textContent = 'Créer la fiche →';
    }
    return;
  }

  // Valider : au moins le nom du fournisseur principal
  const fourn0 = fournisseursListe[0];
  const searchInp = document.getElementById('rec-fourn-search-0');
  const nomSaisi = searchInp ? searchInp.value.trim() : '';

  if (!fourn0.id && !nomSaisi) {
    if (searchInp) {
      searchInp.classList.add('rec-champ-invalide');
      searchInp.focus();
      searchInp.title = 'Saisissez le nom d\'un fournisseur';
    }
    elErreur2.textContent = 'Le nom du fournisseur est obligatoire.';
    elErreur2.hidden = false;
    return;
  }

  // Si nom saisi mais pas d'ID (pas sélectionné dans la liste), utiliser le nom
  if (nomSaisi && !fourn0.id) {
    fourn0.nom = nomSaisi;
  }

  // Valider photo du bon de livraison principal
  if (!fourn0.photos.length) {
    const photoZone0 = document.getElementById('rec-photo-zone-0');
    if (photoZone0) {
      photoZone0.classList.add('photo-requise');
      photoZone0.scrollIntoView({ behavior: 'smooth', block: 'center' });
    }
    elErreur2.textContent = 'La photo du bon de livraison est obligatoire.';
    elErreur2.hidden = false;
    return;
  }

  // Valider et sauvegarder les noms des fournisseurs supplémentaires
  for (let i = 1; i < fournisseursListe.length; i++) {
    const fournI = fournisseursListe[i];
    const searchInpI = document.getElementById(`rec-fourn-search-${i}`);
    const nomSaisiI = searchInpI ? searchInpI.value.trim() : '';

    if (!fournI.id && !nomSaisiI) {
      if (searchInpI) {
        searchInpI.classList.add('rec-champ-invalide');
        searchInpI.focus();
        searchInpI.title = 'Saisissez le nom du fournisseur';
      }
      elErreur2.textContent = `Le nom du fournisseur ${i + 1} est obligatoire.`;
      elErreur2.hidden = false;
      return;
    }

    if (nomSaisiI && !fournI.id) {
      fournI.nom = nomSaisiI;
    }

    // Valider photo du BL supplémentaire
    if (!fournI.photos.length) {
      const photoZoneI = document.getElementById(`rec-photo-zone-${i}`);
      if (photoZoneI) {
        photoZoneI.classList.add('photo-requise');
        photoZoneI.scrollIntoView({ behavior: 'smooth', block: 'center' });
      }
      elErreur2.textContent = `La photo du bon de livraison ${i + 1} est obligatoire.`;
      elErreur2.hidden = false;
      return;
    }
  }

  elBtnCreerFiche.disabled = true;
  elBtnCreerFiche.textContent = 'Création…';

  try {
    const fd = new FormData();
    fd.append('personnel_id',    personnelId);
    fd.append('heure_reception', elHeure.value || new Date().toTimeString().slice(0, 5));
    if (elDateReception.value) fd.append('date_reception', elDateReception.value);
    if (elTempCamion.value !== '') {
      fd.append('temperature_camion', elTempCamion.value);
    }
    fd.append('proprete_camion', propreteCamion);
    if (propreteCamion === 'non_satisfaisant') {
      if (propreteProblemes.length) fd.append('proprete_problemes', propreteProblemes.join(', '));
      if (propretePhotoFile) fd.append('photo_proprete', propretePhotoFile, propretePhotoFile.name);
    }
    const fourn0 = fournisseursListe[0];
    if (fourn0.id) fd.append('fournisseur_principal_id', fourn0.id);
    else if (fourn0.nom) fd.append('fournisseur_nom', fourn0.nom);
    fourn0.photos.forEach(p => fd.append('photo_bl', p.file, p.file.name));
    // N° BL saisi à l'étape précédente (avant que la réception n'existe) : on le
    // rattache directement à la création.
    const blSaisi = (elNumeroBl && elNumeroBl.value || '').trim();
    if (blSaisi) fd.append('numero_bon_livraison', blSaisi);

    const rec = await apiFetch('/api/receptions', {
      method: 'POST',
      body: fd,
    });
    receptionId = rec.id;
    if (blSaisi) numeroBlValide = blSaisi;
    const tempEnvoyee = parseFloat(elTempCamion.value);
    dernierTempCamionEnvoye = isNaN(tempEnvoyee) ? null : tempEnvoyee;
    fourn0.photos.forEach(p => { p.envoye = true; });

    // BLs supplémentaires + liens commande. Un échec n'empêche pas de continuer,
    // mais il est SIGNALÉ (sinon un BL manque ou la commande ne passe jamais
    // « livrée » sans que personne le sache) ; on peut réessayer en revenant à
    // cette étape, seuls les éléments manquants seront renvoyés.
    const echecs = [
      ...await envoyerBlsSupplementaires(),
      ...await synchroniserCommandesLiees(),
    ];
    if (echecs.length) signalerEchecsEnvoi(echecs);

    // Réinitialiser le formulaire produit et passer à l'étape 3
    reinitFormProduit();
    majListeLignes();
    majSelectorFournisseur(); // Mettre à jour le sélecteur si mode multi

    // Rattacher par défaut le fournisseur principal (= celui de la commande si liée,
    // car le bloc 0 a été auto-rempli avec) à chaque produit ajouté.
    if (fourn0 && (fourn0.id || (fourn0.nom && fourn0.nom.trim()))) {
      fournisseurProduitSelected = {
        id: fourn0.id || null,
        nom: (fourn0.nom || '').trim() || null,
      };
      if (modeMultiFourn && elFournProduitSel && fournisseursListe.length > 0) {
        elFournProduitSel.value = '0';
      }
    }

    // Commande liée → vue LISTE (toutes les lignes d'un coup).
    // Sinon → formulaire unitaire classique.
    commandeLigneIdx = 0;
    if (commandeIds.some(Boolean) && commandeLignes.length > 0) {
      entrerModeBatch();
    } else {
      sortirModeBatch();
    }

    majBlocOcr();

    allerEtape(3);

  } catch (err) {
    elErreur2.textContent = `Erreur : ${err.message}`;
    elErreur2.hidden = false;
  } finally {
    elBtnCreerFiche.disabled = false;
    elBtnCreerFiche.textContent = 'Créer la fiche →';
  }
}


// ── Envois rattachés à une fiche existante (création ou retour arrière) ──
let commandesLiees = new Set();   // commandes dont le lien est enregistré en base

// Nom du fournisseur d'un bloc BL : choisi dans la liste, sinon tapé à la main.
function nomFournisseurBloc(i) {
  const f = fournisseursListe[i];
  const saisi = (document.getElementById(`rec-fourn-search-${i}`)?.value || '').trim();
  return (f && f.nom) || saisi || '';
}

// Envoie les BL des fournisseurs supplémentaires pas encore enregistrés.
// Retourne la liste des échecs (libellés lisibles).
async function envoyerBlsSupplementaires() {
  const echecs = [];
  for (let i = 1; i < fournisseursListe.length; i++) {
    const fi = fournisseursListe[i];
    if (fi.envoye) continue;
    const nom = nomFournisseurBloc(i);
    if (!fi.id && !nom) continue;
    const fd2 = new FormData();
    if (fi.id) fd2.append('fournisseur_id', fi.id);
    if (nom)   fd2.append('fournisseur_nom', nom);
    fi.photos.forEach(p => fd2.append('photo', p.file, p.file.name));
    try {
      await apiFetch(`/api/receptions/${receptionId}/bls-supplementaires`, { method: 'POST', body: fd2 });
      fi.envoye = true;
      fi.photos.forEach(p => { p.envoye = true; });
    } catch (e) {
      console.warn('BL supplémentaire échoué :', e);
      echecs.push(`bon de livraison de ${nom || `fournisseur ${i + 1}`}`);
    }
  }
  return echecs;
}

// Aligne les liens commande ↔ réception en base sur les commandes choisies.
// (Le passage en « livrée » se fait seulement à la clôture — cf. cloturer_reception.)
async function synchroniserCommandesLiees() {
  const echecs = [];
  const voulues = new Set(commandeIds.filter(Boolean));
  for (const cid of voulues) {
    if (commandesLiees.has(cid)) continue;
    try {
      await apiFetch('/api/achats/commande_receptions_mapping', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ commande_id: cid, reception_id: receptionId, personnel_id: personnelId }),
      });
      commandesLiees.add(cid);
    } catch (e) {
      console.warn('[haccp] Mapping commande échoué :', e);
      const cmd = toutesCommandes.find(c => c.id === cid);
      echecs.push(`lien avec la commande ${cmd ? cmd.numero_commande : cid}`);
    }
  }
  for (const cid of [...commandesLiees]) {
    if (voulues.has(cid)) continue;
    try {
      await apiFetch(`/api/receptions/${receptionId}/commandes/${cid}`, { method: 'DELETE' });
      commandesLiees.delete(cid);
    } catch (e) {
      echecs.push(`retrait de la commande ${cid}`);
    }
  }
  return echecs;
}

function signalerEchecsEnvoi(echecs) {
  alert(
    `⚠️ Certains éléments n'ont PAS été enregistrés (connexion instable ?) :\n`
    + echecs.map(e => `• ${e}`).join('\n')
    + `\n\nRevenez à l'étape « Bon de livraison » (← Retour) puis « Créer la fiche » `
    + `pour réessayer : seuls les éléments manquants seront renvoyés.`
  );
}

// Retour arrière après création de la fiche : enregistre ce qui a changé aux
// étapes camion / BL (fournisseur, propreté, date, heure, n° BL, nouvelles
// pages, BL supplémentaires, commandes liées), puis revient aux produits.
async function synchroniserFicheExistante() {
  const echecs = [];
  const f0 = fournisseursListe[0];
  const nom0 = nomFournisseurBloc(0);
  if (!f0.id && !nom0) {
    elErreur2.textContent = 'Le nom du fournisseur est obligatoire.';
    elErreur2.hidden = false;
    return;
  }

  try {
    await apiFetch(`/api/receptions/${receptionId}/entete`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        fournisseur_principal_id: f0.id || null,
        fournisseur_nom:          f0.id ? null : nom0,
        proprete_camion:          propreteCamion,
        proprete_problemes:       propreteCamion === 'non_satisfaisant' ? propreteProblemes.join(', ') : null,
        date_reception:           elDateReception.value || null,
        heure_reception:          elHeure.value || null,
      }),
    });
  } catch (e) {
    echecs.push('fournisseur / propreté / date de la fiche');
  }
  await propagerTempCamionSiModifiee();

  // N° de BL modifié et pas encore validé
  const blSaisi = (elNumeroBl.value || '').trim();
  if (blSaisi && blSaisi !== numeroBlValide) {
    if (!await validerNumeroBl()) echecs.push('n° du bon de livraison');
  }

  // Nouvelles pages du BL principal
  const nouvelles = f0.photos.filter(p => !p.envoye);
  if (nouvelles.length) {
    const fd = new FormData();
    nouvelles.forEach(p => fd.append('fichier', p.file, p.file.name));
    try {
      await apiFetch(`/api/receptions/${receptionId}/bl-pages`, { method: 'POST', body: fd });
      nouvelles.forEach(p => { p.envoye = true; });
    } catch (e) {
      echecs.push(`${nouvelles.length} nouvelle(s) page(s) du bon de livraison`);
    }
  }

  echecs.push(...await envoyerBlsSupplementaires());
  echecs.push(...await synchroniserCommandesLiees());
  if (echecs.length) signalerEchecsEnvoi(echecs);

  // Commande liée après coup et aucun produit saisi : passer en vue liste commande
  if (!modeBatch && !lignesAjoutees.length && commandeIds.some(Boolean) && commandeLignes.length) {
    entrerModeBatch();
  }
  majSelectorFournisseur();
  majBlocOcr();
  allerEtape(3);
}


// ── ÉTAPE 3 : Produits ─────────────────────────────────────
async function chargerProduits() {
  try {
    tousProduits = await apiFetch('/api/produits?type=brut');
  } catch {
    tousProduits = [];
  }
}

// Catalogue achats de CHAQUE fournisseur de la livraison (multi-fournisseurs :
// la recherche produit doit couvrir tous les fournisseurs, pas seulement le 1er).
const cataloguesParFourn = new Map();   // fournisseur_id → [articles]

function recalculerCatalogueBl() {
  const ids = new Set(fournisseursListe.map(f => f.id).filter(Boolean));
  if (fournisseurId) ids.add(fournisseurId);
  catalogueBl = [...ids].flatMap(id => cataloguesParFourn.get(id) || []);
}

async function chargerCatalogueBl(fournId) {
  if (fournId && !cataloguesParFourn.has(fournId)) {
    try {
      cataloguesParFourn.set(fournId, await apiFetch(`/api/achats/catalogue?fournisseur_id=${fournId}`));
    } catch {
      cataloguesParFourn.set(fournId, []);
    }
  }
  recalculerCatalogueBl();
}

// Recherche produit sur le catalogue achats des fournisseurs de la livraison
// dès qu'il est disponible (sinon : produits internes).
function useCatalogueBl() {
  return catalogueBl.length > 0;
}

function filtrerCatalogueBl(q) {
  if (!q) return catalogueBl.slice(0, 50);
  const mots = q.toLowerCase().split(/[\s\-\/,;]+/).filter(m => m.length > 0 && !STOP_WORDS.has(m));
  if (!mots.length) return catalogueBl.slice(0, 50);
  return catalogueBl.filter(a => {
    const hay = ((a.designation || '') + ' ' + (a.code_article || '')).toLowerCase();
    return mots.every(m => hay.includes(m));
  }).slice(0, 50);
}

// Pré-remplir le formulaire produit depuis la ligne de commande courante
function preRemplirDepuisCommande() {
  if (!commandeLignes.length || commandeLigneIdx >= commandeLignes.length) return;

  const ligne = commandeLignes[commandeLigneIdx];

  // Mémoriser la référence catalogue pour la propager vers la ligne de réception
  // (permet de compter le stock par référence catalogue dans le module commandes).
  catalogueIdPrefill = ligne.catalogue_fournisseur_id || null;
  // Type de DLC du catalogue (dlc / date_abattage / no_dlc) : détermine l'exigence
  // de traçabilité (DLC vs date d'abattage) pour le statut « en attente ».
  dlcTypePrefill = ligne.dlc_type || null;
  // Adapter le champ date (DLC / date d'abattage / aucune) selon le type catalogue.
  appliquerModeDate(dlcTypePrefill);

  // Rattacher le fournisseur de CETTE commande au produit (cas multi-commandes).
  if (ligne._fournisseur_id || ligne._fournisseur_nom) {
    fournisseurProduitSelected = {
      id:  ligne._fournisseur_id  || null,
      nom: (ligne._fournisseur_nom || '').trim() || null,
    };
    // En mode multi, refléter ce fournisseur dans le sélecteur visuel de l'étape 4.
    if (modeMultiFourn && elFournProduitSel) {
      const idx = fournisseursListe.findIndex(f =>
        (ligne._fournisseur_id && f.id === ligne._fournisseur_id) ||
        (ligne._fournisseur_nom && f.nom === ligne._fournisseur_nom));
      if (idx >= 0) elFournProduitSel.value = String(idx);
    }
  }

  // Pré-remplir la recherche produit avec la désignation de la commande
  if (elProdSearch) {
    elProdSearch.value = ligne.designation;
    elProdSearch.dispatchEvent(new Event('input')); // déclenche l'autocomplete
  }

  // Pré-remplir le poids avec la quantité commandée
  const elPoids = document.getElementById('rec-poids');
  if (elPoids) elPoids.value = ligne.quantite_commandee;

  // Badge visuel indiquant la pré-saisie
  const badge = document.createElement('div');
  badge.className = 'rec-commande-prefill-badge';
  badge.style.cssText = 'display:block;background:#166534;color:#fff;padding:.3rem .75rem;border-radius:6px;font-size:.8rem;font-weight:700;margin-bottom:.5rem;';
  badge.textContent = `📋 Commande : ${ligne.code_article} — ${ligne.designation} (${ligne.quantite_commandee} ${ligne.unite})`;

  const formProduit = document.getElementById('rec-form-produit');
  if (formProduit) {
    const existant = formProduit.querySelector('.rec-commande-prefill-badge');
    if (existant) existant.remove();
    formProduit.insertBefore(badge, formProduit.firstChild);
  }
}

async function chargerTextesAide() {
  try {
    textesAide = await apiFetch('/api/receptions/textes-aide-visuel');
  } catch {
    textesAide = {};
  }
}

// Synonymes espèces ↔ codes produits
const SEARCH_SYNONYMS = {
  'boeuf': 'vb', 'bœuf': 'vb', 'bovin': 'vb', 'bovine': 'vb', 'beef': 'vb',
  'agneau': 'agn', 'mouton': 'agn', 'ovin': 'agn',
  'veau': 'vx',
  'porc': 'pc', 'cochon': 'pc', 'porcin': 'pc',
};
const CODE_LABELS = { 'vb': 'boeuf', 'agn': 'agneau', 'vx': 'veau', 'pc': 'porc' };
const STOP_WORDS  = new Set(['de', 'du', 'la', 'le', 'les', 'un', 'une', 'des', 'au', 'et', 'avec', 'sans']);

function filtrerProduits(q) {
  if (!q) return tousProduits.slice(0, 50);
  // Découper en mots, ignorer stop words
  const mots = q.toLowerCase().split(/[\s\-\/,;]+/).filter(m => m.length > 0 && !STOP_WORDS.has(m));
  if (!mots.length) return tousProduits.slice(0, 50);
  // Pour chaque mot, construire ses variantes (mot + synonyme/code)
  const variantes = mots.map(m => {
    const s = new Set([m]);
    if (SEARCH_SYNONYMS[m]) s.add(SEARCH_SYNONYMS[m]);
    if (CODE_LABELS[m])     s.add(CODE_LABELS[m]);
    return [...s];
  });
  return tousProduits.filter(p => {
    const hay = (p.nom + ' ' + (p.code_unique || '')).toLowerCase();
    // Chaque mot doit matcher (directement ou via une de ses variantes)
    return variantes.every(vars => vars.some(v => hay.includes(v)));
  }).slice(0, 50);
}

// Un article catalogue achats n'a pas de `nom` mais `designation` et `code_article`.
// Cette fonction normalise les deux formes pour l'autocomplete et la sélection.
function labelArticle(p) {
  return p.nom || p.designation || '';
}
function codeArticle(p) {
  return p.code_unique || p.code_article || '';
}

function afficherAutoComplete(liste) {
  elProdAutoComplete.innerHTML = '';
  if (!liste.length) {
    elProdAutoComplete.hidden = true;
    return;
  }
  liste.forEach(p => {
    const div = document.createElement('div');
    div.className = 'rec-autocomplete-item';
    div.setAttribute('role', 'option');
    const nom  = document.createElement('span');
    nom.textContent = labelArticle(p);
    const code = document.createElement('span');
    code.className = 'rec-autocomplete-code';
    // Plusieurs fournisseurs : afficher le fournisseur de l'article catalogue
    code.textContent = (modeMultiFourn && p.fournisseur_nom)
      ? `${codeArticle(p)} · ${p.fournisseur_nom}` : codeArticle(p);
    div.appendChild(nom);
    div.appendChild(code);
    div.addEventListener('click', () => selectionnerProduit(p));
    elProdAutoComplete.appendChild(div);
  });
  elProdAutoComplete.hidden = false;
}

function selectionnerProduit(p) {
  // p peut être un produit interne (p.nom) ou un article catalogue (p.designation)
  if (!p.nom && p.designation) {
    // Article catalogue : pas de produit interne, on stocke comme article catalogue
    produitSelectionne = p;
    elProdSelNom.textContent  = p.designation;
    elProdSelCode.textContent = p.code_article || '';
    catalogueIdPrefill = p.id;
    dlcTypePrefill     = p.dlc_type || null;
    appliquerModeDate(dlcTypePrefill);
    // Plusieurs fournisseurs : l'article catalogue désigne son fournisseur.
    if (p.fournisseur_id && modeMultiFourn) {
      const fIdx = fournisseursListe.findIndex(f => f.id === p.fournisseur_id);
      fournisseurProduitSelected = {
        id: p.fournisseur_id,
        nom: p.fournisseur_nom || (fIdx >= 0 ? fournisseursListe[fIdx].nom : null),
      };
      if (elFournProduitSel && fIdx >= 0) elFournProduitSel.value = String(fIdx);
    }
  } else {
    produitSelectionne = p;
    elProdSelNom.textContent  = p.nom;
    elProdSelCode.textContent = p.code_unique || '';
  }
  elProdSel.hidden      = false;
  elProdSearchWrap.hidden = true;
  elProdAutoComplete.hidden = true;
  elProdSearch.value = '';

  // Mise à jour aide visuelle selon l'espèce
  majAideVisuel(p.espece);
  // pH plage
  const aideEspece = textesAide[p.espece];
  elPhPlage.textContent = aideEspece ? `(norme : ${aideEspece.ph.normal})` : '';

  // Verdict température temps réel
  majTempVerdict();
  majBtnAjouter();
}

function majAideVisuel(espece) {
  const aide = textesAide[espece];
  ['couleur', 'consistance', 'exsudat', 'odeur'].forEach(c => {
    const el = document.getElementById(`rec-aide-${c}`);
    if (el) el.textContent = aide ? `Normal : ${aide[c].normal}` : '';
  });
}

elBtnChangerProduit.addEventListener('click', () => {
  produitSelectionne = null;
  elProdSel.hidden = true;
  elProdSearchWrap.hidden = false;
  elProdSearch.value = '';
  afficherAutoComplete(useCatalogueBl() ? catalogueBl.slice(0, 50) : tousProduits.slice(0, 50));
  elProdSearch.focus();
  majBtnAjouter();
});

elProdSearch.addEventListener('input', () => {
  const q = elProdSearch.value.trim();
  clearTimeout(debounceTimer);
  debounceTimer = setTimeout(() => {
    afficherAutoComplete(useCatalogueBl() ? filtrerCatalogueBl(q) : filtrerProduits(q));
  }, 180);
});
elProdSearch.addEventListener('focus', () => {
  if (!produitSelectionne) {
    const q = elProdSearch.value;
    afficherAutoComplete(useCatalogueBl() ? filtrerCatalogueBl(q) : filtrerProduits(q));
  }
});
document.addEventListener('click', e => {
  if (!elProdAutoComplete.contains(e.target) && e.target !== elProdSearch) {
    elProdAutoComplete.hidden = true;
  }
}, true);

// ── Substitution ──────────────────────────────────────────────
elSubstitutionCheck.addEventListener('change', () => {
  elSubstitutionWrap.hidden = !elSubstitutionCheck.checked;
  if (!elSubstitutionCheck.checked) {
    substitutionArticle = null;
    elSubstitutionSearch.value = '';
    elSubstitutionResults.hidden = true;
    elSubstitutionSel.hidden = true;
  } else {
    elSubstitutionSearch.focus();
  }
});

function afficherSubstitutionResultats(articles) {
  elSubstitutionResults.innerHTML = '';
  if (!articles.length) { elSubstitutionResults.hidden = true; return; }
  articles.slice(0, 12).forEach(a => {
    const div = document.createElement('div');
    div.className = 'rec-fourn-item';
    div.textContent = a.designation + (a.code_article ? ` · ${a.code_article}` : '');
    div.addEventListener('click', () => {
      substitutionArticle = { id: a.id, designation: a.designation };
      elSubstitutionSelNom.textContent = a.designation;
      elSubstitutionSel.hidden = false;
      elSubstitutionSearch.value = '';
      elSubstitutionResults.hidden = true;
    });
    elSubstitutionResults.appendChild(div);
  });
  elSubstitutionResults.hidden = false;
}

elSubstitutionSearch.addEventListener('input', () => {
  const q = elSubstitutionSearch.value.trim();
  if (!q) { elSubstitutionResults.hidden = true; return; }
  // Cherche dans le catalogue BL si disponible, sinon texte libre uniquement
  const liste = catalogueBl.length > 0 ? filtrerCatalogueBl(q) : [];
  if (liste.length) {
    afficherSubstitutionResultats(liste);
  } else {
    // Pas de catalogue : stocker le texte libre directement
    substitutionArticle = { id: null, designation: q };
    elSubstitutionSelNom.textContent = q;
    elSubstitutionSel.hidden = false;
    elSubstitutionResults.hidden = true;
  }
});

elSubstitutionSearch.addEventListener('focus', () => {
  const q = elSubstitutionSearch.value.trim();
  if (q && catalogueBl.length > 0) afficherSubstitutionResultats(filtrerCatalogueBl(q));
});

document.addEventListener('click', e => {
  if (!elSubstitutionResults.contains(e.target) && e.target !== elSubstitutionSearch) {
    elSubstitutionResults.hidden = true;
  }
}, true);

elSubstitutionClear.addEventListener('click', () => {
  substitutionArticle = null;
  elSubstitutionSel.hidden = true;
  elSubstitutionSearch.value = '';
});

// Température produit → verdict temps réel
function parseIntervalleTemp(str) {
  if (!str) return null;
  const m = str.match(/([-+]?\d+(?:\.\d+)?)\s*°C\s*à\s*([-+]?\d+(?:\.\d+)?)\s*°C/i);
  if (!m) return null;
  return { min: parseFloat(m[1]), max: parseFloat(m[2]) };
}

/**
 * Évalue la conformité d'une température par rapport à la plage de conservation.
 * Retourne { statut: 'conforme'|'nc'|'attention', texte: string } ou null.
 * Tolérance : borne_min - 1°C à borne_max + 1°C
 */
function evaluerTemperature(tempRecep, tempConservationStr) {
  if (tempRecep === null || tempRecep === undefined || isNaN(tempRecep)) return null;
  const rng = parseIntervalleTemp(tempConservationStr);
  if (!rng) return null;
  const tolMin = rng.min - 1;
  const tolMax = rng.max + 1;
  if (tempRecep >= tolMax) {
    return { statut: 'nc', texte: `NON CONFORME — ${tempRecep}°C ≥ max toléré ${tolMax}°C` };
  }
  if (tempRecep < tolMin) {
    return { statut: 'attention', texte: `Attention — température basse ${tempRecep}°C (min ${tolMin}°C)` };
  }
  return { statut: 'conforme', texte: `Conforme — ${tempRecep}°C (tolérance ${tolMin}°C à ${tolMax}°C)` };
}

function majTempVerdict() {
  if (!elTempVerdict || !produitSelectionne) {
    if (elTempVerdict) elTempVerdict.hidden = true;
    return;
  }
  const tempCamion = parseFloat(elTempCamion.value);
  const verdict = evaluerTemperature(tempCamion, produitSelectionne.temperature_conservation);
  if (!verdict) {
    elTempVerdict.hidden = true;
    return;
  }
  elTempVerdict.hidden = true;
}


// Critères visuels toggles
function reinitCriteres() {
  criteres = { couleur: 1, consistance: 1, exsudat: 1, odeur: 1 };
  CRITERES.forEach(c => {
    const [btnOk, btnNc] = document.querySelectorAll(`[data-critere="${c}"]`);
    btnOk.classList.add('ok-sel');
    btnOk.setAttribute('aria-pressed', 'true');
    btnNc.classList.remove('nc-sel');
    btnNc.setAttribute('aria-pressed', 'false');
    const obsEl = document.getElementById(`rec-obs-${c}`);
    if (obsEl) { obsEl.value = ''; obsEl.hidden = true; }
  });
}

document.querySelectorAll('[data-critere]').forEach(btn => {
  btn.addEventListener('click', () => {
    const c   = btn.dataset.critere;
    const val = parseInt(btn.dataset.val, 10);
    criteres[c] = val;

    const [btnOk, btnNc] = document.querySelectorAll(`[data-critere="${c}"]`);
    if (val === 1) {
      btnOk.classList.add('ok-sel');
      btnNc.classList.remove('nc-sel');
      btnOk.setAttribute('aria-pressed', 'true');
      btnNc.setAttribute('aria-pressed', 'false');
    } else {
      btnNc.classList.add('nc-sel');
      btnOk.classList.remove('ok-sel');
      btnNc.setAttribute('aria-pressed', 'true');
      btnOk.setAttribute('aria-pressed', 'false');
    }

    const obsEl = document.getElementById(`rec-obs-${c}`);
    if (obsEl) obsEl.hidden = (val === 1);
  });
});

function majBtnAjouter() {
  // Lot et DLC ne sont PLUS bloquants : un produit sans lot/DLC est accepté et
  // mis « en attente » (à compléter via la tâche HACCP). Seul le produit est requis.
  // Une date saisie mais invalide (DLC passée) reste bloquante.
  const dateInvalide = elDlc.classList.contains('rec-champ-invalide');
  const ok = produitSelectionne !== null && !dateInvalide;
  elBtnAjouter.disabled   = !ok;
  if (elBtnEnregistrer) elBtnEnregistrer.disabled = !ok;
}

function mettreEnEvidenceChampsManquants() {
  let premier = null;
  if (!produitSelectionne) {
    elProdSearch.classList.add('rec-champ-invalide');
    elProdSearch.title = 'Sélectionnez un produit dans la liste';
    premier = premier || elProdSearch;
  }
  // Seule une date saisie mais invalide (DLC dans le passé) bloque l'ajout.
  // Lot/DLC vides sont autorisés (le produit partira « en attente »).
  if (elDlc.classList.contains('rec-champ-invalide')) {
    elDlc.title = 'La DLC ne peut pas être antérieure à la date de réception';
    premier = premier || elDlc;
  }
  if (premier) {
    premier.focus();
    // Afficher le tooltip natif temporairement
    const tip = premier.title;
    if (tip) {
      // Force un re-focus pour déclencher l'affichage natif
      premier.blur();
      premier.focus();
    }
  }
  return premier !== null;
}

// Retirer la mise en évidence au focus/input
[elLot, elDlc, elProdSearch].forEach(el => {
  el.addEventListener('input', () => { el.classList.remove('rec-champ-invalide'); el.title = ''; });
  el.addEventListener('focus', () => { el.classList.remove('rec-champ-invalide'); el.title = ''; });
});

// ── Pas de N° de lot : 2 options (lot interne OU en attente) ─
const elLotChoix        = document.getElementById('rec-lot-choix');
const elLotChoixInterne = document.getElementById('rec-lot-choix-interne');
const elLotChoixAttente = document.getElementById('rec-lot-choix-attente');

// ── N° de bon de livraison (1 par réception, préfixe des lots internes) ──
// Enregistre le n° BL sur la réception. Requis pour générer un lot interne au
// format {BL}-{code article}-{JJMMAA}.
async function validerNumeroBl() {
  const numero = (elNumeroBl.value || '').trim();
  if (!numero) {
    afficherHintBl('Saisir un numéro de BL.', true);
    return false;
  }
  // La réception n'existe pas encore (saisie avant le passage à l'étape produits) :
  // on mémorise le n° localement, il sera enregistré à la création de la réception.
  if (!receptionId) {
    numeroBlValide = numero;
    afficherHintBl(`✔ BL enregistré : ${numero} (rattaché au démarrage de la réception)`, false);
    return true;
  }
  try {
    elBtnBlValider.disabled = true;
    await apiFetch(`/api/receptions/${receptionId}/numero-bl`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ numero_bon_livraison: numero }),
    });
    numeroBlValide = numero;
    afficherHintBl(`✔ BL enregistré : ${numero}`, false);
    return true;
  } catch (e) {
    afficherHintBl(`Erreur : ${e.message}`, true);
    return false;
  } finally {
    elBtnBlValider.disabled = false;
  }
}
function afficherHintBl(msg, erreur) {
  if (!elNumeroBlHint) return;
  elNumeroBlHint.textContent = msg;
  elNumeroBlHint.style.color = erreur ? '#991b1b' : '#166534';
  elNumeroBlHint.hidden = false;
}
if (elBtnBlValider) {
  elBtnBlValider.addEventListener('click', validerNumeroBl);
}
// Toute modification après validation invalide l'état enregistré.
if (elNumeroBl) {
  elNumeroBl.addEventListener('input', () => {
    if ((elNumeroBl.value || '').trim() !== numeroBlValide) {
      numeroBlValide = '';
      if (elNumeroBlHint) elNumeroBlHint.hidden = true;
    }
  });
}

// Clic « Pas de N° de lot » → afficher le choix (au lieu de générer directement)
elBtnPasLot.addEventListener('click', () => {
  if (!produitSelectionne || !receptionId) return;
  if (elLotChoix) elLotChoix.hidden = !elLotChoix.hidden;
});

// Option 1 : générer un lot interne (le produit entre en stock normalement)
if (elLotChoixInterne) {
  elLotChoixInterne.addEventListener('click', async () => {
    if (!produitSelectionne || !receptionId) return;
    // Le BL doit être enregistré avant de générer un lot interne (préfixe du lot).
    if (!numeroBlValide) {
      if ((elNumeroBl.value || '').trim()) {
        const ok = await validerNumeroBl();
        if (!ok) return;
      } else {
        afficherHintBl('Saisir et valider le n° de BL avant de générer un lot interne.', true);
        elNumeroBl.focus();
        return;
      }
    }
    elLotChoixInterne.disabled = true;
    elLotChoixInterne.textContent = '⏳…';
    try {
      // code_article du catalogue (article catalogue) ou code_unique (produit interne).
      const code = produitSelectionne.code_article || produitSelectionne.code_unique || '';
      const data = await apiFetch(
        `/api/receptions/${receptionId}/lot-interne?code_article=${encodeURIComponent(code)}`
      );
      const lotNum = data.lot_interne;
      elLot.value    = lotNum;
      elLot.readOnly = true;
      elLot.style.background = '#f0faf3';
      elLotGenere.textContent = `Lot interne : ${lotNum}`;
      elLotGenere.hidden = false;
      elBtnPasLot.hidden = true;
      elBtnAnnulerLot.hidden = false;
      if (elLotChoix) elLotChoix.hidden = true;
      lotInterneGenere = true;
      setLotsSuppVisible(false);
      majBtnAjouter();
    } catch (e) {
      alert(`Erreur génération lot : ${e.message}`);
    } finally {
      elLotChoixInterne.disabled = false;
      elLotChoixInterne.textContent = '🏷️ Générer un lot interne';
    }
  });
}

// Option 2 : laisser en attente (lot vide → produit hors stock à compléter plus tard)
if (elLotChoixAttente) {
  elLotChoixAttente.addEventListener('click', () => {
    elLot.value = '';
    elLot.readOnly = false;
    lotInterneGenere = false;
    elLotGenere.textContent = '⛔ En attente — N° de lot à compléter plus tard';
    elLotGenere.hidden = false;
    if (elLotChoix) elLotChoix.hidden = true;
    setLotsSuppVisible(false);
    majBtnAjouter();
  });
}

elBtnAnnulerLot.addEventListener('click', () => {
  elLot.value    = '';
  elLot.readOnly = false;
  elLot.style.background = '';
  elLotGenere.hidden = true;
  elBtnPasLot.hidden = false;
  elBtnAnnulerLot.hidden = true;
  lotInterneGenere = false;
  setLotsSuppVisible(true);
  majBtnAjouter();
});

elLot.addEventListener('input', majBtnAjouter);

// ── Lot interne sur toute la commande ──────────────────────
// Applique la règle {BL}-{code article}-{JJMMAA} à toutes les lignes déjà
// ajoutées qui n'ont pas de N° de lot (fournisseur sans lot sur son BL).
// Le n° de BL est requis comme préfixe : on le valide d'abord si besoin.
if (elBtnLotsCommande) {
  elBtnLotsCommande.addEventListener('click', async () => {
    if (!receptionId) return;
    // Le BL doit être enregistré avant de générer les lots internes.
    if (!numeroBlValide) {
      if ((elNumeroBl.value || '').trim()) {
        const ok = await validerNumeroBl();
        if (!ok) return;
      } else {
        afficherHintLotsCommande(
          'Saisir et valider le n° de BL (étape précédente) avant de générer les lots internes.',
          true
        );
        return;
      }
    }
    elBtnLotsCommande.disabled = true;
    const label = elBtnLotsCommande.textContent;
    elBtnLotsCommande.textContent = '⏳ Génération…';
    try {
      const res = await apiFetch(`/api/receptions/${receptionId}/lots-internes`, {
        method: 'POST',
      });
      // Recharger les lignes depuis le serveur (lots + statuts à jour).
      await rechargerLignesReception();
      const msgs = [`✔ ${res.generes} lot(s) interne(s) généré(s)`];
      if (res.deja_lot)        msgs.push(`${res.deja_lot} déjà tracé(s)`);
      if (res.restant_attente) msgs.push(`${res.restant_attente} encore en attente (DLC/date à compléter)`);
      afficherHintLotsCommande(msgs.join(' · ') + '.', res.restant_attente > 0);
    } catch (e) {
      afficherHintLotsCommande('Erreur : ' + e.message, true);
    } finally {
      elBtnLotsCommande.disabled = false;
      elBtnLotsCommande.textContent = label;
    }
  });
}

function afficherHintLotsCommande(msg, alerte) {
  if (!elLotsCommandeHint) return;
  elLotsCommandeHint.textContent = msg;
  elLotsCommandeHint.style.color = alerte ? '#991b1b' : '#166534';
  elLotsCommandeHint.hidden = false;
}

// Recharge la liste des lignes de la réception en cours depuis le serveur.
async function rechargerLignesReception() {
  if (!receptionId) return;
  const rec = await apiFetch(`/api/receptions/${receptionId}`);
  lignesAjoutees = (rec.lignes || []).map(l => _ligneToLocal(l));
  majListeLignes();
}

// ── N° de lot supplémentaires ──────────────────────────────
// Permet de saisir plusieurs n° de lot pour un même produit. À l'ajout, une
// ligne de réception distincte est créée par lot (mêmes critères/DLC/origine).
// Désactivé quand le lot est interne ou « en attente » (pas de lot fournisseur).
function ajouterChampLotSupp(valeur = '', dlcVal = '') {
  if (!elLotsSupp) return;
  const row = document.createElement('div');
  row.className = 'rec-lot-supp-row';

  // Ligne lot
  const lotRow = document.createElement('div');
  lotRow.style.cssText = 'display:flex;gap:.5rem;align-items:center;';

  const input = document.createElement('input');
  input.type = 'text';
  input.className = 'rec-input rec-lot-input rec-lot-supp-input';
  input.placeholder = 'ex : LOT-2026-002';
  input.autocomplete = 'off';
  input.setAttribute('aria-label', 'Numéro de lot fournisseur supplémentaire');
  input.value = valeur;
  input.style.flex = '1';
  input.addEventListener('input', majBtnAjouter);

  const rm = document.createElement('button');
  rm.type = 'button';
  rm.className = 'rec-fourn-clear';
  rm.setAttribute('aria-label', 'Retirer ce n° de lot');
  rm.textContent = '✕';
  rm.style.flexShrink = '0';
  rm.addEventListener('click', () => {
    row.remove();
    majLotsSuppHint();
    majBtnAjouter();
  });

  lotRow.appendChild(input);
  lotRow.appendChild(rm);

  // Ligne DLC
  const dlcRow = document.createElement('div');
  dlcRow.style.cssText = 'display:flex;gap:.5rem;align-items:center;margin-top:.3rem;';

  const dlcLabel = document.createElement('span');
  dlcLabel.className = 'rec-lot-supp-dlc-label';
  // Le libellé s'adapte au mode de date courant
  dlcLabel.textContent = dlcMode === 'abattage' ? "Date d'abattage :" : 'DLC :';
  dlcLabel.style.cssText = 'font-size:.8rem;color:var(--color-offline);white-space:nowrap;flex-shrink:0;';

  const dlcInput = document.createElement('input');
  dlcInput.type = 'date';
  dlcInput.className = 'rec-input rec-lot-supp-dlc';
  dlcInput.setAttribute('aria-label', dlcMode === 'abattage' ? "Date d'abattage pour ce lot" : 'DLC pour ce lot');
  dlcInput.value = dlcVal;
  dlcInput.style.flex = '1';

  dlcRow.appendChild(dlcLabel);
  dlcRow.appendChild(dlcInput);

  row.appendChild(lotRow);
  row.appendChild(dlcRow);
  elLotsSupp.appendChild(row);
  majLotsSuppHint();
  input.focus();
}

// Lots supplémentaires saisis : retourne [{lot, dlc}] (valeurs non vides)
function lotsSuppValeurs() {
  if (!elLotsSupp) return [];
  return [...elLotsSupp.querySelectorAll('.rec-lot-supp-row')].map(row => ({
    lot: (row.querySelector('.rec-lot-supp-input')?.value || '').trim(),
    dlc: (row.querySelector('.rec-lot-supp-dlc')?.value   || ''),
  })).filter(p => p.lot);
}

function viderLotsSupp() {
  if (elLotsSupp) elLotsSupp.innerHTML = '';
  majLotsSuppHint();
}

function majLotsSuppHint() {
  if (elLotsSuppHint) {
    elLotsSuppHint.hidden = !(elLotsSupp && elLotsSupp.children.length > 0);
  }
}

// Masque l'ajout de lots multiples quand le lot n'est pas un lot fournisseur saisi
function setLotsSuppVisible(visible) {
  if (elBtnAddLot) elBtnAddLot.hidden = !visible;
  if (!visible) viderLotsSupp();
}

if (elBtnAddLot) {
  elBtnAddLot.addEventListener('click', () => ajouterChampLotSupp());
}

// ── DLC / DLUO toggle ──────────────────────────────────────
elDlcBtn.addEventListener('click', () => {
  dlcMode = 'dlc';
  elDlcBtn.classList.add('ok-sel');
  elDluoBtn.classList.remove('ok-sel');
  elDlcBtn.setAttribute('aria-pressed', 'true');
  elDluoBtn.setAttribute('aria-pressed', 'false');
  elDlcLabelText.textContent = 'DLC';
});
elDluoBtn.addEventListener('click', () => {
  dlcMode = 'dluo';
  elDluoBtn.classList.add('ok-sel');
  elDlcBtn.classList.remove('ok-sel');
  elDluoBtn.setAttribute('aria-pressed', 'true');
  elDlcBtn.setAttribute('aria-pressed', 'false');
  elDlcLabelText.textContent = 'DLUO';
});

// Adapte le champ date selon le type de DLC du catalogue.
//  - 'date_abattage' → libellé « Date d'abattage », toggle DLC/DLUO masqué, date passée (carcasse)
//  - 'no_dlc'        → champ date masqué (aucune date requise)
//  - 'dlc' / null    → comportement standard (toggle DLC/DLUO visible)
function appliquerModeDate(dlcType) {
  const toggle  = document.querySelector('.rec-dlc-toggle');
  const groupe  = elDlc ? elDlc.closest('.rec-form-group') : null;
  if (dlcType === 'date_abattage') {
    dlcMode = 'abattage';
    elDlcLabelText.textContent = "Date d'abattage";
    if (toggle)  toggle.hidden = true;
    if (groupe)  groupe.hidden = false;
    elDlc.removeAttribute('min'); // l'abattage est une date passée
  } else if (dlcType === 'no_dlc') {
    dlcMode = 'no_dlc';
    if (groupe) groupe.hidden = true;
  } else {
    dlcMode = 'dlc';
    elDlcLabelText.textContent = 'DLC';
    if (toggle) toggle.hidden = false;
    if (groupe) groupe.hidden = false;
    elDlcBtn.classList.add('ok-sel');
    elDluoBtn.classList.remove('ok-sel');
    elDlcBtn.setAttribute('aria-pressed', 'true');
    elDluoBtn.setAttribute('aria-pressed', 'false');
  }
}
elDlc.addEventListener('input', () => {
  // Validation « ≥ date de réception » uniquement pour DLC/DLUO.
  // Une date d'abattage est par nature passée → pas de contrôle de futur.
  if (elDlc.value && dlcMode !== 'abattage') {
    const dateRef = elDateReception.value || new Date().toISOString().slice(0, 10);
    if (elDlc.value < dateRef) {
      elDlc.classList.add('rec-champ-invalide');
    } else {
      elDlc.classList.remove('rec-champ-invalide');
    }
  } else {
    elDlc.classList.remove('rec-champ-invalide');
  }
  majBtnAjouter();
});

function reinitFormProduit() {
  produitSelectionne = null;
  ligneEnEdition     = null;
  lotInterneGenere   = false;
  dlcMode            = 'dlc';
  fournisseurProduitSelected = null;
  catalogueIdPrefill = null;
  dlcTypePrefill     = null;
  substitutionArticle = null;
  if (elSubstitutionCheck) elSubstitutionCheck.checked = false;
  if (elSubstitutionWrap)  elSubstitutionWrap.hidden = true;
  if (elSubstitutionSel)   elSubstitutionSel.hidden = true;
  if (elSubstitutionSearch) elSubstitutionSearch.value = '';

  elProdSel.hidden       = true;
  elProdSearchWrap.hidden = false;
  if (elTempVerdict) elTempVerdict.hidden = true;

  // Réinitialiser le sélecteur fournisseur
  if (elFournProduitSel) {
    elFournProduitSel.value = '';
  }
  elProdSearch.value      = '';
  elProdAutoComplete.hidden = true;

  // Lot
  elLot.value    = '';
  elLot.readOnly = false;
  elLot.style.background = '';
  elLotGenere.hidden = true;
  elBtnPasLot.hidden = false;
  elBtnAnnulerLot.hidden = true;
  if (typeof elLotChoix !== 'undefined' && elLotChoix) elLotChoix.hidden = true;
  // Lots supplémentaires : on repart d'un formulaire propre, ajout réactivé
  if (typeof setLotsSuppVisible === 'function') setLotsSuppVisible(true);

  // Origine : défaut France à chaque nouveau produit
  if (elOrigine) elOrigine.value = 'France';
  if (elOrigineList) elOrigineList.hidden = true;

  // DLC reset to DLC mode (champ + toggle visibles)
  elDlc.value = '';
  appliquerModeDate('dlc');

  elPh.value  = '';
  elPhPlage.textContent = '';
  const elPoidsUnitaire = document.getElementById('rec-poids');
  if (elPoidsUnitaire) elPoidsUnitaire.value = '';

  CRITERES.forEach(c => {
    document.getElementById(`rec-aide-${c}`).textContent = '';
  });
  reinitCriteres();

  // Boutons footer
  elBtnAjouter.hidden    = false;
  if (elBtnEnregistrer) elBtnEnregistrer.hidden = true;

  majBtnAjouter();
}

function majListeLignes() {
  elNbProduits.textContent = lignesAjoutees.length;
  elLignesListe.innerHTML  = '';
  lignesAjoutees.forEach((l, idx) => {
    const carte = document.createElement('div');
    carte.className = 'rec-ligne-carte';
    if (ligneEnEdition && ligneEnEdition.id === l.id) carte.classList.add('edition');

    const info = document.createElement('div');
    info.className = 'rec-ligne-info';

    const nom = document.createElement('div');
    nom.className = 'rec-ligne-nom';
    nom.textContent = l.produit_nom;

    const detail = document.createElement('div');
    detail.className = 'rec-ligne-detail';
    const parts = [];
    if (l.temperature_reception !== null && l.temperature_reception !== undefined) {
      parts.push(`${l.temperature_reception}°C`);
    }
    if (l.numero_lot) parts.push(l.numero_lot);
    if (l.origine) parts.push(`Origine : ${origineCode(l.origine)}`);
    detail.textContent = parts.join(' · ');

    info.appendChild(nom);
    if (parts.length) info.appendChild(detail);

    // Bandeau « en attente » : produit accepté mais hors stock tant que lot/DLC manquant
    if (l.statut === 'en_attente') {
      carte.classList.add('en-attente');
      const att = document.createElement('div');
      att.className = 'rec-ligne-attente';
      att.textContent = `⛔ En attente — ${libelleMotifAttente(l.attente_motif)}`;
      info.appendChild(att);
    }

    const btnModif = document.createElement('button');
    btnModif.className   = 'rec-ligne-modifier';
    btnModif.textContent = '✏️';
    btnModif.title       = 'Modifier ce produit';
    btnModif.addEventListener('click', () => chargerLigneEnEdition(l, idx));

    const badge = document.createElement('span');
    badge.className = 'rec-ligne-badge ' + (l.conforme ? 'ok' : 'nc');
    badge.textContent = l.conforme ? '✓ OK' : '✗ NC';

    carte.appendChild(info);
    carte.appendChild(btnModif);
    carte.appendChild(badge);
    elLignesListe.appendChild(carte);
  });

  elBtnTerminer.disabled = (lignesAjoutees.length === 0);
  majBtnLotsCommande();
}

// Affiche le bouton « lot interne sur toute la commande » dès qu'au moins une
// ligne ajoutée n'a pas de N° de lot (ni fournisseur, ni interne).
function majBtnLotsCommande() {
  if (!elBtnLotsCommande) return;
  const sansLot = lignesAjoutees.filter(
    l => !((l.numero_lot || '').trim()) && !l.lot_interne
  ).length;
  if (sansLot > 0) {
    elBtnLotsCommande.hidden = false;
    elBtnLotsCommande.textContent =
      `🏷️ Lot interne sur toute la commande (${sansLot} sans n° de lot)`;
  } else {
    elBtnLotsCommande.hidden = true;
    if (elLotsCommandeHint) elLotsCommandeHint.hidden = true;
  }
}

// Coche un critère visuel du formulaire unitaire (et son observation).
function appliquerCritereForm(c, val, observation) {
  criteres[c] = val;
  const [btnOk, btnNc] = document.querySelectorAll(`[data-critere="${c}"]`);
  btnOk.classList.toggle('ok-sel', val === 1);
  btnNc.classList.toggle('nc-sel', val === 0);
  btnOk.setAttribute('aria-pressed', val === 1 ? 'true' : 'false');
  btnNc.setAttribute('aria-pressed', val === 0 ? 'true' : 'false');
  const obsEl = document.getElementById(`rec-obs-${c}`);
  if (obsEl) { obsEl.value = observation || ''; obsEl.hidden = (val === 1); }
}

async function chargerLigneEnEdition(ligneLocale, idx) {
  // Relire la ligne en base : le formulaire doit refléter TOUT ce qui est
  // enregistré (critères, observations, poids, pH, substitution…). Sinon
  // « Enregistrer » renverrait un formulaire vide qui écraserait ces valeurs.
  let l;
  try {
    const rec = await apiFetch(`/api/receptions/${receptionId}`);
    l = (rec.lignes || []).find(x => x.id === ligneLocale.id);
  } catch (e) {
    alert(`Impossible de charger ce produit : ${e.message}`);
    return;
  }
  if (!l) { alert('Ce produit est introuvable sur la fiche.'); return; }

  reinitFormProduit();
  ligneEnEdition = { id: l.id, index: idx };

  // Restaurer le produit (produit interne ou article catalogue)
  const produit = l.produit_id ? tousProduits.find(p => p.id === l.produit_id) : null;
  const article = l.catalogue_fournisseur_id
    ? catalogueBl.find(a => a.id === l.catalogue_fournisseur_id) : null;
  if (produit) {
    selectionnerProduit(produit);
  } else {
    selectionnerProduit(article || {
      id: l.catalogue_fournisseur_id || null,
      designation: l.produit_nom || l.designation_libre || 'Article',
      code_article: '',
      dlc_type: l.dlc_type,
    });
  }
  // Référence catalogue + type de date de la ligne (y compris pour un produit interne)
  catalogueIdPrefill = l.catalogue_fournisseur_id || null;
  dlcTypePrefill     = l.dlc_type || dlcTypePrefill;
  appliquerModeDate(dlcTypePrefill);

  // Restaurer le fournisseur de la ligne (id et/ou nom) + sélecteur
  if (l.fournisseur_id || l.fournisseur_nom) {
    fournisseurProduitSelected = {
      id: l.fournisseur_id || null,
      nom: (l.fournisseur_nom || '').trim() || null,
    };
    if (modeMultiFourn && elFournProduitSel) {
      let fIdx = -1;
      if (l.fournisseur_id) {
        fIdx = fournisseursListe.findIndex(f => f.id === l.fournisseur_id);
      }
      if (fIdx < 0 && l.fournisseur_nom) {
        fIdx = fournisseursListe.findIndex(f => (f.nom || '') === l.fournisseur_nom);
      }
      elFournProduitSel.value = fIdx >= 0 ? String(fIdx) : '';
    }
  }

  // Restaurer lot — en édition, on modifie une seule ligne : pas de multi-lot
  setLotsSuppVisible(false);
  elLot.readOnly = false;
  elLot.style.background = '';
  elLot.value = l.numero_lot || '';
  lotInterneGenere = !!l.lot_interne;
  if (lotInterneGenere) {
    elLot.readOnly = true;
    elLot.style.background = '#f0faf3';
    elLotGenere.textContent = `Lot interne : ${l.numero_lot}`;
    elLotGenere.hidden = false;
    elBtnPasLot.hidden = true;
    elBtnAnnulerLot.hidden = false;
  }

  // Restaurer Origine
  if (elOrigine) elOrigine.value = l.origine || 'France';

  // Restaurer la date selon le type de l'article (abattage / sans date / DLC-DLUO)
  if (dlcMode === 'abattage') {
    elDlc.value = l.date_abattage || '';
  } else if (dlcMode !== 'no_dlc') {
    if (l.dluo) {
      dlcMode = 'dluo';
      elDluoBtn.classList.add('ok-sel');
      elDlcBtn.classList.remove('ok-sel');
      elDlcLabelText.textContent = 'DLUO';
      elDlc.value = l.dluo;
    } else {
      elDlc.value = l.dlc || '';
    }
  }

  // Poids, pH, critères visuels + observations, substitution
  const elPoidsUnitaire = document.getElementById('rec-poids');
  if (elPoidsUnitaire) elPoidsUnitaire.value = l.poids_kg ?? '';
  elPh.value = l.ph_valeur ?? '';
  CRITERES.forEach(c => {
    appliquerCritereForm(c, l[`${c}_conforme`] === 0 ? 0 : 1, l[`${c}_observation`]);
  });
  if (l.substitution_article) {
    substitutionArticle = { id: null, designation: l.substitution_article };
    elSubstitutionCheck.checked = true;
    elSubstitutionWrap.hidden = false;
    elSubstitutionSelNom.textContent = l.substitution_article;
    elSubstitutionSel.hidden = false;
  }

  // Boutons footer
  elBtnAjouter.hidden    = true;
  if (elBtnEnregistrer) elBtnEnregistrer.hidden = false;
  majBtnAjouter();
  majListeLignes(); // refresh cartes

  // Scroll vers le formulaire
  document.querySelector('.rec-form-produit').scrollIntoView({ behavior: 'smooth' });
}

elBtnAjouter.addEventListener('click', () => {
  ajouterLigne();
});
// Clic sur zone autour du bouton grisé → mise en évidence des champs manquants
document.querySelector('.rec-step3-footer').addEventListener('click', e => {
  if (e.target === elBtnAjouter || e.target === elBtnEnregistrer) return;
  if (elBtnAjouter.disabled && !elBtnAjouter.hidden) mettreEnEvidenceChampsManquants();
  if (elBtnEnregistrer && elBtnEnregistrer.disabled && !elBtnEnregistrer.hidden) mettreEnEvidenceChampsManquants();
});
if (elBtnEnregistrer) elBtnEnregistrer.addEventListener('click', enregistrerModification);

function _buildPayload() {
  // Article catalogue (pas de produit interne) : designation_libre + catalogue_fournisseur_id
  const estArticleCatalogue = produitSelectionne && !produitSelectionne.nom && produitSelectionne.designation;
  const payload = {
    ...(estArticleCatalogue
      ? { designation_libre: produitSelectionne.designation }
      : { produit_id: produitSelectionne.id }),
    couleur_conforme:     criteres.couleur,
    consistance_conforme: criteres.consistance,
    exsudat_conforme:     criteres.exsudat,
    odeur_conforme:       criteres.odeur,
    lot_interne:          lotInterneGenere ? 1 : 0,
  };
  // Fournisseur du produit : envoyer id (si lié à la table fournisseurs) ET nom (toujours)
  // pour que les fournisseurs en texte libre soient aussi associés à la ligne.
  const fSel = fournisseurProduitSelected
    || (fournisseursListe[0] && (fournisseursListe[0].id || fournisseursListe[0].nom)
        ? { id: fournisseursListe[0].id || null,
            nom: (fournisseursListe[0].nom || '').trim() || null }
        : null);
  if (fSel) {
    if (fSel.id)  payload.fournisseur_id  = fSel.id;
    if (fSel.nom) payload.fournisseur_nom = fSel.nom;
  }
  // La température du camion sert d'évaluation thermique pour chaque produit
  const tempCamion = parseFloat(elTempCamion.value);
  if (!isNaN(tempCamion)) payload.temperature_reception = tempCamion;
  // Observations : toujours envoyées (vides si le critère est conforme), pour
  // qu'une modification remette bien à zéro une observation devenue sans objet.
  CRITERES.forEach(c => {
    const obs = document.getElementById(`rec-obs-${c}`).value.trim();
    payload[`${c}_observation`] = (criteres[c] === 0 && obs) ? obs : null;
  });
  const lot = elLot.value.trim();
  if (lot) payload.numero_lot = lot;
  const origineVal = (elOrigine && elOrigine.value || '').trim();
  payload.origine = origineVal || 'France';
  const dateVal = elDlc.value;
  if (dateVal) {
    if (dlcMode === 'dluo')          payload.dluo          = dateVal;
    else if (dlcMode === 'abattage') payload.date_abattage = dateVal;
    else                             payload.dlc           = dateVal;
  }
  const ph = parseFloat(elPh.value);
  payload.ph_valeur = isNaN(ph) ? null : ph;
  const elPoidsUnitaire = document.getElementById('rec-poids');
  if (elPoidsUnitaire) {
    const poids = parseFloat(elPoidsUnitaire.value);
    if (!isNaN(poids) && poids > 0) payload.poids_kg = poids;
  }
  // Référence catalogue issue de la commande (suivi du stock par référence)
  if (catalogueIdPrefill) payload.catalogue_fournisseur_id = catalogueIdPrefill;
  // Type de DLC catalogue → détermine l'exigence de traçabilité (statut en attente)
  if (dlcTypePrefill) payload.dlc_type = dlcTypePrefill;
  // Substitution : article commandé initialement livré à la place de ce produit
  payload.substitution_article = substitutionArticle ? substitutionArticle.designation : null;
  return payload;
}

// Convertit une ligne renvoyée par le serveur en ligne locale (liste, récap,
// procédure NC). `produit` (facultatif) ne sert qu'à nommer une ligne fraîchement
// créée, dont la réponse serveur ne porte pas encore le libellé.
function _ligneToLocal(ligne, produit = null) {
  const motifsNc = [];
  if (ligne.temperature_conforme === 0) motifsNc.push('température');
  if (ligne.couleur_conforme     === 0) motifsNc.push('couleur');
  if (ligne.consistance_conforme === 0) motifsNc.push('consistance');
  if (ligne.exsudat_conforme     === 0) motifsNc.push('exsudat');
  if (ligne.odeur_conforme       === 0) motifsNc.push('odeur');
  if (ligne.ph_conforme          === 0) motifsNc.push('pH');

  // Résoudre le fournisseur : priorité aux champs renvoyés par le serveur
  // (corrects en mode batch multi-commandes), sinon repli sur la sélection locale.
  let fournId  = ligne.fournisseur_id  ?? null;
  let fournNom = ligne.fournisseur_nom ?? null;
  if (!fournId && !fournNom) {
    const fSel = fournisseurProduitSelected
      || (fournisseursListe[0] && (fournisseursListe[0].id || fournisseursListe[0].nom)
          ? { id: fournisseursListe[0].id || null,
              nom: (fournisseursListe[0].nom || '').trim() || null }
          : null);
    fournId  = fSel ? fSel.id  : null;
    fournNom = fSel ? fSel.nom : null;
  }
  if (!fournNom && fournId) {
    const fObj = tousFournisseurs.find(f => f.id === fournId);
    if (fObj) fournNom = fObj.nom;
  }

  const estCat = produit && !produit.nom && produit.designation;
  const nomLocal = estCat ? produit.designation : (produit ? produit.nom : null);
  return {
    id:                  ligne.id,
    produit_id:          ligne.produit_id ?? null,
    produit_nom:         ligne.produit_nom || nomLocal || ligne.designation_libre || 'Article',
    catalogue_id:        ligne.catalogue_fournisseur_id || null,
    fournisseur_id:      fournId,
    fournisseur_nom:     fournNom,
    conforme:            ligne.conforme,
    temperature_reception: ligne.temperature_reception,
    temperature_cible:   ligne.temperature_cible ?? null,
    poids_kg:            ligne.poids_kg || null,
    numero_lot:          ligne.numero_lot,
    lot_interne:         ligne.lot_interne,
    origine:             ligne.origine || 'France',
    dlc:                 ligne.dlc,
    dluo:                ligne.dluo,
    date_abattage:       ligne.date_abattage || null,
    statut:              ligne.statut || 'complet',
    attente_motif:       ligne.attente_motif || null,
    motifs:              motifsNc,
    substitution_article: ligne.substitution_article || null,
  };
}

// Libellé court du motif d'attente (lot/DLC manquant)
function libelleMotifAttente(motif) {
  if (motif === 'lot_dlc') return 'lot + DLC à compléter';
  if (motif === 'lot')     return 'lot à compléter';
  if (motif === 'dlc')     return 'DLC à compléter';
  return 'à compléter';
}

async function ajouterLigne() {
  if (!produitSelectionne || !receptionId) return;

  // Plusieurs n° de lot → 1 ligne de réception par lot, chacun avec sa propre DLC.
  const payloadBase = _buildPayload();
  const lotPrincipal = (elLot.value || '').trim();
  const dlcPrincipale = elDlc.value; // déjà intégrée dans payloadBase
  const lotsSupp = lotsSuppValeurs(); // [{lot, dlc}]

  // Construire la liste finale de paires {lot, dlc}, dédupliquées par n° de lot.
  const seenLots = new Set();
  const paires = [];
  if (lotPrincipal) seenLots.add(lotPrincipal);
  paires.push({ lot: lotPrincipal, dlc: dlcPrincipale });
  for (const { lot, dlc } of lotsSupp) {
    if (!lot || seenLots.has(lot)) continue;
    seenLots.add(lot);
    paires.push({ lot, dlc: dlc || dlcPrincipale });
  }
  // Si aucun lot saisi (produit en attente), on garde la paire vide pour 1 ligne.

  elBtnAjouter.disabled = true;
  elBtnAjouter.textContent = paires.length > 1 ? `Ajout (0/${paires.length})…` : 'Ajout…';

  try {
    for (let i = 0; i < paires.length; i++) {
      const { lot, dlc } = paires[i];
      const payload = { ...payloadBase };

      if (lot) payload.numero_lot = lot;
      else     delete payload.numero_lot;

      // DLC spécifique à ce lot (override si différente du lot principal)
      if (dlc && dlc !== dlcPrincipale) {
        delete payload.dlc;
        delete payload.dluo;
        delete payload.date_abattage;
        if (dlcMode === 'dluo')          payload.dluo          = dlc;
        else if (dlcMode === 'abattage') payload.date_abattage = dlc;
        else                             payload.dlc           = dlc;
      }

      const ligne = await apiFetch(`/api/receptions/${receptionId}/lignes`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      lignesAjoutees.push(_ligneToLocal(ligne, produitSelectionne));
      if (paires.length > 1) {
        elBtnAjouter.textContent = `Ajout (${i + 1}/${paires.length})…`;
      }
    }

    // Sauvegarder le fournisseur avant le reinit (objet {id, nom})
    if (fournisseurProduitSelected) {
      dernierFournisseurProduit = { ...fournisseurProduitSelected };
    } else if (fournisseursListe[0] && (fournisseursListe[0].id || fournisseursListe[0].nom)) {
      dernierFournisseurProduit = {
        id: fournisseursListe[0].id || null,
        nom: (fournisseursListe[0].nom || '').trim() || null,
      };
    } else {
      dernierFournisseurProduit = null;
    }

    majListeLignes();
    reinitFormProduit();
    document.querySelector('.rec-produits-liste-ajoutee').scrollTop = 9999;

    // Proposer le même fournisseur pour le prochain produit
    afficherModalFournisseur();

  } catch (err) {
    alert(`Erreur lors de l'ajout : ${err.message}`);
    majListeLignes(); // refléter les lignes éventuellement déjà créées
  } finally {
    elBtnAjouter.disabled = !produitSelectionne;
    elBtnAjouter.textContent = '+ Ajouter';
  }
}

/** Affiche le modal "Même fournisseur ?" pour le prochain produit. */
function afficherModalFournisseur() {
  if (!dernierFournisseurProduit) return;
  // En mono-fournisseur, inutile de demander : c'est forcément le même.
  if (!modeMultiFourn || fournisseursListe.length <= 1) return;

  // Nom à afficher : déjà porté par l'objet, sinon résolution par id
  let nomFourn = dernierFournisseurProduit.nom || null;
  if (!nomFourn && dernierFournisseurProduit.id) {
    const fournObj = fournisseursListe.find(f => f.id === dernierFournisseurProduit.id)
      || tousFournisseurs.find(f => f.id === dernierFournisseurProduit.id);
    if (fournObj) nomFourn = fournObj.nom;
  }
  if (!nomFourn) return;

  elDialogFournTexte.textContent =
    `Même fournisseur que le produit précédent ? (${nomFourn})`;
  elDialogFourn.hidden = false;
}

async function enregistrerModification() {
  if (!produitSelectionne || !receptionId || !ligneEnEdition) return;

  if (elBtnEnregistrer) { elBtnEnregistrer.disabled = true; elBtnEnregistrer.textContent = 'Enregistrement…'; }

  try {
    const ligne = await apiFetch(
      `/api/receptions/${receptionId}/lignes/${ligneEnEdition.id}`,
      {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(_buildPayload()),
      }
    );

    lignesAjoutees[ligneEnEdition.index] = _ligneToLocal(ligne, produitSelectionne);
    majListeLignes();
    reinitFormProduit();

  } catch (err) {
    alert(`Erreur lors de la modification : ${err.message}`);
  } finally {
    if (elBtnEnregistrer) { elBtnEnregistrer.disabled = false; elBtnEnregistrer.textContent = '✓ Enregistrer'; }
  }
}

// ═══════════════════════════════════════════════════════════
//  EXTRACTION OCR DU BON DE LIVRAISON (étape 3)
//  Lit la photo BL déjà stockée et pré-remplit les cartes batch.
//  Garde-fou HACCP : rien n'est enregistré ici — l'utilisateur valide
//  chaque ligne (lot/DLC) avant la suite. Les lignes douteuses sont surlignées.
// ═══════════════════════════════════════════════════════════
const elOcrBloc   = document.getElementById('rec-ocr-bloc');
const elBtnOcrBl  = document.getElementById('rec-btn-ocr-bl');
const elOcrStatut = document.getElementById('rec-ocr-statut');

// Affiche le bloc OCR si une photo de BL a été prise (1er fournisseur).
// Affiché dès qu'il y a une photo de BL et que la fiche est créée (receptionId).
// Fonctionne dans les DEUX cas :
//  • sans commande → l'OCR crée les cartes
//  • avec commande → l'OCR remplit lot/DLC sur les cartes déjà créées (cas le
//    plus utile : on connaît les articles attendus, l'OCR complète la traçabilité)
function majBlocOcr() {
  if (!elOcrBloc) return;
  const aPhotoBl = (fournisseursListe[0]?.photos || []).length > 0;
  elOcrBloc.hidden = !(aPhotoBl && receptionId);
  if (elOcrStatut) elOcrStatut.hidden = true;
}

if (elBtnOcrBl) {
  elBtnOcrBl.addEventListener('click', lancerExtractionOcr);
}

async function lancerExtractionOcr() {
  if (!receptionId) return;
  elBtnOcrBl.disabled = true;
  elBtnOcrBl.textContent = '⏳ Lecture du BL en cours…';
  if (elOcrStatut) { elOcrStatut.hidden = false; elOcrStatut.className = 'rec-ocr-statut'; elOcrStatut.textContent = 'Analyse de la photo…'; }
  const barre = demarrerBarreOcr(elOcrStatut);

  try {
    const data = await apiFetch(`/api/receptions/${receptionId}/ocr-bl`, { method: 'POST' });
    barre.terminer();
    const lignes = data.lignes || [];
    if (!lignes.length) {
      throw new Error("Aucun article lu sur le BL. Saisie manuelle nécessaire.");
    }
    // Pré-remplir le n° BL extrait (à confirmer manuellement via "Valider").
    if (data.numero_bl && elNumeroBl && !numeroBlValide) {
      elNumeroBl.value = data.numero_bl;
      afficherHintBl('N° BL extrait du BL — vérifier puis cliquer « Valider ».', false);
    }
    prefillBatchDepuisOcr(lignes);
    ocrFaitBrouillon = true;
    planifierSauvegardeBrouillon();

    const nbSuspect = lignes.filter(l => l.dlc_suspecte).length;
    elOcrBloc.hidden = true;  // l'extraction est faite, on masque le bouton
    if (elOcrStatut) {
      elOcrStatut.hidden = false;
      elOcrStatut.className = 'rec-ocr-statut ok';
      elOcrStatut.textContent = nbSuspect
        ? `✓ ${lignes.length} article(s) lus — ⚠️ ${nbSuspect} à vérifier (surlignés). Contrôlez chaque DLC.`
        : `✓ ${lignes.length} article(s) lus. Contrôlez chaque ligne avant d'enregistrer.`;
      // Coût réel de l'appel (tokens exacts renvoyés par l'API, pas une estimation).
      if (data._meta) {
        const m = data._meta;
        const petitCout = document.createElement('div');
        petitCout.className = 'rec-ocr-cout';
        petitCout.textContent = `🪙 ${m.tokens_entree.toLocaleString('fr-FR')} tokens entrée `
          + `+ ${m.tokens_sortie.toLocaleString('fr-FR')} tokens sortie — coût ≈ $${m.cout_usd.toFixed(4)}`;
        elOcrStatut.appendChild(petitCout);
      }
    }
  } catch (err) {
    barre.annuler();
    elBtnOcrBl.disabled = false;
    elBtnOcrBl.textContent = '🔍 Extraire le BL automatiquement';
    if (elOcrStatut) {
      elOcrStatut.hidden = false;
      elOcrStatut.className = 'rec-ocr-statut erreur';
      elOcrStatut.textContent = `⚠️ ${err.message}`;
    }
  }
}

// Barre de progression « estimée » pour l'OCR : l'extraction est un appel unique
// (analyse Claude vision, ~15-30 s) dont on ne connaît pas l'avancement réel. On
// anime donc une barre qui monte progressivement vers 90 % sur une durée typique,
// puis se complète à 100 % à la réception de la réponse. But : donner à l'utilisateur
// un repère « combien de temps attendre » plutôt qu'un simple ⏳ figé.
// `ancre` : élément après lequel la barre est insérée (comme frère). Une barre
// déjà présente est réutilisée (cas « relancer l'OCR »).
function demarrerBarreOcr(ancre) {
  injecterStylesBarreOcr();
  let wrap = ancre && ancre.nextElementSibling && ancre.nextElementSibling.classList.contains('ocr-barre')
    ? ancre.nextElementSibling : null;
  if (!wrap && ancre && ancre.parentNode) {
    wrap = document.createElement('div');
    wrap.className = 'ocr-barre';
    wrap.innerHTML = '<div class="ocr-barre-piste"><div class="ocr-barre-jauge"></div></div>'
                   + '<div class="ocr-barre-txt">0 %</div>';
    ancre.parentNode.insertBefore(wrap, ancre.nextSibling);
  }
  const jauge = wrap ? wrap.querySelector('.ocr-barre-jauge') : null;
  const txt   = wrap ? wrap.querySelector('.ocr-barre-txt')   : null;

  const DUREE_ESTIMEE = 22000;  // ms : durée typique d'un appel OCR
  const PLAFOND = 90;           // on ne dépasse pas 90 % tant que ce n'est pas fini
  const t0 = Date.now();
  let timer = null;

  function rendu(pct) {
    if (jauge) jauge.style.width = pct + '%';
    if (txt)   txt.textContent = Math.round(pct) + ' %';
  }
  function tick() {
    const ecoule = Date.now() - t0;
    // Progression qui ralentit en approchant du plafond (asymptotique).
    const pct = PLAFOND * (1 - Math.exp(-ecoule / (DUREE_ESTIMEE / 2.3)));
    rendu(pct);
    timer = setTimeout(tick, 150);
  }
  if (wrap) { wrap.hidden = false; tick(); }

  return {
    terminer() {
      clearTimeout(timer);
      rendu(100);
      if (wrap) { wrap.classList.add('ocr-barre--ok'); setTimeout(() => wrap.remove(), 600); }
    },
    annuler() {
      clearTimeout(timer);
      if (wrap) wrap.remove();
    },
  };
}

let _stylesBarreOcrInjectes = false;
function injecterStylesBarreOcr() {
  if (_stylesBarreOcrInjectes) return;
  _stylesBarreOcrInjectes = true;
  const st = document.createElement('style');
  st.textContent = `
    .ocr-barre { margin-top:.6rem; }
    .ocr-barre-piste {
      height:8px; border-radius:6px; background:#e5ddd4; overflow:hidden;
    }
    .ocr-barre-jauge {
      height:100%; width:0%; border-radius:6px;
      background:linear-gradient(90deg,#c8852f,#e0a64b);
      transition:width .15s linear;
    }
    .ocr-barre--ok .ocr-barre-jauge { background:#3aa657; }
    .ocr-barre-txt {
      margin-top:.25rem; font-size:.78rem; font-weight:600; color:#5a3e28;
      text-align:right;
    }`;
  document.head.appendChild(st);
}

// Construit les cartes batch à partir des lignes OCR et pré-remplit lot/DLC/poids.
// Réutilise le mode batch existant : chaque ligne OCR devient un « ligneCmd »
// minimal (pas de catalogue, désignation = libellé lu). L'utilisateur corrige.
function prefillBatchDepuisOcr(lignes) {
  // Si une commande est déjà liée, des cartes batch existent déjà : on REMPLIT
  // ces cartes par appariement (sans les recréer). Sinon, on crée une carte par
  // ligne OCR.
  const commandeLiee = modeBatch && batchLignes.length > 0;
  if (commandeLiee) {
    prefillCartesExistantes(lignes);
  } else {
    creerCartesDepuisOcr(lignes);
  }
  majBtnTerminerBatch();
  // Alerte d'écart prix vs catalogue, en un seul appel (non bloquant).
  comparerPrixToutesCartes();
  majTotalReception();
}

// Normalise un libellé pour comparer deux désignations (minuscules, sans accents,
// sans ponctuation). Sert à apparier une ligne OCR à une carte de commande.
function _normLibelle(s) {
  return (s || '')
    .toLowerCase()
    .normalize('NFD').replace(/[̀-ͯ]/g, '')   // retire les accents
    .replace(/[^a-z0-9]+/g, ' ')
    .trim();
}

// Mots de conditionnement / unités / mentions commerciales, communs à beaucoup
// d'articles d'un même fournisseur (« Chipolata BQT 28P/1,680KG PV » et
// « Merguez BQT 28P/2,24KG PV ») : ils ne disent rien de l'article et faisaient
// rattacher des articles différents à la même carte.
const MOTS_CONDITIONNEMENT = new Set([
  'bqt', 'barquette', 'pce', 'piece', 'pieces', 'pv', 'scht', 'sachet', 'bcl', 'pch',
  'ter', 'terrine', 'seau', 'plat', 'bras', 'col', 'colis', 'kg', 'gr', 'rg', 'sv',
  'uvc', 'ppf', 'lsa', 'vf', 'vpf', 'env', 'carton', 'ctn', 'unite',
]);

// Mots qui identifient l'article : ni chiffres (poids, « 28P », « 12x170G »),
// ni conditionnement, ni mots vides.
function _motsSignificatifs(s) {
  return new Set(_normLibelle(s).split(' ').filter(m =>
    m.length > 1 && !/\d/.test(m) && !MOTS_CONDITIONNEMENT.has(m) && !STOP_WORDS.has(m)));
}

// Score de ressemblance entre deux libellés (0 à 1) sur les mots significatifs,
// rapporté au libellé le PLUS long : « Saucisse herbe » vs « Saucisse francfort » = 0,5
// (pas 1 comme avec l'ancien calcul rapporté au plus court).
function _scoreLibelle(a, b) {
  const ma = _motsSignificatifs(a);
  const mb = _motsSignificatifs(b);
  if (!ma.size || !mb.size) return 0;
  let communs = 0;
  ma.forEach(m => { if (mb.has(m)) communs++; });
  return communs / Math.max(ma.size, mb.size);
}

// Référence article comparable entre BL papier et catalogue : le papier écrit
// souvent les codes avec des zéros en tête (Saveur d'Antoine « 001295 » = « 1295 »,
// Elivia « 07991-07 » = « 7991-7 »).
function _normRef(r) {
  return String(r || '').toLowerCase()
    .split(/[^a-z0-9]+/).filter(Boolean)
    .map(seg => seg.replace(/^0+(?=.)/, ''))
    .join('-');
}

// ── Comparaison prix BL ↔ catalogue (alerte d'écart) ──────────────────────────
// Le calcul €/kg (et la neutralisation du piège kg/colis) est fait CÔTÉ SERVEUR par
// /api/achats/catalogue/comparer-prix, qui connaît le format/poids_colis du catalogue.

// Lit le prix saisi sur une carte (champ principal).
function _prixCarte(etat) {
  const v = parseFloat(etat.el.querySelector('.rec-batch-prix')?.value);
  return isNaN(v) ? null : v;
}

// Peint l'unité + la note d'écart sous le champ prix d'une carte.
function afficherInfoPrixCarte(etat, comp) {
  const zone = etat.el.querySelector('.rec-batch-prix-info');
  if (!zone) return;
  if (!comp) { zone.innerHTML = ''; etat.el.classList.remove('rec-batch-prix-ecart'); return; }

  if (comp.comparable === false || comp.ecart_pct == null) {
    // Pas de comparaison fiable (prix au colis sans poids, viande facturée au colis…).
    zone.innerHTML = `<span class="rec-batch-prix-note neutre">prix indicatif — écart catalogue non calculable</span>`;
    etat.el.classList.remove('rec-batch-prix-ecart');
    return;
  }
  const pct = comp.ecart_pct;
  const ref = comp.prix_kg_catalogue != null ? `${comp.prix_kg_catalogue.toFixed(2)} €/kg` : '—';
  const bl  = comp.prix_kg_bl != null ? `${comp.prix_kg_bl.toFixed(2)} €/kg` : '—';
  if (comp.ecart_significatif && pct > 0) {
    zone.innerHTML = `<span class="rec-batch-prix-note hausse">⚠️ +${pct.toFixed(1)} % vs catalogue (${ref} → ${bl})</span>`;
    etat.el.classList.add('rec-batch-prix-ecart');
  } else if (comp.ecart_significatif && pct < 0) {
    zone.innerHTML = `<span class="rec-batch-prix-note baisse">✓ ${pct.toFixed(1)} % vs catalogue (${ref} → ${bl})</span>`;
    etat.el.classList.remove('rec-batch-prix-ecart');
  } else {
    zone.innerHTML = `<span class="rec-batch-prix-note ok">≈ prix catalogue (${ref})</span>`;
    etat.el.classList.remove('rec-batch-prix-ecart');
  }
}

// Compare le prix d'UNE carte au catalogue (saisie manuelle). Sans article catalogue
// rattaché ou sans prix, on n'affiche rien.
async function comparerPrixCarte(etat) {
  const prix = _prixCarte(etat);
  if (!etat.catalogueId || prix == null) { afficherInfoPrixCarte(etat, null); return; }
  try {
    const r = await apiFetch('/api/achats/catalogue/comparer-prix', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ items: [{
        catalogue_fournisseur_id: etat.catalogueId,
        prix_unitaire: prix,
        unite_prix: etat.unitePrix,
      }] }),
    });
    const comp = (r.resultats || [])[0];
    afficherInfoPrixCarte(etat, comp && comp.trouve ? comp : null);
  } catch (_) { /* silencieux : l'alerte d'écart est un bonus, pas bloquant */ }
}

// Compare en UN SEUL appel le prix de toutes les cartes ayant un article catalogue +
// un prix (après OCR). Réseau DDNS lent → on évite N requêtes.
async function comparerPrixToutesCartes() {
  const cibles = batchLignes.filter(e => e.catalogueId && _prixCarte(e) != null);
  if (!cibles.length) return;
  const items = cibles.map(e => ({
    catalogue_fournisseur_id: e.catalogueId,
    prix_unitaire: _prixCarte(e),
    unite_prix: e.unitePrix,
  }));
  try {
    const r = await apiFetch('/api/achats/catalogue/comparer-prix', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ items }),
    });
    const parId = new Map();
    (r.resultats || []).forEach(res => { if (res.trouve) parId.set(res.catalogue_fournisseur_id, res); });
    cibles.forEach(e => afficherInfoPrixCarte(e, parId.get(e.catalogueId) || null));
  } catch (_) { /* silencieux */ }
}

// Applique lot/DLC/poids d'une ligne OCR sur une carte batch (état existant ou neuf).
// Si le lot principal est déjà rempli (ligne OCR précédente pour le MÊME article :
// article livré en plusieurs lots), on AJOUTE un champ lot supplémentaire au lieu
// d'écraser → 1 ligne de réception par couple (lot, DLC) à la validation.
function _appliquerOcrSurCarte(etat, l) {
  const carte = etat.el;
  const inpLot   = carte.querySelector('.rec-batch-lot');
  const inpDate  = carte.querySelector('.rec-batch-date');
  const inpPoids = carte.querySelector('.rec-batch-poids');
  const inpPrix  = carte.querySelector('.rec-batch-prix');

  // Prix lu sur le BL : on ne remplit le champ que s'il est vide (jamais écraser une
  // saisie manuelle). L'unité (kg/pièce/colis) est mémorisée pour la comparaison €/kg.
  // Plusieurs lots d'un même article partagent en général le même prix unitaire :
  // on garde le premier prix non nul rencontré.
  if (inpPrix && l.prix_unitaire != null && !inpPrix.value) {
    inpPrix.value = l.prix_unitaire;
    // L'unité lue sur le BL est celle du prix affiché : elle prime sur le catalogue.
    if (l.unite_prix) etat.definirUnitePrix(l.unite_prix);
  }
  // Montant imprimé sur le BL (cumulé si l'article est réparti sur plusieurs
  // lignes) : sert de contrôle du total calculé de l'article.
  if (l.montant_ligne != null) {
    etat.montantBl = Math.round(((etat.montantBl || 0) + Number(l.montant_ligne)) * 100) / 100;
  }
  // Prix × quantité ≠ montant du BL : soit l'OCR a pu corriger (unité, poids
  // recalculé depuis le montant → note ℹ), soit non (carte « à vérifier » ⚠️).
  if (l.alerte_prix && !carte.querySelector('.rec-batch-ocr-alerte-prix')) {
    if (l.prix_suspect) carte.classList.add('rec-batch-ocr-suspect');
    const note = document.createElement('div');
    note.className = 'rec-batch-ocr-alerte rec-batch-ocr-alerte-prix'
      + (l.prix_suspect ? '' : ' rec-batch-ocr-info');
    note.textContent = `${l.prix_suspect ? '⚠️' : 'ℹ️'} ${l.alerte_prix}`;
    carte.querySelector('.rec-batch-champs')?.before(note);
  }

  // Date à appliquer selon le type paramétré de l'article :
  //  - no_dlc        → aucune date (champ masqué) ;
  //  - date_abattage → la date lue sur le BL (DLC ou DLUO) EST la date d'abattage ;
  //  - dlc (défaut)  → la DLC lue.
  let dateOcr = '';
  if (etat.dlcType === 'no_dlc')          dateOcr = '';
  else if (etat.dlcType === 'date_abattage') dateOcr = l.dlc || l.dluo || '';
  else                                       dateOcr = l.dlc || '';

  const lotPrincipalRempli = inpLot && inpLot.value.trim() !== '';
  if (l.numero_lot && lotPrincipalRempli && inpLot.value.trim() !== l.numero_lot) {
    // Lot supplémentaire pour cet article (DLC + poids propres au lot).
    ajouterChampLotSuppBatch(etat, l.numero_lot, dateOcr, l.poids_kg != null ? l.poids_kg : '');
    // Lot de plus du même article : ses pièces s'ajoutent à celles déjà lues.
    const inpNbSupp = carte.querySelector('.rec-batch-nb-colis');
    if (inpNbSupp && etat.nbDepuisOcr && Number(l.quantite) > 0) {
      inpNbSupp.value = Number(inpNbSupp.value || 0) + Number(l.quantite);
    }
  } else {
    // On ne remplit que les champs vides : ne jamais écraser une saisie manuelle.
    if (inpLot && l.numero_lot && !inpLot.value.trim())   inpLot.value  = l.numero_lot;
    if (inpDate && dateOcr && !inpDate.value)             inpDate.value = dateOcr;  // ISO
    // Poids principal : le poids LU sur le BL remplace le poids COMMANDÉ pré-rempli
    // (data-prefill) — avant, il ne remplaçait jamais, et la carte gardait le poids
    // commandé au lieu du poids livré. Une saisie à la main n'est jamais écrasée.
    if (inpPoids && l.poids_kg != null && (!inpPoids.value || inpPoids.dataset.prefill)) {
      inpPoids.value = l.poids_kg;
      delete inpPoids.dataset.prefill;
    }
    // Nb de pièces / colis livrés (base du montant d'un prix à la pièce) : même règle.
    const inpNb = carte.querySelector('.rec-batch-nb-colis');
    if (inpNb && Number(l.quantite) > 0 && (!inpNb.value || inpNb.dataset.prefill)) {
      inpNb.value = l.quantite;
      delete inpNb.dataset.prefill;
      etat.nbDepuisOcr = true;
    }
  }

  // Pour un article « date d'abattage », une date antérieure à la livraison est
  // NORMALE (l'abattage précède toujours la réception) : l'OCR ignore le type de
  // l'article et la signale à tort comme suspecte → on neutralise cette alerte.
  const fauxSuspectAbattage = etat.dlcType === 'date_abattage'
    && /antérieure à la livraison/i.test(l.alerte || '');

  if (l.dlc_suspecte && !fauxSuspectAbattage) {
    carte.classList.add('rec-batch-ocr-suspect');
    if (l.alerte && !carte.querySelector('.rec-batch-ocr-alerte:not(.rec-batch-ocr-alerte-prix)')) {
      const note = document.createElement('div');
      note.className = 'rec-batch-ocr-alerte';
      note.textContent = `⚠️ ${l.alerte} — à vérifier`;
      carte.querySelector('.rec-batch-champs')?.before(note);
    }
  }
  majBadgeCarte(etat);
}

// Cas SANS commande : une carte par article. Les lignes OCR partageant le même
// article (même désignation/référence) sont regroupées sur UNE carte : le 1er lot
// remplit le lot principal, les suivants deviennent des lots supplémentaires.
function creerCartesDepuisOcr(lignes) {
  entrerModeBatch();  // remet batchLignes à zéro et affiche la liste
  const elTitre = document.getElementById('rec-batch-titre');
  if (elTitre) elTitre.textContent = 'Articles lus sur le bon de livraison';

  // Clé d'article : référence si présente, sinon désignation normalisée.
  const cartesParArticle = new Map();
  lignes.forEach(l => {
    // Reliquat « 0 livré » (0 colis / 0 kg / 0 €) : pas de carte.
    if (!Number(l.poids_kg) && !Number(l.quantite) && !Number(l.montant_ligne)) return;
    const cle = _normRef(l.reference)
      ? `ref:${_normRef(l.reference)}`
      : `des:${_normLibelle(l.designation)}`;

    if (!cartesParArticle.has(cle)) {
      // Article du catalogue achats correspondant : pour récupérer le dlc_type
      // paramétré (dlc / date_abattage / no_dlc) et la réf catalogue.
      const art = resoudreArticleCatalogue(l);
      creerCarteBatch({
        designation: (art && art.designation) || l.designation || 'Article',
        code_article: (art && art.code_article) || l.reference || null,
        catalogue_fournisseur_id: art ? art.id : null,
        quantite_commandee: l.quantite ?? null,
        unite: 'kg',
        dlc_type: art ? (art.dlc_type || 'dlc') : null,
        _fournisseur_id:  fournisseursListe[0]?.id  || null,
        _fournisseur_nom: fournisseursListe[0]?.nom || null,
      });
      cartesParArticle.set(cle, batchLignes[batchLignes.length - 1]);
    }
    _appliquerOcrSurCarte(cartesParArticle.get(cle), l);
  });
}

// Cas AVEC commande : remplir les cartes existantes. Ordre d'appariement d'une
// ligne lue sur le BL :
//   1) même RÉFÉRENCE article (zéros en tête ignorés) → sans ambiguïté, y compris
//      pour un article livré en plusieurs lots (même carte, lot supplémentaire) ;
//   2) même désignation exactement qu'une carte déjà remplie → lot supplémentaire ;
//   3) carte encore libre la plus ressemblante, si nette (≥ 50 % et sans ex-æquo).
// Avant, 50 % de mots communs suffisaient à rattacher une ligne à une carte DÉJÀ
// remplie : « BQT », « 28P », « PV »… faisaient fusionner Chipolata, Merguez,
// Saucisse herbe et Saucisse francfort sur une seule carte.
function prefillCartesExistantes(lignes) {
  const dispo = [...batchLignes];   // cartes pas encore appariées
  const orphelines = [];            // lignes OCR sans correspondance
  const prendre = (etat) => {
    const i = dispo.indexOf(etat);
    if (i !== -1) dispo.splice(i, 1);
  };

  lignes.forEach(l => {
    const ref = _normRef(l.reference);
    if (ref) {
      const parRef = batchLignes.find(e => _normRef(e.ligneCmd.code_article) === ref);
      if (parRef) { _appliquerOcrSurCarte(parRef, l); prendre(parRef); return; }
    }

    const deja = batchLignes.find(e =>
      !dispo.includes(e) && _scoreLibelle(l.designation, e.designation) === 1);
    if (deja) { _appliquerOcrSurCarte(deja, l); return; }

    let best = null, bestScore = 0, second = 0;
    dispo.forEach(etat => {
      const s = _scoreLibelle(l.designation, etat.designation);
      if (s > bestScore) { second = bestScore; bestScore = s; best = etat; }
      else if (s > second) { second = s; }
    });
    if (best && bestScore >= 0.5 && bestScore > second) {
      _appliquerOcrSurCarte(best, l);
      prendre(best);
    } else {
      orphelines.push(l);
    }
  });

  // Lignes OCR non rattachées à la commande : on les ajoute comme cartes en plus
  // (article livré non commandé, ou libellé trop différent). À vérifier par l'humain.
  // Les lignes « 0 livré » du BL (reliquats à 0 colis / 0 kg / 0 €) sont ignorées.
  orphelines.forEach(l => {
    const rienLivre = !Number(l.poids_kg) && !Number(l.quantite) && !Number(l.montant_ligne);
    if (rienLivre) return;
    const art = resoudreArticleCatalogue(l);
    creerCarteBatch({
      designation: (art && art.designation) || l.designation || 'Article',
      code_article: (art && art.code_article) || l.reference || null,
      catalogue_fournisseur_id: art ? art.id : null,
      quantite_commandee: l.quantite ?? null,
      unite: 'kg',
      dlc_type: art ? (art.dlc_type || 'dlc') : null,
      _fournisseur_id:  fournisseursListe[0]?.id  || null,
      _fournisseur_nom: fournisseursListe[0]?.nom || null,
    });
    const etat = batchLignes[batchLignes.length - 1];
    etat.el.classList.add('rec-batch-ocr-suspect');
    _appliquerOcrSurCarte(etat, l);
  });
}

// ═══════════════════════════════════════════════════════════
//  MODE LISTE COMMANDE (étape 3 batch)
// ═══════════════════════════════════════════════════════════
const elBatchWrap   = document.getElementById('rec-batch-wrap');
const elBatchListe  = document.getElementById('rec-batch-liste');
const elBatchTpl    = document.getElementById('rec-batch-ligne-tpl');
const elFormProduit = document.getElementById('rec-form-produit');
const elListeAjoutee = document.getElementById('rec-produits-liste-ajoutee-wrap');

// ── Brouillon de la liste (sauvegarde automatique) ─────────────────────────
// Les cartes ne deviennent des lignes de réception qu'au clic « Récap → ».
// Jusque-là, leur contenu est sauvegardé tel quel sur la fiche (PUT .../brouillon)
// pour être retrouvé après un rafraîchissement ou une coupure. Le brouillon
// n'entre jamais au stock : il est effacé à la validation et à la clôture.
const DELAI_BROUILLON = 1200;
let timerBrouillon = null;
let restaurationBrouillon = false;   // true pendant la reconstruction des cartes
let fileBrouillon = Promise.resolve();
let ocrFaitBrouillon = false;        // l'OCR du BL a déjà rempli les cartes

function serialiserCarte(etat) {
  const c = etat.el;
  const val = sel => (c.querySelector(sel)?.value ?? '');
  return {
    ligneCmd:     etat.ligneCmd,
    designation:  etat.designation,
    produitId:    etat.produit ? etat.produit.id : null,
    dlcType:      etat.dlcType,
    catalogueId:  etat.catalogueId,
    fournisseur:  etat.fournisseur,
    recu:         etat.recu,
    unitePrix:    etat.unitePrix,
    montantBl:    etat.montantBl,
    criteres:     etat.criteres,
    observations: etat.observations,
    lotInterne:   etat.lotInterne,
    nbLotsInternesGeneres: etat.nbLotsInternesGeneres,
    lotsEnregistres: etat.lotsEnregistres ? [...etat.lotsEnregistres] : [],
    lot:     val('.rec-batch-lot'),
    date:    val('.rec-batch-date'),
    poids:   val('.rec-batch-poids'),
    nbColis: val('.rec-batch-nb-colis'),
    prix:    val('.rec-batch-prix'),
    origine: val('.rec-batch-origine'),
    ph:      val('.rec-batch-ph'),
    lotsSupp: [...c.querySelectorAll('.rec-batch-lot-supp-row')].map(row => {
      const inp = row.querySelector('.rec-batch-lot-supp-input');
      return {
        lot:     inp?.value || '',
        dlc:     row.querySelector('.rec-batch-lot-supp-dlc')?.value || '',
        poids:   row.querySelector('.rec-batch-lot-supp-poids')?.value || '',
        interne: !!(inp && inp.dataset.interne),
      };
    }),
    suspect: c.classList.contains('rec-batch-ocr-suspect'),
    alertes: [...c.querySelectorAll('.rec-batch-ocr-alerte')].map(n => ({
      texte: n.textContent, prix: n.classList.contains('rec-batch-ocr-alerte-prix'),
      info: n.classList.contains('rec-batch-ocr-info'),
    })),
  };
}

function etatBrouillon() {
  if (!modeBatch || !batchLignes.length) return null;
  return {
    version: 1,
    titre: document.getElementById('rec-batch-titre')?.textContent || '',
    ocrFait: ocrFaitBrouillon,
    cartes: batchLignes.map(serialiserCarte),
  };
}

function envoyerBrouillon(keepalive = false) {
  if (!receptionId) return Promise.resolve();
  const rid = receptionId;
  const body = JSON.stringify({ brouillon: etatBrouillon() });
  // Envois en file : un ancien état ne doit jamais écraser un plus récent.
  fileBrouillon = fileBrouillon.then(() => fetch(`/api/receptions/${rid}/brouillon`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body,
    keepalive,
  }).catch(e => console.warn('[haccp] Sauvegarde du brouillon échouée :', e)));
  return fileBrouillon;
}

function planifierSauvegardeBrouillon() {
  if (restaurationBrouillon || !receptionId || !modeBatch) return;
  clearTimeout(timerBrouillon);
  timerBrouillon = setTimeout(() => { timerBrouillon = null; envoyerBrouillon(); }, DELAI_BROUILLON);
}

// Envoi immédiat (validation de la liste, sortie de page).
function sauvegarderBrouillonMaintenant(keepalive = false) {
  clearTimeout(timerBrouillon);
  timerBrouillon = null;
  return envoyerBrouillon(keepalive);
}

// Rafraîchissement / fermeture / mise en veille de la tablette : on pousse la
// dernière saisie sans attendre la fin du délai.
window.addEventListener('pagehide', () => { if (timerBrouillon) sauvegarderBrouillonMaintenant(true); });
document.addEventListener('visibilitychange', () => {
  if (document.visibilityState === 'hidden' && timerBrouillon) sauvegarderBrouillonMaintenant(true);
});

// Champs sans recalcul propre (origine, pH, observations…) : délégation.
if (elBatchListe) {
  elBatchListe.addEventListener('input',  planifierSauvegardeBrouillon);
  elBatchListe.addEventListener('change', planifierSauvegardeBrouillon);
}

// Recrée une carte à l'identique depuis le brouillon.
function restaurerCarte(d) {
  creerCarteBatch(d.ligneCmd || { designation: d.designation });
  const etat = batchLignes[batchLignes.length - 1];
  const c = etat.el;
  const setVal = (sel, v) => { const el = c.querySelector(sel); if (el && v != null) el.value = v; };

  etat.designation = d.designation || etat.designation;
  c.querySelector('.rec-batch-nom').textContent = etat.designation;
  if (d.produitId) etat.produit = tousProduits.find(p => p.id === d.produitId) || etat.produit;
  if (d.fournisseur) etat.fournisseur = d.fournisseur;
  if (d.catalogueId !== undefined) etat.catalogueId = d.catalogueId;
  etat.montantBl = d.montantBl ?? null;
  etat.nbLotsInternesGeneres = d.nbLotsInternesGeneres || 0;
  etat.lotsEnregistres = new Set(d.lotsEnregistres || []);
  if (d.unitePrix) etat.definirUnitePrix(d.unitePrix);

  setVal('.rec-batch-date', d.date);
  setVal('.rec-batch-poids', d.poids);
  setVal('.rec-batch-nb-colis', d.nbColis);
  setVal('.rec-batch-prix', d.prix);
  setVal('.rec-batch-origine', d.origine);
  setVal('.rec-batch-ph', d.ph);
  if (d.lotInterne && d.lot) etat.appliquerLotInternePrincipal(d.lot);
  else setVal('.rec-batch-lot', d.lot);

  (d.lotsSupp || []).forEach(l => ajouterChampLotSuppBatch(etat, l.lot, l.dlc, l.poids, l.interne));

  // Critères NC : on rejoue le clic « ✗ NC » pour retrouver l'affichage exact.
  const rows = c.querySelectorAll('.rec-batch-criteres .rec-critere-row');
  CRITERES.forEach((crit, i) => {
    if (!d.criteres || d.criteres[crit] !== 0 || !rows[i]) return;
    rows[i].querySelector('.rec-toggle-btn[data-val="0"]')?.click();
    const obs = rows[i].querySelector('.rec-obs-input');
    if (obs) obs.value = (d.observations && d.observations[crit]) || '';
    etat.observations[crit] = obs ? obs.value : '';
  });

  if (d.suspect) c.classList.add('rec-batch-ocr-suspect');
  (d.alertes || []).forEach(a => {
    const note = document.createElement('div');
    note.className = 'rec-batch-ocr-alerte' + (a.prix ? ' rec-batch-ocr-alerte-prix' : '')
      + (a.info ? ' rec-batch-ocr-info' : '');
    note.textContent = a.texte;
    c.querySelector('.rec-batch-champs')?.before(note);
  });

  if (d.recu === false) c.querySelector('.rec-batch-recu-non')?.click();
  majBadgeCarte(etat);
}

// Reconstruit la liste complète (reprise d'une réception non terminée).
function restaurerBrouillonBatch(brouillon) {
  restaurationBrouillon = true;
  try {
    modeBatch = true;
    batchLignes = [];
    if (elBatchListe) elBatchListe.innerHTML = '';
    if (elBatchWrap)  elBatchWrap.hidden = false;
    if (elFormProduit)  elFormProduit.hidden = true;
    if (elListeAjoutee) elListeAjoutee.hidden = true;
    if (elBtnAjouter)   elBtnAjouter.hidden = true;
    const elTitre = document.getElementById('rec-batch-titre');
    if (elTitre && brouillon.titre) elTitre.textContent = brouillon.titre;
    ocrFaitBrouillon = !!brouillon.ocrFait;
    (brouillon.cartes || []).forEach(restaurerCarte);
  } finally {
    restaurationBrouillon = false;
  }
  majBtnTerminerBatch();
  majTotalReception();
  comparerPrixToutesCartes();
}

// Bascule l'étape 3 en mode liste commande (toutes les lignes d'un coup).
function entrerModeBatch() {
  modeBatch = true;
  batchLignes = [];
  ocrFaitBrouillon = false;
  if (elBatchListe) elBatchListe.innerHTML = '';
  if (elBatchWrap)  elBatchWrap.hidden = false;
  // Masquer le formulaire unitaire et la liste « produits ajoutés »
  if (elFormProduit)  elFormProduit.hidden = true;
  if (elListeAjoutee) elListeAjoutee.hidden = true;
  if (elBtnAjouter)   elBtnAjouter.hidden = true;

  commandeLignes.forEach(creerCarteBatch);
  majBtnTerminerBatch();
  majTotalReception();
}

// Sort du mode batch (réception sans commande → formulaire unitaire classique).
function sortirModeBatch() {
  modeBatch = false;
  if (elBatchWrap)    elBatchWrap.hidden = true;
  if (elFormProduit)  elFormProduit.hidden = false;
  if (elListeAjoutee) elListeAjoutee.hidden = false;
  if (elBtnAjouter)   elBtnAjouter.hidden = false;
  if (elTotalBar)     elTotalBar.hidden = true;
}

// Génère un n° de lot interne pour une carte batch (lot principal ou sous-lot).
// Le format serveur {BL}-{code article}-{JJMMAA} est unique par article/réception :
// une 2ᵉ génération sur la même carte reproduirait EXACTEMENT le même numéro → on
// suffixe côté client (-B, -C…) pour distinguer plusieurs lots internes d'un même
// article (cas d'un article livré avec plusieurs DLC, sans n° fournisseur).
// Retourne le n° de lot (avec suffixe éventuel), ou null si annulé/en erreur.
async function genererLotInterneBatch(etat) {
  if (!receptionId) return null;
  // Le BL doit être enregistré avant de générer un lot interne (préfixe du lot).
  if (!numeroBlValide) {
    if ((elNumeroBl.value || '').trim()) {
      const ok = await validerNumeroBl();
      if (!ok) return null;
    } else {
      afficherHintBl('Saisir et valider le n° de BL avant de générer un lot interne.', true);
      elNumeroBl.focus();
      return null;
    }
  }
  // Base du lot interne : réf. catalogue achats (code_article) en priorité.
  const code = etat.ligneCmd.code_article
    || (etat.produit && etat.produit.code_unique)
    || 'ART';
  try {
    const data = await apiFetch(
      `/api/receptions/${receptionId}/lot-interne?code_article=${encodeURIComponent(code)}`);
    const suffixe = etat.nbLotsInternesGeneres > 0
      ? '-' + String.fromCharCode(65 + etat.nbLotsInternesGeneres) // 1→B, 2→C, …
      : '';
    etat.nbLotsInternesGeneres++;
    return data.lot_interne + suffixe;
  } catch (e) {
    alert(`Erreur génération lot : ${e.message}`);
    return null;
  }
}

// ── Lot interne sur toute la commande (mode batch) ────────────────────────
// Applique un lot interne au lot principal de chaque carte reçue qui n'a pas
// encore de N° de lot. Les cartes déjà tracées (lot fournisseur ou interne) ne
// sont pas touchées, comme l'équivalent mode unitaire (POST .../lots-internes).
if (elBtnLotsCommandeBatch) {
  elBtnLotsCommandeBatch.addEventListener('click', async () => {
    if (!receptionId) return;
    if (!numeroBlValide) {
      if ((elNumeroBl.value || '').trim()) {
        const ok = await validerNumeroBl();
        if (!ok) return;
      } else {
        afficherHintLotsCommandeBatch('Saisir et valider le n° de BL (étape précédente) avant de générer les lots internes.', true);
        return;
      }
    }
    elBtnLotsCommandeBatch.disabled = true;
    const label = elBtnLotsCommandeBatch.textContent;
    elBtnLotsCommandeBatch.textContent = '⏳ Génération…';
    let generes = 0, dejaLot = 0;
    try {
      for (const etat of batchLignes) {
        if (!etat.recu) continue;
        const inpLot = etat.el.querySelector('.rec-batch-lot');
        if ((inpLot.value || '').trim()) { dejaLot++; continue; }
        const lot = await genererLotInterneBatch(etat);
        if (lot == null) continue; // erreur déjà affichée par genererLotInterneBatch
        etat.appliquerLotInternePrincipal(lot);
        generes++;
      }
      majTotalReception();
      afficherHintLotsCommandeBatch(
        `✔ ${generes} lot(s) interne(s) généré(s)` + (dejaLot ? ` · ${dejaLot} déjà tracé(s)` : '') + '.',
        false
      );
    } finally {
      elBtnLotsCommandeBatch.disabled = false;
      elBtnLotsCommandeBatch.textContent = label;
    }
  });
}

function afficherHintLotsCommandeBatch(msg, alerte) {
  if (!elLotsCommandeHintBatch) return;
  elLotsCommandeHintBatch.textContent = msg;
  elLotsCommandeHintBatch.style.color = alerte ? 'var(--color-alert)' : 'var(--color-ok)';
  elLotsCommandeHintBatch.hidden = false;
}

// Tente un rattachement souple vers un produit interne (bonus, non bloquant).
// Le catalogue achats est la source : si rien ne matche, on garde la désignation.
function resoudreProduit(designation) {
  const res = filtrerProduits(designation || '');
  return res.length === 1 ? res[0] : null;  // match seulement si non ambigu
}

// Tente de retrouver l'article du catalogue achats du fournisseur BL correspondant
// à une ligne OCR (par référence exacte, sinon par désignation normalisée non
// ambiguë). Sert à récupérer le `dlc_type` paramétré (dlc / date_abattage / no_dlc)
// et le `catalogue_fournisseur_id` : sans ça, l'OCR force une DLC sur des articles
// « sans DLC » ou « date d'abattage » → mise en attente injustifiée.
function resoudreArticleCatalogue(ocrLigne) {
  // L'OCR lit le BL du fournisseur principal : on cherche dans SON catalogue.
  const catalogueBl = cataloguesParFourn.get(fournisseursListe[0]?.id) || [];
  if (!catalogueBl.length) return null;
  const ref = _normRef(ocrLigne.reference);
  if (ref) {
    const parRef = catalogueBl.find(a => _normRef(a.code_article) === ref);
    if (parRef) return parRef;
  }
  const cible = _normLibelle(ocrLigne.designation);
  if (!cible) return null;
  const exacts = catalogueBl.filter(a => _normLibelle(a.designation) === cible);
  if (exacts.length === 1) return exacts[0];
  // Recouvrement de mots si pas de correspondance exacte unique.
  let best = null, bestScore = 0, nbBest = 0;
  catalogueBl.forEach(a => {
    const s = _scoreLibelle(ocrLigne.designation, a.designation);
    if (s > bestScore) { bestScore = s; best = a; nbBest = 1; }
    else if (s === bestScore) { nbBest++; }
  });
  return (best && bestScore >= 0.6 && nbBest === 1) ? best : null;
}

// Crée une carte éditable pour une ligne de commande (article du catalogue achats).
function creerCarteBatch(ligneCmd) {
  const frag = elBatchTpl.content.cloneNode(true);
  const carte = frag.querySelector('.rec-batch-carte');

  const produit = resoudreProduit(ligneCmd.designation);  // peut rester null
  const dlcType = ligneCmd.dlc_type || null;

  // État local de la carte. L'article du catalogue achats fait foi : produit
  // interne facultatif (rattachement souple), designation = libellé commande.
  const etat = {
    el: carte,
    ligneCmd,
    produit,                       // null = pas de produit interne (OK, non bloquant)
    designation: ligneCmd.designation || ligneCmd.code_article || 'Article',
    dlcType,
    catalogueId: ligneCmd.catalogue_fournisseur_id || null,
    fournisseur: {
      id:  ligneCmd._fournisseur_id  || null,
      nom: (ligneCmd._fournisseur_nom || '').trim() || null,
    },
    lotInterne: false,
    nbLotsInternesGeneres: 0,      // compteur pour suffixer les lots internes multiples (-B, -C…)
    recu: true,                    // true = reçu, false = non reçu (ligne ignorée)
    unitePrix: uniteParDefautCarte(ligneCmd),  // à quoi se rapporte le prix : 'kg'|'piece'|'colis'
    montantBl: null,               // montant de la ligne imprimé sur le BL (lu par l'OCR)
    criteres:     { couleur: 1, consistance: 1, exsudat: 1, odeur: 1 },
    observations: { couleur: '', consistance: '', exsudat: '', odeur: '' },
  };
  batchLignes.push(etat);

  // En-tête : toujours le libellé de la commande (catalogue achats)
  const elNom  = carte.querySelector('.rec-batch-nom');
  const elCode = carte.querySelector('.rec-batch-code');
  elNom.textContent  = etat.designation;
  elCode.textContent = ligneCmd.code_article ? `Réf. ${ligneCmd.code_article}` : '';

  // Fournisseur de la ligne
  const elFourn = carte.querySelector('.rec-batch-fourn');
  if (elFourn) elFourn.textContent = etat.fournisseur.nom ? `🏪 ${etat.fournisseur.nom}` : '';

  // Toggle Reçu / Non reçu
  const btnRecuOui = carte.querySelector('.rec-batch-recu-oui');
  const btnRecuNon = carte.querySelector('.rec-batch-recu-non');
  const elChampsBatch = carte.querySelector('.rec-batch-champs');
  const elDetailToggle = carte.querySelector('.rec-batch-detail-toggle');

  function appliquerEtatRecu(recu) {
    etat.recu = recu;
    if (recu) {
      btnRecuOui.classList.add('ok-sel');
      btnRecuNon.classList.remove('nc-sel');
      btnRecuOui.setAttribute('aria-pressed', 'true');
      btnRecuNon.setAttribute('aria-pressed', 'false');
      if (elChampsBatch) { elChampsBatch.style.opacity = ''; elChampsBatch.style.pointerEvents = ''; }
      if (elDetailToggle) { elDetailToggle.style.opacity = ''; elDetailToggle.style.pointerEvents = ''; }
    } else {
      btnRecuNon.classList.add('nc-sel');
      btnRecuOui.classList.remove('ok-sel');
      btnRecuNon.setAttribute('aria-pressed', 'true');
      btnRecuOui.setAttribute('aria-pressed', 'false');
      if (elChampsBatch) { elChampsBatch.style.opacity = '0.35'; elChampsBatch.style.pointerEvents = 'none'; }
      if (elDetailToggle) { elDetailToggle.style.opacity = '0.35'; elDetailToggle.style.pointerEvents = 'none'; }
    }
    majBadgeCarte(etat);
    majTotalReception();
  }

  btnRecuOui.addEventListener('click', () => appliquerEtatRecu(true));
  btnRecuNon.addEventListener('click', () => appliquerEtatRecu(false));

  // Bouton « Voir le bon de livraison » : retrouve la photo BL du bloc fournisseur
  // correspondant (prise à l'étape 2). Affiché seulement si une photo existe.
  const btnBl = carte.querySelector('.rec-batch-bl-btn');
  if (btnBl) {
    const blocFourn = fournisseursListe.find(f =>
      (etat.fournisseur.id  && f.id  === etat.fournisseur.id) ||
      (etat.fournisseur.nom && f.nom === etat.fournisseur.nom));
    const photos = blocFourn?.photos || [];
    if (photos.length) {
      btnBl.hidden = false;
      btnBl.addEventListener('click', () => ouvrirBlFlottant(photos[0].url, photos.map(p => p.url)));
    }
  }

  // Champ date selon dlc_type
  const dateLabel = carte.querySelector('.rec-batch-date-label');
  const dateChamp = carte.querySelector('.rec-batch-date-champ');
  if (dlcType === 'date_abattage') {
    dateLabel.textContent = "Date d'abattage";
  } else if (dlcType === 'no_dlc') {
    dateChamp.hidden = true;
  } else {
    dateLabel.textContent = 'DLC';
  }

  // Nb de colis (ou de pièces) reçus : pré-rempli avec la quantité commandée.
  // C'est la base du total quand le prix est à la pièce ou au colis.
  const elNbColis      = carte.querySelector('.rec-batch-nb-colis');
  const elNbColisLabel = carte.querySelector('.rec-batch-nb-colis-label');
  const uniteCmd = (ligneCmd.unite || '').trim();
  function majLibelleQuantite() {
    if (!elNbColisLabel) return;
    const quoi = etat.unitePrix === 'piece' ? 'Nb de pièces reçues' : 'Nb de colis reçus';
    elNbColisLabel.textContent = ligneCmd.quantite_commandee != null && uniteCmd
      ? `${quoi} — commandé : ${ligneCmd.quantite_commandee} ${labelUnite(uniteCmd)}`
      : quoi;
  }
  // data-prefill : valeur reprise de la COMMANDE (pas une saisie) → l'OCR du BL
  // peut la remplacer par ce qui a réellement été livré.
  if (elNbColis && ligneCmd.quantite_commandee != null) {
    elNbColis.value = ligneCmd.quantite_commandee;
    elNbColis.dataset.prefill = '1';
  }
  if (elNbColis) elNbColis.addEventListener('input', () => {
    delete elNbColis.dataset.prefill;
    majTotalReception();
  });

  // Unité du prix (€/kg · €/pièce · €/colis) : modifiable d'un geste si l'OCR ou
  // le catalogue s'est trompé ; le total de l'article et la facture en dépendent.
  const btnsUnite = [...carte.querySelectorAll('.rec-batch-unite-prix button')];
  etat.definirUnitePrix = function (u) {
    if (!['kg', 'piece', 'colis'].includes(u)) return;
    etat.unitePrix = u;
    btnsUnite.forEach(b => b.classList.toggle('actif', b.dataset.unite === u));
    majLibelleQuantite();
    majTotalReception();
  };
  btnsUnite.forEach(b => b.addEventListener('click', () => {
    etat.definirUnitePrix(b.dataset.unite);
    comparerPrixCarte(etat);
  }));
  etat.definirUnitePrix(etat.unitePrix);

  // Poids reçu : toujours en kg (poids réel pesé, le stock HACCP est en kg).
  const elPoids      = carte.querySelector('.rec-batch-poids');
  const elPoidsLabel = carte.querySelector('.rec-batch-poids-label');
  const uniteEstKg = /^kg$/i.test(uniteCmd) || uniteCmd === '';
  if (elPoidsLabel) {
    elPoidsLabel.textContent = 'Poids reçu (kg)';
  }
  if (uniteEstKg && ligneCmd.quantite_commandee != null) {
    elPoids.value = ligneCmd.quantite_commandee;
    elPoids.dataset.prefill = '1';   // poids COMMANDÉ, remplaçable par le poids du BL
  }
  // Le poids étant obligatoire, on retire le marquage d'erreur dès la saisie.
  elPoids.addEventListener('input', () => {
    delete elPoids.dataset.prefill;
    elPoids.classList.remove('rec-champ-invalide');
    majTotalReception();
  });

  // Prix d'achat HT (indicatif) : pré-rempli depuis l'OCR, modifiable. Une saisie
  // manuelle relance la comparaison au catalogue (alerte d'écart).
  const elPrix = carte.querySelector('.rec-batch-prix');
  if (elPrix) {
    elPrix.addEventListener('input', () => {
      comparerPrixCarte(etat);
      majTotalReception();
    });
  }

  // Lot interne
  const btnLotInterne  = carte.querySelector('.rec-batch-lot-interne');
  const btnAnnulerLot  = carte.querySelector('.rec-batch-lot-interne-annuler');
  const inpLot         = carte.querySelector('.rec-batch-lot');

  // Revient à une saisie manuelle du lot principal : réautorise l'édition.
  // Utilisé par le bouton « Annuler » (rattrapage d'un clic « Lot interne » par erreur).
  function annulerLotInterneBatch() {
    etat.lotInterne = false;
    inpLot.value = '';
    inpLot.readOnly = false;
    inpLot.style.background = '';
    btnLotInterne.hidden = false;
    btnAnnulerLot.hidden = true;
    majBadgeCarte(etat);
    majTotalReception();
  }

  // Applique visuellement un lot déjà généré au champ principal (bouton individuel
  // ou bouton « Lot interne sur toute la commande »).
  etat.appliquerLotInternePrincipal = function (lot) {
    inpLot.value = lot;
    inpLot.readOnly = true;
    inpLot.style.background = '#f0faf3';
    etat.lotInterne = true;
    btnLotInterne.hidden = true;
    btnAnnulerLot.hidden = false;
    majBadgeCarte(etat);
  };

  btnLotInterne.addEventListener('click', async () => {
    const lot = await genererLotInterneBatch(etat);
    if (lot == null) return;
    etat.appliquerLotInternePrincipal(lot);
  });
  btnAnnulerLot.addEventListener('click', annulerLotInterneBatch);
  inpLot.addEventListener('input', () => {
    if (etat.lotInterne) {
      etat.lotInterne = false; inpLot.readOnly = false; inpLot.style.background = '';
      btnLotInterne.hidden = false;
      btnAnnulerLot.hidden = true;
    }
    majBadgeCarte(etat);
  });
  carte.querySelector('.rec-batch-date').addEventListener('input', () => majBadgeCarte(etat));

  // N° de lot supplémentaires : permet plusieurs lots (DLC + poids propres par lot)
  // sur une même carte, y compris quand le lot principal est un lot interne — chaque
  // sous-lot peut lui aussi recevoir son propre lot interne (suffixe -B, -C… pour
  // éviter la collision avec le lot principal, qui a le même préfixe BL/article/date).
  const elAddLotBatch = carte.querySelector('.rec-batch-add-lot');
  if (elAddLotBatch) {
    elAddLotBatch.addEventListener('click', () => ajouterChampLotSuppBatch(etat));
  }

  // Dépliant contrôle visuel
  const toggle = carte.querySelector('.rec-batch-detail-toggle');
  const detail = carte.querySelector('.rec-batch-detail');
  toggle.addEventListener('click', () => {
    const ouvert = detail.classList.toggle('ouvert');
    toggle.setAttribute('aria-expanded', ouvert ? 'true' : 'false');
  });

  // Critères visuels (réutilise le markup .rec-critere-row)
  const elCriteres = carte.querySelector('.rec-batch-criteres');
  const aide = textesAide[produit ? produit.espece : ''] || null;
  CRITERES.forEach(c => {
    const row = document.createElement('div');
    row.className = 'rec-critere-row';
    const labelAide = aide ? `Normal : ${aide[c].normal}` : '';
    row.innerHTML = `
      <div class="rec-critere-header">
        <span class="rec-critere-label">${c.charAt(0).toUpperCase() + c.slice(1)}</span>
        <span class="rec-critere-aide">${escHtml(labelAide)}</span>
      </div>
      <div class="rec-toggle-pair">
        <button type="button" class="rec-toggle-btn ok-sel" data-val="1" aria-pressed="true">✓ Conforme</button>
        <button type="button" class="rec-toggle-btn" data-val="0" aria-pressed="false">✗ NC</button>
      </div>
      <input type="text" class="rec-obs-input" placeholder="Observation ${c}…" hidden>`;
    const [btnOk, btnNc] = row.querySelectorAll('.rec-toggle-btn');
    const obs = row.querySelector('.rec-obs-input');
    btnOk.addEventListener('click', () => {
      etat.criteres[c] = 1;
      btnOk.classList.add('ok-sel'); btnNc.classList.remove('nc-sel');
      btnOk.setAttribute('aria-pressed', 'true'); btnNc.setAttribute('aria-pressed', 'false');
      obs.hidden = true;
      majBadgeCarte(etat);
    });
    btnNc.addEventListener('click', () => {
      etat.criteres[c] = 0;
      btnNc.classList.add('nc-sel'); btnOk.classList.remove('ok-sel');
      btnNc.setAttribute('aria-pressed', 'true'); btnOk.setAttribute('aria-pressed', 'false');
      obs.hidden = false;
      detail.classList.add('ouvert');
      toggle.setAttribute('aria-expanded', 'true');
      majBadgeCarte(etat);
    });
    obs.addEventListener('input', () => { etat.observations[c] = obs.value.trim(); });
    elCriteres.appendChild(row);
  });

  elBatchListe.appendChild(carte);
  majBadgeCarte(etat);
}

// ── Ajout d'un article non prévu dans la commande (mode batch) ──────────────
// Ouvre/ferme la recherche catalogue sous la liste des cartes.
if (elBtnAjouterBatch) {
  elBtnAjouterBatch.addEventListener('click', () => {
    const ouvre = elBatchAjoutWrap.hidden;
    elBatchAjoutWrap.hidden = !ouvre;
    if (ouvre) {
      elBatchAjoutSearch.value = '';
      elBatchAjoutResults.hidden = true;
      elBatchAjoutSearch.focus();
      // Le catalogue du 1ᵉʳ fournisseur est déjà chargé pour l'OCR/substitution ;
      // s'il n'y a qu'un seul fournisseur sur la réception on peut le réutiliser tel quel.
      if (!catalogueBl.length && fournisseurId) chargerCatalogueBl(fournisseurId);
    }
  });
}

function afficherResultatsAjoutBatch(articles) {
  elBatchAjoutResults.innerHTML = '';
  if (!articles.length) { elBatchAjoutResults.hidden = true; return; }
  articles.slice(0, 12).forEach(a => {
    const div = document.createElement('div');
    div.className = 'rec-fourn-item';
    div.textContent = a.designation + (a.code_article ? ` · ${a.code_article}` : '');
    div.addEventListener('click', () => ajouterArticleLibreBatch(a));
    elBatchAjoutResults.appendChild(div);
  });
  elBatchAjoutResults.hidden = false;
}

if (elBatchAjoutSearch) {
  elBatchAjoutSearch.addEventListener('input', () => {
    const q = elBatchAjoutSearch.value.trim();
    if (!q) { elBatchAjoutResults.hidden = true; return; }
    afficherResultatsAjoutBatch(filtrerCatalogueBl(q));
  });
  elBatchAjoutSearch.addEventListener('focus', () => {
    const q = elBatchAjoutSearch.value.trim();
    if (q) afficherResultatsAjoutBatch(filtrerCatalogueBl(q));
  });
  document.addEventListener('click', e => {
    if (!elBatchAjoutResults.contains(e.target) && e.target !== elBatchAjoutSearch) {
      elBatchAjoutResults.hidden = true;
    }
  }, true);
}

// Crée une carte batch pour un article catalogue choisi hors commande (pas de
// quantité commandée à pré-remplir — l'utilisateur saisit poids/lot/DLC/prix
// comme pour les autres lignes).
function ajouterArticleLibreBatch(article) {
  const ligneLibre = {
    designation: article.designation,
    code_article: article.code_article || '',
    catalogue_fournisseur_id: article.id,
    dlc_type: article.dlc_type || null,
    quantite_commandee: null,
    unite: '',
    _fournisseur_id:  article.fournisseur_id  || fournisseurId || null,
    _fournisseur_nom: article.fournisseur_nom || null,
  };
  creerCarteBatch(ligneLibre);
  majBtnTerminerBatch();
  elBatchAjoutSearch.value = '';
  elBatchAjoutResults.hidden = true;
  elBatchAjoutWrap.hidden = true;
  const nouvelleCarte = batchLignes[batchLignes.length - 1].el;
  nouvelleCarte.scrollIntoView({ behavior: 'smooth', block: 'center' });
}

// ── Création d'un article achat depuis la réception ───────────────────────
// Même popup et même tunnel que le module Catalogue achats (proposition de lien
// au catalogue de vente comprise), avec le fournisseur de la réception imposé.
// L'article créé rejoint le catalogue chargé puis est ajouté à la saisie.
function fournisseurCourantReception() {
  if (!modeBatch && fournisseurProduitSelected
      && (fournisseurProduitSelected.id || fournisseurProduitSelected.nom)) {
    return fournisseurProduitSelected;
  }
  const f0 = fournisseursListe[0] || {};
  return { id: f0.id || null, nom: (f0.nom || nomFournisseurBloc(0) || '').trim() || null };
}

function ouvrirCreationArticleAchat(designation) {
  if (typeof PopupArticleAchat === 'undefined') {
    alert("Module de création d'article indisponible : rechargez la page.");
    return;
  }
  const fourn = fournisseurCourantReception();
  PopupArticleAchat.ouvrir({
    fournisseurId:  fourn.id,
    fournisseurNom: fourn.nom,
    designation:    (designation || '').trim(),
    onCree(article) {
      if (!article.fournisseur_nom) article.fournisseur_nom = fourn.nom || null;
      const fid = article.fournisseur_id;
      if (fid) {
        const liste = cataloguesParFourn.get(fid) || [];
        liste.push(article);
        cataloguesParFourn.set(fid, liste);
        recalculerCatalogueBl();
      }
      // Fournisseur saisi en texte libre sur la fiche : son catalogue n'est pas
      // dans la recherche, on y ajoute au moins l'article créé.
      if (!catalogueBl.includes(article)) catalogueBl.push(article);
      if (modeBatch) {
        ajouterArticleLibreBatch(article);
      } else {
        selectionnerProduit(article);
      }
    },
  });
}

const elBtnCreerArticleBatch = document.getElementById('rec-btn-creer-article-batch');
if (elBtnCreerArticleBatch) {
  elBtnCreerArticleBatch.addEventListener('click', () =>
    ouvrirCreationArticleAchat(elBatchAjoutSearch ? elBatchAjoutSearch.value : ''));
}
const elBtnCreerArticle = document.getElementById('rec-btn-creer-article');
if (elBtnCreerArticle) {
  elBtnCreerArticle.addEventListener('click', () =>
    ouvrirCreationArticleAchat(elProdSearch ? elProdSearch.value : ''));
}

// ── Total HT de la livraison ──────────────────────────────────────────────
// Somme le montant HT (prix × poids) de chaque carte batch reçue avec un prix
// et un poids saisis. Purement indicatif (le montant définitif vient de la
// facture) — recalculé à chaque saisie de prix/poids/nb de colis.
function fmtEuros(n) {
  return n.toLocaleString('fr-FR', { minimumFractionDigits: 2, maximumFractionDigits: 2 }) + ' €';
}

// Unité du prix par défaut d'une carte — même ordre que la facture générée à la
// clôture : unité lue sur le BL, sinon format du catalogue, sinon unité de commande.
function uniteParDefautCarte(ligneCmd) {
  const norm = u => {
    const v = String(u || '').trim().toLowerCase();
    return ['kg', 'piece', 'colis'].includes(v) ? v : null;
  };
  const art = ligneCmd.catalogue_fournisseur_id
    ? catalogueBl.find(a => a.id === ligneCmd.catalogue_fournisseur_id) : null;
  return norm(ligneCmd.unite_prix) || norm(art && art.format_prix) || norm(ligneCmd.unite) || 'kg';
}

function fmtNombre(n, dec = 2) {
  return Number(n).toLocaleString('fr-FR', { minimumFractionDigits: 0, maximumFractionDigits: dec });
}

// Total HT d'une carte selon l'unité du prix :
//   €/kg            → prix × poids reçu (lot principal + lots supplémentaires)
//   €/pièce, €/colis → prix × nombre de pièces / colis reçus (jamais le poids)
// Retourne {montant, detail} ou {montant: null, manque} si incalculable.
function totalCarte(etat) {
  const prix = _prixCarte(etat);
  if (prix == null) return { montant: null, manque: 'prix' };
  if (etat.unitePrix === 'kg') {
    const poids = pairesLotsBatch(etat)
      .map(p => parseFloat(p.poids)).filter(v => !isNaN(v))
      .reduce((a, b) => a + b, 0);
    if (!poids) return { montant: null, manque: 'poids' };
    return {
      montant: Math.round(prix * poids * 100) / 100,
      detail: `${fmtNombre(poids, 3)} kg × ${fmtNombre(prix)} €/kg`,
    };
  }
  const qte = parseFloat(etat.el.querySelector('.rec-batch-nb-colis')?.value);
  const nom = etat.unitePrix === 'piece' ? 'pièce' : 'colis';
  if (isNaN(qte) || qte <= 0) return { montant: null, manque: etat.unitePrix };
  return {
    montant: Math.round(prix * qte * 100) / 100,
    detail: `${fmtNombre(qte, 3)} ${nom}${qte > 1 && nom === 'pièce' ? 's' : ''} × ${fmtNombre(prix)} €/${nom}`,
  };
}

function afficherTotalCarte(etat, t) {
  const zone = etat.el.querySelector('.rec-batch-total-article');
  if (!zone) return;
  if (!etat.recu || t.manque === 'prix') { zone.hidden = true; return; }
  zone.hidden = false;
  if (t.montant == null) {
    zone.className = 'rec-batch-total-article incomplet';
    zone.textContent = t.manque === 'poids'
      ? 'Total : indiquez le poids reçu.'
      : `Total : indiquez le nombre de ${t.manque === 'piece' ? 'pièces' : 'colis'} reçus.`;
    return;
  }
  zone.className = 'rec-batch-total-article';
  const ecartBl = etat.montantBl != null && Math.abs(etat.montantBl - t.montant) > 0.05;
  zone.innerHTML = `Total article : <strong>${fmtEuros(t.montant)}</strong>`
    + `<span class="detail">${escHtml(t.detail)}</span>`
    + (ecartBl ? `<span class="alerte-bl">⚠️ Le BL indique ${fmtEuros(etat.montantBl)} — vérifiez le poids, la quantité ou l'unité du prix.</span>` : '');
}

// Recalcule le total de chaque carte et celui de la livraison (indicatif : le
// montant définitif vient de la facture).
function majTotalReception() {
  planifierSauvegardeBrouillon();
  if (!elTotalBar) return;
  let total = 0;
  let nbAvecTotal = 0;
  let nbIncomplets = 0;

  if (modeBatch) {
    batchLignes.forEach(etat => {
      const t = totalCarte(etat);
      afficherTotalCarte(etat, t);
      if (!etat.recu || t.manque === 'prix') return;
      if (t.montant == null) { nbIncomplets++; return; }
      nbAvecTotal++;
      total += t.montant;
    });
  }

  if (!nbAvecTotal && !nbIncomplets) { elTotalBar.hidden = true; return; }
  elTotalBar.hidden = false;
  elTotalHt.textContent = fmtEuros(total)
    + (nbIncomplets ? ` (+ ${nbIncomplets} article${nbIncomplets > 1 ? 's' : ''} sans total)` : '');
}

// Ajoute un champ « n° de lot + DLC + poids » supplémentaire sur une carte batch.
// Mêmes critères/origine que le lot principal ; lot, DLC et poids sont propres au
// lot. `valeur`/`dlcVal`/`poidsVal` permettent de pré-remplir (OCR multi-lot).
function ajouterChampLotSuppBatch(etat, valeur = '', dlcVal = '', poidsVal = '', interne = false) {
  const cont = etat.el.querySelector('.rec-batch-lots-supp');
  if (!cont) return;
  const row = document.createElement('div');
  row.className = 'rec-lot-supp-row rec-batch-lot-supp-row';
  row.style.cssText = 'margin-top:.5rem;padding-top:.5rem;border-top:1px dashed #e0d6c8;';

  const lotRow = document.createElement('div');
  lotRow.style.cssText = 'display:flex;gap:.5rem;align-items:center;';

  const input = document.createElement('input');
  input.type = 'text';
  input.className = 'rec-input rec-batch-lot-supp-input';
  input.placeholder = 'ex : LOT-2026-002';
  input.autocomplete = 'off';
  input.setAttribute('aria-label', 'Numéro de lot fournisseur supplémentaire');
  input.value = valeur;
  input.style.flex = '1';
  input.addEventListener('input', () => {
    if (input.dataset.interne) { delete input.dataset.interne; input.readOnly = false; input.style.background = ''; btnLotInterneSupp.hidden = false; btnAnnulerSupp.hidden = true; }
    majBadgeCarte(etat);
  });

  // Lot interne pour ce sous-lot précis (suffixe -B, -C… géré par genererLotInterneBatch).
  const btnLotInterneSupp = document.createElement('button');
  btnLotInterneSupp.type = 'button';
  btnLotInterneSupp.className = 'rec-btn-pas-lot';
  btnLotInterneSupp.textContent = 'Lot interne';
  btnLotInterneSupp.style.cssText = 'flex-shrink:0;padding:.5rem .7rem;min-height:auto;font-size:.78rem;';

  const btnAnnulerSupp = document.createElement('button');
  btnAnnulerSupp.type = 'button';
  btnAnnulerSupp.className = 'rec-btn-annuler-lot';
  btnAnnulerSupp.textContent = '↺';
  btnAnnulerSupp.setAttribute('aria-label', 'Annuler ce lot interne');
  btnAnnulerSupp.style.cssText = 'flex-shrink:0;padding:.5rem .6rem;';
  btnAnnulerSupp.hidden = true;

  btnLotInterneSupp.addEventListener('click', async () => {
    btnLotInterneSupp.disabled = true; btnLotInterneSupp.textContent = '⏳';
    const lot = await genererLotInterneBatch(etat);
    btnLotInterneSupp.disabled = false; btnLotInterneSupp.textContent = 'Lot interne';
    if (lot == null) return;
    input.value = lot;
    input.readOnly = true;
    input.style.background = '#f0faf3';
    input.dataset.interne = '1';
    btnLotInterneSupp.hidden = true;
    btnAnnulerSupp.hidden = false;
    majBadgeCarte(etat);
  });
  btnAnnulerSupp.addEventListener('click', () => {
    input.value = '';
    input.readOnly = false;
    input.style.background = '';
    delete input.dataset.interne;
    btnLotInterneSupp.hidden = false;
    btnAnnulerSupp.hidden = true;
    majBadgeCarte(etat);
  });

  const rm = document.createElement('button');
  rm.type = 'button';
  rm.className = 'rec-fourn-clear';
  rm.setAttribute('aria-label', 'Retirer ce n° de lot');
  rm.textContent = '✕';
  rm.style.flexShrink = '0';
  rm.addEventListener('click', () => {
    row.remove();
    majLotsSuppHintBatch(etat);
    majBadgeCarte(etat);
    majTotalReception();
  });

  lotRow.appendChild(input);
  lotRow.appendChild(btnLotInterneSupp);
  lotRow.appendChild(btnAnnulerSupp);
  lotRow.appendChild(rm);

  const dlcRow = document.createElement('div');
  dlcRow.style.cssText = 'display:flex;gap:.5rem;align-items:center;margin-top:.3rem;';

  const dlcLabel = document.createElement('span');
  dlcLabel.className = 'rec-batch-lot-supp-dlc-label';
  dlcLabel.textContent = etat.dlcType === 'date_abattage' ? "Date d'abattage :" : 'DLC :';
  dlcLabel.style.cssText = 'font-size:.8rem;color:var(--color-offline);white-space:nowrap;flex-shrink:0;min-width:90px;';

  const dlcInput = document.createElement('input');
  dlcInput.type = 'date';
  dlcInput.className = 'rec-input rec-batch-lot-supp-dlc';
  dlcInput.setAttribute('aria-label', etat.dlcType === 'date_abattage' ? "Date d'abattage pour ce lot" : 'DLC pour ce lot');
  dlcInput.value = dlcVal;
  dlcInput.style.flex = '1';
  // Le champ date est masqué pour les articles sans DLC (cohérent avec le lot principal).
  if (etat.dlcType === 'no_dlc') dlcRow.hidden = true;

  dlcRow.appendChild(dlcLabel);
  dlcRow.appendChild(dlcInput);

  // Poids propre à ce lot (kg) — chaque lot a son propre poids pesé.
  const poidsRow = document.createElement('div');
  poidsRow.style.cssText = 'display:flex;gap:.5rem;align-items:center;margin-top:.3rem;';

  const poidsLabel = document.createElement('span');
  poidsLabel.textContent = 'Poids (kg) :';
  poidsLabel.style.cssText = 'font-size:.8rem;color:var(--color-offline);white-space:nowrap;flex-shrink:0;min-width:90px;';

  const poidsInput = document.createElement('input');
  poidsInput.type = 'number';
  poidsInput.step = '0.01';
  poidsInput.min = '0';
  poidsInput.inputMode = 'decimal';
  poidsInput.className = 'rec-input rec-batch-lot-supp-poids';
  poidsInput.placeholder = 'kg';
  poidsInput.setAttribute('aria-label', 'Poids reçu pour ce lot (kg)');
  poidsInput.value = poidsVal;
  poidsInput.style.flex = '1';
  poidsInput.addEventListener('input', () => { poidsInput.classList.remove('rec-champ-invalide'); majTotalReception(); });

  poidsRow.appendChild(poidsLabel);
  poidsRow.appendChild(poidsInput);

  // Sous-lot interne déjà généré (reprise d'un brouillon) : même rendu qu'après le clic.
  if (interne && valeur) {
    input.readOnly = true;
    input.style.background = '#f0faf3';
    input.dataset.interne = '1';
    btnLotInterneSupp.hidden = true;
    btnAnnulerSupp.hidden = false;
  }

  row.appendChild(lotRow);
  row.appendChild(dlcRow);
  row.appendChild(poidsRow);
  cont.appendChild(row);
  majLotsSuppHintBatch(etat);
  if (!valeur && !restaurationBrouillon) input.focus();
  planifierSauvegardeBrouillon();
}

// Lots supplémentaires saisis sur une carte batch : [{lot, dlc, poids, interne}]
// (lot non vide). `interne` reflète le lot INTERNE PROPRE À CE SOUS-LOT (peut
// différer du lot principal : un sous-lot peut être interne alors que le lot
// principal est un lot fournisseur, ou l'inverse).
function lotsSuppValeursBatch(etat) {
  const cont = etat.el.querySelector('.rec-batch-lots-supp');
  if (!cont) return [];
  return [...cont.querySelectorAll('.rec-batch-lot-supp-row')].map(row => {
    const inpLot = row.querySelector('.rec-batch-lot-supp-input');
    return {
      lot:     (inpLot?.value || '').trim(),
      dlc:     (row.querySelector('.rec-batch-lot-supp-dlc')?.value   || ''),
      poids:   (row.querySelector('.rec-batch-lot-supp-poids')?.value || '').trim(),
      interne: !!(inpLot && inpLot.dataset.interne),
    };
  }).filter(p => p.lot);
}

function majLotsSuppHintBatch(etat) {
  const cont = etat.el.querySelector('.rec-batch-lots-supp');
  const hint = etat.el.querySelector('.rec-batch-lots-supp-hint');
  if (hint) hint.hidden = !(cont && cont.children.length > 0);
}

// Recherche produit manuelle sur une carte (produit non résolu auto).
function initRechercheProduitCarte(carte, etat) {
  const inp  = carte.querySelector('.rec-batch-prod-search');
  const list = carte.querySelector('.rec-batch-prod-autocomplete');
  const afficher = (liste) => {
    list.innerHTML = '';
    if (!liste.length) { list.hidden = true; return; }
    liste.slice(0, 12).forEach(p => {
      const div = document.createElement('div');
      div.className = 'rec-autocomplete-item';
      div.textContent = `${p.nom}${p.code_unique ? ' · ' + p.code_unique : ''}`;
      div.addEventListener('click', () => {
        etat.produit = p;
        carte.querySelector('.rec-batch-nom').textContent  = p.nom;
        carte.querySelector('.rec-batch-code').textContent = p.code_unique || '';
        carte.querySelector('.rec-batch-resolve').hidden = true;
        majBadgeCarte(etat);
      });
      list.appendChild(div);
    });
    list.hidden = false;
  };
  inp.addEventListener('input', () => {
    const q = inp.value.trim();
    if (!q) { list.hidden = true; return; }
    afficher(filtrerProduits(q));
  });
  document.addEventListener('click', e => {
    if (!list.contains(e.target) && e.target !== inp) list.hidden = true;
  }, true);
}

// Met à jour le badge de statut d'une carte (non reçu / en attente / OK / NC).
function majBadgeCarte(etat) {
  planifierSauvegardeBrouillon();
  const badge = etat.el.querySelector('.rec-batch-badge');
  etat.el.classList.remove('en-attente', 'nc', 'non-recu');

  if (!etat.recu) {
    etat.el.classList.add('non-recu');
    badge.className = 'rec-batch-badge non-recu';
    badge.textContent = '— Non reçu';
    return;
  }

  const inpLot = etat.el.querySelector('.rec-batch-lot');
  const inpDate = etat.el.querySelector('.rec-batch-date');
  const aLot  = etat.lotInterne || (inpLot.value.trim() !== '');
  const aDate = etat.dlcType === 'no_dlc' ? true : (inpDate.value.trim() !== '');
  const estNc = Object.values(etat.criteres).some(v => v === 0);

  if (estNc) {
    etat.el.classList.add('nc');
    badge.className = 'rec-batch-badge nc';
    badge.textContent = '✗ NC';
  } else if (aLot && aDate) {
    badge.className = 'rec-batch-badge ok';
    badge.textContent = '✓ Complet';
  } else {
    etat.el.classList.add('en-attente');
    badge.className = 'rec-batch-badge attente';
    badge.textContent = '⛔ En attente';
  }
}

function majBtnTerminerBatch() {
  if (!modeBatch) return;
  // En mode batch, « Récap → » est actif s'il y a au moins une ligne.
  elBtnTerminer.disabled = (batchLignes.length === 0);
}

// Liste finale des couples {lot, dlc, poids} d'une carte batch (lot principal +
// lots supplémentaires), dédupliqués par n° de lot. 1 couple = 1 ligne de
// réception, chacune avec son propre poids. On garde toujours au moins un couple
// (le principal, éventuellement vide pour un produit en attente).
function pairesLotsBatch(etat) {
  const lotPrincipal   = etat.el.querySelector('.rec-batch-lot').value.trim();
  const dlcPrincipale  = etat.el.querySelector('.rec-batch-date').value;
  const poidsPrincipal = etat.el.querySelector('.rec-batch-poids').value.trim();
  const seen = new Set();
  const paires = [{ lot: lotPrincipal, dlc: dlcPrincipale, poids: poidsPrincipal, interne: etat.lotInterne }];
  if (lotPrincipal) seen.add(lotPrincipal);
  // Sous-lots (chacun avec son propre n° — fournisseur ou interne — et sa DLC/poids).
  for (const { lot, dlc, poids, interne } of lotsSuppValeursBatch(etat)) {
    if (!lot || seen.has(lot)) continue;
    seen.add(lot);
    // Poids propre au lot (obligatoire à la validation) : jamais celui du lot
    // principal, qui serait alors compté deux fois.
    paires.push({ lot, dlc: dlc || dlcPrincipale, poids, interne });
  }
  return paires;
}

// Construit le payload d'une carte (même forme que _buildPayload unitaire).
// `paire` (optionnel) {lot, dlc, poids} : si fourni, surcharge le lot, la DLC et
// le poids de base (cas multi-lot : 1 payload par couple lot/DLC/poids).
function _buildPayloadBatch(etat, paire = null) {
  const payload = {
    couleur_conforme:     etat.criteres.couleur,
    consistance_conforme: etat.criteres.consistance,
    exsudat_conforme:     etat.criteres.exsudat,
    odeur_conforme:       etat.criteres.odeur,
    lot_interne:          (paire ? paire.interne : etat.lotInterne) ? 1 : 0,
    origine:              (etat.el.querySelector('.rec-batch-origine')?.value || '').trim() || 'France',
    // Article du catalogue achats : produit interne facultatif, libellé toujours envoyé.
    designation_libre:    etat.designation,
  };
  if (etat.produit)         payload.produit_id = etat.produit.id;
  if (etat.fournisseur.id)  payload.fournisseur_id  = etat.fournisseur.id;
  if (etat.fournisseur.nom) payload.fournisseur_nom = etat.fournisseur.nom;
  if (etat.catalogueId)     payload.catalogue_fournisseur_id = etat.catalogueId;
  if (etat.dlcType)         payload.dlc_type = etat.dlcType;

  const tempCamion = parseFloat(elTempCamion.value);
  if (!isNaN(tempCamion)) payload.temperature_reception = tempCamion;

  const lot = paire ? paire.lot : etat.el.querySelector('.rec-batch-lot').value.trim();
  if (lot) payload.numero_lot = lot;

  const dateVal = paire ? paire.dlc : etat.el.querySelector('.rec-batch-date').value;
  if (dateVal) {
    if (etat.dlcType === 'date_abattage') payload.date_abattage = dateVal;
    else                                  payload.dlc           = dateVal;
  }
  const poids = parseFloat(paire ? paire.poids : etat.el.querySelector('.rec-batch-poids').value);
  if (!isNaN(poids)) payload.poids_kg = poids;

  // Prix d'achat HT (indicatif) + son unité, identiques pour tous les lots d'un
  // même article. Montant de la ligne :
  //   €/kg            → prix × poids DU LOT (chaque ligne a son propre poids) ;
  //   €/pièce, €/colis → prix × nombre reçu, porté par la 1re ligne de l'article
  //                      seulement (les lots suivants : 0 colis / 0 €), sinon la
  //                      quantité serait comptée une fois par lot (ici et en facture).
  // 1re ligne de l'article = celle du lot principal (les lots supp. ont un n° distinct)
  const premiereLigne = !paire
    || paire.lot === (etat.el.querySelector('.rec-batch-lot').value || '').trim();
  const prixU = parseFloat(etat.el.querySelector('.rec-batch-prix')?.value);
  const nbColis = parseFloat(etat.el.querySelector('.rec-batch-nb-colis')?.value);
  const parQuantite = etat.unitePrix === 'piece' || etat.unitePrix === 'colis';
  if (!isNaN(prixU)) {
    payload.prix_unitaire_ht = prixU;
    payload.unite_prix = etat.unitePrix;
    if (!parQuantite && !isNaN(poids)) {
      payload.montant_ht = Math.round(prixU * poids * 100) / 100;
    } else if (parQuantite && !isNaN(nbColis) && nbColis > 0) {
      payload.montant_ht = premiereLigne ? Math.round(prixU * nbColis * 100) / 100 : 0;
    }
  }

  if (!isNaN(nbColis) && nbColis > 0) {
    payload.nb_colis = (parQuantite && !premiereLigne) ? 0 : nbColis;
  }
  // Montant de l'article IMPRIMÉ sur le BL (lu par l'OCR), sur la 1re ligne :
  // preuve de l'unité du prix pour proposer de corriger le catalogue.
  if (premiereLigne && etat.montantBl != null) payload.montant_bl_ht = etat.montantBl;

  // Observations sur critères NC
  CRITERES.forEach(c => {
    if (etat.criteres[c] === 0 && etat.observations[c]) {
      payload[`${c}_observation`] = etat.observations[c];
    }
  });
  const ph = parseFloat(etat.el.querySelector('.rec-batch-ph').value);
  if (!isNaN(ph)) payload.ph_valeur = ph;
  return payload;
}

// Valide toute la liste : POST chaque carte (sauf "Non reçu") puis passe au récap.
async function validerBatch() {
  // Seule garde : une DLC saisie ne doit pas être antérieure à la date de réception (pas pour l'abattage).
  // Le produit interne n'est PAS requis (article catalogue achats = source).
  const dateRef = elDateReception.value || new Date().toISOString().slice(0, 10);
  for (const etat of batchLignes) {
    if (!etat.recu) continue; // lignes "Non reçu" ignorées

    // Poids reçu obligatoire : on ne réceptionne pas une ligne sans poids pesé.
    const inpPoids = etat.el.querySelector('.rec-batch-poids');
    const poids = parseFloat(inpPoids.value);
    if (isNaN(poids) || poids <= 0) {
      inpPoids.classList.add('rec-champ-invalide');
      inpPoids.focus();
      etat.el.scrollIntoView({ behavior: 'smooth', block: 'center' });
      alert('Le poids reçu (kg) est obligatoire et doit être supérieur à 0.');
      return;
    }

    // Poids des lots supplémentaires : obligatoire dès que le lot a un n°. Sinon
    // la ligne reprenait le poids du lot principal → poids compté deux fois
    // (stock et total faux).
    for (const row of etat.el.querySelectorAll('.rec-batch-lot-supp-row')) {
      const lot  = (row.querySelector('.rec-batch-lot-supp-input')?.value || '').trim();
      const inpP = row.querySelector('.rec-batch-lot-supp-poids');
      const v = parseFloat((inpP?.value || '').trim());
      if (lot && (isNaN(v) || v <= 0)) {
        inpP.classList.add('rec-champ-invalide');
        inpP.focus();
        etat.el.scrollIntoView({ behavior: 'smooth', block: 'center' });
        alert(`Indiquez le poids reçu (kg) du lot ${lot} — chaque lot a son propre poids.`);
        return;
      }
    }

    // DLC dans le passé : on contrôle la DLC principale ET celles des lots supp.
    if (etat.dlcType !== 'date_abattage') {
      const dlcs = [
        { el: etat.el.querySelector('.rec-batch-date'), val: etat.el.querySelector('.rec-batch-date').value },
        ...[...etat.el.querySelectorAll('.rec-batch-lot-supp-dlc')].map(el => ({ el, val: el.value })),
      ];
      for (const { el, val } of dlcs) {
        if (val && val < dateRef) {
          el.classList.add('rec-champ-invalide');
          etat.el.scrollIntoView({ behavior: 'smooth', block: 'center' });
          alert('Une DLC est antérieure à la date de réception.');
          return;
        }
      }
    }
  }

  const lignesRecues = batchLignes.filter(e => e.recu);
  if (lignesRecues.length === 0) {
    alert('Aucun produit marqué comme reçu. Veuillez indiquer au moins un produit reçu.');
    return;
  }

  elBtnTerminer.disabled = true;
  const txt = elBtnTerminer.textContent;
  elBtnTerminer.textContent = 'Enregistrement…';

  // Chaque carte est envoyée indépendamment : une erreur réseau/serveur sur UNE
  // carte (ex. connexion instable, cf. lenteur DDNS documentée) ne doit ni bloquer
  // l'enregistrement des autres, ni les reposter en double si l'utilisateur relance
  // (une carte déjà enregistrée avec succès est retirée de batchLignes au fur et à
  // mesure). Les échecs sont listés nommément à la fin, pour que l'utilisateur sache
  // précisément quel produit retenter — jamais une alerte générique silencieuse.
  const echecs = [];
  for (const etat of lignesRecues) {
    const prodAffiche = etat.produit || { id: null, nom: etat.designation };
    try {
      // Plusieurs n° de lot → 1 ligne de réception par lot, chacune avec sa DLC.
      // Les lots déjà enregistrés lors d'un essai précédent (échec au milieu
      // d'une carte multi-lots) ne sont pas renvoyés : pas de doublon au réessai.
      etat.lotsEnregistres = etat.lotsEnregistres || new Set();
      for (const paire of pairesLotsBatch(etat)) {
        const cle = `${paire.lot}|${paire.dlc}|${paire.poids}`;
        if (etat.lotsEnregistres.has(cle)) continue;
        const ligne = await apiFetch(`/api/receptions/${receptionId}/lignes`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(_buildPayloadBatch(etat, paire)),
        });
        etat.lotsEnregistres.add(cle);
        lignesAjoutees.push(_ligneToLocal(ligne, prodAffiche));
      }
      // Retirer la carte réussie de batchLignes pour ne jamais la reposter en double.
      const idx = batchLignes.indexOf(etat);
      if (idx !== -1) batchLignes.splice(idx, 1);
    } catch (err) {
      console.error(`[haccp] Échec enregistrement « ${etat.designation} » :`, err);
      echecs.push(etat.designation || 'Article');
    }
  }

  elBtnTerminer.disabled = false;
  elBtnTerminer.textContent = txt;

  // Les cartes enregistrées sont devenues des lignes : le brouillon ne garde
  // plus que celles en échec (ou est effacé si tout est passé).
  await sauvegarderBrouillonMaintenant();

  if (echecs.length) {
    alert(
      `⚠️ ${echecs.length} produit(s) NON enregistré(s) (connexion instable ?) :\n`
      + echecs.map(n => `• ${n}`).join('\n')
      + '\n\nIls restent dans la liste — cliquez à nouveau sur ce bouton pour réessayer '
      + '(les produits déjà enregistrés ne seront pas dupliqués).'
    );
    return; // reste à l'étape batch : les cartes en échec sont toujours visibles/éditables
  }

  majListeLignes();
  remplirRecap();
  initNcProcedure();
  allerEtape(4);
}

elBtnTerminer.addEventListener('click', () => {
  if (modeBatch) { validerBatch(); return; }
  if (lignesAjoutees.length === 0) return;
  remplirRecap();
  initNcProcedure();
  allerEtape(4);
});


// ── ÉTAPE 4 : Récap + Clôture ──────────────────────────────
function remplirRecap() {
  // Camion
  const tempCamion = parseFloat(elTempCamion.value);
  const infoTexte  = [];
  if (!isNaN(tempCamion)) infoTexte.push(`Température : ${tempCamion}°C`);
  infoTexte.push(`Propreté : ${propreteCamion === 'satisfaisant' ? 'Satisfaisante' : 'Non satisfaisante'}`);
  elRecapCamionInfo.innerHTML = infoTexte.join('<br>');

  // La température camion ne crée PAS de NC — seule la propreté compte
  const camionProprete = propreteCamion === 'satisfaisant';
  if (!camionProprete) {
    elRecapCamionBadge.className = 'rec-badge nc';
    elRecapCamionBadge.textContent = '✗ Propreté NC';
  } else {
    elRecapCamionBadge.className = 'rec-badge conforme';
    elRecapCamionBadge.textContent = '✓ Conforme';
  }

  // Conformité globale estimée (avant clôture serveur)
  // Une ligne NC initiale mais conforme après contrôle à cœur est considérée conforme
  const toutesConformes = lignesAjoutees.every(l => l.conforme || conformeApresCoeur(l));
  const globalOk = toutesConformes && camionProprete;
  elConformiteGlobale.className = 'rec-conformite-globale ' + (globalOk ? 'conforme' : 'nc');
  elConformiteGlobale.textContent = globalOk
    ? '✓ Tout conforme'
    : '✗ Présence de non-conformité(s)';

  // Liste produits
  elRecapLignes.innerHTML = '';
  lignesAjoutees.forEach(l => {
    const row = document.createElement('div');
    row.className = 'rec-recap-ligne-item';

    const left = document.createElement('div');
    const nom  = document.createElement('div');
    nom.className = 'rec-recap-ligne-nom';
    nom.textContent = l.produit_nom;
    const det = document.createElement('div');
    det.className = 'rec-recap-ligne-detail';
    const parts = [];
    if (l.fournisseur_nom) parts.push(l.fournisseur_nom);
    if (l.temperature_reception !== null && l.temperature_reception !== undefined) {
      parts.push(`${l.temperature_reception}°C`);
    }
    if (l.numero_lot) parts.push(`Lot${l.lot_interne ? ' interne' : ''} : ${l.numero_lot}`);
    if (l.origine) parts.push(`Origine : ${origineCode(l.origine)}`);
    det.textContent = parts.join(' · ');
    left.appendChild(nom);
    if (parts.length) left.appendChild(det);

    const ligneConforme = l.conforme || conformeApresCoeur(l);
    const badge = document.createElement('span');
    badge.className = 'rec-ligne-badge ' + (ligneConforme ? 'ok' : 'nc');
    badge.textContent = ligneConforme ? '✓ OK' : '✗ NC';

    // Badge substitution
    if (l.substitution_article) {
      const sub = document.createElement('div');
      sub.style.cssText = 'font-size:.75rem;color:var(--hors-ligne);margin-top:.2rem;';
      sub.textContent = `↔ Substitution de : ${l.substitution_article}`;
      left.appendChild(sub);
    }

    row.appendChild(left);
    row.appendChild(badge);
    elRecapLignes.appendChild(row);
  });

  // Bloc "Créer commande" : visible seulement si aucune commande liée
  const aCommande = commandeIds.some(Boolean);
  if (elBlocCreerCommande) {
    elBlocCreerCommande.hidden = aCommande;
    if (elCreerCmdStatut) elCreerCmdStatut.hidden = true;
    if (elBtnCreerCommande) {
      elBtnCreerCommande.disabled = false;
      elBtnCreerCommande.textContent = '📋 Créer la commande associée';
    }
  }
}

// ── Création commande rétroactive ──────────────────────────
const elDialogCmdReview   = document.getElementById('rec-dialog-cmd-review');
const elCmdReviewListe    = document.getElementById('rec-cmd-review-liste');
const elCmdReviewErreur   = document.getElementById('rec-cmd-review-erreur');
const elCmdReviewValider  = document.getElementById('rec-cmd-review-valider');
const elCmdReviewAnnuler  = document.getElementById('rec-cmd-review-annuler');

// État interne du modal : une entrée par ligne réceptionnée
let cmdReviewLignes = []; // [{ligneLocal, catalogueArticle, qte, unite}]

function unitesDisponibles(art) {
  if (!art) return ['kg'];
  const csv = art.unites_autorisees;
  if (!csv || !csv.trim()) return ['kg'];
  return csv.split(',').map(s => s.trim()).filter(Boolean);
}

function labelUnite(u) {
  return u === 'piece' ? 'pièce' : u;
}

function construireLigneReview(entry, idx) {
  const { ligneLocal, catalogueArticle, qte, unite } = entry;
  const unites = unitesDisponibles(catalogueArticle);
  const uniqId = `cmd-rev-${idx}`;

  const wrap = document.createElement('div');
  wrap.style.cssText = 'border-bottom:1px solid #e5d9c8;padding:.65rem 0;display:flex;flex-direction:column;gap:.4rem;';

  const nom = document.createElement('div');
  nom.style.cssText = 'font-weight:600;font-size:.95rem;color:var(--noyer);';
  nom.textContent = ligneLocal.produit_nom;
  wrap.appendChild(nom);

  const row = document.createElement('div');
  row.style.cssText = 'display:flex;align-items:center;gap:8px;flex-wrap:wrap;';

  // Stepper − valeur +
  const btnMinus = document.createElement('button');
  btnMinus.type = 'button';
  btnMinus.className = 'ach-step-btn';
  btnMinus.textContent = '−';

  const inp = document.createElement('input');
  inp.type = 'number';
  inp.min = '0';
  inp.step = 'any';
  inp.inputMode = 'decimal';
  inp.value = qte || '';
  inp.placeholder = '0';
  inp.className = 'ach-qte-input';
  inp.style.cssText = 'width:70px;min-height:42px;text-align:center;border:1px solid #d6c3a8;border-radius:6px;font-size:1rem;padding:4px 6px;';

  const btnPlus = document.createElement('button');
  btnPlus.type = 'button';
  btnPlus.className = 'ach-step-btn';
  btnPlus.textContent = '+';

  const step = unite === 'kg' ? 0.5 : 1;
  btnMinus.addEventListener('click', () => {
    const v = parseFloat(inp.value) || 0;
    const s = cmdReviewLignes[idx].unite === 'kg' ? 0.5 : 1;
    inp.value = Math.max(0, +(v - s).toFixed(3));
    cmdReviewLignes[idx].qte = parseFloat(inp.value);
    btnMinus.disabled = parseFloat(inp.value) <= 0;
  });
  btnPlus.addEventListener('click', () => {
    const v = parseFloat(inp.value) || 0;
    const s = cmdReviewLignes[idx].unite === 'kg' ? 0.5 : 1;
    inp.value = +(v + s).toFixed(3);
    cmdReviewLignes[idx].qte = parseFloat(inp.value);
    btnMinus.disabled = false;
  });
  inp.addEventListener('input', () => {
    cmdReviewLignes[idx].qte = parseFloat(inp.value) || 0;
    btnMinus.disabled = (cmdReviewLignes[idx].qte <= 0);
  });
  btnMinus.disabled = (qte <= 0);

  row.appendChild(btnMinus);
  row.appendChild(inp);
  row.appendChild(btnPlus);

  // Boutons unité (seulement si plusieurs disponibles)
  if (unites.length > 1) {
    const grp = document.createElement('div');
    grp.className = 'ach-unite-btns';
    unites.forEach(u => {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'ach-unite-btn' + (u === unite ? ' is-active' : '');
      btn.textContent = labelUnite(u);
      btn.addEventListener('click', () => {
        cmdReviewLignes[idx].unite = u;
        grp.querySelectorAll('.ach-unite-btn').forEach(b => b.classList.remove('is-active'));
        btn.classList.add('is-active');
        // Adapter le step du stepper à l'unité
        const newStep = u === 'kg' ? 0.5 : 1;
        // Rien de plus à faire, les closures lisent cmdReviewLignes[idx].unite à chaque clic
      });
      grp.appendChild(btn);
    });
    row.appendChild(grp);
  } else {
    const lbl = document.createElement('span');
    lbl.style.cssText = 'font-size:.9rem;color:var(--color-offline);';
    lbl.textContent = labelUnite(unites[0] || 'kg');
    row.appendChild(lbl);
  }

  wrap.appendChild(row);
  return wrap;
}

function ouvrirModalCmdReview() {
  const fourn = fournisseursListe[0];
  if (!fourn || !fourn.id) {
    if (elCreerCmdStatut) {
      elCreerCmdStatut.textContent = '⚠️ Le fournisseur doit être enregistré dans la base pour créer une commande.';
      elCreerCmdStatut.style.color = 'var(--hors-ligne)';
      elCreerCmdStatut.hidden = false;
    }
    return;
  }

  // Construire l'état à partir des lignes réceptionnées + données catalogue
  cmdReviewLignes = lignesAjoutees.map(l => {
    const art = l.catalogue_id ? catalogueBl.find(a => a.id === l.catalogue_id) : null;
    const unites = unitesDisponibles(art);
    // Unité par défaut : format_prix du catalogue si dispo, sinon première unité autorisée
    const uniteDefaut = (art && art.format_prix) ? art.format_prix : (unites[0] || 'kg');
    return {
      ligneLocal: l,
      catalogueArticle: art || null,
      qte: l.poids_kg || 1,
      unite: uniteDefaut,
    };
  });

  // Remplir le modal
  elCmdReviewListe.innerHTML = '';
  cmdReviewLignes.forEach((entry, idx) => {
    elCmdReviewListe.appendChild(construireLigneReview(entry, idx));
  });
  if (elCmdReviewErreur) elCmdReviewErreur.hidden = true;
  elCmdReviewValider.disabled = false;
  elCmdReviewValider.textContent = 'Créer la commande';
  elDialogCmdReview.hidden = false;
}

if (elBtnCreerCommande) {
  elBtnCreerCommande.addEventListener('click', ouvrirModalCmdReview);
}

if (elCmdReviewAnnuler) {
  elCmdReviewAnnuler.addEventListener('click', () => {
    elDialogCmdReview.hidden = true;
  });
}

if (elCmdReviewValider) {
  elCmdReviewValider.addEventListener('click', async () => {
    elCmdReviewValider.disabled = true;
    elCmdReviewValider.textContent = 'Création…';
    if (elCmdReviewErreur) elCmdReviewErreur.hidden = true;

    try {
      const lignes = cmdReviewLignes.map(e => ({
        designation:              e.ligneLocal.produit_nom,
        catalogue_fournisseur_id: e.ligneLocal.catalogue_id || null,
        code_article:             (e.catalogueArticle && e.catalogueArticle.code_article) || '',
        prix_unitaire_ht:         (e.catalogueArticle && e.catalogueArticle.prix_achat_ht) || 0,
        quantite_commandee:       e.qte || 1,
        unite:                    e.unite || 'kg',
        commentaire_ligne:        null,
      }));

      const fourn = fournisseursListe[0];
      const dateRecep = elDateReception.value || new Date().toISOString().slice(0, 10);
      const cmd = await apiFetch('/api/achats/commandes', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          fournisseur_id:        fourn.id,
          date_commande:         dateRecep,
          date_livraison_prevue: dateRecep,
          commentaire:           `Créée depuis la réception du ${dateRecep} (saisie rétroactive)`,
          personnel_id:          personnelId || null,
          lignes,
        }),
      });

      await apiFetch(`/api/achats/commandes/${cmd.id}`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ statut: 'confirmee' }),
      });

      // Lier la commande à CETTE réception : elle passera « livrée » à la clôture
      // et ne réapparaîtra pas comme commande disponible pour une autre livraison.
      await apiFetch('/api/achats/commande_receptions_mapping', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ commande_id: cmd.id, reception_id: receptionId, personnel_id: personnelId }),
      });
      commandeIds.push(cmd.id);
      commandesLiees.add(cmd.id);

      elDialogCmdReview.hidden = true;
      if (elBtnCreerCommande) elBtnCreerCommande.textContent = '✓ Commande créée';
      if (elCreerCmdStatut) {
        elCreerCmdStatut.textContent = `Commande ${cmd.numero_commande} créée — visible dans le module Commandes.`;
        elCreerCmdStatut.style.color = 'var(--conforme)';
        elCreerCmdStatut.hidden = false;
      }
    } catch (err) {
      elCmdReviewValider.disabled = false;
      elCmdReviewValider.textContent = 'Créer la commande';
      if (elCmdReviewErreur) {
        elCmdReviewErreur.textContent = `Erreur : ${err.message}`;
        elCmdReviewErreur.hidden = false;
      }
    }
  });
}

// ── PROCÉDURE NC ───────────────────────────────────────────

// Le contrôle à cœur ne concerne que les NC de TEMPÉRATURE. Une ligne ne
// redevient conforme après ce contrôle que si la température était son SEUL
// motif : une T° à cœur correcte ne corrige ni une odeur, ni une couleur.
// (Le serveur applique la même règle à la clôture.)
function ncTemperatureSeule(l) {
  return Array.isArray(l.motifs) && l.motifs.length === 1 && l.motifs[0] === 'température';
}
function conformeApresCoeur(l) {
  const r = ncCoeurResultats[l.id] || ncCoeurResultats[String(l.id)];
  return !!(r && r.conforme_apres_coeur && ncTemperatureSeule(l));
}
let ncCandidatsCoeur = [];   // lignes NC dont un motif est la température

function initNcProcedure() {
  ncProduitsInitiaux = lignesAjoutees.filter(l => !l.conforme);
  ncProduits         = [...ncProduitsInitiaux];
  ncCandidatsCoeur   = ncProduitsInitiaux.filter(l => (l.motifs || []).includes('température'));
  ncCoeurResultats   = {};
  livreurPresent     = null;
  ncFicheIndex       = 0;

  const aNc = ncProduitsInitiaux.length > 0;
  elNcProcedure.hidden = !aNc;
  elBtnCloturer.disabled = aNc;

  if (!aNc) return;

  // Réinitialiser les sous-étapes. Sans NC de température, pas de contrôle à
  // cœur : on passe directement à la question du livreur (→ fiche PCR01).
  const avecCoeur = ncCandidatsCoeur.length > 0;
  elNcStepA.hidden = !avecCoeur;
  elNcStepB.hidden = avecCoeur;
  elNcBtnASuivant.disabled = true;
  elNcBtnBSuivant.disabled = true;
  if (elNcTousConformes) elNcTousConformes.hidden = true;
  elLivreurOui.className = 'rec-livreur-btn';
  elLivreurNon.className = 'rec-livreur-btn';

  // Construire la liste des contrôles à cœur
  elNcProduitsCoeur.innerHTML = '';
  ncCandidatsCoeur.forEach(l => {
    const produit = tousProduits.find(p => p.id === l.produit_id);
    const cible = l.temperature_cible || (produit && produit.temperature_conservation) || null;
    const intervalle = parseIntervalleTemp(cible);
    const tempMax = intervalle ? intervalle.max : null;

    const row = document.createElement('div');
    row.className = 'rec-nc-coeur-row';
    row.dataset.ligneId = l.id;

    const nomEl = document.createElement('div');
    nomEl.className = 'rec-nc-produit-nom';
    nomEl.textContent = l.produit_nom;
    row.appendChild(nomEl);

    const fourn = tousFournisseurs.find(f => f.id === (l.fournisseur_id || fournisseurId));
    if (fourn) {
      const fournEl = document.createElement('div');
      fournEl.className = 'rec-nc-fourn-nom';
      fournEl.textContent = `Fournisseur : ${fourn.nom}`;
      row.appendChild(fournEl);
    }

    const motifEl = document.createElement('div');
    motifEl.className = 'rec-nc-motif';

    const motifTitre = document.createElement('div');
    motifTitre.textContent = `✗ NC : ${l.motifs.join(', ') || 'non-conformité'}`;
    motifEl.appendChild(motifTitre);

    const infoLignes = [];
    if (l.temperature_reception != null) {
      infoLignes.push(`Temp. camion : ${l.temperature_reception}°C`);
    }
    if (cible) {
      infoLignes.push(`Cible : ${cible}`);
    }
    if (tempMax !== null) {
      infoLignes.push(`Tolérance max : +${tempMax + 1}°C`);
    }
    if (infoLignes.length) {
      const infoEl = document.createElement('div');
      infoEl.className = 'rec-nc-motif-info';
      infoEl.textContent = infoLignes.join(' — ');
      motifEl.appendChild(infoEl);
    }
    row.appendChild(motifEl);

    const wrap = document.createElement('div');
    wrap.className = 'rec-nc-coeur-wrap';

    const label = document.createElement('label');
    label.style.cssText = 'font-size:.85rem;font-weight:600;color:var(--color-text)';
    label.textContent = 'Temp. à cœur (°C) :';

    const input = document.createElement('input');
    input.type = 'number';
    input.inputMode = 'decimal';
    input.step = '0.1';
    input.className = 'rec-nc-coeur-input';
    input.placeholder = 'ex : 3.5';

    const badge = document.createElement('span');
    badge.className = 'rec-nc-coeur-badge';

    input.addEventListener('input', () => {
      const val = parseFloat(input.value);
      if (isNaN(val)) {
        badge.textContent = '';
        badge.className = 'rec-nc-coeur-badge';
        delete ncCoeurResultats[l.id];
      } else {
        // Seuil à cœur : NC dès borne_max + 1°C (même règle que le serveur).
        // Sans température cible connue, la mesure est notée mais la NC reste.
        const tempOk = tempMax !== null && val < (tempMax + 1);
        const conforme = tempOk && ncTemperatureSeule(l);
        badge.textContent = conforme
          ? '✓ Conforme après contrôle'
          : (tempOk ? '✓ Température OK — reste NC (autre motif)' : '✗ Non conforme confirmé');
        badge.className = 'rec-nc-coeur-badge ' + (conforme ? 'ok' : 'nc');
        ncCoeurResultats[l.id] = { temp_coeur: val, conforme_apres_coeur: conforme };
      }
      majEtatCoeur();
    });

    wrap.appendChild(label);
    wrap.appendChild(input);
    wrap.appendChild(badge);
    row.appendChild(wrap);
    elNcProduitsCoeur.appendChild(row);
  });
}

function majEtatCoeur() {
  // Tous renseignés ?
  const tousRenseignes = ncCandidatsCoeur.every(l => l.id in ncCoeurResultats);
  if (!tousRenseignes) {
    elNcBtnASuivant.disabled = true;
    if (elNcTousConformes) elNcTousConformes.hidden = true;
    return;
  }

  // Recalculer ncProduits = ceux qui restent NC après coeur
  ncProduits = ncProduitsInitiaux.filter(l => !conformeApresCoeur(l));

  const tousConformes = ncProduits.length === 0;
  if (elNcTousConformes) elNcTousConformes.hidden = !tousConformes;

  // Mettre à jour le récap pour refléter les résultats du contrôle à cœur
  remplirRecap();

  elNcBtnASuivant.disabled = false;
  // Si tous conformes après coeur → débloquer clôture directement
  if (tousConformes) {
    elNcBtnASuivant.textContent = 'Clôturer →';
  } else {
    elNcBtnASuivant.textContent = 'Suivant →';
  }
}

// Sous-étape A → B (ou clôture directe si tous conformes)
elNcBtnASuivant.addEventListener('click', () => {
  if (ncProduits.length === 0) {
    // Tous conformes après contrôle à cœur → débloquer clôture
    elNcProcedure.hidden = true;
    if (elPcrDoneBadge) {
      elPcrDoneBadge.textContent = '✓ Tous les produits conformes après contrôle à cœur';
      elPcrDoneBadge.hidden = false;
    }
    elBtnCloturer.disabled = false;
    return;
  }
  elNcStepA.hidden = true;
  elNcStepB.hidden = false;
});

// Livreur présent / absent
elLivreurOui.addEventListener('click', () => {
  livreurPresent = true;
  elLivreurOui.className = 'rec-livreur-btn sel-oui';
  elLivreurNon.className = 'rec-livreur-btn';
  elNcBtnBSuivant.disabled = false;
});

elLivreurNon.addEventListener('click', () => {
  livreurPresent = false;
  elLivreurNon.className = 'rec-livreur-btn sel-non';
  elLivreurOui.className = 'rec-livreur-btn';
  elNcBtnBSuivant.disabled = false;
});

// Sous-étape B → PCR01 (écran dédié)
elNcBtnBSuivant.addEventListener('click', () => {
  // Sauvegarder l'état complet du wizard pour le restaurer au retour
  const recState = {
    receptionId,
    personnelId,
    personnelPrenom,
    fournisseurId,
    lignesAjoutees,
    tempCamion:    parseFloat(elTempCamion.value) || null,
    propreteCamion,
    commandeIds:   commandeIds.filter(Boolean),
  };
  sessionStorage.setItem('haccp_rec_state', JSON.stringify(recState));

  // Données spécifiques à la procédure PCR01
  const pcrData = {
    receptionId,
    personnelPrenom,
    fournisseurId,
    livreurPresent,
    ncProduits,          // produits NC confirmés (après contrôle à cœur)
    ncCoeurResultats,    // {ligne_id: {temp_coeur, conforme_apres_coeur}}
    ncFicheIndex: 0,
    tempCamion: parseFloat(elTempCamion.value) || null,
    heureReception: elHeure.value,
  };
  sessionStorage.setItem('haccp_pcr01_data', JSON.stringify(pcrData));
  sessionStorage.removeItem('haccp_pcr01_signature'); // sera capturée dans pcr01.html

  window.location.href = '/pcr01.html';
});

// chargerFichePcr / enregistrerFichePcr → déplacés dans pcr01.js (écran dédié)

// ── Clôture ─────────────────────────────────────────────────
elBtnCloturer.addEventListener('click', cloturerFiche);

async function cloturerFiche() {
  elErreur4.hidden = true;
  elBtnCloturer.disabled = true;
  elBtnCloturer.textContent = 'Clôture…';

  // Lignes dont le contrôle à cœur a été conforme → remettre conforme = 1 en DB
  const coeurConformes = lignesAjoutees.filter(conformeApresCoeur).map(l => l.id);

  const coeurTemperatures = {};
  for (const [id, r] of Object.entries(ncCoeurResultats)) {
    if (r.temp_coeur !== null && r.temp_coeur !== undefined) {
      coeurTemperatures[parseInt(id, 10)] = r.temp_coeur;
    }
  }

  const payload = {
    commentaire_nc: elCommentaireNc.value.trim() || null,
    coeur_conformes: coeurConformes,
    coeur_temperatures: coeurTemperatures,
  };

  try {
    const rec = await apiFetch(`/api/receptions/${receptionId}/cloturer`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });

    const conf = rec.conformite_globale === 'conforme';
    elConfirmDetail.textContent = `${lignesAjoutees.length} produit(s) — par ${personnelPrenom}`;
    elConfirmBadge.className   = 'rec-confirm-badge ' + (conf ? 'conforme' : 'nc');
    elConfirmBadge.textContent = conf ? '✓ Conformité globale : OK' : '✗ Non-conformité(s) détectée(s)';

    allerEtape(5);
    demarrerCompteurConfirmation();
    // Bandeau « prix changés vs catalogue ? » (non bloquant : bonus post-clôture).
    afficherBandeauEcartsPrix(receptionId);
    // Bandeau « traiter la facture » — la facture brouillon a déjà été générée
    // côté serveur à la clôture (cf. cloturer_reception → _generer_facture_depuis_
    // reception) ; ce bandeau ne fait qu'exposer le lien, aucun appel réseau de plus.
    afficherBandeauFacture(rec.facture_auto);

  } catch (err) {
    elErreur4.textContent = `Erreur : ${err.message}`;
    elErreur4.hidden = false;
  } finally {
    elBtnCloturer.disabled = false;
    elBtnCloturer.textContent = '✔ Clôturer la fiche';
  }
}


// ── Bandeau « traiter la facture » ──────────────────────────────────────────
// La clôture a déjà généré une facture BROUILLON (prix lu sur le BL, litige auto
// si écart > 2 % vs commande) — cf. cloturer_reception côté serveur. On se
// contente d'exposer le lien : traitement (n°, TVA, import du PDF, validation)
// reste un geste comptable volontaire, jamais automatique ni bloquant.
function afficherBandeauFacture(factureAuto) {
  const zone = document.getElementById('rec-confirm-facture');
  if (!zone) return;
  if (!factureAuto || !factureAuto.creee || !factureAuto.facture_id) {
    zone.hidden = true;
    return;
  }
  zone.hidden = false;
  zone.innerHTML = `
    <div class="rec-facture-titre">🧾 Facture brouillon créée</div>
    <a class="rec-facture-lien" href="/factures-achats.html?facture_id=${factureAuto.facture_id}&depuis=reception">
      Traiter la facture →
    </a>`;
}


// ── Bandeau « mettre à jour le prix catalogue ? » (MAJ semi-auto) ──────────────
// Après la clôture, on liste les articles dont le prix BL s'écarte du prix de
// référence catalogue. L'utilisateur décide article par article : rien n'est
// écrasé sans son clic (décision produit : MAJ semi-auto sur validation).
async function afficherBandeauEcartsPrix(rid) {
  const zone = document.getElementById('rec-confirm-prix-ecarts');
  if (!zone || !rid) return;
  let data, dataUnite;
  try {
    [data, dataUnite] = await Promise.all([
      apiFetch(`/api/achats/catalogue/ecarts-prix/${rid}`),
      apiFetch(`/api/achats/catalogue/ecarts-unite/${rid}`).catch(() => null),
    ]);
  } catch (_) { return; }  // silencieux : le bandeau est un bonus
  const ecarts = (data && data.ecarts) || [];
  const unites = (dataUnite && dataUnite.propositions) || [];
  if (!ecarts.length && !unites.length) { zone.hidden = true; return; }
  // Articles dont l'unité est en question : leur ligne « prix » attend la décision.
  const catsUnite = new Set(unites.map(u => u.catalogue_fournisseur_id));

  injecterStylesBandeauPrix();
  zone.hidden = false;
  zone.innerHTML = `
    <div class="rec-unite-bloc" ${unites.length ? '' : 'hidden'}>
      <div class="rec-prix-maj-titre">📐 Unité de prix différente du catalogue</div>
      <div class="rec-prix-maj-sous">Le BL facture ces articles dans une autre unité que celle configurée. Corriger le catalogue ?</div>
      <div class="rec-unite-liste"></div>
    </div>
    <div class="rec-prix-bloc" ${ecarts.length ? '' : 'hidden'}>
      <div class="rec-prix-maj-titre">💶 Prix d'achat différents du catalogue</div>
      <div class="rec-prix-maj-sous">Mettre à jour le prix de référence ? (sinon on garde l'ancien)</div>
      ${ecarts.length > 1 ? '<button type="button" class="rec-prix-maj-tout">Tout mettre à jour</button>' : ''}
      <div class="rec-prix-maj-liste"></div>
    </div>
    <button type="button" class="rec-prix-vente-btn" hidden></button>`;
  const liste = zone.querySelector('.rec-prix-maj-liste');
  const btnVente = zone.querySelector('.rec-prix-vente-btn');
  let popupDejaOuvert = false;

  // Après chaque « Mettre à jour » : propositions de prix de vente de cette réception
  // (marge maintenue). Le popup s'ouvre seul quand toutes les lignes sont tranchées.
  async function majPrixVente() {
    if (!window.PropositionsPrix) return;
    const c = await PropositionsPrix.compter({ receptionId: rid });
    const n = c.a_decider + c.baisses;
    btnVente.hidden = n === 0;
    btnVente.textContent = `💶 Adapter les prix de vente (${c.a_decider} hausse${c.a_decider > 1 ? 's' : ''}`
      + (c.baisses ? `, ${c.baisses} baisse${c.baisses > 1 ? 's' : ''} pour info` : '') + ')';
    const resteATrancher = zone.querySelector(
      '.rec-prix-maj-item:not([hidden]) .rec-prix-maj-oui:not(:disabled), .rec-unite-oui:not(:disabled)');
    if (n > 0 && !resteATrancher && !popupDejaOuvert) {
      popupDejaOuvert = true;
      PropositionsPrix.ouvrir({ receptionId: rid, onFerme: majPrixVente });
    }
  }
  btnVente.addEventListener('click', () => {
    popupDejaOuvert = true;
    PropositionsPrix.ouvrir({ receptionId: rid, onFerme: majPrixVente });
  });
  const btnTout = zone.querySelector('.rec-prix-maj-tout');
  if (btnTout) {
    btnTout.addEventListener('click', async () => {
      btnTout.disabled = true;
      for (const b of liste.querySelectorAll('.rec-prix-maj-item:not([hidden]) .rec-prix-maj-oui:not(:disabled)')) {
        await b._appliquer();
      }
      btnTout.hidden = true;
    });
  }

  ecarts.forEach(e => {
    const sens = e.ecart_pct > 0 ? 'hausse' : 'baisse';
    const signe = e.ecart_pct > 0 ? '+' : '';
    const ligne = document.createElement('div');
    ligne.className = 'rec-prix-maj-item';
    ligne.dataset.cat = e.catalogue_fournisseur_id;
    // Unité en question : la ligne prix n'apparaît que si on GARDE l'unité actuelle.
    if (catsUnite.has(e.catalogue_fournisseur_id)) ligne.hidden = true;
    ligne.innerHTML = `
      <div class="rec-prix-maj-info">
        <div class="rec-prix-maj-nom">${escHtml(e.designation || 'Article')}</div>
        <div class="rec-prix-maj-chiffres ${sens}">
          ${e.prix_kg_reference.toFixed(2)} → <strong>${e.prix_kg_constate.toFixed(2)} €/kg</strong>
          <span class="rec-prix-maj-pct">(${signe}${e.ecart_pct.toFixed(1)} %)</span>
        </div>
      </div>
      <div class="rec-prix-maj-actions">
        <button type="button" class="rec-prix-maj-oui">Mettre à jour</button>
        <button type="button" class="rec-prix-maj-non">Garder</button>
      </div>`;

    const btnOui = ligne.querySelector('.rec-prix-maj-oui');
    const btnNon = ligne.querySelector('.rec-prix-maj-non');
    btnOui._appliquer = async () => {
      btnOui.disabled = true; btnNon.disabled = true; btnOui.textContent = '⏳';
      try {
        const res = await apiFetch(`/api/achats/catalogue/${e.catalogue_fournisseur_id}/appliquer-prix`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ nouveau_prix_ht: e.prix_constate, reception_id: rid }),
        });
        ligne.classList.add('rec-prix-maj-done');
        ligne.querySelector('.rec-prix-maj-actions').innerHTML =
          '<span class="rec-prix-maj-ok">✓ Catalogue mis à jour</span>';
        afficherDiagnosticPrixVente(ligne, res && res.prix_vente_diagnostic);
        await majPrixVente();
      } catch (err) {
        btnOui.disabled = false; btnNon.disabled = false; btnOui.textContent = 'Mettre à jour';
        alert(`Erreur mise à jour du prix : ${err.message}`);
      }
    };
    btnOui.addEventListener('click', btnOui._appliquer);
    btnNon.addEventListener('click', () => {
      btnOui.disabled = true; btnNon.disabled = true;
      ligne.querySelector('.rec-prix-maj-actions').innerHTML =
        '<span class="rec-prix-maj-garde">Prix conservé</span>';
      majPrixVente();
    });

    liste.appendChild(ligne);
  });

  // ── Propositions « unité du BL ≠ unité du catalogue » ──
  const listeUnite = zone.querySelector('.rec-unite-liste');
  unites.forEach(p => listeUnite.appendChild(carteChangementUnite(p, rid, {
    // Unité gardée : la variation de prix (convertie dans l'unité du catalogue)
    // redevient une décision à prendre.
    garder: () => {
      const l = liste.querySelector(`.rec-prix-maj-item[data-cat="${p.catalogue_fournisseur_id}"]`);
      if (l) { l.hidden = false; zone.querySelector('.rec-prix-bloc').hidden = false; }
      majPrixVente();
    },
    // Unité changée : le prix de référence a été posé avec → plus de ligne prix.
    applique: () => {
      liste.querySelector(`.rec-prix-maj-item[data-cat="${p.catalogue_fournisseur_id}"]`)?.remove();
      majPrixVente();
    },
  })));
}

// Après une mise à jour du prix d'achat : ce que devient le prix de VENTE de chaque
// produit relié (proposition, hausse absorbée par l'arrondi, autre achat de
// référence…). Avant, rien ne s'affichait quand aucune proposition n'était créée.
function afficherDiagnosticPrixVente(ligne, diag) {
  if (!diag) return;
  const info = ligne.querySelector('.rec-prix-maj-info');
  if (!info) return;
  const div = document.createElement('div');
  div.className = 'rec-prix-diag';
  if (diag.resume) {
    div.innerHTML = `<span class="rec-prix-diag-muet">💶 ${escHtml(diag.resume)}</span>`;
    info.appendChild(div);
    return;
  }
  // Seuls les produits dont la marge dépend de CET achat sont listés ; les autres
  // (un grand groupe « bœuf » en compte des dizaines) tiennent sur une ligne repliée.
  const HORS = new Set(['autre_reference', 'sans_reference', 'inactif']);
  const ICONES = { a_decider: '🔺', absorbee: '＝', baisse_info: '🔻' };
  const ligneHtml = p => `<div class="rec-prix-diag-ligne ${p.statut === 'a_decider' ? 'a-decider' : ''}">`
    + `${ICONES[p.statut] || '·'} <strong>${escHtml(p.nom)}</strong> — ${escHtml(p.message)}</div>`;
  const concernes = (diag.produits || []).filter(p => !HORS.has(p.statut));
  const autres = (diag.produits || []).filter(p => HORS.has(p.statut));
  div.innerHTML = '💶 Prix de vente :'
    + (concernes.length ? concernes.map(ligneHtml).join('')
      : '<div class="rec-prix-diag-ligne rec-prix-diag-muet">aucun produit ne calcule sa marge sur cet achat</div>')
    + (autres.length ? `<details class="rec-prix-diag-autres"><summary>+ ${autres.length} autre${autres.length > 1 ? 's' : ''} produit${autres.length > 1 ? 's' : ''} relié${autres.length > 1 ? 's' : ''} (marge sur un autre achat ou désactivé${autres.length > 1 ? 's' : ''})</summary>`
      + autres.map(ligneHtml).join('') + '</details>' : '');
  info.appendChild(div);
}

const LIB_UNITE_PRIX = { kg: 'kg', piece: 'pièce', colis: 'colis' };
const fmt2 = n => Number(n).toLocaleString('fr-FR', { minimumFractionDigits: 2, maximumFractionDigits: 2 });

// Carte « passer l'article dans l'unité du BL ? » : rien n'est modifié sans clic.
// Passer à la pièce exige le poids d'une pièce (sinon €/kg, marge et coefficient
// ne seraient plus calculables) — pré-rempli avec le catalogue ou, à défaut, le
// poids moyen constaté sur cette livraison.
function carteChangementUnite(p, rid, { garder, applique }) {
  const u = p.unite_bl, avant = p.format_actuel;
  const carte = document.createElement('div');
  carte.className = 'rec-prix-maj-item rec-unite-item';
  const poidsPiece = p.poids_unitaire_kg || p.poids_piece_constate || '';
  carte.innerHTML = `
    <div class="rec-prix-maj-info">
      <div class="rec-prix-maj-nom">${escHtml(p.designation || 'Article')}</div>
      <div class="rec-prix-maj-chiffres">
        Catalogue : ${p.prix_actuel != null ? fmt2(p.prix_actuel) + ' ' : ''}€/${LIB_UNITE_PRIX[avant]}
        → BL : <strong>${fmt2(p.prix_bl)} €/${LIB_UNITE_PRIX[u]}</strong>
      </div>
      <div class="rec-unite-preuve">${p.montant_bl != null ? '✓ ' : 'ℹ️ '}${escHtml(p.preuve)}</div>
      <div class="rec-unite-champs">
        <label>Prix au ${LIB_UNITE_PRIX[u]}
          <input type="number" step="0.01" min="0" class="rec-unite-prix" value="${p.prix_bl}"> €</label>
        ${u !== 'kg' ? `<label>Poids d'une pièce
          <input type="number" step="0.001" min="0" class="rec-unite-poids" value="${poidsPiece}"> kg</label>` : ''}
        ${u === 'colis' ? `<label>Pièces / colis
          <input type="number" step="1" min="1" class="rec-unite-qte" value="${p.qte_par_colis || ''}"></label>` : ''}
      </div>
      <div class="rec-unite-erreur" hidden></div>
    </div>
    <div class="rec-prix-maj-actions rec-unite-actions">
      <button type="button" class="rec-unite-oui">Passer ${u === 'kg' ? 'au kg' : u === 'piece' ? 'à la pièce' : 'au colis'}</button>
      <button type="button" class="rec-prix-maj-non rec-unite-non">Garder ${avant === 'kg' ? 'au kg' : avant === 'piece' ? 'à la pièce' : 'au colis'}</button>
      <button type="button" class="rec-unite-jamais">Ne plus me demander</button>
    </div>`;

  const actions = carte.querySelector('.rec-unite-actions');
  const erreur = carte.querySelector('.rec-unite-erreur');
  const fin = (html) => { actions.innerHTML = html; carte.querySelector('.rec-unite-champs').remove(); };

  carte.querySelector('.rec-unite-oui').addEventListener('click', async (ev) => {
    const btn = ev.currentTarget;
    const val = sel => { const v = parseFloat(carte.querySelector(sel)?.value); return isNaN(v) ? null : v; };
    const corps = { format_prix: u, prix_achat_ht: val('.rec-unite-prix'), reception_id: rid };
    if (corps.prix_achat_ht == null) { erreur.textContent = 'Indiquez le prix.'; erreur.hidden = false; return; }
    if (u !== 'kg') corps.poids_unitaire_kg = val('.rec-unite-poids');
    if (u === 'colis') corps.qte_par_colis = val('.rec-unite-qte');
    btn.disabled = true; btn.textContent = '⏳'; erreur.hidden = true;
    try {
      const res = await apiFetch(`/api/achats/catalogue/${p.catalogue_fournisseur_id}/changer-unite`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(corps),
      });
      carte.classList.add('rec-prix-maj-done');
      fin(`<span class="rec-prix-maj-ok">✓ Catalogue : ${fmt2(corps.prix_achat_ht)} €/${LIB_UNITE_PRIX[u]}</span>`);
      afficherDiagnosticPrixVente(carte, res && res.prix_vente_diagnostic);
      applique();
    } catch (err) {
      btn.disabled = false;
      btn.textContent = `Passer ${u === 'kg' ? 'au kg' : u === 'piece' ? 'à la pièce' : 'au colis'}`;
      erreur.textContent = err.message; erreur.hidden = false;
    }
  });
  carte.querySelector('.rec-unite-non').addEventListener('click', () => {
    fin('<span class="rec-prix-maj-garde">Unité conservée</span>');
    garder();
  });
  carte.querySelector('.rec-unite-jamais').addEventListener('click', async () => {
    try {
      await apiFetch(`/api/achats/catalogue/${p.catalogue_fournisseur_id}/ignorer-unite`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ unite: u }),
      });
    } catch (_) { /* tant pis : on redemandera la prochaine fois */ }
    fin('<span class="rec-prix-maj-garde">Ne sera plus proposé</span>');
    garder();
  });
  return carte;
}

function injecterStylesBandeauPrix() {
  if (document.getElementById('rec-prix-maj-styles')) return;
  const st = document.createElement('style');
  st.id = 'rec-prix-maj-styles';
  st.textContent = `
    .rec-confirm-prix-ecarts {
      margin: 1rem auto; max-width: 520px; text-align: left;
      background: #FFF8EC; border: 1px solid #E8C98A; border-radius: 12px; padding: .9rem 1rem;
    }
    .rec-prix-maj-titre { font-weight: 700; color: #8a5a12; margin-bottom: .15rem; }
    .rec-prix-maj-sous  { font-size: .82rem; color: #9a7637; margin-bottom: .7rem; }
    .rec-prix-maj-item {
      display: flex; align-items: center; justify-content: space-between; gap: .6rem;
      padding: .5rem 0; border-top: 1px solid #efe0c2;
    }
    .rec-prix-maj-item:first-child { border-top: none; }
    .rec-prix-maj-nom { font-weight: 600; font-size: .9rem; }
    .rec-prix-maj-chiffres { font-size: .82rem; color: #555; }
    .rec-prix-maj-chiffres.hausse strong { color: #c12828; }
    .rec-prix-maj-chiffres.baisse strong { color: #1f6b32; }
    .rec-prix-maj-pct { color: #888; }
    .rec-prix-maj-actions { display: flex; gap: .4rem; flex-shrink: 0; }
    .rec-prix-maj-oui, .rec-prix-maj-non {
      border: none; border-radius: 8px; padding: .4rem .7rem; font-size: .8rem; font-weight: 600; cursor: pointer;
    }
    .rec-prix-maj-oui { background: #2f7d3a; color: #fff; }
    .rec-prix-maj-non { background: #eee; color: #555; }
    .rec-prix-maj-ok    { color: #1f6b32; font-weight: 600; font-size: .82rem; }
    .rec-prix-maj-garde { color: #888; font-size: .82rem; }
    .rec-prix-maj-done  { opacity: .75; }
    .rec-prix-maj-tout {
      border: 1.5px solid #2f7d3a; background: #fff; color: #2f7d3a; border-radius: 8px;
      padding: .45rem .8rem; font-weight: 700; font-size: .82rem; cursor: pointer; margin-bottom: .4rem;
    }
    .rec-prix-vente-btn {
      display: block; width: 100%; margin-top: .8rem; min-height: 48px; border: none;
      border-radius: 10px; background: #2f7d3a; color: #fff; font-weight: 700; font-size: .95rem;
      cursor: pointer;
    }
    .rec-prix-bloc:not([hidden]) { margin-top: .4rem; }
    .rec-unite-bloc + .rec-prix-bloc:not([hidden]) { border-top: 1px dashed #E8C98A; padding-top: .7rem; margin-top: .7rem; }
    .rec-unite-item { flex-wrap: wrap; }
    .rec-unite-preuve { font-size: .78rem; color: #1f6b32; margin-top: .15rem; }
    .rec-unite-champs { display: flex; flex-wrap: wrap; gap: .5rem .9rem; margin-top: .4rem; font-size: .8rem; color: #555; }
    .rec-unite-champs input {
      width: 5.5rem; min-height: 40px; padding: .25rem .4rem; margin-left: .25rem;
      border: 1px solid #d9c49a; border-radius: 6px; font-size: .9rem;
    }
    .rec-unite-erreur { color: #c12828; font-size: .8rem; font-weight: 600; margin-top: .3rem; }
    .rec-unite-actions { flex-wrap: wrap; width: 100%; justify-content: flex-end; margin-top: .4rem; }
    .rec-unite-oui, .rec-unite-jamais {
      border: none; border-radius: 8px; padding: .4rem .7rem; font-size: .8rem; font-weight: 600;
      cursor: pointer; min-height: 40px;
    }
    .rec-unite-oui { background: #2f7d3a; color: #fff; }
    .rec-unite-jamais { background: transparent; color: #888; text-decoration: underline; }
    .rec-prix-diag { font-size: .78rem; color: #6b5a3a; margin-top: .3rem; }
    .rec-prix-diag-ligne { margin-left: .4rem; }
    .rec-prix-diag-ligne.a-decider { color: #c12828; }
    .rec-prix-diag-muet { color: #888; }
    .rec-prix-diag-autres { margin: .2rem 0 0 .4rem; color: #888; }
    .rec-prix-diag-autres summary { cursor: pointer; min-height: 32px; line-height: 32px; }
  `;
  document.head.appendChild(st);
}

// ── CONFIRMATION ───────────────────────────────────────────
function demarrerCompteurConfirmation() {
  clearInterval(timerConfirmation);
  elConfirmCountdown.textContent = '';
}

elBtnHub.addEventListener('click', () => {
  clearInterval(timerConfirmation);
  window.location.href = '/hub.html';
});


// ── Restauration état après retour depuis pcr01.html ────────
//
// Si l'opérateur revient de pcr01.html (avec ou sans validation),
// on restaure le wizard à l'étape 4 depuis sessionStorage.
//
function restaurerDepuisPcr01() {
  const recStateRaw = sessionStorage.getItem('haccp_rec_state');
  if (!recStateRaw) return false;

  const pcrDone = sessionStorage.getItem('haccp_pcr01_done') === '1';

  try {
    const state = JSON.parse(recStateRaw);

    // Restaurer l'état mémoire
    receptionId     = state.receptionId;
    personnelId     = state.personnelId;
    personnelPrenom = state.personnelPrenom;
    fournisseurId   = state.fournisseurId;
    lignesAjoutees  = state.lignesAjoutees || [];
    propreteCamion  = state.propreteCamion || 'satisfaisant';
    commandeIds     = state.commandeIds || [];
    commandesLiees  = new Set(commandeIds);

    // Restaurer les inputs DOM nécessaires à remplirRecap()
    if (state.tempCamion !== null && state.tempCamion !== undefined) {
      elTempCamion.value = state.tempCamion;
      dernierTempCamionEnvoye = state.tempCamion;
    }

    // Restaurer ncCoeurResultats depuis les données pcr01 (pour la clôture)
    const pcrDataRaw = sessionStorage.getItem('haccp_pcr01_data');
    if (pcrDataRaw) {
      try {
        const pcrData = JSON.parse(pcrDataRaw);
        if (pcrData.ncCoeurResultats) ncCoeurResultats = pcrData.ncCoeurResultats;
      } catch (_) { /* ignore */ }
    }

    // Nettoyage sessionStorage
    sessionStorage.removeItem('haccp_rec_state');
    sessionStorage.removeItem('haccp_pcr01_data');
    sessionStorage.removeItem('haccp_pcr01_done');
    sessionStorage.removeItem('haccp_pcr01_signature');

    // Reconstruire le récap
    remplirRecap();

    if (pcrDone) {
      // PCR01 validé → masquer la procédure NC, afficher le badge, débloquer clôture
      ncProduitsInitiaux = lignesAjoutees.filter(l => !l.conforme);
      ncProduits = [];
      elNcProcedure.hidden = true;
      if (elPcrDoneBadge) elPcrDoneBadge.hidden = false;
      elBtnCloturer.disabled = false;
    } else {
      // Retour sans validation (← Retour sur pcr01) → reprendre depuis étape A
      initNcProcedure();
    }

    allerEtape(4);
    return true;
  } catch (e) {
    console.error('[haccp] Restauration échouée :', e);
    // Nettoyer pour éviter une boucle
    sessionStorage.removeItem('haccp_rec_state');
    sessionStorage.removeItem('haccp_pcr01_data');
    sessionStorage.removeItem('haccp_pcr01_done');
    sessionStorage.removeItem('haccp_pcr01_signature');
    return false;
  }
}


// ── Dropdown Origine (pays UE) ─────────────────────────────
function _afficherSuggestionsOrigine(filtreTxt) {
  if (!elOrigineList) return;
  const norm = s => String(s || '').trim().toLowerCase()
    .normalize('NFD').replace(/[̀-ͯ]/g, '');
  const filtre = norm(filtreTxt);
  const filtreUp = String(filtreTxt || '').trim().toUpperCase();
  const pays = typeof PAYS_UE !== 'undefined' ? PAYS_UE : ['France'];
  const liste = pays.filter(p => {
    if (!filtre) return true;
    if (norm(p).includes(filtre)) return true;
    const code = (typeof origineCode === 'function') ? origineCode(p) : '';
    return filtreUp.length >= 1 && code.startsWith(filtreUp);
  });
  if (!liste.length) {
    elOrigineList.hidden = true;
    return;
  }
  elOrigineList.innerHTML = liste.map(p => {
    const code = (typeof origineCode === 'function') ? origineCode(p) : '';
    return `<div class="rec-autocomplete-item" role="option" data-pays="${p}">
      <span style="font-weight:600;">${p}</span>
      ${code ? `<span style="color:var(--hors-ligne);margin-left:.5rem;">${code}</span>` : ''}
    </div>`;
  }).join('');
  elOrigineList.hidden = false;
}

if (elOrigine) {
  elOrigine.addEventListener('input', () => {
    _afficherSuggestionsOrigine(elOrigine.value);
  });
  elOrigine.addEventListener('blur', () => {
    // Laisser le temps au clic sur l'item de se propager
    setTimeout(() => { if (elOrigineList) elOrigineList.hidden = true; }, 150);
  });
}
if (elOrigineToggle) {
  elOrigineToggle.addEventListener('mousedown', e => e.preventDefault());
  elOrigineToggle.addEventListener('click', (e) => {
    e.preventDefault();
    if (!elOrigineList) return;
    if (elOrigineList.hidden) {
      _afficherSuggestionsOrigine('');
      elOrigine && elOrigine.focus();
    } else {
      elOrigineList.hidden = true;
    }
  });
}
if (elOrigineList) {
  elOrigineList.addEventListener('mousedown', (e) => {
    const item = e.target.closest('[data-pays]');
    if (!item) return;
    e.preventDefault();
    if (elOrigine) elOrigine.value = item.dataset.pays;
    elOrigineList.hidden = true;
  });
}

// ── Initialisation ─────────────────────────────────────────
async function init() {
  // Suggestions de pays du champ Origine des cartes (mode commande / OCR)
  const elPaysListe = document.getElementById('rec-pays-liste');
  if (elPaysListe && typeof PAYS_UE !== 'undefined') {
    elPaysListe.innerHTML = PAYS_UE.map(p => `<option value="${escHtml(p)}"></option>`).join('');
  }

  // Pré-remplir date réception à aujourd'hui
  if (elDateReception && !elDateReception.value) {
    elDateReception.value = new Date().toISOString().slice(0, 10);
  }

  // Charger les référentiels en parallèle — toujours nécessaires, y compris
  // en cas de restauration depuis pcr01.html (initNcProcedure utilise
  // tousProduits / tousFournisseurs pour calculer les seuils à cœur).
  await Promise.all([
    chargerPersonnel(),
    chargerFournisseurs(),
    chargerProduits(),
    chargerTextesAide(),
  ]);

  // Vérifier si retour depuis pcr01.html
  if (restaurerDepuisPcr01()) return;

  reinitCriteres();

  // Proposer de reprendre/abandonner une réception laissée 'en_cours'
  // (fiche créée puis quittée sans clôture).
  await detecterReceptionEnCours();
}

init();
