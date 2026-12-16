from app.course_links import link_course_names
from app.main import trim_history
from app.rate_limit import RateLimiter

COURSES = [
    {"name": "NLP Practitioner", "url": "https://unlp.nl/practitioner"},
    {"name": "NLP Practitioner Intensief", "url": "https://unlp.nl/intensief"},
    {"name": "Systemisch Coachen", "url": "https://unlp.nl/systemisch"},
    {"name": "Teamcoaching", "url": None},
]


def test_every_mentioned_course_is_linked():
    text = "Je kunt kiezen tussen de NLP Practitioner en Systemisch Coachen."
    assert link_course_names(text, COURSES) == (
        "Je kunt kiezen tussen de [NLP Practitioner](https://unlp.nl/practitioner) "
        "en [Systemisch Coachen](https://unlp.nl/systemisch)."
    )


def test_longest_course_name_wins():
    text = "De NLP Practitioner Intensief duurt korter."
    assert link_course_names(text, COURSES) == (
        "De [NLP Practitioner Intensief](https://unlp.nl/intensief) duurt korter."
    )


def test_course_linked_once_and_case_kept():
    text = "De nlp practitioner is fijn. Na de NLP Practitioner kun je verder."
    linked = link_course_names(text, COURSES)
    assert linked.count("](https://unlp.nl/practitioner)") == 1
    assert linked.startswith("De [nlp practitioner](")


def test_existing_links_and_courses_without_url_are_left_alone():
    text = (
        "Bij Teamcoaching of de NLP Practitioner kun je je inschrijven.\n\n"
        "[Inschrijven voor NLP Practitioner](https://unlp.nl/checkout/1)"
    )
    linked = link_course_names(text, COURSES)
    assert "[Teamcoaching]" not in linked
    assert linked.endswith("[Inschrijven voor NLP Practitioner](https://unlp.nl/checkout/1)")
    assert "[NLP Practitioner](https://unlp.nl/practitioner)" in linked


def test_course_already_linked_by_model_is_not_linked_twice():
    text = "Lees over de [NLP Practitioner](https://unlp.nl/practitioner). De NLP Practitioner duurt 7 dagen."
    assert link_course_names(text, COURSES).count("](https://unlp.nl/practitioner)") == 1


def test_certificate_names_and_quoted_labels_are_not_linked():
    text = (
        'Bij de online variant staat als certificering: NLP Practitioner (ABNLP). '
        'Bij de andere staat "NLP Practitioner". De NLP Practitioner duurt 15 dagen.'
    )
    linked = link_course_names(text, COURSES)
    assert "certificering: NLP Practitioner (ABNLP)" in linked
    assert '"NLP Practitioner"' in linked
    # The first mention that really means the course gets the link.
    assert linked.endswith("De [NLP Practitioner](https://unlp.nl/practitioner) duurt 15 dagen.")


def test_trim_history_keeps_recent_turns_and_starts_with_user():
    history = []
    for i in range(10):
        history.append({"role": "user", "content": f"u{i}"})
        history.append({"role": "assistant", "content": f"a{i}"})
    history.append({"role": "user", "content": "latest"})

    trimmed = trim_history(history, 6)

    assert trimmed[0]["role"] == "user"
    assert trimmed[-1]["content"] == "latest"
    assert len(trimmed) <= 6


def test_rate_limiter_blocks_after_limit_and_recovers_after_window():
    limiter = RateLimiter(max_requests=2, window_seconds=60)
    assert limiter.allow("ip", now=0)
    assert limiter.allow("ip", now=1)
    assert not limiter.allow("ip", now=2)
    assert limiter.allow("other-ip", now=2)
    assert limiter.allow("ip", now=61)


def test_prices_are_listed_per_variant():
    from app.course_data import summarize_prices
    offers = [
        {"variant": "Practitioner Intensief (8 dagen)", "price": 2750},
        {"variant": "NLP Practitioner (15 dagen)", "price": 2995},
        {"variant": "Inclusief:", "price": 2995},
        {"variant": "NLP Practitioner Online (15 avonden)", "price": 1795},
    ]
    assert summarize_prices(offers) == (
        "NLP Practitioner Online (15 avonden): € 1795; Practitioner Intensief (8 dagen): € 2750; "
        "NLP Practitioner (15 dagen): € 2995; andere data (zie prijs per datum): € 2995"
    )
    assert summarize_prices([{"variant": "Inclusief:", "price": 1099}]) == "€ 1099"
    assert summarize_prices([]) is None


def test_every_option_in_a_variant_list_is_linked():
    courses = [
        {"name": "NLP Practitioner", "url": "https://unlp.nl/practitioner"},
        {"name": "NLP Practitioner Intensief", "url": "https://unlp.nl/intensief"},
        {"name": "NLP Practitioner Online", "url": "https://unlp.nl/online"},
    ]
    text = (
        "De NLP Practitioner heeft meerdere varianten, elk met een eigen prijs:\n\n"
        "NLP Practitioner Online (15 avonden): € 1795\n"
        "Practitioner Intensief (8 dagen): € 2750\n"
        "NLP Practitioner (15 dagen): € 2995"
    )
    assert link_course_names(text, courses).split("\n") == [
        "De [NLP Practitioner](https://unlp.nl/practitioner) heeft meerdere varianten, elk met een eigen prijs:",
        "",
        "[NLP Practitioner Online](https://unlp.nl/online) (15 avonden): € 1795",
        "[Practitioner Intensief](https://unlp.nl/intensief) (8 dagen): € 2750",
        "[NLP Practitioner](https://unlp.nl/practitioner) (15 dagen): € 2995",
    ]


