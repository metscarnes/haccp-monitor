'use strict';
/* ============================================================
   historique.js — Module historique unifié (catégories + onglets)
   Au Comptoir des Lilas — Mets Carnés Holding
   ============================================================ */

// ── Références DOM communes ──────────────────────────────────
const elHorloge = document.getElementById('he-horloge');
const elBtnRetour = document.getElementById('he-btn-retour');
const elTabOuv = document.getElementById('he-tab-ouv');
const elTabRec = document.getElementById('he-tab-rec');
const elTabFab = document.getElementById('he-tab-fab');
const elTabNett = document.getElementById('he-tab-nett');
const elContentOuv = document.getElementById('he-content-ouv');
const elContentRec = document.getElementById('he-content-rec');
const elContentFab = document.getElementById('he-content-fab');
const elContentNett = document.getElementById('he-content-nett');

// ── Onglet Ouvertures ────────────────────────────────────────
const ouvRefs = {
  input: document.getElementById('he-ouv-produit'),
  auto: document.getElementById('he-ouv-auto'),
  debut: document.getElementById('he-ouv-debut'),
  fin: document.getElementById('he-ouv-fin'),
  filtrer: document.getElementById('he-ouv-filtrer'),
  reset: document.getElementById('he-ouv-reset'),
  compteur: document.getElementById('he-ouv-compteur'),
  liste: document.getElementById('he-ouv-liste'),
  message: document.getElementById('he-ouv-message'),
  icone: document.getElementById('he-ouv-icone'),
  texte: document.getElementById('he-ouv-texte'),
  plus: document.getElementById('he-ouv-plus'),
};

// ── Onglet Fabrications ──────────────────────────────────────
const fabRefs = {
  debut:    document.getElementById('he-fab-debut'),
  fin:      document.getElementById('he-fab-fin'),
  filtrer:  document.getElementById('he-fab-filtrer'),
  reset:    document.getElementById('he-fab-reset'),
  compteur: document.getElementById('he-fab-compteur'),
  liste:    document.getElementById('he-fab-liste'),
  message:  document.getElementById('he-fab-message'),
  icone:    document.getElementById('he-fab-icone'),
  texte:    document.getElementById('he-fab-texte'),
  plus:     document.getElementById('he-fab-plus'),
};

// ── Onglet Réceptions ────────────────────────────────────────
const recRefs = {
  input: document.getElementById('he-rec-fourn'),
  auto: document.getElementById('he-rec-auto'),
  debut: document.getElementById('he-rec-debut'),
  fin: document.getElementById('he-rec-fin'),
  filtrer: document.getElementById('he-rec-filtrer'),
  reset: document.getElementById('he-rec-reset'),
  compteur: document.getElementById('he-rec-compteur'),
  liste: document.getElementById('he-rec-liste'),
  message: document.getElementById('he-rec-message'),
  icone: document.getElementById('he-rec-icone'),
  texte: document.getElementById('he-rec-texte'),
  plus: document.getElementById('he-rec-plus'),
};

// Modal
const elModal = document.getElementById('he-modal');
const elModalImg = document.getElementById('he-modal-img');

// ── État ─────────────────────────────────────────────────────
const ouvState = {
  produitId: null,
  offset: 0,
  totalCharges: 0,
  debounce: null,
  inactivite: null,
};

const recState = {
  fournisseurId: null,
  fournisseurNom: null,   // utilisé quand le fournisseur sélectionné n'a pas d'id (texte libre)
  offset: 0,
  totalCharges: 0,
  debounce: null,
  inactivite: null,
};

const fabState = {
  offset: 0,
  totalCharges: 0,
  charge: false,   // true une fois le 1er chargement effectué
  rows: [],        // toutes les lignes accumulées (pour filtrage/tri client)
};

const LIMIT = 50;

// ── Horloge ──────────────────────────────────────────────────
function majHorloge() {
  elHorloge.textContent = new Date().toLocaleTimeString('fr-FR', {
    hour: '2-digit', minute: '2-digit',
  });
}
setInterval(majHorloge, 1000);
majHorloge();

// ── Inactivité ───────────────────────────────────────────────
function resetInactivite() {
  clearTimeout(ouvState.inactivite);
  clearTimeout(recState.inactivite);
  ouvState.inactivite = setTimeout(() => {
    window.location.href = '/hub.html';
  }, 5 * 60 * 1000);
  recState.inactivite = setTimeout(() => {
    window.location.href = '/hub.html';
  }, 5 * 60 * 1000);
}
document.addEventListener('click',      resetInactivite, true);
document.addEventListener('touchstart', resetInactivite, { passive: true, capture: true });
document.addEventListener('input',      resetInactivite, true);
resetInactivite();

// ── Fetch helper ─────────────────────────────────────────────
async function apiFetch(url, options = {}) {
  const res = await fetch(url, { cache: 'no-store', ...options });
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return res.json();
}

// ── Formatage ────────────────────────────────────────────────
function formatDateFR(isoStr) {
  if (!isoStr) return '—';
  try {
    const d = new Date(isoStr);
    return d.toLocaleDateString('fr-FR', { day: '2-digit', month: '2-digit', year: 'numeric' });
  } catch { return isoStr; }
}

function formatDateHeureFR(isoStr) {
  if (!isoStr) return '—';
  try {
    const d = new Date(isoStr);
    const date = d.toLocaleDateString('fr-FR', { day: '2-digit', month: '2-digit', year: 'numeric' });
    const heure = d.toLocaleTimeString('fr-FR', { hour: '2-digit', minute: '2-digit' });
    return `${date} à ${heure}`;
  } catch { return isoStr; }
}

function formatTemp(val) {
  if (val === null || val === undefined) return '—';
  return `${parseFloat(val).toFixed(1)} °C`;
}

// ── Onglets ──────────────────────────────────────────────────
function initDates(refs) {
  const auj = new Date();
  const il7 = new Date();
  il7.setDate(il7.getDate() - 6);
  refs.fin.value   = auj.toISOString().slice(0, 10);
  refs.debut.value = il7.toISOString().slice(0, 10);
}

/* ══════════════════════════════════════════════════════════════
   NAVIGATION — Catégories (niveau 1) + Sous-onglets (niveau 2)
   ══════════════════════════════════════════════════════════════ */

const elsCatBtns  = Array.from(document.querySelectorAll('.he-cat-btn'));
const elsSubtabs  = Array.from(document.querySelectorAll('.he-subtabs'));
const elsTabBtns  = Array.from(document.querySelectorAll('.he-tab-btn[data-target]'));
const elsContents = Array.from(document.querySelectorAll('.he-tab-content'));

// Hooks par onglet : déclenchés au 1er affichage (chargement lazy)
const TAB_HOOKS = {
  'he-content-ouv'   : () => ouvCharger(),
  'he-content-rec'   : () => recCharger(),
  'he-content-fab'   : () => { if (!fabState.charge) fabCharger(); },
  'he-content-nett'  : () => { if (!nettState.charge) nettCharger(); },
  'he-content-relev' : () => {},  // Redirection vers /index.html?vue=historique
  'he-content-cuis'  : () => cuisCharger(),
  'he-content-refr'  : () => refrCharger(),
  'he-content-etal'  : () => etalCharger(),
  'he-content-dlcdev': () => dlcdevCharger(),
  'he-content-nuis'  : () => nuisCharger(),
  'he-content-rapp'  : () => rappCharger(),
  'he-content-attest': () => attestCharger(),
  'he-content-ac-inc'  : () => acIncCharger(),
  'he-content-ac-etal' : () => acEtalCharger(),
  'he-content-ac-cuis' : () => acCuisCharger(),
  'he-content-ac-refr' : () => acRefrCharger(),
};
const _tabCharge = new Set();

function activerCategorie(cat) {
  elsCatBtns.forEach(b => {
    const actif = b.dataset.cat === cat;
    b.classList.toggle('actif', actif);
    b.setAttribute('aria-selected', String(actif));
  });
  elsSubtabs.forEach(s => s.classList.toggle('actif', s.dataset.cat === cat));

  const subtabs = elsSubtabs.find(s => s.dataset.cat === cat);
  if (!subtabs) return;
  const btnActif = subtabs.querySelector('.he-tab-btn.actif') || subtabs.querySelector('.he-tab-btn');
  if (btnActif) activerOnglet(btnActif);
}

function activerOnglet(btn) {
  const target = btn.dataset.target;
  if (!target) return;

  const parent = btn.closest('.he-subtabs');
  if (parent) {
    parent.querySelectorAll('.he-tab-btn').forEach(b => {
      const actif = b === btn;
      b.classList.toggle('actif', actif);
      b.setAttribute('aria-selected', String(actif));
    });
  }

  elsContents.forEach(c => c.classList.toggle('actif', c.id === target));

  if (!_tabCharge.has(target)) {
    _tabCharge.add(target);
    const hook = TAB_HOOKS[target];
    if (hook) { try { hook(); } catch (e) { console.error(e); } }
  }
}

elsCatBtns.forEach(b => b.addEventListener('click', () => activerCategorie(b.dataset.cat)));
elsTabBtns.forEach(b => b.addEventListener('click', () => activerOnglet(b)));

// Compat : ancienne fn utilisée par le legacy hash `#nettoyage`
function basculerTab(btn) { activerOnglet(btn); }

// ══════════════════════════════════════════════════════════════
// ONGLET OUVERTURES
// ══════════════════════════════════════════════════════════════

function ouvBuildUrl(offset = 0) {
  const p = new URLSearchParams();
  p.set('limit', String(LIMIT));
  p.set('offset', String(offset));
  if (ouvState.produitId !== null) p.set('produit_id', String(ouvState.produitId));
  if (ouvRefs.debut.value) p.set('date_debut', ouvRefs.debut.value);
  if (ouvRefs.fin.value) p.set('date_fin', ouvRefs.fin.value);
  return `/api/ouvertures?${p.toString()}`;
}

async function ouvCharger() {
  ouvState.offset = 0;
  ouvState.totalCharges = 0;
  ouvRefs.liste.innerHTML = '';
  ouvRefs.plus.hidden = true;
  ouvRefs.compteur.textContent = '';
  ouvAfficherMessage('⏳', 'Chargement…');

  try {
    const rows = await apiFetch(ouvBuildUrl(0));
    ouvMasquerMessage();
    ouvAjouterResultats(rows);
  } catch (err) {
    ouvAfficherMessage('⚠️', `Erreur : ${err.message}`);
  }
}

async function ouvChargerSuite() {
  ouvRefs.plus.disabled = true;
  ouvRefs.plus.textContent = 'Chargement…';
  try {
    const rows = await apiFetch(ouvBuildUrl(ouvState.offset));
    ouvAjouterResultats(rows);
  } catch (err) {
    ouvRefs.plus.disabled = false;
    ouvRefs.plus.textContent = 'Voir plus…';
    alert(`Erreur : ${err.message}`);
  }
}

function ouvAjouterResultats(rows) {
  if (rows.length === 0 && ouvState.totalCharges === 0) {
    ouvAfficherMessage('🔍', 'Aucune ouverture trouvée.');
    return;
  }

  rows.forEach(ouv => ouvRefs.liste.appendChild(ouvCreerCarte(ouv)));

  ouvState.offset += rows.length;
  ouvState.totalCharges += rows.length;
  ouvMajCompteur();

  if (rows.length === LIMIT) {
    ouvRefs.plus.hidden = false;
    ouvRefs.plus.disabled = false;
    ouvRefs.plus.textContent = 'Voir plus…';
  } else {
    ouvRefs.plus.hidden = true;
  }
}

function ouvMajCompteur() {
  ouvRefs.compteur.textContent = ouvState.totalCharges === 1
    ? '1 ouverture'
    : `${ouvState.totalCharges} ouvertures`;
}

function ouvAfficherMessage(icone, texte) {
  ouvRefs.icone.textContent = icone;
  ouvRefs.texte.textContent = texte;
  ouvRefs.message.hidden = false;
}
function ouvMasquerMessage() { ouvRefs.message.hidden = true; }

function ouvCreerCarte(ouv) {
  const estTracee = ouv.reception_ligne_id !== null;

  const carte = document.createElement('div');
  carte.className = 'he-carte-ouv ' + (estTracee ? 'he-carte-ouv--tracee' : 'he-carte-ouv--manuelle');
  carte.setAttribute('role', 'listitem');

  const photoWrap = document.createElement('div');
  photoWrap.className = 'he-photo-ouv';
  photoWrap.setAttribute('role', 'button');
  photoWrap.tabIndex = 0;

  if (ouv.photo_filename) {
    const img = document.createElement('img');
    img.src = `/api/ouvertures/${ouv.id}/photo`;
    img.alt = `Photo ouverture ${ouv.produit_nom}`;
    img.loading = 'lazy';
    photoWrap.appendChild(img);
  } else {
    const ph = document.createElement('div');
    ph.className = 'he-photo-ouv-placeholder';
    ph.textContent = '📷';
    photoWrap.appendChild(ph);
  }

  photoWrap.addEventListener('click', () => ouvrirModal(ouv.id, ouv.produit_nom));
  photoWrap.addEventListener('keydown', e => {
    if (e.key === 'Enter' || e.key === ' ') ouvrirModal(ouv.id, ouv.produit_nom);
  });

  const corps = document.createElement('div');
  corps.className = 'he-carte-ouv-corps';

  const entete = document.createElement('div');
  entete.className = 'he-carte-ouv-entete';

  const nom = document.createElement('div');
  nom.className = 'he-produit-nom';
  nom.textContent = ouv.produit_nom;
  entete.appendChild(nom);

  const badge = document.createElement('span');
  badge.className = 'he-badge ' + (estTracee ? 'he-badge--ok' : 'he-badge--attention');
  badge.textContent = estTracee ? '✓ Traçabilité' : '⚠ Manuelle';
  entete.appendChild(badge);

  corps.appendChild(entete);

  if (ouv.produit_espece) {
    const espece = document.createElement('div');
    espece.className = 'he-produit-espece';
    espece.textContent = ouv.produit_espece;
    corps.appendChild(espece);
  }

  const meta = document.createElement('div');
  meta.className = 'he-meta';
  meta.textContent = `${formatDateHeureFR(ouv.timestamp)} — ${ouv.personnel_prenom}`;
  corps.appendChild(meta);

  // N° lot + DLC visibles dès qu'on les a (même sans le bloc traçabilité complet)
  if (ouv.numero_lot || ouv.dlc_fournisseur) {
    const lotDlc = document.createElement('div');
    lotDlc.className = 'he-ouv-lotdlc';
    lotDlc.style.cssText = 'font-size:14px;font-weight:600;color:var(--accent);margin-bottom:4px;';
    const parties = [];
    if (ouv.numero_lot)      parties.push(`Lot : ${ouv.numero_lot}`);
    if (ouv.dlc_fournisseur) parties.push(`DLC : ${formatDateFR(ouv.dlc_fournisseur)}`);
    lotDlc.textContent = parties.join('  •  ');
    corps.appendChild(lotDlc);
  }

  if (estTracee) {
    const infos = document.createElement('div');
    infos.className = 'he-reception-infos';

    const champs = [
      { label: 'Fournisseur',      valeur: ouv.fournisseur_nom || '—' },
      { label: 'N° lot',           valeur: ouv.numero_lot || '—' },
      { label: 'DLC fournisseur',  valeur: formatDateFR(ouv.dlc_fournisseur) },
      { label: 'Origine',          valeur: ouv.origine || '—' },
      { label: 'Date réception',   valeur: formatDateFR(ouv.date_reception) },
    ];

    champs.forEach(({ label, valeur }) => {
      const ligne = document.createElement('div');
      ligne.className = 'he-info-ligne';
      const lbl = document.createElement('span');
      lbl.className = 'he-info-label';
      lbl.textContent = label;
      const val = document.createElement('span');
      val.className = 'he-info-valeur';
      val.textContent = valeur;
      ligne.appendChild(lbl);
      ligne.appendChild(val);
      infos.appendChild(ligne);
    });

    corps.appendChild(infos);

    // Lien vers la fiche de réception associée
    if (ouv.reception_id) {
      const lien = document.createElement('a');
      lien.className = 'he-ouv-lien-reception';
      lien.href = `/reception-detail.html?id=${ouv.reception_id}`;
      lien.textContent = '→ Voir la fiche de réception';
      lien.style.cssText = 'display:inline-block;margin-top:8px;color:var(--ok,#2D7D46);font-size:14px;font-weight:600;text-decoration:underline;';
      corps.appendChild(lien);
    }
  }

  carte.appendChild(photoWrap);
  carte.appendChild(corps);
  return carte;
}

