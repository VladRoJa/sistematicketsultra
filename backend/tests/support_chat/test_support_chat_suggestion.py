from app.services.support_chat_suggestion import suggest_classification


PRINTER, NETWORK, CAMERA = 1, 2, 3
EXAMPLES = [
    (PRINTER, "Impresoras"), (NETWORK, "Internet y red"), (CAMERA, "Cámaras"),
    (PRINTER, "La impresora de recepción no saca tickets"),
    (PRINTER, "No imprime los recibos, luz roja"),
    (NETWORK, "Se cayó el internet en gerencia"),
    (NETWORK, "El wifi no conecta en recepción"),
    (CAMERA, "No se ven las camaras del área de pesas"),
]


def test_similar_words_accents_and_plurals():
    assert suggest_classification("no quiere imprimir", EXAMPLES) == PRINTER
    assert suggest_classification("INTERNET caído otra vez", EXAMPLES) == NETWORK
    assert suggest_classification("la cámara de pesas está negra", EXAMPLES) == CAMERA


def test_no_suggestion_without_clear_evidence():
    for text in ("", "Hola, buenas tardes", "???", "necesito cambiar mi contraseña",
                 "algo raro pasa en recepción"):
        assert suggest_classification(text, EXAMPLES) is None
    assert suggest_classification("no imprime", []) is None


def test_tie_between_categories_is_not_guessed():
    examples = [(PRINTER, "falla checador"), (NETWORK, "falla checador")]
    assert suggest_classification("falla checador", examples) is None
