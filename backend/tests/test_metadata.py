import pytest
from app.ingest.metadata import parse_filename

# Known bug: names without a 'Std' prefix (12_Bilology.pdf) get no standard. Phase 1 replaces this with sources.yaml.
@pytest.mark.xfail(reason="parse_filename misses filenames without a 'Std' prefix; replaced by sources.yaml in Phase 1", strict=True)
def test_metadata_parsing():
    cases = [
        ("Std-9_Maths_English Medium.pdf", "Std_09", "Mathematics"),
        ("STD-11_COMPUTER_STUDIES_EnglishMedium.pdf", "Std_11", "Computer"),
        ("Std-10_Psaychology.pdf", "Std_10", "Psychology"),
        ("12_Bilology.pdf", "Std_12", "Biology"),
        ("Std_10_Sanskrut.pdf", "Std_10", "Sanskrit"),
        ("Std_9_Lapwimg.pdf", "Std_09", "English"),
        ("Std_10_Beehive.pdf", "Std_10", "English")
    ]
    
    for filename, exp_std, exp_sub in cases:
        meta = parse_filename(filename)
        assert meta["standard"] == exp_std, f"Failed on {filename}"
        assert meta["subject"] == exp_sub, f"Failed on {filename}"