// ── Autocomplete ouvertures ──────────────────────────────────
ouvRefs.input.addEventListener('input', () => {
  ouvState.produitId = null;
  const q = ouvRefs.input.value.trim();
  if (!q) { ouvRefs.auto.hidden = true; ouvRefs.auto.innerHTML = ''; return; }

  clearTimeout(ouvState.debounce);
  ouvState.debounce = setTimeout(async () => {
    try {
      const res = await apiFetch(`/api/ouvertures/suggestions?q=${encodeURIComponent(q)}`);
      ouvAfficherAuto(res);
    } catch { /* silencieux */ }
  }, 300);
});

function ouvAfficherAuto(liste) {
  ouvRefs.auto.innerHTML = '';
  if (!liste.length) { ouvRefs.auto.hidden = true; return; }
  liste.slice(0, 10).forEach(p => {
    const item = document.createElement('div');
    item.className = 'he-ac-item';
    item.setAttribute('role', 'option');
    const nom = document.createElement('div');
    nom.style.fontWeight = '600';
    nom.textContent = p.nom;
    item.appendChild(nom);
    if (p.espece) {
      const esp = document.createElement('div');
      esp.style.fontSize = '13px';
      esp.style.color = '#666';
      esp.textContent = p.espece;
      item.appendChild(esp);
    }
    item.addEventListener('click', () => {
      ouvState.produitId = p.produit_id;
      ouvRefs.input.value = p.nom;
      ouvRefs.auto.hidden = true;
      ouvRefs.auto.innerHTML = '';
    });
    ouvRefs.auto.appendChild(item);
  });
  ouvRefs.auto.hidden = false;
}

document.addEventListener('click', e => {
  if (!ouvRefs.input.contains(e.target) && !ouvRefs.auto.contains(e.target)) {
    ouvRefs.auto.hidden = true;
  }
});

// ── Boutons ouvertures ───────────────────────────────────────
ouvRefs.filtrer.addEventListener('click', ouvCharger);
ouvRefs.reset.addEventListener('click', () => {
  ouvState.produitId = null;
  ouvRefs.input.value = '';
  ouvRefs.auto.hidden = true;
  initDates(ouvRefs);
  ouvCharger();
});
ouvRefs.plus.addEventListener('click', ouvChargerSuite);

// ══════════════════════════════════════════════════════════════
// ONGLET RÉCEPTIONS
// ══════════════════════════════════════════════════════════════

function recBuildUrl(offset = 0) {
  const p = new URLSearchParams();
  p.set('limit', String(LIMIT));
  p.set('offset', String(offset));
  if (recState.fournisseurId !== null) {
    p.set('fournisseur_id', String(recState.fournisseurId));
  } else if (recState.fournisseurNom) {
    p.set('fournisseur_nom', recState.fournisseurNom);
  }
  if (recRefs.debut.value) p.set('date_debut', recRefs.debut.value);
  if (recRefs.fin.value) p.set('date_fin', recRefs.fin.value);
  const elQ = document.getElementById('he-rec-q');
  const q = elQ ? elQ.value.trim() : '';
  if (q) p.set('q', q);
  return `/api/receptions?${p.toString()}`;
}

async function recCharger() {
  recState.offset = 0;
  recState.totalCharges = 0;
  recRefs.liste.innerHTML = '';
  recRefs.plus.hidden = true;
  recRefs.compteur.textContent = '';
  recAfficherMessage('⏳', 'Chargement…');

  try {
    const rows = await apiFetch(recBuildUrl(0));
    recMasquerMessage();
    recAjouterResultats(rows);
  } catch (err) {
    recAfficherMessage('⚠️', `Erreur : ${err.message}`);
  }
}

async function recChargerSuite() {
  recRefs.plus.disabled = true;
  recRefs.plus.textContent = 'Chargement…';
  try {
    const rows = await apiFetch(recBuildUrl(recState.offset));
    recAjouterResultats(rows);
  } catch (err) {
    recRefs.plus.disabled = false;
    recRefs.plus.textContent = 'Voir plus…';
    alert(`Erreur : ${err.message}`);
  }
}

function recAjouterResultats(rows) {
  if (rows.length === 0 && recState.totalCharges === 0) {
    recAfficherMessage('🔍', 'Aucune réception trouvée.');
    return;
  }

  rows.forEach(rec => recRefs.liste.appendChild(recCreerCarte(rec)));

  recState.offset += rows.length;
  recState.totalCharges += rows.length;
  recMajCompteur();

  if (rows.length === LIMIT) {
    recRefs.plus.hidden = false;
    recRefs.plus.disabled = false;
    recRefs.plus.textContent = 'Voir plus…';
  } else {
    recRefs.plus.hidden = true;
  }
}

function recMajCompteur() {
  recRefs.compteur.textContent = recState.totalCharges === 1
    ? '1 réception'
    : `${recState.totalCharges} réceptions`;
}

function recAfficherMessage(icone, texte) {
  recRefs.icone.textContent = icone;
  recRefs.texte.textContent = texte;
  recRefs.message.hidden = false;
}
function recMasquerMessage() { recRefs.message.hidden = true; }

function recCamionNonConforme(rec) {
  return rec.camion_conforme === 0
      || (rec.proprete_camion && rec.proprete_camion !== 'satisfaisant');
}

function recBadgeConformite(rec) {
  if (rec.livraison_refusee) return { cls: 'he-badge--attention', txt: '✗ Refusée' };
  if (rec.nb_nc > 0) return { cls: 'he-badge--attention', txt: `⚠ ${rec.nb_nc} NC` };
  if (recCamionNonConforme(rec)) return { cls: 'he-badge--attention', txt: '⚠ Camion NC' };
  return { cls: 'he-badge--ok', txt: '✓ OK' };
}

function recClasseCarte(rec) {
  if (rec.livraison_refusee) return 'he-carte-rec--refusee';
  if (rec.nb_nc > 0 || recCamionNonConforme(rec)) return 'he-carte-rec--nc';
  return 'he-carte-rec--conforme';
}

function recCreerCarte(rec) {
  const carte = document.createElement('div');
  carte.className = `he-carte-rec ${recClasseCarte(rec)}`;
  carte.setAttribute('role', 'listitem');

  const resume = document.createElement('div');
  resume.className = 'he-carte-rec-resume';

  const photoWrap = document.createElement('div');
  photoWrap.className = 'he-photo-rec';
  if (rec.photo_bl_filename) {
    const img = document.createElement('img');
    img.src = `/api/receptions/${rec.id}/photo-bl`;
    img.alt = 'BL';
    img.loading = 'lazy';
    photoWrap.appendChild(img);
    photoWrap.addEventListener('click', e => {
      e.stopPropagation();
      ouvrirModalBL(rec.id);
    });
  } else {
    const ph = document.createElement('div');
    ph.className = 'he-photo-rec-placeholder';
    ph.textContent = '📋';
    photoWrap.appendChild(ph);
  }
  resume.appendChild(photoWrap);

  const info = document.createElement('div');
  info.className = 'he-carte-rec-info';

  const entete = document.createElement('div');
  entete.className = 'he-carte-rec-entete';

  const date = document.createElement('div');
  date.className = 'he-date';
  date.textContent = formatDateFR(rec.date_reception);
  entete.appendChild(date);

  const b = recBadgeConformite(rec);
  const badge = document.createElement('span');
  badge.className = `he-badge ${b.cls}`;
  badge.textContent = b.txt;
  entete.appendChild(badge);
  info.appendChild(entete);

  const meta = document.createElement('div');
  meta.className = 'he-meta';
  const fournisseurLabel = rec.fournisseur_nom ? ` — ${rec.fournisseur_nom}` : '';
  meta.textContent = `${rec.personnel_prenom || '—'}${fournisseurLabel}`;
  info.appendChild(meta);

  const chips = document.createElement('div');
  chips.className = 'he-chips';

  if (rec.fournisseur_nom) {
    const c1 = document.createElement('span');
    c1.className = 'he-chip';
    c1.textContent = rec.fournisseur_nom;
    chips.appendChild(c1);
  }

  const c2 = document.createElement('span');
  c2.className = 'he-chip';
  c2.textContent = `${rec.nb_lignes || 0} produit${(rec.nb_lignes || 0) > 1 ? 's' : ''}`;
  chips.appendChild(c2);

  if (rec.proprete_camion && rec.proprete_camion !== 'satisfaisant') {
    const c3 = document.createElement('span');
    c3.className = 'he-chip he-chip--nc';
    c3.textContent = '⚠ Camion NC';
    chips.appendChild(c3);
  }

  info.appendChild(chips);
  resume.appendChild(info);

  const chev = document.createElement('span');
  chev.className = 'he-chevron';
  chev.textContent = '▾';
  chev.setAttribute('aria-hidden', 'true');
  resume.appendChild(chev);

  carte.appendChild(resume);

  const detail = document.createElement('div');
  detail.className = 'he-detail';
  carte.appendChild(detail);

  let detailCharge = false;

  resume.addEventListener('click', async () => {
    carte.classList.toggle('ouvert');
    if (carte.classList.contains('ouvert') && !detailCharge) {
      detailCharge = true;
      detail.innerHTML = '<div style="padding:12px;color:#888;">Chargement…</div>';
      try {
        const rec2 = await apiFetch(`/api/receptions/${rec.id}`);
        recRemplirDetail(detail, rec2);
      } catch (err) {
        detail.innerHTML = `<div style="padding:12px;color:var(--alerte);">Erreur : ${err.message}</div>`;
      }
    }
  });

  return carte;
}

function recRemplirDetail(el, rec) {
  el.innerHTML = '';

  // ── Boutons d'action ────────────────────────────────────
  const btnActions = document.createElement('div');
  btnActions.style.cssText = 'display:flex;gap:10px;margin-bottom:12px;padding-bottom:12px;border-bottom:1px solid #DDD;';

  const btnFiche = document.createElement('button');
  btnFiche.style.cssText = 'flex:1;background:var(--accent);color:#FFF;border:none;border-radius:8px;padding:10px;font-size:14px;font-weight:700;cursor:pointer;';
  btnFiche.textContent = '📋 Fiche d\'enregistrement';
  btnFiche.addEventListener('click', e => {
    e.stopPropagation();
    window.location.href = `/reception-detail.html?id=${rec.id}`;
  });
  btnActions.appendChild(btnFiche);

  // Afficher le bouton PCR01 si NC produit ou NC propreté camion
  const nbNc = (rec.lignes || []).filter(l => l.conforme === 0).length;
  if (nbNc > 0 || recCamionNonConforme(rec)) {
    const btnPcr = document.createElement('button');
    btnPcr.style.cssText = 'flex:1;background:var(--alerte);color:#FFF;border:none;border-radius:8px;padding:10px;font-size:14px;font-weight:700;cursor:pointer;';
    btnPcr.textContent = '⚠️ Fiches PCR01';
    btnPcr.addEventListener('click', e => {
      e.stopPropagation();
      window.location.href = `/incidents.html?reception_id=${rec.id}`;
    });
    btnActions.appendChild(btnPcr);
  }

  el.appendChild(btnActions);

  const blsSupp = Array.isArray(rec.bls_supplementaires) ? rec.bls_supplementaires : [];
  if (rec.photo_bl_filename) {
    const btn = document.createElement('button');
    btn.className = 'he-detail-bl-btn';
    btn.textContent = blsSupp.length
      ? `📋 BL — ${rec.fournisseur_nom || 'Fournisseur principal'}`
      : '📋 Voir le bon de livraison';
    btn.addEventListener('click', e => {
      e.stopPropagation();
      ouvrirModalBL(rec.id);
    });
    el.appendChild(btn);
  }
  blsSupp.forEach(b => {
    if (!b.photo_bl_filename) return;
    const btn = document.createElement('button');
    btn.className = 'he-detail-bl-btn';
    btn.textContent = `📋 BL — ${b.fournisseur_nom || 'Fournisseur'}`;
    btn.addEventListener('click', e => {
      e.stopPropagation();
      ouvrirModalBL(rec.id, b.id);
    });
    el.appendChild(btn);
  });

  const titreCamion = document.createElement('div');
  titreCamion.className = 'he-detail-section-titre';
  titreCamion.textContent = 'Contrôle camion';
  el.appendChild(titreCamion);

  const divCamion = document.createElement('div');
  divCamion.className = 'he-detail-camion';

  const champsCamion = [
    { label: 'Température', valeur: formatTemp(rec.temperature_camion) },
    { label: 'Propreté', valeur: rec.proprete_camion === 'satisfaisant' ? '✓ OK' : '✗ NC' },
    { label: 'Heure', valeur: rec.heure_reception || '—' },
  ];
  champsCamion.forEach(({ label, valeur }) => {
    const div = document.createElement('div');
    div.className = 'he-camion-info';
    const lbl = document.createElement('span');
    lbl.className = 'he-camion-label';
    lbl.textContent = label;
    const val = document.createElement('span');
    val.className = 'he-camion-valeur';
    val.textContent = valeur;
    div.appendChild(lbl);
    div.appendChild(val);
    divCamion.appendChild(div);
  });
  el.appendChild(divCamion);

  if (rec.commentaire_nc) {
    const divCmt = document.createElement('div');
    divCmt.className = 'he-commentaire';
    const lbl = document.createElement('div');
    lbl.className = 'he-commentaire-label';
    lbl.textContent = 'Commentaire NC';
    const txt = document.createElement('div');
    txt.textContent = rec.commentaire_nc;
    divCmt.appendChild(lbl);
    divCmt.appendChild(txt);
    el.appendChild(divCmt);
  }

  const titreProd = document.createElement('div');
  titreProd.className = 'he-detail-section-titre';
  titreProd.textContent = `Produits réceptionnés (${(rec.lignes || []).length})`;
  el.appendChild(titreProd);

  const divLignes = document.createElement('div');
  divLignes.className = 'he-lignes';

  if (!rec.lignes || rec.lignes.length === 0) {
    const vide = document.createElement('div');
    vide.style.cssText = 'padding:8px;color:#888;font-size:15px;';
    vide.textContent = 'Aucun produit enregistré.';
    divLignes.appendChild(vide);
  } else {
    rec.lignes.forEach(lig => divLignes.appendChild(recCreerLigne(lig, rec.fournisseur_nom)));
  }

  el.appendChild(divLignes);
}

