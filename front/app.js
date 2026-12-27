'use strict';

const $ = (id) => document.getElementById(id);
const COLONNES = {
  NOUVELLE: { titre: 'Nouvelle', suite: 'QUALIFIEE', action: 'Qualifier' },
  QUALIFIEE: { titre: 'Qualifiée', suite: 'PROPOSITION', action: 'Proposer' },
  PROPOSITION: { titre: 'Proposition', suite: 'GAGNEE', action: 'Gagnée' },
  GAGNEE: { titre: 'Gagnée' },
  PERDUE: { titre: 'Perdue' },
};
const dinars = (n) => new Intl.NumberFormat('fr-FR', { maximumFractionDigits: 2 }).format(n) + ' TND';

async function api(chemin, corps) {
  const reponse = await fetch('/api/v1/' + chemin, corps && {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(corps),
  });
  if (!reponse.ok) {
    const e = await reponse.json().catch(() => ({}));
    const champs = (e.champs || []).map((c) => c.champ).join(', ');
    throw new Error(champs ? `Valeur invalide : ${champs}.` : e.detail || `Erreur ${reponse.status}`);
  }
  return { donnees: await reponse.json(), total: Number(reponse.headers.get('X-Total-Count')) };
}

let minuterie;
function dire(texte, erreur = false) {
  $('message').textContent = texte;
  $('message').className = erreur ? 'erreur' : '';
  $('message').hidden = false;
  clearTimeout(minuterie);
  minuterie = setTimeout(() => { $('message').hidden = true; }, 5000);
}

// textContent uniquement : une donnée saisie n'est jamais interprétée comme du HTML.
function el(balise, texte, classe) {
  const e = document.createElement(balise);
  if (texte !== undefined) e.textContent = texte;
  if (classe) e.className = classe;
  return e;
}

function bouton(texte, action) {
  const b = el('button', texte);
  b.addEventListener('click', async () => {
    b.disabled = true;
    try { await action(); } catch (e) { dire(e.message, true); }
    b.disabled = false;
  });
  return b;
}

async function chargerClients() {
  const { donnees, total } = await api('clients?size=100&recherche=' + encodeURIComponent($('recherche').value.trim()));
  $('nb-clients').textContent = `(${total})`;
  $('clients').replaceChildren(...donnees.map((c) => {
    const li = el('li', c.nom);
    li.append(el('span', c.entreprise, 'discret'));
    return li;
  }));
  if (!$('recherche').value.trim()) {
    const choix = document.querySelector('[name=client_id]');
    const avant = choix.value;
    choix.replaceChildren(new Option('Client…', ''), ...donnees.map((c) => new Option(`${c.nom} (${c.entreprise})`, c.id)));
    choix.value = avant;
  }
}

async function chargerVentes() {
  const statuts = Object.keys(COLONNES);
  const [stats, ...listes] = await Promise.all([api('statistiques'), ...statuts.map((s) => api(`opportunites?size=20&statut=${s}`))]);
  const enCours = statuts.slice(0, 3).reduce((t, s) => t + stats.donnees[s].montant, 0);
  $('chiffres').textContent = `En cours : ${dinars(enCours)}. Gagné : ${dinars(stats.donnees.GAGNEE.montant)}.`;
  $('colonnes').replaceChildren(...statuts.map((s, i) => {
    const { titre, suite, action } = COLONNES[s];
    const colonne = el('div', undefined, 'colonne');
    const h = el('h3', titre);
    h.append(el('span', stats.donnees[s].nombre, 'discret'));
    colonne.append(h, ...listes[i].donnees.map((o) => {
      const carte = el('div', undefined, 'carte');
      carte.append(el('strong', o.titre), el('span', o.client_nom, 'discret'), el('span', dinars(o.montant)));
      if (suite) {
        const avancer = (statut) => async () => {
          await api(`opportunites/${o.id}/avancement`, { statut });
          await chargerVentes();
          if (COLONNES[statut].suite === undefined) setTimeout(() => essayer(chargerNotifications), 1500);
        };
        const actions = el('div');
        actions.append(bouton(action, avancer(suite)), bouton('Perdue', avancer('PERDUE')));
        carte.append(actions);
      }
      return carte;
    }));
    return colonne;
  }));
}

async function chargerNotifications() {
  const { donnees } = await api('notifications?size=30');
  $('notifications').replaceChildren(...donnees.map((n) => {
    const li = el('li', n.message);
    li.append(el('span', `${n.delai_ms} ms`, 'discret'));
    return li;
  }));
}

// Chaque zone se charge seule : un service en panne ne vide pas les autres.
const essayer = (f) => f().catch((e) => dire(e.message, true));

function formulaire(id, chemin, succes, suite) {
  $(id).addEventListener('submit', async (evt) => {
    evt.preventDefault();
    const b = evt.target.querySelector('button');
    b.disabled = true;
    try {
      await api(chemin, Object.fromEntries(new FormData(evt.target)));
      evt.target.reset();
      dire(succes);
      await suite();
    } catch (e) { dire(e.message, true); }
    b.disabled = false;
  });
}

formulaire('f-client', 'clients', 'Client ajouté.', chargerClients);
formulaire('f-opportunite', 'opportunites', 'Opportunité créée.', chargerVentes);
$('recherche').addEventListener('input', () => essayer(chargerClients));
[chargerClients, chargerVentes, chargerNotifications].forEach(essayer);
setInterval(() => { if (!document.hidden) essayer(chargerNotifications); }, 5000);
