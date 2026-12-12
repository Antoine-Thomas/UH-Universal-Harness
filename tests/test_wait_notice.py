def test_a_full_card_is_named_in_the_wait_notice() -> None:
    """Mesuré le 12/12 : 120 s d'attente muette alors que la carte était pleine.

    « le modèle local charge ou réfléchit » est exact et inutile quand 0,6 Go
    libres empêchent toute allocation : la phrase doit nommer la mesure et l'action.
    """
    from uh.wait_notice import WaitNotice

    watcher = WaitNotice(
        model="lfm3:latest",
        kind="ollama",
        started=0.0,
        vram_free_gb=0.6,
        vram_total_gb=8.0,
    )

    sentence = watcher.sentence(30.0, 30.0)

    assert "0.6 Go libres sur 8" in sentence, sentence
    assert "Libérer la VRAM" in sentence, sentence


def test_a_roomy_card_adds_nothing_to_the_sentence() -> None:
    from uh.wait_notice import WaitNotice

    watcher = WaitNotice(
        model="lfm3:latest", kind="ollama", started=0.0, vram_free_gb=6.0, vram_total_gb=8.0
    )

    assert "Libérer la VRAM" not in watcher.sentence(30.0, 30.0)


def test_a_cloud_turn_never_talks_about_the_card() -> None:
    from uh.wait_notice import WaitNotice

    watcher = WaitNotice(
        model="deepseek-flash",
        kind="deepseek",
        started=0.0,
        vram_free_gb=0.4,
        vram_total_gb=8.0,
    )

    assert "carte" not in watcher.sentence(30.0, 30.0)