function recCreerLigne(lig, receptionFournisseurNom = null) {
  const estNC = lig.conforme === 0;

  const div = document.createElement('div');
  div.className = `he-ligne ${estNC ? 'he-ligne--nc' : ''}`;
  div.style.cssText = `border: 3px solid ${estNC ? '#C93030' : '#2D7D46'}; border-radius: 8px; padding: 12px;`;

  const entete = document.createElement('div');
  entete.className = 'he-ligne-entete';

  const gauche = document.createElement('div');
  const nom = document.createElement('div');
  nom.className = 'he-ligne-nom';
  nom.textContent = lig.produit_nom || '—';
  gauche.appendChild(nom);
  if (lig.espece) {
    const esp = document.createElement('div');
    esp.className = 'he-ligne-espece';
    esp.textContent = lig.espece;
    gauche.appendChild(esp);
  }
  entete.appendChild(gauche);

  const badge = document.createElement('span');
  badge.className = `he-ligne-badge ${estNC ? 'he-ligne-badge--nc' : 'he-ligne-badge--ok'}`;
  badge.textContent = estNC ? '✗ NC' : '✓ OK';
  entete.appendChild(badge);
  div.appendChild(entete);

  const grille = document.createElement('div');
  grille.className = 'he-ligne-grille';

  const poidsRecu = (lig.poids_kg != null && lig.poids_kg !== '')
    ? `${lig.poids_kg} kg`
    : '—';
  const champs = [
    { label: 'Fournisseur', valeur: lig.fournisseur_nom || receptionFournisseurNom || '—' },
    { label: 'N° lot', valeur: lig.numero_lot || '—' },
    { label: 'Origine', valeur: lig.origine || '—' },
    { label: 'Poids reçu', valeur: poidsRecu },
    { label: 'DLC', valeur: formatDateFR(lig.dlc) },
    { label: 'T° réception', valeur: formatTemp(lig.temperature_reception) },
    { label: 'T° à cœur', valeur: formatTemp(lig.temperature_coeur) },
  ];
  if (lig.ph_valeur !== null && lig.ph_valeur !== undefined) {
    champs.push({ label: 'pH', valeur: String(lig.ph_valeur) });
  }

  champs.forEach(({ label, valeur }) => {
    const c = document.createElement('div');
    c.className = 'he-ligne-champ';
    const lbl = document.createElement('span');
    lbl.className = 'he-ligne-champ-label';
    lbl.textContent = label;
    const val = document.createElement('span');
    val.className = 'he-ligne-champ-val';
    val.textContent = valeur;
    c.appendChild(lbl);
    c.appendChild(val);
    grille.appendChild(c);
  });
  div.appendChild(grille);

  if (estNC) {
    const criteres = [];
    if (lig.couleur_conforme === 0) criteres.push(`Couleur : ${lig.couleur_observation || 'NC'}`);
    if (lig.consistance_conforme === 0) criteres.push(`Consistance : ${lig.consistance_observation || 'NC'}`);
    if (lig.exsudat_conforme === 0) criteres.push(`Exsudat : ${lig.exsudat_observation || 'NC'}`);
    if (lig.odeur_conforme === 0) criteres.push(`Odeur : ${lig.odeur_observation || 'NC'}`);
    if (lig.temperature_conforme === 0) criteres.push('Température hors seuil');
    if (criteres.length) {
      const nc = document.createElement('div');
      nc.className = 'he-criteres-nc';
      nc.textContent = criteres.join(' — ');
      div.appendChild(nc);
    }
  }

  return div;
}

// ── Autocomplete réceptions (fournisseurs dérivés des réceptions) ─
// La liste est dérivée des réceptions réelles, pas de la table `fournisseurs`,
// pour couvrir aussi les fournisseurs saisis en texte libre. Le cross-filter par
// produit est appliqué côté serveur via le paramètre q_produit.
let _recFrnFetchSeq = 0;

function _recProduitQ() {
  const elQ = document.getElementById('he-rec-q');
  return elQ ? elQ.value.trim() : '';
}

async function _suggererFournisseurs() {
  const myFetch = ++_recFrnFetchSeq;
  const qFrn = recRefs.input.value.trim().toLowerCase();
  const qProduit = _recProduitQ();
  const url = qProduit
    ? `/api/receptions/fournisseurs-suggestions?q_produit=${encodeURIComponent(qProduit)}`
    : `/api/receptions/fournisseurs-suggestions`;
  let liste;
  try {
    liste = await apiFetch(url);
  } catch (err) {
    console.warn('Impossible de charger les fournisseurs :', err);
    liste = [];
  }
  if (myFetch !== _recFrnFetchSeq) return; // requête obsolète
  if (!Array.isArray(liste)) liste = [];
  // Filtrage local par texte saisi dans le champ fournisseur
  let filtres = qFrn
    ? liste.filter(f => (f.nom || '').toLowerCase().includes(qFrn))
    : [...liste];
  filtres.sort((a, b) => (a.nom || '').localeCompare(b.nom || '', 'fr', { sensitivity: 'base' }));
  recAfficherAuto(filtres, { aProduit: !!qProduit });
}

recRefs.input.addEventListener('input', () => {
  recState.fournisseurId = null;
  recState.fournisseurNom = null;
  clearTimeout(recState.debounce);
  recState.debounce = setTimeout(_suggererFournisseurs, 200);
});

recRefs.input.addEventListener('focus', () => {
  _suggererFournisseurs();
});
recRefs.input.addEventListener('keydown', (e) => {
  if (e.key === 'Escape' || e.key === 'Enter') recRefs.auto.hidden = true;
});

(function bindRecFournChev() {
  const chev = recRefs.input.parentElement?.querySelector('.he-search-chev');
  if (!chev) return;
  chev.addEventListener('click', (e) => {
    e.stopPropagation();
    if (!recRefs.auto.hidden) {
      recRefs.auto.hidden = true;
    } else {
      _suggererFournisseurs();
    }
  });
})();

function recAfficherAuto(liste, { aProduit = false } = {}) {
  recRefs.auto.innerHTML = '';
  if (!liste.length) {
    const msg = aProduit
      ? 'Aucun fournisseur n\'a livré le produit recherché.'
      : 'Aucun fournisseur trouvé.';
    recRefs.auto.innerHTML = `<div class="he-ac-vide">${msg}</div>`;
    recRefs.auto.hidden = false;
    return;
  }
  liste.forEach(f => {
    const item = document.createElement('div');
    item.className = 'he-ac-item';
    item.setAttribute('role', 'option');
    item.textContent = f.nom;
    item.addEventListener('click', () => {
      recState.fournisseurId = (f.id != null) ? f.id : null;
      recState.fournisseurNom = (f.id == null) ? f.nom : null;
      recRefs.input.value = f.nom;
      recRefs.auto.hidden = true;
      recRefs.auto.innerHTML = '';
    });
    recRefs.auto.appendChild(item);
  });
  recRefs.auto.hidden = false;
}

// ── Autocomplete recherche produit (réceptions, server-side) ──
(function bindRecProduitAC() {
  const inQ = document.getElementById('he-rec-q');
  const auto = document.getElementById('he-rec-q-auto');
  if (!inQ || !auto) return;

  let debounce;
  let dernierFetch = 0;

  async function fetchSuggestions(q) {
    const myFetch = ++dernierFetch;
    try {
      const url = q
        ? `/api/receptions/produits-suggestions?q=${encodeURIComponent(q)}`
        : `/api/receptions/produits-suggestions?limit=50`;
      const liste = await apiFetch(url);
      if (myFetch !== dernierFetch) return; // requête obsolète
      _renderHistAC(auto, liste, (nom) => {
        inQ.value = nom;
        auto.hidden = true;
        recCharger();
      });
    } catch (e) {
      // silencieux
    }
  }

  function ouvrir(force = false) {
    const q = inQ.value.trim();
    if (!q && !force) {
      // Premier focus avec champ vide : montrer une page de produits récents
      fetchSuggestions('');
      return;
    }
    fetchSuggestions(q);
  }
  function fermer() { auto.hidden = true; }

  inQ.addEventListener('focus', () => ouvrir());
  inQ.addEventListener('input', () => {
    clearTimeout(debounce);
    debounce = setTimeout(() => ouvrir(), 250);
  });
  inQ.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' || e.key === 'Enter') fermer();
  });
  const chev = inQ.parentElement?.querySelector('.he-search-chev');
  if (chev) chev.addEventListener('click', (e) => {
    e.stopPropagation();
    if (!auto.hidden) fermer();
    else ouvrir(true);
  });
  document.addEventListener('click', (e) => {
    const wrap = inQ.closest('.he-search-wrap');
    if (wrap && !wrap.contains(e.target)) fermer();
  });

})();

document.addEventListener('click', e => {
  // Inclure tout le wrap (input + chevron + auto) pour ne pas fermer
  // le dropdown quand on clique sur le bouton chevron du fournisseur.
  const wrap = recRefs.input.closest('.he-search-wrap');
  if (wrap && wrap.contains(e.target)) return;
  if (recRefs.auto.contains(e.target)) return;
  recRefs.auto.hidden = true;
});

// ── Boutons réceptions ───────────────────────────────────────
recRefs.filtrer.addEventListener('click', recCharger);
recRefs.reset.addEventListener('click', () => {
  recState.fournisseurId = null;
  recState.fournisseurNom = null;
  recRefs.input.value = '';
  recRefs.auto.hidden = true;
  const elQ = document.getElementById('he-rec-q');
  if (elQ) elQ.value = '';
  const elQAuto = document.getElementById('he-rec-q-auto');
  if (elQAuto) elQAuto.hidden = true;
  initDates(recRefs);
  recCharger();
});
recRefs.plus.addEventListener('click', recChargerSuite);

// Recherche produit (déclenche un rechargement serveur, debounce 350ms)
(function bindRecQ() {
  const elQ = document.getElementById('he-rec-q');
  if (!elQ) return;
  let deb;
  elQ.addEventListener('input', () => {
    clearTimeout(deb);
    deb = setTimeout(() => recCharger(), 350);
  });
})();

// ── Modal ────────────────────────────────────────────────────
function ouvrirModal(ouvertureId, nom) {
  blModalPages = [];
  if (elModalNav) elModalNav.hidden = true;
  elModalImg.src = `/api/ouvertures/${ouvertureId}/photo`;
  elModalImg.alt = `Ouverture ${nom}`;
  elModal.hidden = false;
  document.body.style.overflow = 'hidden';
}

// Navigation multi-pages BL (un BL PDF de plusieurs pages = 1 image par page :
// page 0 dans la réception / le BL supplémentaire, les suivantes dans reception_bl_pages)
const elModalNav      = document.getElementById('he-modal-nav');
const elModalNavLabel = document.getElementById('he-modal-nav-label');
const elModalNavPrev  = document.getElementById('he-modal-nav-prev');
const elModalNavNext  = document.getElementById('he-modal-nav-next');
let blModalPages = [];
let blModalIdx   = 0;
let blModalJeton = 0;   // ignore une réponse arrivée après fermeture / autre ouverture

function majModalNav() {
  if (!elModalNav) return;
  if (blModalPages.length <= 1) { elModalNav.hidden = true; return; }
  elModalNav.hidden = false;
  elModalNavLabel.textContent = `${blModalIdx + 1} / ${blModalPages.length}`;
  elModalNavPrev.disabled = blModalIdx === 0;
  elModalNavNext.disabled = blModalIdx === blModalPages.length - 1;
}

function afficherPageBl() {
  elModalImg.src = blModalPages[blModalIdx];
  elModalImg.alt = `Bon de livraison — page ${blModalIdx + 1}`;
  majModalNav();
}

// blSuppId absent → BL principal ; sinon BL supplémentaire (autre fournisseur)
async function ouvrirModalBL(recId, blSuppId = null) {
  const jeton = ++blModalJeton;
  blModalPages = [blSuppId
    ? `/api/receptions/${recId}/bls-supplementaires/${blSuppId}/photo`
    : `/api/receptions/${recId}/photo-bl`];
  blModalIdx = 0;
  elModal.hidden = false;
  document.body.style.overflow = 'hidden';
  afficherPageBl();
  try {
    const qs = blSuppId ? `?bl_supplementaire_id=${blSuppId}` : '';
    const pages = await apiFetch(`/api/receptions/${recId}/bl-pages${qs}`);
    if (jeton !== blModalJeton || elModal.hidden) return;
    if (Array.isArray(pages) && pages.length) {
      for (const p of pages) {
        blModalPages.push(`/api/receptions/${recId}/bl-pages/${p.id}/photo`);
      }
      majModalNav();
    }
  } catch (err) {
    // pas de pages supplémentaires (ou erreur réseau) : on garde la 1re page
  }
}

function pageBlPrecedente() {
  if (blModalIdx > 0) { blModalIdx--; afficherPageBl(); }
}
function pageBlSuivante() {
  if (blModalIdx < blModalPages.length - 1) { blModalIdx++; afficherPageBl(); }
}
if (elModalNavPrev) elModalNavPrev.addEventListener('click', e => { e.stopPropagation(); pageBlPrecedente(); });
if (elModalNavNext) elModalNavNext.addEventListener('click', e => { e.stopPropagation(); pageBlSuivante(); });

function fermerModal() {
  blModalJeton++;
  elModal.hidden = true;
  elModalImg.src = '';
  document.body.style.overflow = '';
  blModalPages = [];
  blModalIdx = 0;
  if (elModalNav) elModalNav.hidden = true;
}

elModal.addEventListener('click', e => {
  // ne pas fermer si on clique sur la barre de navigation
  if (e.target.closest('.he-modal-nav')) return;
  fermerModal();
});
document.addEventListener('keydown', e => {
  if (elModal.hidden) return;
  if (e.key === 'Escape') fermerModal();
  else if (e.key === 'ArrowLeft')  pageBlPrecedente();
  else if (e.key === 'ArrowRight') pageBlSuivante();
});

// ══════════════════════════════════════════════════════════════
// ONGLET FABRICATIONS
// ══════════════════════════════════════════════════════════════

function fabBuildUrl(offset = 0) {
  const p = new URLSearchParams();
  p.set('limit', String(LIMIT));
  p.set('offset', String(offset));
  if (fabRefs.debut.value) p.set('date_debut', fabRefs.debut.value);
  if (fabRefs.fin.value)   p.set('date_fin',   fabRefs.fin.value);
  return `/api/fabrications?${p.toString()}`;
}

async function fabCharger() {
  fabState.offset = 0;
  fabState.totalCharges = 0;
  fabState.charge = true;
  fabState.rows = [];
  fabRefs.liste.innerHTML = '';
  fabRefs.plus.hidden = true;
  fabRefs.compteur.textContent = '';
  fabAfficherMessage('⏳', 'Chargement…');

  try {
    const rows = await apiFetch(fabBuildUrl(0));
    fabMasquerMessage();
    fabAjouterResultats(rows);
  } catch (err) {
    fabAfficherMessage('⚠️', `Erreur : ${err.message}`);
  }
}

async function fabChargerSuite() {
  fabRefs.plus.disabled = true;
  fabRefs.plus.textContent = 'Chargement…';
  try {
    const rows = await apiFetch(fabBuildUrl(fabState.offset));
    fabAjouterResultats(rows);
  } catch (err) {
    fabRefs.plus.disabled = false;
    fabRefs.plus.textContent = 'Voir plus…';
    alert(`Erreur : ${err.message}`);
  }
}

function fabAjouterResultats(rows) {
  if (rows.length === 0 && fabState.totalCharges === 0) {
    fabAfficherMessage('🔍', 'Aucune fabrication trouvée.');
    return;
  }

  // Accumuler dans le cache (pour permettre filtre/tri client)
  fabState.rows.push(...rows);
  fabState.offset       += rows.length;
  fabState.totalCharges += rows.length;

  fabRendre();

  if (rows.length === LIMIT) {
    fabRefs.plus.hidden = false;
    fabRefs.plus.disabled = false;
    fabRefs.plus.textContent = 'Voir plus…';
  } else {
    fabRefs.plus.hidden = true;
  }
}

