from datetime import date, datetime, timezone
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import app.admin as admin
import app.main as main
import app.stats as stats
from app.rate_limit import RateLimiter
from app.summarize import summarize_conversation

STATS = {
    "totals": {"opened": 12, "conversations": 8, "questions": 30, "median_questions": 2.5, "leads": 2,
               "unlabelled": 3, "last_used": datetime(2026, 11, 3, 9, 0, tzinfo=timezone.utc),
               "first_seen": datetime(2026, 10, 1, tzinfo=timezone.utc)},
    "weekly": [{"week": date(2026, 10, 19), "conversations": 1, "opened": 2},
               {"week": date(2026, 11, 2), "conversations": 7, "opened": 10}],
    "topics": [{"topic": "prijs", "n": 4}, {"topic": "data_locatie", "n": 2}],
    "groups": [{"group": "Praktische vragen", "n": 5}, {"group": "Opleiding kiezen", "n": 0}],
    "steps": [{"step": "advice_call", "n": 3}],
    "courses": [{"course": "<b>NLP Practitioner</b>", "n": 5}],
    "contact": {"asked": 4, "lead": 1, "advice_button": 2, "neither": 1, "human_button": 3},
}


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("STATS_PASSWORD", "cijfers")
    monkeypatch.setenv("ADMIN_PASSWORD", "geheim")
    periods = []
    monkeypatch.setattr(stats, "usage_stats", lambda _db, days, groups: periods.append(days) or STATS)
    monkeypatch.setattr(admin, "login_limiter", RateLimiter(max_requests=100, window_seconds=60))
    client = TestClient(main.app, base_url="https://testserver", follow_redirects=False)
    client.periods = periods
    return client


def login(client, password="cijfers"):
    return client.post("/stats/login", data={"username": "unlp", "password": password, "next": "/stats"})


def test_stats_disabled_without_password(monkeypatch):
    monkeypatch.delenv("STATS_PASSWORD", raising=False)
    assert TestClient(main.app, follow_redirects=False).get("/stats").status_code == 404


def test_stats_requires_its_own_login(client):
    assert client.get("/stats").headers["location"] == "/stats/login?next=/stats"
    assert login(client, password="geheim").status_code == 401  # the admin password doesn't work here
    assert login(client).headers["location"] == "/stats"
    assert client.get("/admin").status_code == 303  # and a stats login doesn't open /admin


def test_stats_page_shows_totals_topics_and_weeks(client):
    login(client)
    res = client.get("/stats")
    assert res.status_code == 200 and res.headers["cache-control"] == "no-store"
    assert client.periods == [90]  # default period
    text = res.text
    assert "Praktische vragen" in text and "5 · 62%" in text  # theme, counted once per conversation
    assert "Prijs en financiering" in text and "4 · 50%" in text  # its topics underneath
    assert "Adviesgesprek" in text and "mediaan 2,5 per gesprek" in text
    assert "3 gesprekken hebben nog geen onderwerp" in text
    assert "1 gesprek · 2 geopend" in text and "week van 26-10-2026" in text  # empty week filled in
    assert "<b>NLP Practitioner</b>" not in text  # escaped
    assert "4 gesprekken waarin de bezoeker een mens wilde spreken" in text
    assert "Knop voor een adviesgesprek gekregen" in text and "2 · 50%" in text
    assert "3 daarvan begonnen via de knop" in text


def test_stats_period_choice(client):
    login(client)
    client.get("/stats?periode=alles")
    client.get("/stats?periode=onzin")
    assert client.periods == [None, 90]


def test_summary_keeps_only_known_topics():
    reply = SimpleNamespace(stop_reason="end_turn", content=[SimpleNamespace(type="text", text=(
        '{"summary": "s", "recommended_course": "", "recommended_step": "none", "persona_guess": "p",'
        ' "topics": ["prijs", "verzonnen", "prijs", "coach_worden", "trainers", "inschrijven"]}'
    ))])
    claude = SimpleNamespace(messages=SimpleNamespace(create=lambda **kw: reply))
    result = summarize_conversation(claude, "model", [{"role": "user", "content": "hoi"}], [])
    assert result["topics"] == ["prijs", "coach_worden", "trainers"]


