// UH web — cartes : résultats web, galerie d'images, vidéo YouTube.
//
// Module séparé pour deux raisons : app.js pèse 11 000 lignes et câble la page
// au chargement, alors que ces cartes sont des fonctions pures sur un conteneur.
// Séparées, elles s'importent seules dans un test de navigateur — c'est ainsi
// que l'interception réseau prouve qu'aucune image ne part vers un tiers.
//
// Rien n'est deviné ici : le serveur envoie la charge utile déjà mesurée (`/web`
// et `/web image` la produisent, `/api/media/video` pour YouTube). Un résultat
// sans URL n'a pas de carte, une image sans licence affiche « licence
// inconnue », et aucune image n'est demandée directement à un tiers : la CSP
// n'autorise que 'self' et data:, donc tout passe par /api/media/thumb.

function node(tag, className, text) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  if (text !== undefined) element.textContent = text;
  return element;
}

export function thubMedia(url, session = "") {
  const query = new URLSearchParams({ url: String(url || ""), session });
  return `/api/media/thumb?${query.toString()}`;
}

function externalLink(url, className, text) {
  const link = node("a", className, text);
  link.href = String(url || "");
  link.target = "_blank";
  link.rel = "noopener noreferrer";
  return link;
}

function cardNote(container, text) {
  container.appendChild(node("p", "card-note", text));
}

// Un résultat d'outil porte `failed` en **liste** (« brave: HTTP 429 »), la
// commande `/web` en **objet** (moteur → raison). Les deux disent la même chose
// et sont rendus de la même façon ; une clé « 0 » n'apprend rien à personne.
function failedNotes(container, failed) {
  if (Array.isArray(failed)) {
    for (const reason of failed) cardNote(container, `moteur en échec — ${String(reason)}`);
    return;
  }
  for (const [engine, reason] of Object.entries(failed || {})) {
    cardNote(container, `moteur en échec — ${engine} : ${reason}`);
  }
}

function webCards(payload) {
  const wrap = node("div", "cards web-cards");
  const results = Array.isArray(payload.results) ? payload.results : [];
  for (const item of results) {
    if (!item || !item.url) continue;
    const card = node("div", "web-card");
    card.appendChild(externalLink(item.url, "card-title", item.title || item.url));
    const meta = node("p", "card-meta");
    meta.appendChild(node("span", "card-domain", item.domain || ""));
    card.appendChild(meta);
    if (item.snippet) card.appendChild(node("p", "card-snippet", item.snippet));
    wrap.appendChild(card);
  }
  if (payload.engine) cardNote(wrap, `moteur : ${payload.engine}`);
  failedNotes(wrap, payload.failed);
  return wrap;
}

function imageGallery(payload, session) {
  const wrap = node("div", "gallery");
  const results = Array.isArray(payload.results) ? payload.results : [];
  for (const item of results) {
    if (!item || !item.thumb) continue;
    const figure = node("figure", "gallery-item");
    // L'aperçu agrandi réutilise le comportement d'un artefact : nouvel onglet,
    // noopener, et **l'URL du proxy** — jamais l'adresse tierce (G48).
    const source = thubMedia(item.thumb, session);
    const link = node("a", "gallery-open");
    link.href = source;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    link.setAttribute("aria-label", `Ouvrir l'image en grand : ${item.title || "image"}`);
    const img = node("img", "gallery-img");
    img.src = source;
    img.alt = item.title || "image";
    img.loading = "lazy";
    // Un cadre visible tant que les octets ne sont pas décodés, puis l'image ; une
    // vignette refusée (hôte hors liste, 429, format) n'est jamais une image
    // cassée muette : un état visible, et la raison reste dans le texte.
    figure.classList.add("loading");
    figure.setAttribute("aria-busy", "true");
    img.addEventListener("load", () => {
      figure.classList.remove("loading");
      figure.setAttribute("aria-busy", "false");
    });
    img.addEventListener("error", () => {
      figure.classList.remove("loading");
      figure.classList.add("unavailable");
      figure.setAttribute("aria-busy", "false");
    });
    link.appendChild(img);
    figure.appendChild(link);
    const caption = node("figcaption");
    caption.appendChild(node("p", "card-title", item.title || "sans titre"));
    caption.appendChild(
      node(
        "p",
        "card-licence",
        `licence : ${item.licence || "inconnue"} — auteur : ${item.author || "inconnu"}`
      )
    );
    const meta = node("p", "card-meta");
    if (item.page) {
      meta.appendChild(externalLink(item.page, "card-source", "page source"));
      meta.appendChild(document.createTextNode(" "));
    }
    meta.appendChild(node("span", "card-domain", item.domain || ""));
    if (item.provider) {
      meta.appendChild(document.createTextNode(" · "));
      meta.appendChild(node("span", "card-provider", item.provider));
    }
    caption.appendChild(meta);
    figure.appendChild(caption);
    wrap.appendChild(figure);
  }
  failedNotes(wrap, payload.failed);
  return wrap;
}

function videoCard(payload, session) {
  const card = node("div", "video-card");
  if (payload.thumb) {
    const img = node("img", "video-thumb");
    img.src = thubMedia(payload.thumb, session);
    img.alt = payload.title || "vidéo";
    img.loading = "lazy";
    card.appendChild(img);
  }
  const body = node("div", "video-body");
  body.appendChild(externalLink(payload.page, "card-title", payload.title || "vidéo"));
  if (payload.channel) body.appendChild(node("p", "card-meta", payload.channel));
  if (payload.description) {
    body.appendChild(node("p", "card-snippet", payload.description));
  } else {
    // La réponse oEmbed n'a pas de description : on le dit, on ne fait pas semblant.
    cardNote(body, "description indisponible sans clé de l'API YouTube Data");
  }
  body.appendChild(externalLink(payload.page, "notice-action continuation", "Ouvrir sur YouTube"));
  card.appendChild(body);
  return card;
}