function fabFiltrerEtTrier(rows) {
  const inQ = document.getElementById('he-fab-q');
  const inTri = document.getElementById('he-fab-tri');
  const q = inQ ? _normaliserHist(inQ.value).trim() : '';
  const tri = inTri ? inTri.value : 'date_desc';

  let liste = rows;
  if (q) {
    liste = liste.filter(f =>
      _normaliserHist(f.recette_nom).includes(q) ||
      _normaliserHist(f.lot_interne).includes(q)
    );
  }
  return _trierLignes(liste, tri, { date: 'date', dlc: 'dlc_finale', nom: 'recette_nom' });
}

function fabRendre() {
  const filtres = fabFiltrerEtTrier(fabState.rows);
  fabRefs.liste.innerHTML = '';

  if (filtres.length === 0) {
    if (fabState.rows.length === 0) {
      fabAfficherMessage('🔍', 'Aucune fabrication trouvée.');
    } else {
      fabAfficherMessage('🔍', 'Aucun résultat pour cette recherche.');
    }
    fabRefs.compteur.textContent = '';
    return;
  }
  fabMasquerMessage();
  filtres.forEach(fab => fabRefs.liste.appendChild(fabCreerCarte(fab)));
  fabMajCompteur(filtres.length);
}

function fabMajCompteur(visible) {
  const total = fabState.totalCharges;
  if (visible != null && visible !== total) {
    fabRefs.compteur.textContent = `${visible} sur ${total} fabrication${total > 1 ? 's' : ''}`;
  } else {
    fabRefs.compteur.textContent = total === 1 ? '1 fabrication' : `${total} fabrications`;
  }
}

function fabAfficherMessage(icone, texte) {
  fabRefs.icone.textContent = icone;
  fabRefs.texte.textContent = texte;
  fabRefs.message.hidden = false;
}
function fabMasquerMessage() { fabRefs.message.hidden = true; }

function fabCreerCarte(fab) {
  const carte = document.createElement('div');
  carte.className = 'he-carte-fab';
  carte.setAttribute('role', 'listitem');

  // ── Résumé (cliquable) ───────────────────────────────────
  const resume = document.createElement('div');
  resume.className = 'he-carte-fab-resume';

  const icone = document.createElement('div');
  icone.className = 'he-fab-icone';
  icone.setAttribute('aria-hidden', 'true');
  icone.textContent = '🏭';
  resume.appendChild(icone);

  const info = document.createElement('div');
  info.className = 'he-carte-fab-info';

  const entete = document.createElement('div');
  entete.className = 'he-fab-entete';

  const nom = document.createElement('div');
  nom.className = 'he-fab-nom';
  nom.textContent = fab.recette_nom || '—';
  entete.appendChild(nom);

  const lot = document.createElement('span');
  lot.className = 'he-fab-lot';
  lot.textContent = fab.lot_interne || '—';
  entete.appendChild(lot);

  if (fab.dlc_finale) {
    const dlcBadge = document.createElement('span');
    dlcBadge.className = 'ml-4 text-xs font-bold text-red-600 bg-red-100 px-2 py-1 rounded';
    dlcBadge.style.cssText = 'display:inline-block;margin-left:1rem;font-size:.7rem;font-weight:700;color:#dc2626;background:#fee2e2;padding:2px 8px;border-radius:4px;';
    dlcBadge.textContent = `DLC: ${formatDateFR(fab.dlc_finale)}`;
    entete.appendChild(dlcBadge);
  }
  info.appendChild(entete);

  const meta = document.createElement('div');
  meta.className = 'he-fab-meta';
  const { unite: uniteMetaBase } = fabExtraireBase(fab.recette_instructions);
  const poidsLabel = (fab.poids_fabrique != null && fab.poids_fabrique > 0)
    ? ` — ⚖️ ${fab.poids_fabrique} ${uniteMetaBase} fabriqués`
    : '';
  meta.textContent = `${formatDateFR(fab.date)} — ${fab.personnel_prenom || '—'}${poidsLabel}`;
  info.appendChild(meta);

  const chips = document.createElement('div');
  chips.className = 'he-fab-chips';

  const nbIng = (fab.ingredients || []).length;
  const cIng = document.createElement('span');
  cIng.className = 'he-fab-chip';
  cIng.textContent = `${nbIng} ingrédient${nbIng > 1 ? 's' : ''}`;
  chips.appendChild(cIng);

  if (fab.info_complementaire) {
    const cInfo = document.createElement('span');
    cInfo.className = 'he-fab-chip';
    cInfo.textContent = fab.info_complementaire;
    chips.appendChild(cInfo);
  }

  const btnPrint = document.createElement('button');
  btnPrint.className = 'he-btn-reimprimer';
  btnPrint.textContent = '🖨 Imprimer';
  btnPrint.addEventListener('click', e => {
    e.stopPropagation();
    fabReimprimer(fab);
  });
  chips.appendChild(btnPrint);

  info.appendChild(chips);
  resume.appendChild(info);

  const chev = document.createElement('span');
  chev.className = 'he-chevron';
  chev.textContent = '▾';
  chev.setAttribute('aria-hidden', 'true');
  resume.appendChild(chev);

  carte.appendChild(resume);

  // ── Détail ingrédients (accordéon) ──────────────────────
  const detail = document.createElement('div');
  detail.className = 'he-fab-detail';
  carte.appendChild(detail);

  resume.addEventListener('click', () => {
    carte.classList.toggle('ouvert');
    if (carte.classList.contains('ouvert') && !detail.dataset.charge) {
      detail.dataset.charge = '1';
      fabRemplirIngredients(detail, fab.ingredients || [], fab);
    }
  });

  return carte;
}

function fabRemplirIngredients(el, ingredients, fab) {
  // ── Calcul du multiplicateur ─────────────────────────────
  const { base: baseKg, unite: uniteBase } = fabExtraireBase(fab ? fab.recette_instructions : null);
  const poids = (fab && fab.poids_fabrique != null && fab.poids_fabrique > 0) ? fab.poids_fabrique : 0;
  const multiplicateur = (baseKg && baseKg > 0 && poids > 0) ? (poids / baseKg) : null;

  // ── Badge poids fabriqué ─────────────────────────────────
  if (poids > 0) {
    const poidsEl = document.createElement('div');
    poidsEl.className = 'he-fab-det-poids';
    poidsEl.textContent = `⚖️ ${poids} ${uniteBase} fabriqués`;
    el.appendChild(poidsEl);
  }

  if (ingredients.length === 0) {
    const vide = document.createElement('div');
    vide.style.cssText = 'padding:10px 14px;color:#888;font-size:15px;';
    vide.textContent = 'Aucun ingrédient enregistré.';
    el.appendChild(vide);
    return;
  }

  const liste = document.createElement('div');
  liste.className = 'he-fab-ing-liste';

  ingredients.forEach(ing => {
    const div = document.createElement('div');
    div.className = 'he-fab-ing';

    // Colonne gauche : nom de l'ingrédient
    const nomEl = document.createElement('div');
    nomEl.className = 'he-fab-ing-nom';
    nomEl.textContent = ing.produit_nom || '—';
    div.appendChild(nomEl);

    // Colonne milieu : quantité proportionnelle calculée
    const qteEl = document.createElement('div');
    qteEl.className = 'he-fab-ing-qte';
    if (ing.quantite_base != null) {
      const qte = multiplicateur !== null ? ing.quantite_base * multiplicateur : ing.quantite_base;
      const qteStr = parseFloat(qte.toFixed(3)).toString();
      qteEl.textContent = `${qteStr} ${ing.unite || 'kg'}`;
    } else {
      qteEl.textContent = '—';
    }
    div.appendChild(qteEl);

    // Colonne droite : lot + DLC + lien traçabilité
    const lotEl = document.createElement('div');
    lotEl.className = 'he-fab-ing-lot';

    const lotTxt = document.createElement('span');
    lotTxt.textContent = ing.numero_lot ? `Lot ${ing.numero_lot}` : '—';
    lotEl.appendChild(lotTxt);

    if (ing.dlc) {
      const dlcTxt = document.createElement('span');
      dlcTxt.className = 'he-fab-ing-dlc';
      dlcTxt.textContent = ` · DLC ${formatDateFR(ing.dlc)}`;
      lotEl.appendChild(dlcTxt);
    }

    if (ing.origine) {
      const origTxt = document.createElement('span');
      origTxt.className = 'he-fab-ing-origine';
      const code = typeof origineCode === 'function' ? origineCode(ing.origine) : ing.origine;
      origTxt.textContent = ` · Origine ${code}`;
      lotEl.appendChild(origTxt);
    }

    if (ing.reception_id) {
      const lien = document.createElement('a');
      lien.href = `/reception-detail.html?id=${ing.reception_id}`;
      lien.textContent = ' 🔗';
      lien.title = 'Voir la réception';
      lien.style.cssText = 'color:var(--accent);text-decoration:none;font-size:14px;';
      lien.addEventListener('click', e => e.stopPropagation());
      lotEl.appendChild(lien);
    }

    div.appendChild(lotEl);
    liste.appendChild(div);
  });

  el.appendChild(liste);
}

// ── Ré-impression d'un ticket depuis l'historique ────────────

/** Extrait "Base pour X kg/pièces" depuis le champ instructions (même logique que etiquettes.js) */
function fabExtraireBase(instructions) {
  if (!instructions) return { base: null, unite: 'kg' };
  const m = String(instructions).match(/base pour (\d+(?:[.,]\d+)?)\s*(kg|g|pièces?|pc|l)?/i);
  if (!m) return { base: null, unite: 'kg' };
  const base = parseFloat(m[1].replace(',', '.'));
  if (isNaN(base) || base <= 0) return { base: null, unite: 'kg' };
  return { base, unite: m[2] || 'kg' };
}

/* ── Étiquette produit transformé (cuisson / refroidissement) ─────────── */

function ajouterBoutonEtiquette(carte, sourceType, sourceId, personnelId) {
  if (!carte || !sourceId) return;
  const btn = document.createElement('button');
  btn.className  = 'he-btn-reimprimer';
  btn.type       = 'button';
  btn.textContent = '🖨 Étiquette';
  btn.style.marginTop = '8px';
  btn.addEventListener('click', e => {
    e.stopPropagation();
    transformeReimprimer(sourceType, sourceId, personnelId, btn);
  });
  carte.appendChild(btn);
}

function remplirGabaritEtiquetteTransforme(data) {
  const fmtDate = iso => {
    if (!iso) return '--/--/--';
    const [y, m, d] = iso.split('-');
    return `${d}/${m}/${(y || '').slice(-2)}`;
  };
  const dlcFmt   = fmtDate(data.dlc);
  const dateFmt  = fmtDate(data.date_action);
  const heureFmt = (data.heure_action || '').replace(':', 'h');
  const ligneAction = heureFmt
    ? `${data.action_verbe} le ${dateFmt} à ${heureFmt}`
    : `${data.action_verbe} le ${dateFmt}`;

  const quantiteTxt = (data.quantite != null && data.quantite !== '')
    ? `Quantité : ${data.quantite} ${data.unite || 'kg'}`
    : 'Quantité : —';
  const tempTxt = (data.temperature != null && data.temperature !== '')
    ? `${data.temp_label || 'T°'} : ${parseFloat(data.temperature).toFixed(1)} °C`
    : `${data.temp_label || 'T°'} : —`;

  document.getElementById('pt-tag').textContent         = `[${data.tag}]`;
  document.getElementById('pt-nom').textContent         = data.produit_nom || '—';
  document.getElementById('pt-quantite').textContent    = quantiteTxt;
  document.getElementById('pt-dlc').textContent         = dlcFmt;
  document.getElementById('pt-lot').textContent         = `Lot : ${data.numero_lot || '—'}`;
  document.getElementById('pt-temperature').textContent = tempTxt;
  document.getElementById('pt-action').textContent      = ligneAction;
  document.getElementById('pt-meta').textContent        = `Par : ${data.operateur || '—'}`;
}

async function transformeReimprimer(sourceType, sourceId, personnelId, btn) {
  if (!personnelId) {
    alert("Impossible d'imprimer : opérateur d'origine manquant pour cet enregistrement.");
    return;
  }
  if (btn) {
    btn.disabled    = true;
    btn.dataset.lbl = btn.textContent;
    btn.textContent = '⏳ Impression…';
  }
  try {
    const res = await apiFetch('/api/etiquettes/transformes', {
      method:  'POST',
      headers: { 'Content-Type': 'application/json' },
      body:    JSON.stringify({
        source_type:  sourceType,
        source_id:    sourceId,
        personnel_id: Number(personnelId),
      }),
    });
    remplirGabaritEtiquetteTransforme(res);
    // Cette page porte les deux gabarits (fabrication + transformé) : la classe
    // bascule le CSS d'impression de l'un à l'autre et doit rester posée
    // jusqu'à la fin du print.
    document.body.classList.add('printing-transforme');
    const cleanup = () => {
      document.body.classList.remove('printing-transforme');
      window.removeEventListener('afterprint', cleanup);
    };
    window.addEventListener('afterprint', cleanup);
    // La longueur de page n'a plus à être figée par mode : `imprimerEtiquette`
    // mesure le gabarit rempli et cale le papier dessus.
    imprimerEtiquette(document.getElementById('print-label-transforme'));
    // Filet de sécurité si afterprint ne se déclenche pas (vieux navigateurs)
    setTimeout(cleanup, 5000);
  } catch (err) {
    alert(`Erreur impression : ${err.message}`);
  } finally {
    if (btn) {
      btn.disabled    = false;
      btn.textContent = btn.dataset.lbl || '🖨 Étiquette';
    }
  }
}

function fabReimprimer(fab) {
  const dlcFormatee = fab.dlc_finale
    ? fab.dlc_finale.split('-').reverse().join('/')
    : '--/--/----';

  document.getElementById('print-nom').textContent = fab.recette_nom || '—';

  // Afficher le poids réellement fabriqué (stocké en BDD)
  const elPoids = document.getElementById('print-poids');
  if (fab.poids_fabrique != null && fab.poids_fabrique > 0) {
    const { unite } = fabExtraireBase(fab.recette_instructions);
    elPoids.textContent = `${fab.poids_fabrique} ${unite} fabriqués`;
    elPoids.hidden = false;
  } else if (fab.info_complementaire) {
    elPoids.textContent = fab.info_complementaire;
    elPoids.hidden = false;
  } else {
    elPoids.textContent = '';
    elPoids.hidden = true;
  }

  document.getElementById('print-dlc').textContent = dlcFormatee;
  document.getElementById('print-lot').textContent = `Lot : ${fab.lot_interne || '—'}`;
  document.getElementById('print-meta').textContent =
    `Fabriqué le ${formatDateFR(fab.date)} par ${fab.personnel_prenom || '—'}`;

  // Calcul du multiplicateur pour remettre à l'échelle les quantités d'ingrédients
  const { base: baseKg } = fabExtraireBase(fab.recette_instructions);
  const poids = fab.poids_fabrique ?? 0;
  const multiplicateur = (baseKg && baseKg > 0 && poids > 0) ? (poids / baseKg) : 1;

  const ul = document.getElementById('print-ingredients');
  ul.innerHTML = '';
  (fab.ingredients || []).forEach(ing => {
    const li     = document.createElement('li');
    const nom    = ing.produit_nom || '?';
    const lot    = ing.numero_lot || 'N/A';
    const dlcIng = ing.dlc
      ? new Date(ing.dlc).toLocaleDateString('fr-FR', { day: '2-digit', month: '2-digit', year: '2-digit' })
      : 'N/A';
    let qteTexte = '';
    if (ing.quantite_base != null) {
      const qteScalee = multiplicateur !== 1
        ? Math.round(ing.quantite_base * multiplicateur * 100) / 100
        : ing.quantite_base;
      qteTexte = `${qteScalee}${ing.unite || ''} `;
    }
    const origStr = (typeof origineCode === 'function' && ing.origine)
      ? ` | Orig:${origineCode(ing.origine)}` : '';
    li.textContent = `${qteTexte}${nom} (L:${lot} | DLC:${dlcIng}${origStr})`;
    ul.appendChild(li);
  });

  // Longueur de papier calée sur la liste d'ingrédients qu'on vient de bâtir.
  imprimerEtiquette(document.getElementById('print-label'));
}

