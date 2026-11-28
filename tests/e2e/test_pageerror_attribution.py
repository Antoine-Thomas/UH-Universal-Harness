"""La garde `pageerror` attribue une erreur à la page qui l'a produite.

Défaut trouvé en CI Windows (PR #94) : deux tests tombaient en `teardown` avec des
`TypeError: Failed to fetch` qui ne venaient pas d'eux. Le registre d'erreurs était
global au module : une erreur tardive, émise par la page d'un test **précédent**
après la fermeture de son contexte, était comptée pour le test suivant. Windows
ferme les contextes plus lentement, d'où un rouge qui n'existait que là.

Ces deux tests se suivent et mesurent exactement ça.
"""

from __future__ import annotations

import pytest

pytestmark = pytest.mark.e2e

from .conftest import open_app  # noqa: E402


@pytest.mark.pageerror_ok("ce test provoque l'erreur, c'est son sujet")
def test_a_page_that_throws_after_its_context_closed(browser, server) -> None:
    context, page = open_app(browser, server)
    # L'erreur part 400 ms plus tard : le contexte est déjà fermé quand elle arrive.
    # Un nom qui n'existe pas : c'est la forme que la garde retient (« is not
    # defined »). Playwright ne rapporte que le message d'une erreur levée à la
    # main, donc `throw new ReferenceError("tardive")` ne serait pas reconnu.
    page.evaluate("() => setTimeout(() => { notDefinedAnywhere(); }, 400)")
    page.wait_for_timeout(700)  # l'erreur part APRÈS la fermeture
    context.close()


def test_the_next_test_is_not_blamed_for_it(browser, server) -> None:
    """Rien ne doit être imputé ici : l'erreur appartenait au test précédent."""
    context, page = open_app(browser, server)
    try:
        page.wait_for_timeout(600)  # laisse le temps à une erreur tardive d'arriver
        assert page.locator("#input").count() == 1
    finally:
        context.close()
