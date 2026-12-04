import logging

from hcdmap_server.config import load


def test_removed_keys_in_an_old_server_toml_are_ignored(tmp_path, caplog):
    path = tmp_path / "server.toml"
    path.write_text(
        '[fusion]\nmatch_window_s = 3.0\ncamera_offline_after_s = 30\n'
        '[state]\nsnapshot_path = "state/track.snapshot"\n'
    )
    with caplog.at_level(logging.WARNING):
        cfg = load(path)
    assert cfg.fusion.match_window_s == 3.0
    assert "camera_offline_after_s" in caplog.text
    assert "state" in caplog.text