// ── Boutons fabrications ─────────────────────────────────────
fabRefs.filtrer.addEventListener('click', fabCharger);
fabRefs.reset.addEventListener('click', () => {
  initDates(fabRefs);
  const fq = document.getElementById('he-fab-q');
  const ft = document.getElementById('he-fab-tri');
  if (fq) fq.value = '';
  if (ft) ft.value = 'date_desc';
  fabCharger();
});
fabRefs.plus.addEventListener('click', fabChargerSuite);

// Filtre/tri client (instantané, sans rechargement)
(function bindFabClientFiltres() {
  const fq = document.getElementById('he-fab-q');
  const ft = document.getElementById('he-fab-tri');
  if (fq) {
    let deb;
    fq.addEventListener('input', () => {
      clearTimeout(deb);
      deb = setTimeout(() => { if (fabState.rows.length) fabRendre(); }, 150);
    });
  }
  if (ft) ft.addEventListener('change', () => { if (fabState.rows.length) fabRendre(); });

  // ── Autocomplete fabrication (recette_nom / lot_interne) ──
  const auto = document.getElementById('he-fab-q-auto');
  if (!fq || !auto) return;

  function suggestionsFab(qNorm) {
    const map = new Map();
    for (const f of fabState.rows) {
      const nom = (f.recette_nom || '').trim();
      if (!nom) continue;
      const lot = f.lot_interne || '';
      const matchN = !qNorm || _normaliserHist(nom).includes(qNorm);
      const matchL = !qNorm || _normaliserHist(lot).includes(qNorm);
      if (!matchN && !matchL) continue;
      const cur = map.get(nom);
      if (cur) cur.count += 1;
      else map.set(nom, { nom, count: 1 });
    }
    return [...map.values()].sort((a, b) =>
      a.nom.localeCompare(b.nom, 'fr', { sensitivity: 'base' })
    );
  }

  const ouvrir = () => {
    const q = _normaliserHist(fq.value).trim();
    _renderHistAC(auto, suggestionsFab(q), (nom) => {
      fq.value = nom;
      auto.hidden = true;
      if (fabState.rows.length) fabRendre();
    });
  };
  fq.addEventListener('focus', () => { if (fabState.rows.length) ouvrir(); });
  fq.addEventListener('input', ouvrir);
  fq.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' || e.key === 'Enter') auto.hidden = true;
  });
  const chev = fq.parentElement?.querySelector('.he-search-chev');
  if (chev) chev.addEventListener('click', (e) => {
    e.stopPropagation();
    if (!auto.hidden) auto.hidden = true; else ouvrir();
  });
  document.addEventListener('click', (e) => {
    const wrap = fq.closest('.he-search-wrap');
    if (wrap && !wrap.contains(e.target)) auto.hidden = true;
  });
})();

// ── Bouton retour ────────────────────────────────────────────
elBtnRetour.addEventListener('click', () => { window.location.href = '/hub.html'; });

// ══════════════════════════════════════════════════════════════
// ONGLET NETTOYAGE
// ══════════════════════════════════════════════════════════════

const nettState = { charge: false };
const elHnMessage = document.getElementById('hn-message');
const elHnMessageTexte = document.getElementById('hn-message-texte');
const elHnArbre = document.getElementById('hn-arbre');

async function nettCharger() {
  nettState.charge = true;
  elHnMessage.hidden = false;
  elHnArbre.hidden = true;
  elHnArbre.innerHTML = '';
  elHnMessageTexte.textContent = 'Chargement…';

  try {
    const data = await apiFetch('/api/nettoyage/historique');
    if (!data.length) {
      elHnMessageTexte.textContent = 'Aucune validation enregistrée pour l\'instant.';
      return;
    }
    elHnMessage.hidden = true;
    elHnArbre.hidden = false;
    nettRendreArbre(data);
  } catch (err) {
    elHnMessageTexte.textContent = `Erreur : ${err.message}`;
  }
}

function nettRendreArbre(data) {
  const anneeActuelle = new Date().getFullYear();
  const moisActuel    = new Date().getMonth() + 1;

  data.forEach(blocAnnee => {
    const divAnnee = document.createElement('div');
    divAnnee.className = 'hn-annee';
    const ouvertAnnee = blocAnnee.annee === anneeActuelle;
    if (ouvertAnnee) divAnnee.classList.add('ouvert');

    const nbJours = blocAnnee.mois.reduce(
      (s, m) => s + m.semaines.reduce((ss, sem) => ss + sem.jours.length, 0), 0
    );

    const btnAnnee = document.createElement('button');
    btnAnnee.className = 'hn-annee-btn';
    btnAnnee.innerHTML = `
      📅 ${blocAnnee.annee}
      <span style="font-size:13px;font-weight:400;opacity:.75;">${nbJours} jour(s)</span>
      <span class="hn-annee-chev">▼</span>`;
    btnAnnee.addEventListener('click', () => divAnnee.classList.toggle('ouvert'));

    const corpsAnnee = document.createElement('div');
    corpsAnnee.className = 'hn-annee-corps';

    // ── Mois ────────────────────────────────────────────────
    blocAnnee.mois.forEach(blocMois => {
      const divMois = document.createElement('div');
      divMois.className = 'hn-mois';
      const ouvertMois = ouvertAnnee && blocMois.numero === moisActuel;
      if (ouvertMois) divMois.classList.add('ouvert');

      const nbJoursMois = blocMois.semaines.reduce((s, sem) => s + sem.jours.length, 0);

      const btnMois = document.createElement('button');
      btnMois.className = 'hn-mois-btn';
      btnMois.innerHTML = `
        🗓️ ${blocMois.nom}
        <span class="hn-mois-badge">${nbJoursMois} jour(s)</span>
        <span class="hn-mois-chev">▼</span>`;
      btnMois.addEventListener('click', () => divMois.classList.toggle('ouvert'));

      const corpsMois = document.createElement('div');
      corpsMois.className = 'hn-mois-corps';

      // ── Semaines ──────────────────────────────────────────
      blocMois.semaines.forEach((blocSem, idx) => {
        const divSem = document.createElement('div');
        divSem.className = 'hn-sem';
        const ouvertSem = ouvertMois && idx === 0;
        if (ouvertSem) divSem.classList.add('ouvert');

        const btnSem = document.createElement('button');
        btnSem.className = 'hn-sem-btn';
        btnSem.innerHTML = `
          <span class="hn-sem-label">Semaine ${blocSem.numero}</span>
          <span class="hn-sem-nb">${blocSem.jours.length} jour(s) validé(s)</span>
          <span class="hn-sem-chev">▼</span>`;

        const corpsSem = document.createElement('div');
        corpsSem.className = 'hn-sem-corps';

        let planningCharge = false;

        btnSem.addEventListener('click', async () => {
          const estOuvert = divSem.classList.toggle('ouvert');
          if (estOuvert && !planningCharge) {
            planningCharge = true;
            corpsSem.innerHTML = '<div class="hn-sem-loading">⏳ Chargement du planning…</div>';
            try {
              const semData = await apiFetch(
                `/api/nettoyage/historique/semaine?annee_iso=${blocSem.annee_iso}&semaine=${blocSem.numero}`
              );
              corpsSem.innerHTML = '';
              corpsSem.appendChild(nettRendrePlanning(semData));
            } catch (err) {
              corpsSem.innerHTML = `<div class="hn-sem-loading" style="color:#C93030;">Erreur : ${err.message}</div>`;
            }
          }
        });

        // Si la semaine est déjà ouverte au rendu, charger le planning immédiatement
        if (ouvertSem) {
          planningCharge = true;
          corpsSem.innerHTML = '<div class="hn-sem-loading">⏳ Chargement…</div>';
          apiFetch(`/api/nettoyage/historique/semaine?annee_iso=${blocSem.annee_iso}&semaine=${blocSem.numero}`)
            .then(semData => {
              corpsSem.innerHTML = '';
              corpsSem.appendChild(nettRendrePlanning(semData));
            })
            .catch(err => {
              corpsSem.innerHTML = `<div class="hn-sem-loading" style="color:#C93030;">Erreur : ${err.message}</div>`;
            });
        }

        divSem.appendChild(btnSem);
        divSem.appendChild(corpsSem);
        corpsMois.appendChild(divSem);
      });

      divMois.appendChild(btnMois);
      divMois.appendChild(corpsMois);
      corpsAnnee.appendChild(divMois);
    });

    divAnnee.appendChild(btnAnnee);
    divAnnee.appendChild(corpsAnnee);
    elHnArbre.appendChild(divAnnee);
  });
}

function nettRendrePlanning(semData) {
  const wrap = document.createElement('div');
  wrap.className = 'hn-planning-wrap';

  const table = document.createElement('table');
  table.className = 'hn-planning-table';

  // ── En-tête ───────────────────────────────────────────────
  const thead = document.createElement('thead');
  const trHead = document.createElement('tr');

  [
    { txt: 'Secteur',  cls: 'hn-th-zone' },
    { txt: 'Tâche',    cls: 'hn-th-tache' },
    { txt: 'Fréq.',    cls: 'hn-th-freq' },
    { txt: 'Produit',  cls: 'hn-th-prod' },
  ].forEach(({ txt, cls }) => {
    const th = document.createElement('th');
    th.className = cls;
    th.textContent = txt;
    trHead.appendChild(th);
  });

  semData.jours_noms.forEach((nom, i) => {
    const date = semData.dates[i];
    // Vérifier si au moins une tâche a été validée ce jour
    const jouValide = semData.zones.some(z =>
      z.taches.some(t => t.validations[date])
    );
    const th = document.createElement('th');
    th.className = 'hn-th-day' + (jouValide ? ' hn-th-day--valide' : '');
    th.textContent = nom;
    trHead.appendChild(th);
  });

  thead.appendChild(trHead);
  table.appendChild(thead);

  // ── Corps ─────────────────────────────────────────────────
  const tbody = document.createElement('tbody');

  semData.zones.forEach(zone => {
    zone.taches.forEach((tache, taskIdx) => {
      const tr = document.createElement('tr');

      // Cellule secteur (fusionnée)
      if (taskIdx === 0) {
        const tdZone = document.createElement('td');
        tdZone.className = 'hn-td-zone';
        tdZone.rowSpan = zone.taches.length;
        tdZone.textContent = zone.zone;
        tr.appendChild(tdZone);
      }

      const tdNom = document.createElement('td');
      tdNom.className = 'hn-td-tache';
      tdNom.title = tache.nom_tache;
      tdNom.textContent = tache.nom_tache;
      tr.appendChild(tdNom);

      const tdFreq = document.createElement('td');
      tdFreq.className = 'hn-td-freq';
      tdFreq.textContent = tache.frequence;
      tr.appendChild(tdFreq);

      const tdProd = document.createElement('td');
      tdProd.className = 'hn-td-prod';
      tdProd.title = tache.methode_produit;
      tdProd.textContent = tache.methode_produit;
      tr.appendChild(tdProd);

      // Colonnes jours
      semData.dates.forEach(date => {
        const initial = tache.validations[date];
        const td = document.createElement('td');
        td.className = 'hn-td-day' + (initial ? ' hn-td-day--ok' : ' hn-td-day--vide');
        if (initial) {
          td.innerHTML = `✅<span class="hn-td-initial">${initial}</span>`;
        } else {
          // Afficher — seulement si la fréquence rend la tâche applicable ce jour
          td.textContent = '·';
        }
        tr.appendChild(td);
      });

      tbody.appendChild(tr);
    });
  });

  table.appendChild(tbody);
  wrap.appendChild(table);
  return wrap;
}

/* ══════════════════════════════════════════════════════════════
   HELPERS GÉNÉRIQUES pour les 11 onglets simples
   ══════════════════════════════════════════════════════════════ */

function $(id) { return document.getElementById(id); }

// Le script est chargé en fin de <body>, le DOM est déjà parsé → exécution immédiate
function _onReady(fn) {
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', fn);
  else fn();
}

function afficherMessage(key, icone, texte) {
  const elMsg = $(`he-${key}-message`);
  const elIc  = $(`he-${key}-icone`);
  const elTxt = $(`he-${key}-texte`);
  if (!elMsg) return;
  if (elIc)  elIc.textContent  = icone;
  if (elTxt) elTxt.textContent = texte;
  elMsg.hidden = false;
}
function masquerMessage(key) {
  const el = $(`he-${key}-message`);
  if (el) el.hidden = true;
}
function majCompteur(key, n, singulier, pluriel) {
  const el = $(`he-${key}-compteur`);
  if (!el) return;
  el.textContent = n === 0 ? '' : (n === 1 ? `1 ${singulier}` : `${n} ${pluriel}`);
}

function creerCarteSimple({ titre, sousTitre, meta, chips, badge, variant }) {
  const d = document.createElement('div');
  d.className = 'he-carte-simple' + (variant ? ` he-carte-simple--${variant}` : '');
  d.setAttribute('role', 'listitem');

  const entete = document.createElement('div');
  entete.className = 'he-carte-simple-entete';
  const t = document.createElement('div');
  t.className = 'he-carte-simple-titre';
  t.textContent = titre || '—';
  entete.appendChild(t);
  if (badge) {
    const b = document.createElement('span');
    b.className = `he-badge he-badge--${badge.variant || 'ok'}`;
    b.textContent = badge.text;
    entete.appendChild(b);
  }
  d.appendChild(entete);

  if (sousTitre) {
    const s = document.createElement('div');
    s.className = 'he-carte-simple-sous';
    s.textContent = sousTitre;
    d.appendChild(s);
  }
  if (meta) {
    const m = document.createElement('div');
    m.className = 'he-carte-simple-meta';
    m.textContent = meta;
    d.appendChild(m);
  }
  if (chips && chips.length) {
    const c = document.createElement('div');
    c.className = 'he-carte-simple-chips';
    chips.forEach(txt => {
      const chip = document.createElement('span');
      chip.className = 'he-carte-simple-chip';
      chip.textContent = txt;
      c.appendChild(chip);
    });
    d.appendChild(c);
  }
  return d;
}

