"""The state across synchronisations: a deadline missing from a read is kept, a submitted one
leaves what is to submit, a failed read changes nothing."""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from moodlebox.moodle import Deadline, MoodleUnavailableError
from moodlebox.service import State, sync

NOW = datetime(2026, 12, 19, 12, tzinfo=UTC)


def deadline(cmid: int, due: datetime, submitted: bool = False) -> Deadline:
    return Deadline(
        cmid=cmid,
        type="assign",
        title=f"Devoir {cmid}",
        course="Algèbre",
        url=f"https://moodle.example.org/mod/assign/view.php?id={cmid}",
        due=due,
        submitted=submitted,
    )


class Reads:
    """Moodle answering each read in turn (an exception: that read fails)."""

    def __init__(self, *reads: list[Deadline] | Exception) -> None:
        self.reads = list(reads)
        self.since: list[datetime] = []

    def deadlines(self, since: datetime) -> list[Deadline]:
        self.since.append(since)
        read = self.reads.pop(0)
        if isinstance(read, Exception):
            raise read
        return read


def test_missing_from_a_read_is_kept_and_a_submission_leaves_what_is_to_submit(
    tmp_path: Path,
) -> None:
    path = tmp_path / "state.json"
    soon, later = NOW + timedelta(days=2), NOW + timedelta(days=9)
    moodle = Reads(
        [deadline(1, soon), deadline(2, later)],
        [deadline(1, soon, submitted=True)],  # 2 missing: kept as it was
        [deadline(1, soon), deadline(2, later + timedelta(days=3))],  # reopened, extended
    )
    sync(moodle, path, NOW)
    assert moodle.since == [NOW - timedelta(days=30)]
    state = State.load(path)
    assert [d.cmid for d in state.pending()] == [1, 2]
    assert state.synced == NOW

    sync(moodle, path, NOW + timedelta(minutes=15))
    state = State.load(path)
    assert sorted(state.deadlines) == [1, 2]
    assert [d.cmid for d in state.pending()] == [2]

    sync(moodle, path, NOW + timedelta(minutes=30))
    state = State.load(path)
    assert [(d.cmid, d.due) for d in state.pending()] == [
        (1, soon),
        (2, later + timedelta(days=3)),
    ]


def test_a_deadline_leaves_the_state_30_days_after_its_time(tmp_path: Path) -> None:
    path = tmp_path / "state.json"
    old = NOW - timedelta(days=29)
    sync(Reads([deadline(1, old)], []), path, NOW)
    assert sorted(State.load(path).deadlines) == [1]
    sync(Reads([]), path, NOW + timedelta(days=2))
    assert State.load(path).deadlines == {}


def test_a_failed_read_changes_nothing(tmp_path: Path) -> None:
    path = tmp_path / "state.json"
    sync(Reads([deadline(1, NOW + timedelta(days=1))]), path, NOW)
    before = path.read_bytes()
    with pytest.raises(MoodleUnavailableError):
        sync(Reads(MoodleUnavailableError("HTTP 503")), path, NOW + timedelta(minutes=15))
    assert path.read_bytes() == before


def test_a_state_file_with_former_keys_still_loads(tmp_path: Path) -> None:
    """moodlebox 0.4 kept a quiz's opening date (``opens``) and the tasks sent to Tempo
    (``tempo``): ignored, dropped at the next save."""
    path = tmp_path / "state.json"
    old = deadline(1, NOW + timedelta(days=1)).model_dump(mode="json")
    tasks = {"1": {"external_id": "moodle:1"}}
    path.write_text(json.dumps({"deadlines": {"1": {**old, "opens": None}}, "tempo": tasks}))
    assert State.load(path).deadlines == {1: deadline(1, NOW + timedelta(days=1))}
    sync(Reads([deadline(2, NOW + timedelta(days=2))]), path, NOW)
    assert sorted(State.load(path).deadlines) == [1, 2]
    assert "tempo" not in path.read_text()
    assert "opens" not in path.read_text()


def test_the_lookback_is_a_setting(tmp_path: Path) -> None:
    path = tmp_path / "state.json"
    reads = Reads([deadline(1, NOW - timedelta(days=2)), deadline(2, NOW - timedelta(days=1))])
    sync(reads, path, NOW, timedelta(days=1))
    assert sorted(State.load(path).deadlines) == [2]  # due exactly a day ago: still kept
    assert reads.since == [NOW - timedelta(days=1)]