def test_every_topic_in_exactly_one_theme():
    from app.summarize import TOPIC_GROUPS, TOPICS
    grouped = [key for keys in TOPIC_GROUPS.values() for key in keys]
    assert sorted(grouped) == sorted(TOPICS)


def test_topic_report_resolves_topics_and_themes_and_trims_replies():
    from app.scripts.topic_report import MAX_REPLY_CHARS, condense, resolve
    assert resolve("coach_worden")[1] == ["coach_worden"]
    assert resolve("Coach of trainer worden")[1] == ["coach_worden"]
    assert resolve("Praktische vragen")[1] == ["data_locatie", "prijs", "certificering", "trainers"]
    with pytest.raises(SystemExit):
        resolve("onbekend")
    text = condense([{"role": "user", "content": "Hoe word ik coach?"},
                     {"role": "assistant", "content": "x" * (MAX_REPLY_CHARS + 50)}])
    assert text.startswith("Bezoeker: Hoe word ik coach?\nStudiekompas: xxx") and text.endswith("[...]")


def test_statistics_start_at_launch(client, monkeypatch):
    from datetime import date
    from app.storage import live_since
    assert live_since() == date(2026, 10, 12)
    login(client)
    assert "Vanaf de livegang op 12-10-2026" in client.get("/stats").text
    monkeypatch.setenv("STATS_LIVE_SINCE", "2026-11-01")
    assert live_since() == date(2026, 11, 1)


def test_question_export_writes_csv_per_theme(monkeypatch, capsys):
    import csv
    import io
    import json
    from types import SimpleNamespace
    from app.scripts import topic_report

    seen = []

    def transcripts(_db, keys, days, limit):
        seen.append((keys, days))
        if keys == topic_report.TOPIC_GROUPS["Praktische vragen"]:
            return [[{"role": "user", "content": "Wat kost de Practitioner?"}]] * 3
        return []

    class Stream:
        def __init__(self, **kwargs):
            self.kwargs = kwargs
        def __enter__(self):
            return self
        def __exit__(self, *exc):
            return False
        def get_final_message(self):
            assert '<gesprek nr="3">' in self.kwargs["messages"][0]["content"]
            vragen = [
                {"vraag": "Kan ik in termijnen betalen?", "aantal_gesprekken": 1,
                 "beantwoord": "nee", "toelichting": "Geen info over termijnen."},
                {"vraag": "Wat kost de Practitioner?", "aantal_gesprekken": 3,
                 "beantwoord": "ja", "toelichting": "genegeerd"},
            ]
            return SimpleNamespace(content=[SimpleNamespace(type="text", text=json.dumps({"vragen": vragen}))])

    monkeypatch.setattr(topic_report, "topic_transcripts", transcripts)
    monkeypatch.setattr(topic_report.claude.messages, "stream", lambda **kw: Stream(**kw))
    topic_report.export()

    out, err = capsys.readouterr()
    rows = list(csv.reader(io.StringIO(out)))
    assert rows[0] == topic_report.EXPORT_COLUMNS
    assert rows[1:] == [
        ["Praktische vragen", "Wat kost de Practitioner?", "3", "3", "ja", ""],
        ["Praktische vragen", "Kan ik in termijnen betalen?", "1", "3", "nee", "Geen info over termijnen."],
    ]
    assert len(seen) == len(topic_report.TOPIC_GROUPS) and all(days is None for _, days in seen)
    assert "Praktische vragen: 3 conversations" in err


def test_contact_markers_match_widget_and_prompt():
    from pathlib import Path
    from app.prompts import ADVICE_CALL_BUTTON
    from app.storage import ADVICE_CALL_URL, HUMAN_BUTTON_MESSAGE
    assert ADVICE_CALL_URL in ADVICE_CALL_BUTTON
    widget = Path(__file__).parent.parent.joinpath("frontend", "widget.js").read_text()
    assert f'"{HUMAN_BUTTON_MESSAGE}"' in widget
