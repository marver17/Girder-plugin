from diadema_trame.engine.lut import parse_freesurfer_lut


def test_parse_lut(tmp_path):
    f = tmp_path / "lut.txt"
    f.write_text("#No. Label Name: R G B A\n\n0   Unknown   0 0 0 0\n17  Left-Hippocampus  220 216 20  0\n")
    assert parse_freesurfer_lut(f) == {0: ("Unknown", (0, 0, 0)), 17: ("Left-Hippocampus", (220, 216, 20))}