/* ── Carte accordéon avec traçabilité (cuissons / refroidissements) ── */
function creerCarteTraca({ icone, titre, lot, origine, dlc, meta, chips, variant, etiquette, remplirDetail }) {
  const carte = document.createElement('div');
  carte.className = 'he-carte-fab' + (variant ? ` he-carte-fab--${variant}` : '');
  carte.setAttribute('role', 'listitem');

  const resume = document.createElement('div');
  resume.className = 'he-carte-fab-resume';

  const iconeEl = document.createElement('div');
  iconeEl.className = 'he-fab-icone';
  iconeEl.setAttribute('aria-hidden', 'true');
  iconeEl.textContent = icone || '📋';
  resume.appendChild(iconeEl);

  const info = document.createElement('div');
  info.className = 'he-carte-fab-info';

  const entete = document.createElement('div');
  entete.className = 'he-fab-entete';
  const nom = document.createElement('div');
  nom.className = 'he-fab-nom';
  nom.textContent = titre || '—';
  entete.appendChild(nom);
  if (lot) {
    const lotEl = document.createElement('span');
    lotEl.className = 'he-fab-lot';
    lotEl.textContent = `Lot ${lot}`;
    entete.appendChild(lotEl);
  }
  if (origine && typeof origineCode === 'function') {
    const code = origineCode(origine);
    if (code) {
      const oriEl = document.createElement('span');
      oriEl.className = 'he-fab-origine';
      oriEl.style.cssText = 'display:inline-block;margin-left:.5rem;font-size:.7rem;font-weight:700;color:#2D7D46;background:#dcfce7;padding:2px 8px;border-radius:4px;flex-shrink:0;';
      oriEl.textContent = `Origine : ${code}`;
      entete.appendChild(oriEl);
    }
  }
  if (dlc) {
    const dlcBadge = document.createElement('span');
    dlcBadge.style.cssText = 'display:inline-block;margin-left:.5rem;font-size:.7rem;font-weight:700;color:#dc2626;background:#fee2e2;padding:2px 8px;border-radius:4px;flex-shrink:0;';
    dlcBadge.textContent = `DLC: ${formatDateFR(dlc)}`;
    entete.appendChild(dlcBadge);
  }
  info.appendChild(entete);

  if (meta) {
    const metaEl = document.createElement('div');
    metaEl.className = 'he-fab-meta';
    metaEl.textContent = meta;
    info.appendChild(metaEl);
  }

  const chipsEl = document.createElement('div');
  chipsEl.className = 'he-fab-chips';
  (chips || []).forEach(txt => {
    const chip = document.createElement('span');
    chip.className = 'he-fab-chip';
    chip.textContent = txt;
    chipsEl.appendChild(chip);
  });
  if (etiquette) {
    const btn = document.createElement('button');
    btn.className = 'he-btn-reimprimer';
    btn.type = 'button';
    btn.textContent = '🖨 Étiquette';
    btn.addEventListener('click', e => {
      e.stopPropagation();
      transformeReimprimer(etiquette.type, etiquette.id, etiquette.personnelId, btn);
    });
    chipsEl.appendChild(btn);
  }
  info.appendChild(chipsEl);

  resume.appendChild(info);

  const chev = document.createElement('span');
  chev.className = 'he-chevron';
  chev.textContent = '▾';
  chev.setAttribute('aria-hidden', 'true');
  resume.appendChild(chev);

  carte.appendChild(resume);

  const detail = document.createElement('div');
  detail.className = 'he-fab-detail';
  carte.appendChild(detail);

  resume.addEventListener('click', () => {
    carte.classList.toggle('ouvert');
    if (carte.classList.contains('ouvert') && !detail.dataset.charge) {
      detail.dataset.charge = '1';
      remplirDetail && remplirDetail(detail);
    }
  });

  return carte;
}

function _tracaLienReception(reception_id) {
  const lien = document.createElement('a');
  lien.href = `/reception-detail.html?id=${reception_id}`;
  lien.textContent = '🔗 Voir la réception d\'origine';
  lien.className = 'he-traca-lien';
  lien.title = 'Voir la fiche de réception';
  lien.addEventListener('click', e => e.stopPropagation());
  return lien;
}

function _tracaInfo(texte) {
  const p = document.createElement('div');
  p.className = 'he-traca-info';
  p.textContent = texte;
  return p;
}

/* ══════════════════════════════════════════════════════════════
   FILTRE/TRI CLIENT — applicable à toute liste cachée
   ══════════════════════════════════════════════════════════════ */

function _normaliserHist(s) {
  return String(s ?? '')
    .toLowerCase()
    .normalize('NFD').replace(/[̀-ͯ]/g, '');
}

// Cache des lignes par onglet : permet ré-application instantanée du filtre/tri
const histCache = {};

function _trierLignes(rows, tri, fields) {
  const dateF = fields?.date || 'date';
  const dlcF  = fields?.dlc  || 'dlc';
  const nomF  = fields?.nom  || 'produit_nom';
  const arr = [...rows];
  switch (tri) {
    case 'date_asc':
      arr.sort((a, b) => String(a[dateF] || '').localeCompare(String(b[dateF] || '')));
      break;
    case 'dlc_asc':
      arr.sort((a, b) => {
        const da = a[dlcF] || '', db = b[dlcF] || '';
        if (!da && !db) return 0;
        if (!da) return 1;
        if (!db) return -1;
        return da.localeCompare(db);
      });
      break;
    case 'dlc_desc':
      arr.sort((a, b) => {
        const da = a[dlcF] || '', db = b[dlcF] || '';
        if (!da && !db) return 0;
        if (!da) return 1;
        if (!db) return -1;
        return db.localeCompare(da);
      });
      break;
    case 'nom_asc':
      arr.sort((a, b) => String(a[nomF] || '').localeCompare(String(b[nomF] || ''), 'fr', { sensitivity: 'base' }));
      break;
    case 'nom_desc':
      arr.sort((a, b) => String(b[nomF] || '').localeCompare(String(a[nomF] || ''), 'fr', { sensitivity: 'base' }));
      break;
    case 'date_desc':
    default:
      arr.sort((a, b) => String(b[dateF] || '').localeCompare(String(a[dateF] || '')));
      break;
  }
  return arr;
}

function _majSelectEspeceHist(key, rows) {
  const sel = $(`he-${key}-espece`);
  if (!sel) return;
  const especes = [...new Set(
    rows.map(r => (r.espece || '').trim()).filter(Boolean)
  )].sort((a, b) => a.localeCompare(b, 'fr', { sensitivity: 'base' }));
  const courant = sel.value;
  sel.innerHTML = '<option value="">Toutes</option>' +
    especes.map(e => `<option value="${e.replace(/"/g, '&quot;')}">${e}</option>`).join('');
  if (especes.includes(courant)) sel.value = courant;
}

function _appliquerFiltresHist(key) {
  const c = histCache[key];
  if (!c) return;
  const liste = $(`he-${key}-liste`);
  if (!liste) return;

  const inQ = $(`he-${key}-q`);
  const inTri = $(`he-${key}-tri`);
  const inEsp = $(`he-${key}-espece`);
  const q = inQ ? _normaliserHist(inQ.value).trim() : '';
  const tri = inTri ? inTri.value : 'date_desc';
  const esp = inEsp ? inEsp.value : '';

  let rows = c.rows;
  if (q && c.searchFields?.length) {
    rows = rows.filter(r => c.searchFields.some(f => _normaliserHist(r[f]).includes(q)));
  }
  if (esp) {
    rows = rows.filter(r => (r.espece || '') === esp);
  }
  rows = _trierLignes(rows, tri, c.triFields);

  liste.innerHTML = '';
  if (!rows.length) {
    const msg = (c.rows.length === 0)
      ? `Aucun ${c.singulier} trouvé.`
      : 'Aucun résultat pour cette recherche.';
    afficherMessage(key, '🔍', msg);
    majCompteur(key, 0, c.singulier, c.pluriel);
    return;
  }
  masquerMessage(key);
  rows.forEach(r => {
    const carte = c.render(r);
    if (carte) liste.appendChild(carte);
  });
  majCompteur(key, rows.length, c.singulier, c.pluriel);
}

// ── Autocomplete générique sur cache local (cuis/refr/dlcdev) ────
function _produitsFromCache(key, qNorm) {
  const c = histCache[key];
  if (!c) return [];
  const map = new Map();
  const fNom = c.triFields?.nom || 'produit_nom';
  const fLots = c.searchFields || [];
  for (const r of c.rows) {
    const nom = (r[fNom] || '').trim();
    if (!nom) continue;
    const lots = fLots.map(f => r[f]).filter(v => v && v !== nom);
    const matchN = !qNorm || _normaliserHist(nom).includes(qNorm);
    const matchL = !qNorm || lots.some(l => _normaliserHist(l).includes(qNorm));
    if (!matchN && !matchL) continue;
    const cur = map.get(nom);
    if (cur) {
      cur.count += 1;
      if (r.espece && !cur.especes.includes(r.espece)) cur.especes.push(r.espece);
    } else {
      map.set(nom, { nom, count: 1, especes: r.espece ? [r.espece] : [] });
    }
  }
  return [...map.values()].sort((a, b) =>
    a.nom.localeCompare(b.nom, 'fr', { sensitivity: 'base' })
  );
}

function _renderHistAC(autoEl, items, onPick) {
  if (!autoEl) return;
  if (!items.length) {
    autoEl.innerHTML = '<div class="he-ac-vide">Aucun produit correspondant.</div>';
    autoEl.hidden = false;
    return;
  }
  autoEl.innerHTML = items.map(p => {
    const meta = [];
    if (p.count != null) meta.push(`${p.count} entrée${p.count > 1 ? 's' : ''}`);
    if (p.especes?.length) meta.push(p.especes.join(', '));
    if (p.fournisseurs?.length) meta.push('Frn : ' + p.fournisseurs.slice(0, 3).join(', '));
    return `
      <div class="he-ac-item" role="option" data-nom="${p.nom.replace(/"/g, '&quot;')}">
        <div style="font-weight:600;">${p.nom}</div>
        ${meta.length ? `<span class="he-ac-item-meta">${meta.join(' · ')}</span>` : ''}
      </div>
    `;
  }).join('');
  autoEl.hidden = false;
  autoEl.querySelectorAll('.he-ac-item').forEach(el => {
    el.addEventListener('click', () => {
      onPick(el.dataset.nom);
    });
  });
}

function _bindAutocompleteCache(key) {
  const inQ = $(`he-${key}-q`);
  const auto = $(`he-${key}-q-auto`);
  if (!inQ || !auto) return;
  if (histCache[`__ac_${key}`]) return;
  histCache[`__ac_${key}`] = true;

  const ouvrir = () => {
    const q = _normaliserHist(inQ.value).trim();
    _renderHistAC(auto, _produitsFromCache(key, q), (nom) => {
      inQ.value = nom;
      auto.hidden = true;
      _appliquerFiltresHist(key);
    });
  };
  const fermer = () => { auto.hidden = true; };

  inQ.addEventListener('focus', () => { if (histCache[key]?.rows.length) ouvrir(); });
  inQ.addEventListener('input', ouvrir);
  inQ.addEventListener('keydown', (e) => { if (e.key === 'Escape' || e.key === 'Enter') fermer(); });

  // Bouton chevron
  const chev = inQ.parentElement?.querySelector('.he-search-chev');
  if (chev) {
    chev.addEventListener('click', (e) => {
      e.stopPropagation();
      if (!auto.hidden) fermer();
      else ouvrir();
    });
  }
  // Fermer si clic ailleurs
  document.addEventListener('click', (e) => {
    const wrap = inQ.closest('.he-search-wrap');
    if (wrap && !wrap.contains(e.target)) fermer();
  });
}

function _bindFiltresHist(key) {
  if (histCache[`__bound_${key}`]) return;
  histCache[`__bound_${key}`] = true;
  const inQ = $(`he-${key}-q`);
  const inTri = $(`he-${key}-tri`);
  const inEsp = $(`he-${key}-espece`);
  if (inQ) {
    let deb;
    inQ.addEventListener('input', () => {
      clearTimeout(deb);
      deb = setTimeout(() => _appliquerFiltresHist(key), 150);
    });
  }
  if (inTri) inTri.addEventListener('change', () => _appliquerFiltresHist(key));
  if (inEsp) inEsp.addEventListener('change', () => _appliquerFiltresHist(key));
  // Autocomplete depuis le cache (uniquement si la combinaison input + dropdown existe)
  if (inQ && $(`he-${key}-q-auto`)) _bindAutocompleteCache(key);
}

/* ── Helper de chargement générique (liste simple) ─────────────── */
async function chargerListe(key, url, render, {
  singulier = 'élément',
  pluriel = 'éléments',
  searchFields = null,        // ex: ['produit_nom', 'numero_lot']
  triFields = null,           // ex: { date: 'date_cuisson', dlc: 'dlc_finale', nom: 'produit_nom' }
} = {}) {
  const liste = $(`he-${key}-liste`);
  if (!liste) return;
  liste.innerHTML = '';
  afficherMessage(key, '⏳', 'Chargement…');
  try {
    const rows = await apiFetch(url);
    masquerMessage(key);
    histCache[key] = {
      rows: rows || [],
      render,
      singulier,
      pluriel,
      searchFields,
      triFields,
    };
    _majSelectEspeceHist(key, histCache[key].rows);
    _bindFiltresHist(key);
    _appliquerFiltresHist(key);
  } catch (err) {
    afficherMessage(key, '⚠️', `Erreur : ${err.message}`);
  }
}

function dateDefaut30j(refDebut, refFin) {
  const auj = new Date();
  const j30 = new Date(); j30.setDate(j30.getDate() - 30);
  if (refDebut && !refDebut.value) refDebut.value = j30.toISOString().slice(0, 10);
  if (refFin   && !refFin.value)   refFin.value   = auj.toISOString().slice(0, 10);
}

/* ══════════════════════════════════════════════════════════════
   🔥 CUISSONS
   ══════════════════════════════════════════════════════════════ */
async function cuisCharger() {
  dateDefaut30j($('he-cuis-debut'), $('he-cuis-fin'));
  cuisLister();
}
async function cuisLister() {
  const type  = $('he-cuis-type').value;
  const debut = $('he-cuis-debut').value;
  const fin   = $('he-cuis-fin').value;
  const p = new URLSearchParams({ type, limit: '100' });
  if (debut) p.set('date_debut', debut);
  if (fin)   p.set('date_fin',   fin);
  await chargerListe('cuis',
    `/api/cuisson/enregistrements?${p.toString()}`,
    c => creerCarteTraca({
      icone: '🔥',
      titre: c.produit_nom || '—',
      lot:   c.numero_lot || null,
      origine: c.origine || null,
      dlc:   c.dlc_finale || null,
      meta:  `${formatDateFR(c.date_cuisson)} — ${c.personnel_prenom || '—'} — T° à cœur ${formatTemp(c.temperature_sortie)}`,
      chips: [
        c.duree_minutes ? `${c.duree_minutes} min` : null,
        c.type_cuisson  ? `Cuisson ${c.type_cuisson}` : null,
      ].filter(Boolean),
      variant:   (c.temperature_sortie >= 75) ? null : 'warn',
      etiquette: { type: 'cuisson', id: c.id, personnelId: c.personnel_id },
      remplirDetail: el => {
        const wrap = document.createElement('div');
        wrap.className = 'he-traca-det';
        if (c.temperature_sortie != null) {
          const ok = c.temperature_sortie >= 75;
          wrap.appendChild(_tracaInfo(`T° à cœur : ${formatTemp(c.temperature_sortie)} ${ok ? '✓ conforme' : '⚠ < 75 °C'}`));
        }
        if (c.duree_minutes) wrap.appendChild(_tracaInfo(`Durée : ${c.duree_minutes} min`));
        if (c.type_cuisson)  wrap.appendChild(_tracaInfo(`Type : Cuisson ${c.type_cuisson}`));
        if (c.reception_id)  wrap.appendChild(_tracaLienReception(c.reception_id));
        else                 wrap.appendChild(_tracaInfo('Réception d\'origine non liée.'));
        el.appendChild(wrap);
      },
    }),
    {
      singulier: 'cuisson',
      pluriel: 'cuissons',
      searchFields: ['produit_nom', 'numero_lot'],
      triFields: { date: 'date_cuisson', dlc: 'dlc_finale', nom: 'produit_nom' },
    }
  );
}
_onReady(() => {
  $('he-cuis-filtrer')?.addEventListener('click', cuisLister);
  $('he-cuis-type')   ?.addEventListener('change', cuisLister);
  $('he-cuis-reset')  ?.addEventListener('click', () => {
    $('he-cuis-debut').value = ''; $('he-cuis-fin').value = '';
    if ($('he-cuis-q'))      $('he-cuis-q').value = '';
    if ($('he-cuis-tri'))    $('he-cuis-tri').value = 'date_desc';
    if ($('he-cuis-espece')) $('he-cuis-espece').value = '';
    dateDefaut30j($('he-cuis-debut'), $('he-cuis-fin'));
    cuisLister();
  });
});

