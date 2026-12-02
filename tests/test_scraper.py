import datetime

from bs4 import BeautifulSoup

from app.scripts.scrape_unlp_courses import (
    extract_price, find_field_after_label, parse_bundles, parse_faq, parse_listed_dates, select_upcoming,
)


def soup(html):
    return BeautifulSoup(html, "html.parser")


def test_labelled_price_wins_over_add_ons():
    page = soup(
        "<p>Deelnameprijs € 695,-</p><p>De investering in deze training is €695,-</p>"
        "<p>De investering in dit coachpakket bedraagt €395,=</p>"
        "<p>Je kunt maximaal € 15.000,- aftrekken</p>"
    )
    assert extract_price(page) == "€ 695"


def test_page_with_several_products_has_no_single_price():
    page = soup("<p>Pakket A €3.000</p><p>Pakket B €5.990</p><p>Pakket C €11.400</p>")
    assert extract_price(page) is None


def test_single_amount_is_the_price():
    assert extract_price(soup("<p>Doe mee voor €2.750</p>")) == "€2.750"


def test_dates_listed_as_text_lines():
    page = soup(
        "<p>Aanmelden gratis NLP informatieavond</p>"
        "<p>Rotterdam, 13 oktober 2026 start om 19:30. Trainer: Nicolette van der Helm</p>"
        "<p>'s-Graveland, 15 januari 2027 start om 19:30. Trainer: Karin Prince</p>"
    )
    offers = parse_listed_dates(page)
    assert [(o["location"], o["start_date"], o["trainer"], o["start_time"]) for o in offers] == [
        ("Rotterdam", datetime.date(2026, 10, 13), "Nicolette van der Helm", "19:30"),
        ("'s-Graveland", datetime.date(2027, 1, 15), "Karin Prince", "19:30"),
    ]


def test_upcoming_dates_six_months_capped_with_minimum():
    today = datetime.date(2026, 10, 13)
    day = lambda n: {"start_date": today + datetime.timedelta(days=n)}

    assert select_upcoming([day(-5), day(1)], today) == [day(1)]
    assert len(select_upcoming([day(i) for i in range(25)], today)) == 20
    assert len(select_upcoming([day(1)] + [day(300 + i) for i in range(5)], today)) == 3


def test_offline_pages_are_recognised():
    from types import SimpleNamespace
    from app.scripts.scrape_unlp_courses import is_gone

    page = lambda status, url, redirected=False: SimpleNamespace(
        status_code=status, url=url, history=[object()] if redirected else []
    )
    assert is_gone(page(404, "https://unlp.nl/opleidingen/oud/"))
    assert is_gone(page(410, "https://unlp.nl/opleidingen/oud/"))
    assert is_gone(page(200, "https://unlp.nl/", redirected=True))
    # A renamed course page that redirects to its new address is still a course.
    assert not is_gone(page(200, "https://unlp.nl/opleidingen/nlp-coach/", redirected=True))
    assert not is_gone(page(200, "https://unlp.nl/opleidingen/nlp-coach/"))


def label_pair(label, value):
    # How Elementor renders a label/value pair: two sibling heading widgets.
    return (f'<div class="elementor-element"><div class="elementor-widget-container"><h5>{label}</h5></div></div>'
            f'<div class="elementor-element"><div class="elementor-widget-container"><h5>{value}</h5></div></div>')


def test_label_found_with_or_without_colon():
    page = soup("<div>" + label_pair("Vooropleiding:", "Familieopstellingen Verdieping")
                + label_pair("Opleidingsduur", "14 dagen") + "</div>")
    assert find_field_after_label(page, "Vooropleiding") == "Familieopstellingen Verdieping"
    assert find_field_after_label(page, "Opleidingsduur") == "14 dagen"
    assert find_field_after_label(page, "Certificering") is None


def test_bundle_packages_with_prices():
    page = soup(
        "<p>1.</p><p>Opleidingstraject Familieopstellingen (Basisopleiding + Verdiepingsopleiding)</p>"
        "<p>Voor wie verdieping zoekt.</p>"
        "<h3>1. Opleidingstraject Familieopstellingen</h3><p>Familieopstellingen basis</p><p>+</p>"
        "<p>Familieopstellingen verdieping</p><p>2 x 8 dagen</p><p>Basisopleiding Familieopstellingen</p>"
        "<p>Originele prijs: €3.800</p><p>Bundelprijs: €3.250</p>"
        "<h3>2. Opleidingstraject tot NLP Master Practitioner</h3><p>NLP Practitioner online</p><p>+</p>"
        "<p>NLP Master Pracitioner online</p><p>2x 16 avonden</p><p>Originele prijs: €3.590</p>"
        "<p>Bundelprijs €3.000</p>"
    )
    assert parse_bundles(page) == [
        "Opleidingstraject Familieopstellingen: Familieopstellingen basis + Familieopstellingen "
        "verdieping (2 x 8 dagen), bundelprijs €3.250 in plaats van €3.800",
        "Opleidingstraject tot NLP Master Practitioner: NLP Practitioner online + NLP Master "
        "Practitioner online (2x 16 avonden), bundelprijs €3.000 in plaats van €3.590",
    ]


def test_faq_read_from_structured_data():
    page = soup(
        '<script type="application/ld+json">{"@context":"https://schema.org","@graph":[{"@type":"WebPage"},'
        '{"@type":"FAQPage","mainEntity":[{"@type":"Question","name":"Hoe groot is de groep?",'
        '"acceptedAnswer":{"@type":"Answer","text":"<p>Maximaal <b>22</b> deelnemers. </p>"}},'
        '{"@type":"Question","name":"Leeg?","acceptedAnswer":{"text":""}}]}]}</script>'
        '<script type="application/ld+json">not json</script>'
    )
    assert parse_faq(page) == [{"vraag": "Hoe groot is de groep?", "antwoord": "Maximaal 22 deelnemers."}]
