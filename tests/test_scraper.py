import datetime

from bs4 import BeautifulSoup

from app.scripts.scrape_unlp_courses import (
    extract_price, find_field_after_label, page_text, parse_bundles, parse_card_offers, parse_faq,
    parse_listed_dates, select_upcoming,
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


def accordion_item(title, body):
    return (f'<details class="e-n-accordion-item"><summary><div class="e-n-accordion-item-title-text"> {title} '
            f'</div></summary><div role="region">{body}</div></details>')


def card(heading, price, href, planning="", trainer=""):
    return (
        f'<div class="card"><h3 class="elementor-heading-title">{heading}</h3>'
        "<span class=\"elementor-heading-title\">'s-Graveland (Hilversum)</span>"
        f'<div class="e-n-accordion">{accordion_item("Planning", planning)}{accordion_item("Trainer", trainer)}</div>'
        f'<h3 class="elementor-heading-title">{price}</h3>'
        f'<a class="elementor-button" href="{href}">Schrijf je in</a></div>'
    )


def test_dates_read_from_hand_built_cards():
    page = soup(
        card("Titel", "€2.995", "#", "<p>Lorem ipsum</p>")
        + card("NLP Trainersopleiding met NOBTRA accreditatie - start 18 januari 2027", "€4.750",
               "https://unlp.plugandpay.nl/checkout/trainers-18-01-2027",
               "<p>ma 18 januari 2027</p><p>di 19 januari 2027</p><p>woe 20 januari 2027</p>",
               "<p>Alex Vaassen </p>")
        + card("Certificeringstraject - start 17 december 2026", "€1.650",
               "https://unlp.plugandpay.nl/checkout/cert-17-12-2026",
               "<p>do 17 december 2026</p><p>ma 5 april 2027 (praktijkexamen)</p>")
    )
    offers = parse_card_offers(page)
    assert [(o["start_date"], o["variant"], o["price"], o["trainer"]) for o in offers] == [
        (datetime.date(2027, 1, 18), "NLP Trainersopleiding met NOBTRA accreditatie", 4750, "Alex Vaassen"),
        (datetime.date(2026, 12, 17), "Certificeringstraject", 1650, None),
    ]
    assert offers[0]["location"] == "'s-Graveland (Hilversum)"
    assert offers[0]["enrollment_url"] == "https://unlp.plugandpay.nl/checkout/trainers-18-01-2027"
    assert offers[0]["lesdagen"] == ["maandag", "dinsdag", "woensdag"]
    assert offers[1]["lesdagen"] == ["maandag", "donderdag"]


def test_visible_faq_wins_over_outdated_structured_data():
    page = soup(
        '<script type="application/ld+json">{"@type":"FAQPage","mainEntity":[{"name":"Hoe oud?",'
        '"acceptedAnswer":{"text":"Tussen de 17 en 21 jaar."}}]}</script>'
        '<div class="e-n-accordion">' + accordion_item("Planning", "ma 18 januari 2027") + "</div>"
        '<h2>Veelgestelde vragen</h2>'
        '<div class="e-n-accordion">' + accordion_item("Hoe oud?", "<p>Tussen de 16 en 21 jaar.</p>") + "</div>"
        '<div class="e-n-accordion">' + accordion_item("Lunch?", "<p>Ja.</p>") + "</div>"
    )
    assert parse_faq(page) == [
        {"vraag": "Hoe oud?", "antwoord": "Tussen de 16 en 21 jaar."},
        {"vraag": "Lunch?", "antwoord": "Ja."},
    ]


def test_general_faq_page_and_subsidy_text():
    page = soup(
        '<div class="accordion-section__item"><button class="accordion">Vergoedt het UWV?</button>'
        '<div class="panel"><p>Wij hebben een scholingsovereenkomst met het UWV.</p></div></div>'
    )
    assert parse_faq(page) == [{"vraag": "Vergoedt het UWV?", "antwoord": "Wij hebben een scholingsovereenkomst met het UWV."}]
    subsidy = soup('<div id="primary"><h4>UWV</h4><p>UNLP is partner van het UWV.</p>'
                   "<p>Schrijf je in voor onze nieuwsbrief</p><p>Voornaam</p></div>")
    assert page_text(subsidy) == "UWV UNLP is partner van het UWV."
