from defib.chain import Clock, open_text, seal_text

ME, THIEF = "5CcvEaLEcQVZ7pKDfWhmfiNik1fHzvveFkX539FWKLKfyhMk", "5F2Rw5sJ817wgAoGSQJuyUvCVC71NivhLbFstFBNamDoLRT1"
LINE = "3.8 | 2021-06-10 | mock pytest==5.4.2"


def test_open_what_was_sealed():
    assert open_text(ME, seal_text(ME, "alembic-1.6.5", LINE)) == ("alembic-1.6.5", LINE)


def test_stolen_envelope_has_the_wrong_name_inside():
    assert open_text(THIEF, seal_text(ME, "alembic-1.6.5", LINE)) is None


def test_garbage_is_ignored():
    for text in ("", "defib1", "hello world", "defib1 a b", "defib2 " + ME + " p " + LINE):
        assert open_text(ME, text) is None


def test_length_gives_nothing_away():
    assert len(seal_text(ME, "a-1", "3.8 | 2020-01-01 |")) == len(seal_text(ME, "alembic-1.6.5", LINE)) == 256


def test_rounds_cover_every_block_once():
    clock = Clock(100)
    assert [clock.round(b) for b in (0, 99, 100, 199, 200)] == [0, 0, 1, 1, 2]
    assert clock.closes(1) == 200 and clock.round(clock.closes(1) - 1) == 1