/** Dessine la charge utile dans `container` ; rend l'élément ajouté, ou null. */
export function drawCards(container, payload, { session = "" } = {}) {
  if (!payload || !container) return null;
  const kind = String(payload.kind || "");
  let element = null;
  if (kind === "web") element = webCards(payload);
  else if (kind === "images") element = imageGallery(payload, session);
  else if (kind === "video") element = videoCard(payload, session);
  if (element) container.appendChild(element);
  return element;
}

// Un tour de chat reçoit le résultat d'outil en texte JSON, avec les noms de
// champs de l'outil (`image`, `thumbnail`, `url`) ; `/web` produit déjà la forme
// des cartes (`thumb`, `page`, `kind`). La traduction se fait ici, une fois,
// pour que les deux chemins ne divergent pas — c'est le trou laissé ouvert par
// G11 : la galerie existait, le tour de chat ne la dessinait pas.
const TOOL_KINDS = { web_search: "web", web_image_search: "images" };

export function cardsFromToolResult(name, content) {
  const kind = TOOL_KINDS[String(name || "")];
  if (!kind) return null;
  let payload = content;
  if (typeof payload === "string") {
    try {
      payload = JSON.parse(payload);
    } catch (error) {
      return null;
    }
  }
  // Un refus ou une panne n'est pas une carte vide : le texte d'outil le dit
  // déjà, et inventer un résultat serait pire que ne rien dessiner.
  if (!payload || typeof payload !== "object" || payload.error) return null;
  if (!Array.isArray(payload.results) || !payload.results.length) return null;
  if (kind === "images") {
    const results = [];
    for (const item of payload.results) {
      if (!item || typeof item !== "object") continue;
      const thumb = item.thumb || item.thumbnail || item.image || "";
      if (!thumb) continue;
      results.push({
        title: item.title || "",
        thumb,
        page: item.page || item.url || "",
        domain: item.domain || "",
        licence: item.licence || "",
        author: item.author || "",
        provider: item.provider || "",
      });
    }
    if (!results.length) return null;
    return { kind, query: payload.query || "", results, failed: payload.failed || {} };
  }
  return {
    kind,
    query: payload.query || "",
    engine: payload.engine || "",
    results: payload.results,
    failed: payload.failed || {},
  };
}

/** Dessine le résultat d'un outil web dans `container` ; null si rien à dessiner. */
export function drawToolCards(container, name, content, { session = "" } = {}) {
  const payload = cardsFromToolResult(name, content);
  if (!payload) return null;
  return drawCards(container, payload, { session });
}

//: La bulle assistant qui précède une carte d'outil, ou null. Les cartes d'appels
//: parallèles sont sautées : la galerie appartient au message, pas à la première
//: carte venue.
export function messageAnchor(card) {
  let node = card && card.previousElementSibling;
  while (node) {
    const classes = node.classList;
    if (classes && classes.contains("msg") && classes.contains("assistant")) return node;
    if (!classes || !classes.contains("tool-card")) return null;
    node = node.previousElementSibling;
  }
  return null;
}

//: Un hôte quand le tour n'a pas de bulle assistant (un message qui ne portait
//: qu'un appel d'outil n'est pas rendu) : la galerie prend sa place dans le fil,
//: juste avant la carte, pour que l'ordre « galerie, puis carte » tienne aussi au
//: rechargement.
function hostBefore(card) {
  const host = node("div", "msg assistant media");
  card.parentElement.insertBefore(host, card);
  return host;
}

/** G48 : la galerie d'un résultat d'outil vit dans le message, carte repliée.

    Le JSON complet reste dans la carte (la charge utile est la preuve), mais
    l'image se lit dans le fil : c'est la différence entre un résultat consultable
    et un résultat visible. Rien n'est dupliqué : la galerie est dessinée une fois,
    dans la bulle assistant, jamais dans la carte.
*/
export function drawToolCardsInMessage(card, name, content, { session = "" } = {}) {
  const payload = cardsFromToolResult(name, content);
  if (!payload) return null;
  const anchor = messageAnchor(card) || hostBefore(card);
  const drawn = drawCards(anchor, payload, { session });
  if (drawn) card.open = false;
  return drawn;
}

// Une adresse YouTube dans une réponse devient une carte, une seule fois, et
// seulement si le serveur sait la décrire (oEmbed sans clé).
const YOUTUBE =
  /https?:\/\/(?:www\.|m\.)?(?:youtube\.com\/(?:watch\?[^\s]+|shorts\/[^\s]+|live\/[^\s]+)|youtu\.be\/[^\s]+)/i;

export function maybeVideoCard(box, text, { session = "" } = {}) {
  if (!box || box.dataset.videoAsked === "1") return;
  const match = YOUTUBE.exec(String(text || ""));
  if (!match) return;
  box.dataset.videoAsked = "1";
  const url = match[0].replace(/[.,;:!?)\]]+$/, "");
  const query = new URLSearchParams({ url, session });
  fetch(`/api/media/video?${query.toString()}`, { credentials: "same-origin" })
    .then((response) => (response.ok ? response.json() : null))
    .then((card) => {
      if (card) drawCards(box, card, { session });
    })
    .catch(() => {});
}