/* ══════════════════════════════════════════════════════════════
   ❄️ REFROIDISSEMENTS
   ══════════════════════════════════════════════════════════════ */
async function refrCharger() {
  dateDefaut30j($('he-refr-debut'), $('he-refr-fin'));
  refrLister();
}
async function refrLister() {
  const debut = $('he-refr-debut').value;
  const fin   = $('he-refr-fin').value;
  const p = new URLSearchParams({ limit: '100' });
  if (debut) p.set('date_debut', debut);
  if (fin)   p.set('date_fin',   fin);
  await chargerListe('refr',
    `/api/refroidissement/enregistrements?${p.toString()}`,
    r => creerCarteTraca({
      icone: '❄️',
      titre: r.produit_nom || '—',
      lot:   r.numero_lot || r.reception_numero_lot || null,
      origine: r.origine || null,
      dlc:   r.dlc_finale || null,
      meta:  `${formatDateFR(r.date_refroidissement)} — ${r.personnel_prenom || '—'} — T° ${formatTemp(r.temperature_initiale)} → ${formatTemp(r.temperature_finale)}`,
      chips: [
        r.duree_minutes ? `${r.duree_minutes} min` : null,
        r.conforme === 0 ? '⚠ Non conforme' : '✓ Conforme',
      ].filter(Boolean),
      variant:   r.conforme === 0 ? 'nc' : null,
      etiquette: r.jeter ? null : { type: 'refroidissement', id: r.id, personnelId: r.personnel_id },
      remplirDetail: el => {
        const wrap = document.createElement('div');
        wrap.className = 'he-traca-det';
        if (r.temperature_initiale != null) wrap.appendChild(_tracaInfo(`T° initiale : ${formatTemp(r.temperature_initiale)}`));
        if (r.temperature_finale   != null) wrap.appendChild(_tracaInfo(`T° finale : ${formatTemp(r.temperature_finale)}`));
        if (r.duree_minutes) wrap.appendChild(_tracaInfo(`Durée : ${r.duree_minutes} min`));
        wrap.appendChild(_tracaInfo(r.conforme === 0 ? '⚠ Non conforme' : '✓ Conforme'));
        if (r.action_corrective) wrap.appendChild(_tracaInfo(`Action corrective : ${r.action_corrective}`));
        if (r.jeter) wrap.appendChild(_tracaInfo('⚠ Produit jeté'));
        if (r.reception_id) wrap.appendChild(_tracaLienReception(r.reception_id));
        else                wrap.appendChild(_tracaInfo('Réception d\'origine non liée.'));
        el.appendChild(wrap);
      },
    }),
    {
      singulier: 'refroidissement',
      pluriel: 'refroidissements',
      searchFields: ['produit_nom', 'numero_lot', 'reception_numero_lot'],
      triFields: { date: 'date_refroidissement', dlc: 'dlc_finale', nom: 'produit_nom' },
    }
  );
}
_onReady(() => {
  $('he-refr-filtrer')?.addEventListener('click', refrLister);
  $('he-refr-reset')  ?.addEventListener('click', () => {
    $('he-refr-debut').value = ''; $('he-refr-fin').value = '';
    if ($('he-refr-q'))      $('he-refr-q').value = '';
    if ($('he-refr-tri'))    $('he-refr-tri').value = 'date_desc';
    if ($('he-refr-espece')) $('he-refr-espece').value = '';
    dateDefaut30j($('he-refr-debut'), $('he-refr-fin'));
    refrLister();
  });
});

/* ══════════════════════════════════════════════════════════════
   📏 ÉTALONNAGES
   ══════════════════════════════════════════════════════════════ */

function creerCarteEtalonnage(e) {
  const comps    = e.comparaisons || [];
  const sondesNC = comps.filter(c => c.conforme === 0);
  const variant  = (e.conforme === 0 || sondesNC.length > 0) ? 'nc' : 'ok';

  const d = document.createElement('div');
  d.className = `he-carte-simple he-carte-simple--${variant}`;
  d.setAttribute('role', 'listitem');

  // ── En-tête Phase 1 ──────────────────────────────────────────
  const entete = document.createElement('div');
  entete.className = 'he-carte-simple-entete';

  const titre = document.createElement('div');
  titre.className = 'he-carte-simple-titre';
  titre.textContent = e.thermometre_nom || `Thermomètre #${e.thermometre_ref_id}`;
  entete.appendChild(titre);

  const badge = document.createElement('span');
  badge.className = `he-badge he-badge--${e.conforme === 0 ? 'attention' : 'ok'}`;
  badge.textContent = e.conforme === 0 ? '⚠ Ph.1 NC' : '✓ Ph.1 OK';
  entete.appendChild(badge);
  d.appendChild(entete);

  // ── Méta Phase 1 ─────────────────────────────────────────────
  const meta = document.createElement('div');
  meta.className = 'he-carte-simple-meta';
  meta.textContent = `${formatDateFR(e.date_etalonnage)} — ${e.operateur || '—'} — ${formatTemp(e.temperature_mesuree)}`;
  d.appendChild(meta);

  // ── Chips Phase 1 ─────────────────────────────────────────────
  const chips = document.createElement('div');
  chips.className = 'he-carte-simple-chips';
  [e.action_corrective, e.reference ? `Réf : ${e.reference}` : null]
    .filter(Boolean)
    .forEach(txt => {
      const chip = document.createElement('span');
      chip.className = 'he-carte-simple-chip';
      chip.textContent = txt;
      chips.appendChild(chip);
    });
  d.appendChild(chips);

  // ── Section Phase 2 — Sondes Zigbee ──────────────────────────
  if (comps.length > 0) {
    const section = document.createElement('div');
    section.style.cssText = 'margin-top:10px;border-top:1px solid #EEE;padding-top:8px;';

    const labelSec = document.createElement('div');
    labelSec.style.cssText = 'font-size:12px;font-weight:700;color:var(--accent);text-transform:uppercase;letter-spacing:.04em;margin-bottom:6px;';
    labelSec.textContent = '📏 Sondes Zigbee — Phase 2';
    section.appendChild(labelSec);

    comps.forEach(c => {
      const ok      = c.conforme !== 0;
      const signe   = c.ecart >= 0 ? '+' : '';
      const ecartTxt = `${signe}${Number(c.ecart).toFixed(1)}°C`;

      const row = document.createElement('div');
      row.style.cssText = `display:flex;flex-wrap:wrap;align-items:center;gap:5px 10px;padding:5px 8px;border-radius:6px;margin-bottom:4px;font-size:14px;background:${ok ? 'rgba(45,125,70,.07)' : 'rgba(201,48,48,.07)'};border:1px solid ${ok ? 'rgba(45,125,70,.2)' : 'rgba(201,48,48,.25)'};`;

      const nom = document.createElement('span');
      nom.style.cssText = 'font-weight:600;flex:1;min-width:120px;';
      nom.textContent   = c.enceinte_nom;

      const tZ = document.createElement('span');
      tZ.style.color  = '#666';
      tZ.textContent  = `Zigbee : ${Number(c.temp_zigbee).toFixed(1)} °C`;

      const tR = document.createElement('span');
      tR.style.color  = '#666';
      tR.textContent  = `Réf : ${Number(c.temp_reference).toFixed(1)} °C`;

      const ecartEl = document.createElement('span');
      ecartEl.style.cssText = `font-weight:700;color:${ok ? 'var(--ok)' : 'var(--alerte)'};`;
      ecartEl.textContent   = `Écart : ${ecartTxt}`;

      const icon = document.createElement('span');
      icon.textContent = ok ? '✅' : '❌';

      row.appendChild(nom);
      row.appendChild(tZ);
      row.appendChild(tR);
      row.appendChild(ecartEl);
      row.appendChild(icon);
      section.appendChild(row);

      if (!ok) {
        const alerte = document.createElement('div');
        alerte.style.cssText = 'background:rgba(201,48,48,.1);border:1px solid var(--alerte);border-radius:6px;padding:7px 10px;font-size:13px;color:var(--alerte);font-weight:600;margin-bottom:4px;';
        alerte.textContent = `⚠️ Sonde Zigbee "${c.enceinte_nom}" à recalibrer, le responsable est prévenu`;
        section.appendChild(alerte);
      }
    });

    d.appendChild(section);
  } else {
    const note = document.createElement('div');
    note.style.cssText = 'font-size:13px;color:#999;font-style:italic;margin-top:6px;';
    note.textContent = 'Phase 2 (sondes Zigbee) : non encore réalisée';
    d.appendChild(note);
  }

  return d;
}

async function etalCharger() {
  await chargerListe('etal',
    '/api/etalonnage/historique?limit=100',
    e => creerCarteEtalonnage(e),
    { singulier: 'étalonnage', pluriel: 'étalonnages' }
  );
}

/* ══════════════════════════════════════════════════════════════
   🗑️ DEVENIR DLC
   ══════════════════════════════════════════════════════════════ */
const DLCDEV_LABELS = {
  jete:     { txt: '🗑️ Jeté',     variant: 'nc'   },
  vendu:    { txt: '💰 Vendu',    variant: 'ok'   },
  consomme: { txt: '🍽️ Consommé', variant: 'ok'   },
  autre:    { txt: 'Autre',        variant: 'warn' },
};
async function dlcdevCharger() {
  dateDefaut30j($('he-dlcdev-debut'), $('he-dlcdev-fin'));
  dlcdevLister();
}
async function dlcdevLister() {
  const statut = $('he-dlcdev-statut').value;
  const source = $('he-dlcdev-source').value;
  const debut  = $('he-dlcdev-debut').value;
  const fin    = $('he-dlcdev-fin').value;
  const p = new URLSearchParams({ limit: '100' });
  if (statut) p.set('statut', statut);
  if (source) p.set('source_type', source);
  if (debut)  p.set('date_debut', debut);
  if (fin)    p.set('date_fin', fin);
  await chargerListe('dlcdev',
    `/api/dlc/devenir?${p.toString()}`,
    d => {
      const label = DLCDEV_LABELS[d.statut] || { txt: d.statut, variant: 'warn' };
      const srcLabel = d.source_type === 'fabrication' ? 'Fabrication' : 'Réception';
      const chips = [ srcLabel ];
      if (d.numero_lot) chips.push(`Lot ${d.numero_lot}`);
      if (d.origine && typeof origineCode === 'function') {
        const code = origineCode(d.origine);
        if (code) chips.push(`Origine : ${code}`);
      }
      if (d.poids_kg)   chips.push(`${d.poids_kg} kg`);
      if (d.fournisseur_nom) chips.push(d.fournisseur_nom);
      return creerCarteSimple({
        titre: d.produit_nom || `#${d.source_id}`,
        meta : `${formatDateHeureFR(d.created_at)} — ${d.personnel_prenom || '—'}${d.dlc ? ` — DLC ${formatDateFR(d.dlc)}` : ''}`,
        sousTitre: d.commentaire || null,
        chips,
        badge: { text: label.txt, variant: label.variant },
        variant: label.variant,
      });
    },
    {
      singulier: 'enregistrement',
      pluriel: 'enregistrements',
      searchFields: ['produit_nom', 'numero_lot'],
      triFields: { date: 'created_at', dlc: 'dlc', nom: 'produit_nom' },
    }
  );
}
_onReady(() => {
  $('he-dlcdev-filtrer')?.addEventListener('click', dlcdevLister);
  $('he-dlcdev-statut') ?.addEventListener('change', dlcdevLister);
  $('he-dlcdev-source') ?.addEventListener('change', dlcdevLister);
  $('he-dlcdev-reset')  ?.addEventListener('click', () => {
    $('he-dlcdev-statut').value = '';
    $('he-dlcdev-source').value = '';
    $('he-dlcdev-debut').value  = '';
    $('he-dlcdev-fin').value    = '';
    if ($('he-dlcdev-q'))   $('he-dlcdev-q').value = '';
    if ($('he-dlcdev-tri')) $('he-dlcdev-tri').value = 'date_desc';
    dateDefaut30j($('he-dlcdev-debut'), $('he-dlcdev-fin'));
    dlcdevLister();
  });
});

/* ══════════════════════════════════════════════════════════════
   🐀 NUISIBLES (grille par semaine)
   ══════════════════════════════════════════════════════════════ */
async function nuisCharger() {
  const anneeInput = $('he-nuis-annee');
  if (!anneeInput.value) anneeInput.value = String(new Date().getFullYear());
  nuisLister();
}
async function nuisLister() {
  const typeId = $('he-nuis-type').value;
  const annee  = $('he-nuis-annee').value;
  const liste  = $('he-nuis-liste');
  liste.innerHTML = '';
  afficherMessage('nuis', '⏳', 'Chargement…');
  try {
    const data = await apiFetch(`/api/nuisibles/controles?type_id=${typeId}&annee=${annee}`);
    masquerMessage('nuis');
    const entries = Object.entries(data).sort((a, b) => +a[0] - +b[0]);
    if (!entries.length) {
      afficherMessage('nuis', '🔍', `Aucun contrôle enregistré pour ${annee}.`);
      majCompteur('nuis', 0, 'semaine', 'semaines');
      return;
    }
    const grille = document.createElement('div');
    grille.className = 'he-nuis-grille';
    entries.forEach(([sem, info]) => {
      const vals = Object.values(info.resultats || {});
      const nbO = vals.filter(v => v === 'O').length;
      const nbN = vals.filter(v => v === 'N').length;
      const variant = nbO > 0 ? 'nc' : (nbN > 0 ? 'ok' : 'vide');
      const case_ = document.createElement('div');
      case_.className = `he-nuis-case he-nuis-case--${variant}`;
      case_.innerHTML = `
        <div class="he-nuis-sem">S${sem}</div>
        <div class="he-nuis-val">${nbO ? `⚠ ${nbO}` : (nbN ? '✓' : '—')}</div>
        <div class="he-nuis-visa">${info.visa || ''}</div>
      `;
      grille.appendChild(case_);
    });
    liste.appendChild(grille);
    majCompteur('nuis', entries.length, 'semaine', 'semaines');
  } catch (err) {
    afficherMessage('nuis', '⚠️', `Erreur : ${err.message}`);
  }
}
_onReady(() => {
  $('he-nuis-filtrer')?.addEventListener('click', nuisLister);
  $('he-nuis-type')   ?.addEventListener('change', nuisLister);
  $('he-nuis-annee')  ?.addEventListener('change', nuisLister);
});

/* ══════════════════════════════════════════════════════════════
   📄 RAPPORTS GÉNÉRÉS
   ══════════════════════════════════════════════════════════════ */
async function rappCharger() {
  await chargerListe('rapp',
    '/api/rapports',
    r => {
      const carte = creerCarteSimple({
        titre: r.type ? `Rapport ${r.type}` : 'Rapport',
        meta : `${formatDateFR(r.periode || r.created_at)} — ${r.statut || ''}`,
        sousTitre: r.boutique_nom || null,
        chips: [ r.format || 'PDF' ],
        variant: 'ok',
      });
      if (r.id) {
        const lien = document.createElement('a');
        lien.href = `/api/rapports/${r.id}/pdf`;
        lien.target = '_blank';
        lien.rel = 'noopener';
        lien.textContent = '📥 Télécharger';
        lien.style.cssText = 'color:var(--accent);font-weight:600;font-size:14px;margin-top:4px;text-decoration:none;';
        carte.appendChild(lien);
      }
      return carte;
    },
    { singulier: 'rapport', pluriel: 'rapports' }
  );
}