def test_everyday_phrases_are_not_mistaken_for_courses():
    courses = [{"name": "NLP voor Jongeren", "url": "https://unlp.nl/jongeren"}]
    assert link_course_names("We hebben ook trainingen voor jongeren.", courses) == (
        "We hebben ook trainingen voor jongeren."
    )
    assert "[NLP voor Jongeren](" in link_course_names("Bekijk NLP voor Jongeren.", courses)


def test_courses_without_dates_are_marked():
    from app.prompts import format_courses_block
    block = format_courses_block([
        {"name": "Festival", "category": "Events", "level": "Beginner", "prerequisites": None,
         "description": "Een dag vol workshops.", "price": None, "upcoming_schedule": None},
        {"name": "NLP Practitioner", "category": "NLP", "level": "Beginner", "prerequisites": None,
         "description": "Basis.", "price": 2995, "upcoming_schedule": "zaterdag 31 oktober 2026 ('s-Graveland)"},
    ])
    assert "eerstvolgende data: geen geplande data" in block
    assert "eerstvolgende data: zaterdag 31 oktober 2026" in block


def test_prompt_includes_background_about_unlp():
    from app.prompts import build_system_prompt
    prompt = build_system_prompt([])
    assert "## Over UNLP" in prompt
    assert "Vincent van der Burg" in prompt and "Marcel Meijlink" in prompt


def test_whatsapp_offered_next_to_email():
    import app.main as main
    from app.prompts import WHATSAPP_BUTTON, build_system_prompt
    assert WHATSAPP_BUTTON.startswith("[Stuur ons een WhatsApp](https://wa.me/31202615383?text=")
    for lead_capture in (False, True):
        prompt = build_system_prompt([], lead_capture=lead_capture)
        assert WHATSAPP_BUTTON in prompt and "mailto:info@unlp.nl" in prompt
    for reply in (main.REFUSAL_REPLY, main.CONTACT_FALLBACK_REPLY):
        assert reply.endswith("\n" + WHATSAPP_BUTTON)  # a button on its own line


def test_advice_call_can_be_booked():
    from app.prompts import ADVICE_CALL_BUTTON, build_system_prompt
    assert ADVICE_CALL_BUTTON == "[Plan een gratis adviesgesprek](https://unlp.nl/adviesgesprek-aanvragen/)"
    for lead_capture in (False, True):
        prompt = build_system_prompt([], lead_capture=lead_capture)
        assert "\n" + ADVICE_CALL_BUTTON + "\n" in prompt  # a button on its own line
        assert "zelf een moment in de agenda van een groeicoach" in " ".join(prompt.split())


def test_no_double_contact_after_booking_an_advice_call():
    from app.prompts import build_system_prompt
    from app.summarize import SUMMARY_SCHEMA
    prompt = " ".join(build_system_prompt([], lead_capture=True).split())
    assert "bied dan niet ook aan om de gegevens door te geven" in prompt
    assert "adviesgesprek" in SUMMARY_SCHEMA["properties"]["summary"]["description"]


def test_request_for_a_person_gets_all_routes_at_once():
    from app.prompts import build_system_prompt
    prompt = " ".join(build_system_prompt([], lead_capture=True).split())
    assert "Vraagt een bezoeker om een mens te spreken, ook als dat het eerste bericht is" in prompt
    assert "niet live kunt doorverbinden" in prompt


def test_general_questions_looked_up_in_general_faq():
    from app.faq import COURSE_FAQ_TOOL, GENERAL_FAQ
    from app.prompts import build_system_prompt
    for lead_capture in (False, True):
        prompt = " ".join(build_system_prompt([], lead_capture=lead_capture).split())
        assert f'roep course_faq aan met de naam "{GENERAL_FAQ}"' in prompt
    assert "UWV" in COURSE_FAQ_TOOL["description"]


def test_course_duration_shown_to_advisor():
    from app.prompts import format_courses_block
    course = {"name": "Systemisch Opsteller", "category": "Systemisch", "level": "Gevorderd",
              "prerequisites": "Familieopstellingen Verdieping", "description": "Opleiding.",
              "price": 3450, "duration": "14 dagen", "upcoming_schedule": None,
              "certification": None, "url": None}
    block = format_courses_block([course])
    assert "vereisten: Familieopstellingen Verdieping" in block and "duur: 14 dagen" in block


def test_faq_availability_shown_and_results_formatted():
    from app.faq import faq_result
    from app.prompts import build_system_prompt, format_courses_block
    course = {"name": "Systemisch Opsteller", "category": "Systemisch", "level": "Gevorderd",
              "prerequisites": None, "description": "Opleiding.", "price": None,
              "upcoming_schedule": None, "certification": None, "url": None, "faq_count": 11}
    assert "veelgestelde vragen: 11 (op te vragen met course_faq)" in format_courses_block([course])
    assert "course_faq" in build_system_prompt([])
    assert faq_result("X", None)[1] is True
    assert faq_result("X", []) == ("Bij X staan geen veelgestelde vragen op de website.", False)
    assert faq_result("X", [{"vraag": "V?", "antwoord": "A."}]) == ("Vraag: V?\nAntwoord: A.", False)


def test_answers_from_unlp_in_prompt():
    from app.prompts import build_system_prompt
    prompt = " ".join(build_system_prompt([]).split())
    assert "## Antwoorden van UNLP" in prompt
    assert "Er is geen verplichte wachttijd" in prompt
    assert "bij een ander instituut gevolgd" in prompt


def test_reviewing_is_looked_up_per_course():
    from app.faq import COURSE_FAQ_TOOL
    from app.prompts import build_system_prompt
    prompt = " ".join(build_system_prompt([]).split())
    assert "Reviewen betekent bij UNLP een opleiding die je al gevolgd hebt nog een keer volgen" in prompt
    assert "reviewen" in COURSE_FAQ_TOOL["description"]
