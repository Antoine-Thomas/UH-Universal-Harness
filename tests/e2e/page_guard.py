"""La garde `pageerror`, sans Playwright : les règles et le branchement.

Séparé du `conftest` pour deux raisons : les règles se testent sans navigateur
(le job unitaire de la CI n'installe pas Playwright), et le branchement au niveau
du CONTEXTE doit couvrir toutes les pages, pas seulement celles d'``open_app``.

Mesure du 29/11 : neuf pages d'application sont créées par un
``context.new_page()`` direct dans cinq fichiers de test — `test_p3_14_role`,
`test_p3_15_skills_editor`, `test_p3_15_skills_ui`, `test_providers_panel`,
`test_ux_invariants`. Une garde posée dans ``open_app`` en couvrait une sur dix.
"""

from __future__ import annotations

#: Ce qu'une erreur JavaScript dit quand du code a disparu. Les trois défauts de
#: l'extraction de `app.js` (28/11) étaient des `ReferenceError` : la page levait,
#: la fonction appelante s'arrêtait, et le test regardait ailleurs — vert.
JS_FAILURES = (
    "ReferenceError",
    "TypeError",
    "SyntaxError",
    "is not defined",
    "is not a function",
    "Can't find variable",
)

#: Un échec de transport n'est pas du code disparu. Un 401 est le sujet de
#: certains tests, et un serveur qui s'arrête pendant une navigation produit
#: « TypeError: Failed to fetch ». La garde le NOTE, elle ne le fait pas échouer.
#: Mesure du 29/11 sur #94 : sans cette exclusion, la garde a rougi deux fois sur
#: `boot: status failed TypeError: Failed to fetch`, sur un produit sain.
TRANSPORT_FAILURES = (
    "Failed to fetch",
    "NetworkError",
    "Load failed",
    "net::ERR_",
    "ERR_CONNECTION",
    "Connexion refusée",
)


def is_javascript_failure(text: str) -> bool:
    """True for a disappeared-name error, False for a transport failure."""
    if any(marker in text for marker in TRANSPORT_FAILURES):
        return False
    return any(marker in text for marker in JS_FAILURES)


def guard_page(page: object, sink: list[str]) -> None:
    """Attache la garde à UNE page : erreur non attrapée, et console de type error."""

    def on_error(error: object) -> None:
        text = str(error)
        if is_javascript_failure(text):
            sink.append(text)

    def on_console(message: object) -> None:
        if getattr(message, "type", "") != "error":
            return
        text = getattr(message, "text", "") or ""
        if is_javascript_failure(text):
            sink.append(text)

    page.on("pageerror", on_error)  # type: ignore[attr-defined]
    page.on("console", on_console)  # type: ignore[attr-defined]


def guard_context(context: object, sink: list[str]) -> None:
    """Couvre toutes les pages du contexte, y compris celles créées plus tard.

    ``context.on("page")`` est le seul point par lequel passent ``new_page()``,
    les popups et une page ouverte par un clic : brancher là rend la couverture
    indépendante de la façon dont le test a ouvert sa page.
    """
    for page in context.pages:  # type: ignore[attr-defined]
        guard_page(page, sink)
    context.on("page", lambda page: guard_page(page, sink))  # type: ignore[attr-defined]
