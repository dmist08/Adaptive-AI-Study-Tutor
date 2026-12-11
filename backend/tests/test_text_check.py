from app.ingest.pdf_extractor import page_text_ok

ENGLISH = (
    "Light is a form of energy. When light falls on a polished surface, it is reflected back. "
    "The angle of incidence is equal to the angle of reflection, and the incident ray, the reflected "
    "ray and the normal all lie in the same plane."
)
GUJARATI = (
    "પ્રકાશ ઊર્જાનું એક સ્વરૂપ છે. જ્યારે પ્રકાશ લીસી સપાટી પર પડે છે ત્યારે તે પરાવર્તિત થાય છે. "
    "આપાતકોણ અને પરાવર્તનકોણ સમાન હોય છે."
)


def test_real_text_passes():
    assert page_text_ok(ENGLISH, "en")
    assert page_text_ok(GUJARATI, "gu")


def test_legacy_font_mojibake_fails():
    # Gujarati book set in a legacy (non-Unicode) font, and an English maths book with a custom encoding
    assert not page_text_ok("±ÞðäëØ-ÕßëÜåýÞ (ç_äìÔýÖ ±ëT²ìkë) " * 5, "gu")
    assert not page_text_ok("weäriweäsgâ äùÿ2QFI grùph2is2ù2line2pùrùllel2to2xEùxisF " * 5, "en")


def test_wrong_script_or_too_short_fails():
    assert not page_text_ok(ENGLISH, "gu")
    assert not page_text_ok(GUJARATI, "en")
    assert not page_text_ok("Fig. 3.10", "en")