/* ══════════════════════════════════════════════════════════════
   🏆 ATTESTATIONS DE RÉUSSITE (quiz e-learning hygiène)
   ══════════════════════════════════════════════════════════════ */
const ATTEST_QUIZ_TITRES = {
  1: 'HACCP', 2: 'Le PND', 3: 'Vestiaire', 4: 'Réception',
  5: 'Températures', 6: 'Traçabilité', 7: 'Fabrication', 8: 'Cuisson',
  9: 'Refroidissement', 10: 'Allergènes',
};
let _attestSelectRempli = false;

function attestTitreQuiz(id) {
  return ATTEST_QUIZ_TITRES[id] ? `Quiz ${id} — ${ATTEST_QUIZ_TITRES[id]}` : `Quiz ${id}`;
}

function attestRemplirSelect() {
  if (_attestSelectRempli) return;
  const sel = $('he-attest-quiz');
  if (!sel) return;
  Object.keys(ATTEST_QUIZ_TITRES).forEach(id => {
    const opt = document.createElement('option');
    opt.value = id;
    opt.textContent = attestTitreQuiz(parseInt(id, 10));
    sel.appendChild(opt);
  });
  _attestSelectRempli = true;
}

async function attestCharger() {
  attestRemplirSelect();
  const btn = $('he-attest-filtrer');
  if (btn && !btn._lie) { btn.addEventListener('click', attestLister); btn._lie = true; }
  attestLister();
}

async function attestLister() {
  const liste = $('he-attest-liste');
  if (!liste) return;
  liste.innerHTML = '';
  afficherMessage('attest', '⏳', 'Chargement…');

  const quizId  = $('he-attest-quiz').value;
  const reussi  = $('he-attest-reussi').value;   // '1' ou ''
  const p = new URLSearchParams({ limit: '500' });
  if (quizId) p.set('quiz_id', quizId);

  try {
    let rows = await apiFetch(`/api/elearning/quiz/resultats?${p.toString()}`);
    if (reussi === '1') rows = rows.filter(r => r.reussi);

    masquerMessage('attest');

    const cpt = $('he-attest-compteur');
    if (cpt) {
      const n = rows.length;
      cpt.textContent = n
        ? `${n} ${reussi === '1' ? (n > 1 ? 'attestations' : 'attestation') : (n > 1 ? 'résultats' : 'résultat')}`
        : '';
    }

    if (!rows.length) {
      afficherMessage('attest', '📭', 'Aucune attestation pour ce filtre.');
      return;
    }

    rows.forEach(r => {
      const carte = creerCarteSimple({
        titre: r.personnel_prenom || '—',
        sousTitre: attestTitreQuiz(r.quiz_id),
        meta: `${formatDateFR(r.date_completion)} — Score ${r.score}/${r.total}`,
        chips: [`${r.pourcentage} %`],
        badge: r.reussi
          ? { text: '✓ Réussi', variant: 'ok' }
          : { text: 'Échec', variant: 'nc' },
        variant: r.reussi ? 'ok' : 'nc',
      });

      if (r.reussi) {
        const lien = document.createElement('a');
        lien.href =
          `/attestation.html?quiz=${r.quiz_id}&personnel_id=${r.personnel_id}` +
          `&retour=${encodeURIComponent('/historique.html?tab=attestations')}`;
        lien.target = '_blank';
        lien.rel = 'noopener';
        lien.textContent = '🏆 Ouvrir l\'attestation';
        lien.style.cssText = 'color:var(--accent);font-weight:600;font-size:14px;margin-top:6px;text-decoration:none;display:inline-block;';
        carte.appendChild(lien);
      }

      liste.appendChild(carte);
    });
  } catch (err) {
    afficherMessage('attest', '⚠️', `Erreur : ${err.message}`);
  }
}

/* ══════════════════════════════════════════════════════════════
   ⚠️ ACTIONS CORRECTIVES — Agrégateur (PCR01 + NC modules)
   ══════════════════════════════════════════════════════════════ */

function _acBuildUrl(source, key) {
  const debut = $(`he-ac-${key}-debut`)?.value;
  const fin   = $(`he-ac-${key}-fin`)?.value;
  const p = new URLSearchParams({ limit: '100' });
  if (debut) p.set('date_debut', debut);
  if (fin)   p.set('date_fin',   fin);
  return `/api/actions-correctives/${source}?${p.toString()}`;
}

function _acTempStr(v) {
  return (v === null || v === undefined) ? '—' : formatTemp(v);
}

/* ── Fiches PCR01 (réceptions NC) ─────────────────────────────── */
async function acIncCharger() {
  dateDefaut30j($('he-ac-inc-debut'), $('he-ac-inc-fin'));
  acIncLister();
}
async function acIncLister() {
  await chargerListe('ac-inc',
    _acBuildUrl('incidents', 'inc'),
    f => {
      const chips = [];
      if (f.fournisseur_nom) chips.push(f.fournisseur_nom);
      if (f.numero_lot)      chips.push(`Lot ${f.numero_lot}`);
      if (f.nature_probleme) chips.push(f.nature_probleme);
      const statutLabel = (f.statut === 'cloturee' || f.statut === 'cloturée')
        ? { text: '✓ Clôturée', variant: 'ok' }
        : { text: '⏳ Ouverte', variant: 'warn' };
      const sousTitre = f.action_corrective
        ? `Action corrective : ${f.action_corrective}`
        : (f.action_immediate ? `Action immédiate : ${f.action_immediate}` : null);
      const carte = creerCarteSimple({
        titre: f.produit_nom || `Fiche #${f.id}`,
        sousTitre,
        meta:  `${formatDateFR(f.date)} ${f.heure || ''}`.trim(),
        chips,
        badge: statutLabel,
        variant: 'nc',
      });
      if (f.reception_id) {
        const lien = document.createElement('a');
        lien.href = `/incidents.html?reception_id=${f.reception_id}`;
        lien.textContent = '📑 Ouvrir la fiche';
        lien.style.cssText = 'color:var(--accent);font-weight:600;font-size:14px;margin-top:6px;text-decoration:none;display:inline-block;';
        carte.appendChild(lien);
      }
      return carte;
    },
    {
      singulier: 'fiche',
      pluriel:   'fiches',
      searchFields: ['produit_nom', 'numero_lot', 'fournisseur_nom', 'nature_probleme'],
      triFields: { date: 'date' },
    }
  );
}
_onReady(() => {
  $('he-ac-inc-filtrer')?.addEventListener('click', acIncLister);
  $('he-ac-inc-reset')  ?.addEventListener('click', () => {
    $('he-ac-inc-debut').value = ''; $('he-ac-inc-fin').value = '';
    dateDefaut30j($('he-ac-inc-debut'), $('he-ac-inc-fin'));
    acIncLister();
  });
});

/* ── Étalonnages NC ───────────────────────────────────────────── */
async function acEtalCharger() {
  dateDefaut30j($('he-ac-etal-debut'), $('he-ac-etal-fin'));
  acEtalLister();
}
async function acEtalLister() {
  await chargerListe('ac-etal',
    _acBuildUrl('etalonnages', 'etal'),
    e => {
      const isP2 = e.type === 'phase2';
      const titre = isP2
        ? (e.enceinte_nom || `Sonde Zigbee #${e.id}`)
        : (e.thermometre_nom || `Thermomètre #${e.id}`);
      const chips = [];
      if (isP2) {
        chips.push('Ph.2 — Sonde Zigbee');
        if (e.thermometre_nom)   chips.push(`Réf. : ${e.thermometre_nom}`);
        if (e.temp_zigbee != null && e.temp_reference != null) {
          chips.push(`Zigbee ${_acTempStr(e.temp_zigbee)} vs réf. ${_acTempStr(e.temp_reference)}`);
        }
        if (e.ecart != null) {
          const signe = e.ecart >= 0 ? '+' : '';
          chips.push(`Écart ${signe}${Number(e.ecart).toFixed(1)}°C`);
        }
      } else {
        chips.push('Ph.1 — Thermomètre réf.');
        if (e.commentaire) chips.push(e.commentaire);
      }
      const meta = isP2
        ? `${formatDateFR(e.date)} — ${e.operateur || '—'}`
        : `${formatDateFR(e.date)} — ${e.operateur || '—'} — ${_acTempStr(e.temperature_mesuree)}`;
      return creerCarteSimple({
        titre,
        sousTitre: e.action_corrective ? `Action corrective : ${e.action_corrective}` : null,
        meta,
        chips,
        badge: { text: '⚠ NC', variant: 'nc' },
        variant: 'nc',
      });
    },
    {
      singulier: 'étalonnage',
      pluriel:   'étalonnages',
      searchFields: ['thermometre_nom', 'enceinte_nom', 'operateur', 'action_corrective'],
      triFields: { date: 'date' },
    }
  );
}
_onReady(() => {
  $('he-ac-etal-filtrer')?.addEventListener('click', acEtalLister);
  $('he-ac-etal-reset')  ?.addEventListener('click', () => {
    $('he-ac-etal-debut').value = ''; $('he-ac-etal-fin').value = '';
    dateDefaut30j($('he-ac-etal-debut'), $('he-ac-etal-fin'));
    acEtalLister();
  });
});

/* ── Cuissons NC ──────────────────────────────────────────────── */
async function acCuisCharger() {
  dateDefaut30j($('he-ac-cuis-debut'), $('he-ac-cuis-fin'));
  acCuisLister();
}
async function acCuisLister() {
  await chargerListe('ac-cuis',
    _acBuildUrl('cuissons', 'cuis'),
    c => {
      const chips = [];
      if (c.type_cuisson) chips.push(`Cuisson ${c.type_cuisson}`);
      if (c.quantite)     chips.push(`${c.quantite} ${c.unite || 'kg'}`);
      const cible = c.temperature_cible != null ? ` (cible ${_acTempStr(c.temperature_cible)})` : '';
      return creerCarteSimple({
        titre: c.produit_nom || `Cuisson #${c.id}`,
        sousTitre: c.action_corrective ? `Action corrective : ${c.action_corrective}` : null,
        meta:  `${formatDateFR(c.date)} — ${c.operateur || '—'} — T° ${_acTempStr(c.temperature_sortie)}${cible}`,
        chips,
        badge: { text: '⚠ NC', variant: 'nc' },
        variant: 'nc',
      });
    },
    {
      singulier: 'cuisson',
      pluriel:   'cuissons',
      searchFields: ['produit_nom', 'operateur', 'action_corrective'],
      triFields: { date: 'date' },
    }
  );
}
_onReady(() => {
  $('he-ac-cuis-filtrer')?.addEventListener('click', acCuisLister);
  $('he-ac-cuis-reset')  ?.addEventListener('click', () => {
    $('he-ac-cuis-debut').value = ''; $('he-ac-cuis-fin').value = '';
    dateDefaut30j($('he-ac-cuis-debut'), $('he-ac-cuis-fin'));
    acCuisLister();
  });
});

/* ── Refroidissements NC ──────────────────────────────────────── */
async function acRefrCharger() {
  dateDefaut30j($('he-ac-refr-debut'), $('he-ac-refr-fin'));
  acRefrLister();
}
async function acRefrLister() {
  await chargerListe('ac-refr',
    _acBuildUrl('refroidissements', 'refr'),
    r => {
      const chips = [];
      if (r.duree_minutes) chips.push(`${r.duree_minutes} min (max ${r.duree_max_minutes})`);
      if (r.numero_lot)    chips.push(`Lot ${r.numero_lot}`);
      if (r.jeter)         chips.push('🗑️ Produit jeté');
      const cible = r.temperature_cible != null ? ` (cible ${_acTempStr(r.temperature_cible)})` : '';
      return creerCarteSimple({
        titre: r.produit_nom || `Refroidissement #${r.id}`,
        sousTitre: r.action_corrective ? `Action corrective : ${r.action_corrective}` : null,
        meta:  `${formatDateFR(r.date)} — ${r.operateur || '—'} — T° ${_acTempStr(r.temperature_initiale)} → ${_acTempStr(r.temperature_finale)}${cible}`,
        chips,
        badge: { text: '⚠ NC', variant: 'nc' },
        variant: 'nc',
      });
    },
    {
      singulier: 'refroidissement',
      pluriel:   'refroidissements',
      searchFields: ['produit_nom', 'operateur', 'numero_lot', 'action_corrective'],
      triFields: { date: 'date' },
    }
  );
}
_onReady(() => {
  $('he-ac-refr-filtrer')?.addEventListener('click', acRefrLister);
  $('he-ac-refr-reset')  ?.addEventListener('click', () => {
    $('he-ac-refr-debut').value = ''; $('he-ac-refr-fin').value = '';
    dateDefaut30j($('he-ac-refr-debut'), $('he-ac-refr-fin'));
    acRefrLister();
  });
});

// ── Init ─────────────────────────────────────────────────────
initDates(ouvRefs);
initDates(recRefs);
initDates(fabRefs);

// Ouvrir l'onglet/catégorie via ?cat= ?tab= ou ancre legacy (#nettoyage)
// ?fab_date=YYYY-MM-DD pré-filtre l'onglet fabrications sur cette journée
const _urlParams = new URLSearchParams(window.location.search);
const _catParam  = _urlParams.get('cat');
const _tabParam  = _urlParams.get('tab');
const _fabDate   = _urlParams.get('fab_date');

// Mapping tab → {cat, btnId}
const TAB_MAP = {
  ouvertures   : { cat: 'haccp', btn: 'he-tab-ouv'   },
  receptions   : { cat: 'flux',  btn: 'he-tab-rec'   },
  fabrications : { cat: 'flux',  btn: 'he-tab-fab'   },
  nettoyage    : { cat: 'haccp', btn: 'he-tab-nett'  },
  releves      : { cat: 'temp',  btn: 'he-tab-relev' },
  cuissons     : { cat: 'flux',  btn: 'he-tab-cuis'  },
  refroidissements: { cat: 'flux', btn: 'he-tab-refr' },
  etalonnages  : { cat: 'temp',  btn: 'he-tab-etal'  },
  dlc          : { cat: 'flux',  btn: 'he-tab-dlcdev'},
  nuisibles    : { cat: 'haccp', btn: 'he-tab-nuis'  },
  attestations : { cat: 'haccp', btn: 'he-tab-attest'},
  rapports     : { cat: 'rap',   btn: 'he-tab-rapp'  },
  'ac-incidents'        : { cat: 'ac', btn: 'he-tab-ac-inc'  },
  'ac-etalonnages'      : { cat: 'ac', btn: 'he-tab-ac-etal' },
  'ac-cuissons'         : { cat: 'ac', btn: 'he-tab-ac-cuis' },
  'ac-refroidissements' : { cat: 'ac', btn: 'he-tab-ac-refr' },
};

let _initTab = null;
if (_tabParam && TAB_MAP[_tabParam]) _initTab = TAB_MAP[_tabParam];
else if (window.location.hash === '#nettoyage') _initTab = TAB_MAP.nettoyage;
else if (_fabDate) _initTab = TAB_MAP.fabrications;

if (_initTab) {
  if (_fabDate && _initTab.btn === 'he-tab-fab') {
    if (fabRefs.debut) fabRefs.debut.value = _fabDate;
    if (fabRefs.fin)   fabRefs.fin.value   = _fabDate;
  }
  activerCategorie(_initTab.cat);
  const btn = document.getElementById(_initTab.btn);
  if (btn) activerOnglet(btn);
} else if (_catParam) {
  activerCategorie(_catParam);
} else {
  // Défaut : catégorie HACCP / onglet Ouvertures
  activerCategorie('haccp');
}
