"""
Scrape course data directly from UNLP's own public website.

Since the site renders live Carta Online data via a WordPress plugin (no
login or API key needed to read it — it's just a public page), this reads
the same information a visitor sees, structures it, and feeds it into the
existing ingestion pipeline.

Usage:
    python -m app.scripts.scrape_unlp_courses            # scrape + print only
    python -m app.scripts.scrape_unlp_courses --ingest    # scrape + write to DB

Three kinds of data are extracted per course:
  1. General course info (name, prerequisites, description, duration,
     certification, a representative price) — via Elementor widget parsing.
  2. Scheduled offers (date, location, trainer, price, enrollment link,
     availability status, day-of-week pattern) — via Carta's own
     `co-offer-*` markup, which is a separate, repeating block per course
     (one course can have many scheduled instances).
"""

import argparse
import datetime
import json
from collections import Counter
import re
import time
from urllib.parse import urlparse

import requests
from bs4 import BeautifulSoup
from dotenv import load_dotenv

from app.course_data import clean_variant, format_price
from app.faq import GENERAL_FAQ

load_dotenv()

HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; StudiekompasBot/1.0; internal course sync)"
}

DUTCH_MONTHS = {
    "januari": 1, "februari": 2, "maart": 3, "april": 4, "mei": 5, "juni": 6,
    "juli": 7, "augustus": 8, "september": 9, "oktober": 10, "november": 11, "december": 12,
}

DUTCH_WEEKDAYS = {
    0: "maandag", 1: "dinsdag", 2: "woensdag", 3: "donderdag",
    4: "vrijdag", 5: "zaterdag", 6: "zondag",
}

WEEKDAY_ABBREV_ORDER = {"ma": 0, "di": 1, "wo": 2, "do": 3, "vr": 4, "za": 5, "zo": 6}
WEEKDAY_ABBREV_FULL = {
    "ma": "maandag", "di": "dinsdag", "wo": "woensdag", "do": "donderdag",
    "vr": "vrijdag", "za": "zaterdag", "zo": "zondag",
}

COURSE_URLS = {
    "NLP": [
        ("NLP Introductiedag", "https://unlp.nl/opleidingen/nlp-introductiedag/"),
        ("NLP Practitioner", "https://unlp.nl/opleidingen/nlp-practitioner-opleiding/"),
        ("NLP Practitioner Intensief", "https://unlp.nl/opleidingen/nlp-practitioner-intensief-opleiding/"),
        ("NLP Practitioner Zomer Intensief", "https://unlp.nl/opleidingen/nlp-zomer-practitioner-intensief/"),
        ("NLP Practitioner Online", "https://unlp.nl/opleidingen/nlp-practitioner-online/"),
        ("NLP Practitioner Curacao", "https://unlp.nl/opleidingen/nlp-practitioner-intensief-curacao/"),
        ("NLP Practitioner Intensive (English)", "https://unlp.nl/opleidingen/nlp-practitioner-opleiding-english/"),
        ("NLP Master Practitioner", "https://unlp.nl/opleidingen/nlp-master-practitioner-opleiding/"),
        ("NLP Master Practitioner Intensief", "https://unlp.nl/opleidingen/nlp-master-practitioner-intensief/"),
        ("NLP Master Practitioner Online", "https://unlp.nl/opleidingen/nlp-master-practitioner-online/"),
        ("NLP Trainersopleiding", "https://unlp.nl/opleidingen/nlp-trainers-opleiding/"),
        ("NLP voor Jongeren", "https://unlp.nl/opleidingen/3-daagse-training-nlp-voor-jongeren/"),
        ("NLP Practitioner Intensief Gent", "https://unlp.nl/opleidingen/nlp-practitioner-intensief-gent/"),
    ],
    "Systemisch": [
        ("Systemisch Coachen", "https://unlp.nl/opleidingen/systemisch-coachen-opleiding/"),
        ("Familieopstellingen Basisopleiding", "https://unlp.nl/opleidingen/basisopleiding-familieopstellingen/"),
        ("Familieopstellingen Verdiepingsopleiding", "https://unlp.nl/opleidingen/verdiepingsopleiding-familieopstellingen/"),
        ("Systemisch Opsteller", "https://unlp.nl/opleidingen/systemisch-opsteller/"),
        ("Stephan Hausner Workshop", "https://unlp.nl/opleidingen/stephan-hausner/"),
        ("Systemisch Werk in Organisaties", "https://unlp.nl/opleidingen/opleiding-systemisch-werk-in-organisaties/"),
        ("Samengestelde gezinnen en patchwork", "https://unlp.nl/opleidingen/workshop-samengestelde-systemen-stiefgezinnen-en-patchwork-families/"),
        ("Familieopstellingen avond", "https://unlp.nl/opleidingen/familieopstellingen-avond/"),
        ("Workshop Organisatieopstellingen", "https://unlp.nl/opleidingen/1-daagse-introductie-in-systemisch-werk-in-organisaties/"),
    ],
    "Coaching": [
        ("Stress en Burn-out Coachopleiding", "https://unlp.nl/opleidingen/stress-en-burn-out-coach/"),
        ("Post-HBO Coachopleiding", "https://unlp.nl/opleidingen/post-hbo-coach/"),
        ("Teamcoaching", "https://unlp.nl/opleidingen/post-hbo-opleiding-teamcoaching/"),
        ("Leiderschaps- en Executive Coaching", "https://unlp.nl/opleidingen/post-hbo-opleiding-leiderschaps-en-executive-coaching/"),
        ("Provocatief Coachen", "https://unlp.nl/opleidingen/2-daagse-provocatief-coachen/"),
        ("3-daagse Coachopleiding", "https://unlp.nl/opleidingen/3-daagse-nlp-coachopleiding/"),
        ("2-daagse opleiding Neurocoach", "https://unlp.nl/opleidingen/2-daagse-opleiding-neurocoach/"),
        ("Lichaamsgericht Coachen", "https://unlp.nl/opleidingen/4-daagse-lichaamsgericht-coachen-met-nlp/"),
        ("NLP Coach opleiding met NOBCO accreditatie", "https://unlp.nl/opleidingen/nlp-coach/"),
    ],
    "Zakelijke trainingen": [
        # The site also has /authentiek-presenteren-2/: the same training and
        # date with less information, which made the advisor contradict itself
        # about the number of days. Only the full page is scraped.
        ("Authentiek Presenteren", "https://unlp.nl/opleidingen/authentiek-presenteren/"),
    ],
    "Online": [
        ("NLP Practitioner Online", "https://unlp.nl/opleidingen/nlp-practitioner-online/"),
        ("NLP Master Practitioner Online", "https://unlp.nl/opleidingen/nlp-master-practitioner-online/"),
        ("Online Mindfulness Training", "https://unlp.nl/opleidingen/mindfulness-training-online/"),
        ("Emotional Freedom Techniques Online", "https://unlp.nl/opleidingen/eft-online-training/"),
        ("NLP Advanced - video modules", "https://unlp.nl/opleidingen/nlp-advanced-video-modules/"),
        ("NLP Essentials - video modules", "https://unlp.nl/opleidingen/nlp-essentials-video-modules/"),
    ],
    "Workshops & Events": [
        ("Coachend Leidinggeven", "https://unlp.nl/opleidingen/coachend-leidinggeven-met-nlp-2/"),
        ("Effectief Communiceren op de Werkvloer", "https://unlp.nl/opleidingen/effectief-communiceren-op-de-werkvloer/"),
        ("Transactionele Analyse", "https://unlp.nl/opleidingen/2-daagse-transactionele-analyse/"),
        ("Overdurfian Hypnotic Coaching", "https://unlp.nl/opleidingen/overdurfian-hypnotic-coaching/"),
        ("Hypno-Coaching", "https://unlp.nl/opleidingen/hypno-coaching/"),
        ("Hypno-Coaching Verdieping", "https://unlp.nl/opleidingen/hypno-coaching-verdieping/"),
        ("Training Adem voor coaches", "https://unlp.nl/opleidingen/training-adem-voor-coaches/"),
        ("Polyvagaal in de Praktijk", "https://unlp.nl/opleidingen/1-daagse-polyvagaal-in-de-praktijk/"),
        ("De Kracht van je Schaduw", "https://unlp.nl/opleidingen/2-daagse-opleiding-de-kracht-van-je-schaduw/"),
        ("Ontdek je Vrouwelijke Kracht", "https://unlp.nl/opleidingen/training-ontdek-je-vrouwelijke-kracht/"),
        ("1-daagse Feedback Geven & Ontvangen", "https://unlp.nl/opleidingen/1-daagse-feedback-geven-ontvangen-met-nlp/"),
        ("2-daagse Geweldloze Communicatie", "https://unlp.nl/opleidingen/geweldloze-communicatie-2-daagse-training/"),
        ("New Code Training", "https://unlp.nl/opleidingen/nlp-new-code-training/"),
        ("NLP voor Jongeren", "https://unlp.nl/opleidingen/3-daagse-training-nlp-voor-jongeren/"),
        ("2-daagse Emotional Freedom Techniques (EFT)", "https://unlp.nl/opleidingen/2-daagse-eft-emotional-freedom-techniques/"),
    ],
    # Pages outside /opleidingen/. The information evening lists its dates as
    # plain text lines instead of offer blocks (see parse_listed_dates).
    "Kennismaken": [
        ("Gratis NLP Informatieavond", "https://unlp.nl/kennismaken/informatieavonden/nlp-informatie-avond/"),
    ],
    "Bundels": [
        ("Bundelpakketten NLP- en Systemische opleidingen", "https://unlp.nl/bundelpakketten/"),
    ],
    "Events": [
        ("Droom Leef Geniet Festival", "https://unlp.nl/festival/"),
    ],
}


def find_field_after_label(soup: BeautifulSoup, label: str) -> str | None:
    """
    Elementor renders each label/value pair as two separate sibling widgets.
    Find the <h5> matching the label, go UP two levels to its outer
    .elementor-element wrapper, then look at THAT element's next sibling
    for the value. Some pages write the label with a colon ("Vooropleiding:").
    """
    pattern = re.compile(rf"^\s*{re.escape(label)}\s*:?\s*$", re.IGNORECASE)
    label_tag = soup.find("h5", string=pattern)
    if not label_tag:
        return None

    widget_container = label_tag.parent
    if widget_container is None:
        return None
    outer_wrapper = widget_container.parent
    if outer_wrapper is None:
        return None

    next_widget = outer_wrapper.find_next_sibling("div", class_="elementor-element")
    if not next_widget:
        return None

    value_h5 = next_widget.find("h5")
    if value_h5:
        return value_h5.get_text(strip=True)

    text = next_widget.get_text(" ", strip=True)
    return text or None


# An amount right after a price label, e.g. "Deelnameprijs € 695,-" or
# "De investering in deze training is €695,-".
LABELLED_PRICE = re.compile(
    r"\b(?:deelnameprijs|investering|prijs|kosten)\b[^€.]{0,40}(€\s?[\d.,]+)", re.IGNORECASE
)


def extract_price(soup: BeautifulSoup) -> str | None:
    """
    The page's price, for pages without scheduled offers. Pages often show
    other amounts too (an optional add-on, a tax rule, other packages), so
    the first € amount is unreliable. Uses, in order: the amount that most
    often follows a price label (an add-on is usually mentioned once, the
    course price in several places); otherwise the only amount on the page. A page
    listing several products (e.g. the bundle packages, €3.000 to €11.400)
    has no one price and gets None, so the advisor says it doesn't know
    instead of presenting one product's price as the price of all.
    """
    text = soup.get_text(" ", strip=True)
    labelled = Counter(parse_price_str(a) for a in LABELLED_PRICE.findall(text))
    labelled.pop(None, None)
    ranked = labelled.most_common(2)
    if ranked and (len(ranked) == 1 or ranked[0][1] > ranked[1][1]):
        return format_price(ranked[0][0])
    amounts = re.findall(r"€\s?[\d.,]+", text)
    distinct = {parse_price_str(a) for a in amounts} - {None}
    return amounts[0] if len(distinct) == 1 else None


def parse_price_str(price_str: str | None) -> float | None:
    """Convert Dutch-formatted price strings into a plain numeric value."""
    if not price_str:
        return None
    digits_only = re.sub(r"[^\d]", "", price_str)
    return float(digits_only) if digits_only else None


def parse_dutch_date(s: str | None) -> datetime.date | None:
    """Parse '7 september 2026' style strings into a real date object."""
    if not s:
        return None
    parts = s.strip().split()
    if len(parts) != 3:
        return None
    day_str, month_name, year_str = parts
    month = DUTCH_MONTHS.get(month_name.lower())
    if not month:
        return None
    try:
        return datetime.date(int(year_str), month, int(day_str))
    except ValueError:
        return None


# "Rotterdam, 13 oktober 2026 start om 19:30. Trainer: Nicolette van der Helm"
LISTED_DATE_LINE = re.compile(
    r"^(?P<location>[^,\n]{2,60}), (?P<date>\d{1,2} [a-z]+ \d{4}) start om (?P<time>\d{1,2}[:.]\d{2})"
    r"(?:\.\s*Trainer: (?P<trainer>.+))?$",
    re.IGNORECASE,
)


def parse_listed_dates(soup: BeautifulSoup) -> list[dict]:
    """
    Fallback for pages that list dates as plain text lines instead of Carta
    offer blocks, like the free NLP information evening. Returns offers in
    the same shape as parse_offers (without price, variant or lesdagen).
    """
    offers = []
    for line in soup.get_text("\n", strip=True).split("\n"):
        match = LISTED_DATE_LINE.match(line.strip())
        if not match:
            continue
        start_date = parse_dutch_date(match.group("date"))
        if not start_date:
            continue
        offers.append({
            "location": match.group("location").strip(),
            "start_date": start_date,
            "trainer": (match.group("trainer") or "").strip().rstrip(".") or None,
            "variant": None,
            "price": None,
            "enrollment_url": None,
            "availability_status": None,
            "lesdagen": [],
            "start_time": match.group("time").replace(".", ":"),
        })
    return offers


# "NLP Trainersopleiding tot Professioneel Trainer met NOBTRA accreditatie - start 18 januari 2027"
CARD_HEADING = re.compile(r"^(?P<title>.+?)\s+[-–]\s+start\s+(?P<date>\d{1,2} [a-z]+ \d{4})$", re.IGNORECASE)
# A line in a card's planning: "ma 18 januari 2027", "woe 7 april 2027 (praktijkexamen)"
PLANNING_DAY = re.compile(r"^[a-z]{2,3}\s+(?P<date>\d{1,2} [a-z]+ \d{4})", re.IGNORECASE)


def card_section(card, title: str):
    """The text of a card's accordion item with this title (Planning, Trainer), or None."""
    for item in card.select("details.e-n-accordion-item"):
        heading = item.select_one(".e-n-accordion-item-title-text")
        region = item.select_one("[role=region]")
        if heading and region and heading.get_text(strip=True).lower() == title.lower():
            return region
    return None


def parse_card_offers(soup: BeautifulSoup) -> list[dict]:
    """
    Fallback for pages whose dates are hand-built Elementor cards instead of
    Carta offer blocks, like the NLP Trainersopleiding: a heading
    "<variant> - start <date>", the location, a Planning and a Trainer
    accordion, the price and a "Schrijf je in" button. Template cards
    without such a heading (placeholder text, no link) are skipped.
    """
    offers = []
    for heading in soup.find_all(["h2", "h3", "h4"]):
        match = CARD_HEADING.match(heading.get_text(" ", strip=True))
        start_date = parse_dutch_date(match.group("date")) if match else None
        if not start_date:
            continue
        # The card is the smallest container around the heading that also
        # holds the sign-up button.
        card = heading
        while card is not None and not card.select("a.elementor-button"):
            card = card.parent
        if card is None:
            continue

        location_tag = card.select_one("span.elementor-heading-title")
        price_tag = next((h for h in card.select(".elementor-heading-title")
                          if h.get_text(strip=True).startswith("€")), None)
        link = card.select_one("a.elementor-button[href^='http']")
        trainer = card_section(card, "Trainer")
        planning = card_section(card, "Planning")
        days = []
        for line in (planning.stripped_strings if planning else []):
            day = PLANNING_DAY.match(line)
            day_date = parse_dutch_date(day.group("date")) if day else None
            if day_date and DUTCH_WEEKDAYS[day_date.weekday()] not in days:
                days.append(DUTCH_WEEKDAYS[day_date.weekday()])
        days.sort(key=lambda d: list(DUTCH_WEEKDAYS.values()).index(d))

        offers.append({
            "location": location_tag.get_text(strip=True) if location_tag else None,
            "start_date": start_date,
            "trainer": (trainer.get_text(" ", strip=True) or None) if trainer else None,
            "variant": match.group("title").strip(),
            "price": parse_price_str(price_tag.get_text(strip=True)) if price_tag else None,
            "enrollment_url": link["href"] if link else None,
            "availability_status": None,
            "lesdagen": days,
        })
    return offers


def parse_availability_status(article) -> str:
    """
    Read the offer's availability status from its CSS class.

    Carta does not publish an exact remaining-spot count anywhere on the
    public page — only this three-level status (co-offer-status-full,
    co-offer-status-almostfull, or neither = normal availability). This is
    the ceiling of what can be scraped; an exact number simply isn't there.
    """
    class_list = article.get("class", [])
    if "co-offer-status-full" in class_list:
        return "vol"
    if "co-offer-status-almostfull" in class_list:
        return "bijna vol"
    return "beschikbaar"


def parse_offer_days(article) -> list[str]:
    """
    Extract the unique weekday names (in Mon-Sun order) this offer's actual
    class sessions fall on, read from the offer's full planning data (every
    individual class day, not just the first start date).

    This is what lets the advisor answer "weekend variant" vs. "doordeweekse
    variant" questions honestly, using real scraped attendance patterns
    instead of guessing from the marketing variant name or just the first
    start date. A course spread across Fri/Sat/Sun sessions and one spread
    across Mon-Sat consecutive days look identical if you only look at the
    first start date — this field is what actually distinguishes them.
    """
    day_spans = article.select(".co-offer-planning-data .co-offer-planning-datestartdaynameshort")
    abbrevs_seen = []
    for span in day_spans:
        abbr = span.get_text(strip=True).lower()
        if abbr and abbr not in abbrevs_seen:
            abbrevs_seen.append(abbr)
    abbrevs_seen.sort(key=lambda a: WEEKDAY_ABBREV_ORDER.get(a, 99))
    return [WEEKDAY_ABBREV_FULL[a] for a in abbrevs_seen if a in WEEKDAY_ABBREV_FULL]


def parse_offers(soup: BeautifulSoup) -> list[dict]:
    """
    Parse every scheduled offer (date + location + trainer + price + variant
    + availability + day pattern) from a course page's Carta-rendered offer
    list (co-offer-* markup). A single course page can have several of
    these — one per scheduled date/location combination.
    """
    offers = []
    for article in soup.select("article.co-offer-item"):
        location_tag = article.select_one(".co-offer-location")
        location = location_tag.get_text(strip=True) if location_tag else None

        date_tag = article.select_one(".co-offer-next-start-date")
        start_date = parse_dutch_date(date_tag.get_text(strip=True) if date_tag else None)

        trainer_links = article.select(".co-offer-teacherlist-data a")
        trainer = ", ".join(a.get_text(strip=True) for a in trainer_links) or None

        # The first line of the price info names the variant on pages that
        # list several (e.g. "Practitioner Intensief (8 dagen)"); elsewhere it
        # is general text such as "Inclusief:", which clean_variant rejects.
        priceinfo = article.select_one(".co-offer-priceinfo-data")
        first_line = next(iter(priceinfo.stripped_strings), None) if priceinfo else None
        variant = clean_variant(first_line)

        price_tag = article.select_one(".co-offer-price")
        price = parse_price_str(price_tag.get_text(strip=True) if price_tag else None)

        link_tag = article.select_one("a.co-offer-register-link")
        enrollment_url = link_tag["href"] if link_tag and link_tag.has_attr("href") else None

        availability_status = parse_availability_status(article)
        lesdagen = parse_offer_days(article)

        offers.append({
            "location": location,
            "start_date": start_date,
            "trainer": trainer,
            "variant": variant,
            "price": price,
            "enrollment_url": enrollment_url,
            "availability_status": availability_status,
            "lesdagen": lesdagen,
        })
    return offers


# Which upcoming dates the advisor sees per course: everything in the next
# six months (what visitors usually ask about), at most MAX_DATES, and at
# least MIN_DATES even when those are further away.
SCHEDULE_HORIZON_DAYS = 183
MAX_DATES = 20
MIN_DATES = 3


def select_upcoming(offers: list[dict], today: datetime.date | None = None) -> list[dict]:
    today = today or datetime.date.today()
    upcoming = sorted(
        (o for o in offers if o["start_date"] and o["start_date"] >= today),
        key=lambda o: o["start_date"],
    )
    horizon = today + datetime.timedelta(days=SCHEDULE_HORIZON_DAYS)
    within = [o for o in upcoming if o["start_date"] <= horizon]
    return upcoming[:max(MIN_DATES, min(len(within), MAX_DATES))]


def build_schedule_summary(offers: list[dict]) -> str | None:
    """Human-readable summary of the upcoming offers (see select_upcoming),
    for the system prompt. Full detail per offer lives in course_schedules.

    Includes the variant and price per date, because one course page can
    list variants at different prices (Intensief vs. regular vs. online).

    Includes the weekday pattern (lesdagen) and trainer so the advisor can
    correctly answer "weekend variant" / "doordeweekse variant" and
    trainer-specific questions using real data, and includes availability
    status so it can mention urgency honestly without ever citing an exact
    spot count Carta doesn't publish."""
    dated = select_upcoming(offers)
    if not dated:
        return None

    month_names_nl = {v: k for k, v in DUTCH_MONTHS.items()}
    parts = []
    for o in dated:
        d = o["start_date"]
        weekday = DUTCH_WEEKDAYS[d.weekday()]
        piece = f"{weekday} {d.day} {month_names_nl[d.month]} {d.year} ({o['location']}"
        if o.get("start_time"):
            piece += f", aanvang {o['start_time']}"
        if o.get("variant"):
            piece += f", variant: {o['variant']}"
        if o.get("price") is not None:
            piece += f", prijs: {format_price(o['price'])}"
        if o.get("availability_status") and o["availability_status"] != "beschikbaar":
            piece += f", {o['availability_status']}"
        if o.get("lesdagen"):
            piece += f", lesdagen: {', '.join(o['lesdagen'])}"
        if o.get("trainer"):
            piece += f", trainer: {o['trainer']}"
        if o.get("enrollment_url"):
            piece += f", inschrijflink: {o['enrollment_url']}"
        piece += ")"
        parts.append(piece)
    return "; ".join(parts)


BUNDLE_HEADING = re.compile(r"^\d\.\s+Opleidingstraject\b")
BUNDLE_DURATION = re.compile(r"\d\s*x\s*\d+\s+(?:dagen|avonden)", re.IGNORECASE)
BUNDLE_PRICE = re.compile(r"^(Originele prijs|Bundelprijs):?\s*(€\s?[\d.,]+)", re.IGNORECASE)


def parse_bundles(soup: BeautifulSoup) -> list[str]:
    """
    One line per package on the bundelpakketten page: the courses in it,
    their length, and the bundle price next to the original price. Each
    package is a card that starts with a numbered "Opleidingstraject ..."
    heading, lists its courses joined by "+" lines, then its duration, and
    ends with both prices.
    """
    lines = [l.strip() for l in soup.get_text("\n").splitlines() if l.strip()]
    bundles = []
    for i, line in enumerate(lines):
        if not BUNDLE_HEADING.match(line):
            continue
        title = BUNDLE_HEADING.sub("Opleidingstraject", line).strip()
        parts, duration, prices = [], None, {}
        for nxt in lines[i + 1:i + 60]:
            if BUNDLE_HEADING.match(nxt):
                break
            if duration is None:
                if BUNDLE_DURATION.search(nxt):
                    duration = nxt
                elif nxt != "+":
                    parts.append(nxt.lstrip("+ ").replace("Pracitioner", "Practitioner"))
                continue
            m = BUNDLE_PRICE.match(nxt)
            if m:
                prices[m.group(1).lower()] = m.group(2).replace(" ", "")
                if len(prices) == 2:
                    break
        if parts and "bundelprijs" in prices:
            was = f" in plaats van {prices['originele prijs']}" if "originele prijs" in prices else ""
            bundles.append(f"{title}: {' + '.join(parts)} ({duration}), "
                           f"bundelprijs {prices['bundelprijs']}{was}")
    return bundles


def faq_pair(question: str, answer: str) -> dict | None:
    question, answer = " ".join(question.split()), " ".join(answer.split())
    return {"vraag": question, "antwoord": answer} if question and answer else None


def parse_visible_faq(soup: BeautifulSoup) -> list[dict]:
    """
    The FAQ as visitors see it. Course pages show it as Elementor
    accordions (often one per column) after a "Veelgestelde vragen"
    heading; the same accordion markup is used higher up the page for
    course content and a course's Planning and Trainer, hence the heading.
    The general FAQ page uses button.accordion with a div.panel per answer.
    """
    pairs = []
    heading = next((h for h in soup.find_all(["h2", "h3"])
                    if h.get_text(" ", strip=True).lower().startswith("veelgestelde vragen")), None)
    items = heading.find_all_next("details", class_="e-n-accordion-item") if heading else []
    for item in items:
        question = item.select_one(".e-n-accordion-item-title-text")
        answer = item.select_one("[role=region]")
        if question and answer:
            pairs.append(faq_pair(question.get_text(" "), answer.get_text(" ")))
    for button in soup.select("button.accordion"):
        panel = button.find_next_sibling("div", class_="panel")
        if panel:
            pairs.append(faq_pair(button.get_text(" "), panel.get_text(" ")))
    return [p for p in pairs if p]


def parse_faq(soup: BeautifulSoup) -> list[dict]:
    """
    The page's FAQ. The visible accordion comes first: the schema.org
    FAQPage data the site embeds for search engines (JSON-LD) is not always
    updated along with it (NLP voor Jongeren said 17-21 there, 16-21 on the
    page). The JSON-LD is the fallback for pages without a recognised
    accordion.
    """
    visible = parse_visible_faq(soup)
    if visible:
        return visible
    faq = []
    for tag in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(tag.string or "")
        except ValueError:
            continue
        stack = [data]
        while stack:
            item = stack.pop()
            if isinstance(item, list):
                stack.extend(item)
            elif isinstance(item, dict):
                stack.extend(item.get("@graph", []))
                if item.get("@type") != "FAQPage":
                    continue
                for entry in item.get("mainEntity", []):
                    answer = (entry.get("acceptedAnswer") or {}).get("text") or ""
                    if "<" in answer:
                        answer = BeautifulSoup(answer, "html.parser").get_text(" ")
                    pair = faq_pair(entry.get("name") or "", answer)
                    if pair:
                        faq.append(pair)
    return faq


class PageGone(Exception):
    """The course page no longer exists: the course has been taken offline."""


def is_gone(resp: requests.Response) -> bool:
    """404/410, or redirected to the homepage (how offline pages are often handled)."""
    if resp.status_code in (404, 410):
        return True
    return bool(resp.history) and urlparse(resp.url).path in ("", "/")


def fetch_page(url: str, retries: int = 2) -> BeautifulSoup:
    last_error = None
    for _ in range(retries):
        try:
            resp = requests.get(url, headers=HEADERS, timeout=25)
            if is_gone(resp):
                raise PageGone(f"{resp.status_code} {resp.url}")
            resp.raise_for_status()
            return BeautifulSoup(resp.text, "html.parser")
        except requests.exceptions.RequestException as e:
            last_error = e
            time.sleep(2)
    raise last_error


def scrape_course(name: str, url: str, category: str, retries: int = 2) -> dict:
    soup = fetch_page(url, retries)

    description = None
    meta_desc = soup.find("meta", attrs={"name": "description"}) or soup.find(
        "meta", attrs={"property": "og:description"}
    )
    if meta_desc and meta_desc.get("content"):
        description = meta_desc["content"].strip()

    prerequisites = find_field_after_label(soup, "Vooropleiding")
    duration = find_field_after_label(soup, "Opleidingsduur")
    certification = find_field_after_label(soup, "Certificering")
    offers = parse_offers(soup) or parse_card_offers(soup) or parse_listed_dates(soup)
    # A page can list variants at different prices, so the first € amount on
    # the page is unreliable. Prefer the scheduled offers' prices (the lowest,
    # as a "from" price); the prompt shows the price per variant separately.
    offer_prices = [o["price"] for o in offers if o.get("price") is not None]
    price = min(offer_prices) if offer_prices else extract_price(soup)
    if price is None and name.lower().startswith("gratis"):
        price = 0

    upcoming_schedule = build_schedule_summary(offers)

    # The bundle page has a price per package rather than one price, so its
    # packages go into the description, where the advisor can quote them.
    bundles = parse_bundles(soup) if category == "Bundels" else []
    if bundles:
        description = (description or "") + "\nPakketten:\n" + "\n".join(f"- {b}" for b in bundles)

    level = "Beginner" if not prerequisites or prerequisites.strip().lower() == "geen" else "Gevorderd"

    return {
        "name": name,
        "category": category,
        "level": level,
        "prerequisites": prerequisites,
        "description": description,
        "price": price,
        "duration": duration,
        "certification": certification,
        "url": url,
        "offers": offers,
        "upcoming_schedule": upcoming_schedule,
        "faq": parse_faq(soup),
    }


# Questions that aren't about one course (paying in instalments, employer or
# UWV funding, subsidies, cancelling, certificates) are answered on these
# pages. They are stored as one row in courses, so the course_faq tool can
# look them up, and kept out of the course list (see fetch_courses).
GENERAL_FAQ_URL = "https://unlp.nl/over-ons/veel-gestelde-vragen/"
SUBSIDY_URL = "https://unlp.nl/over-ons/subsidie/"


def page_text(soup: BeautifulSoup) -> str:
    """The main text of a plain WordPress page, without the newsletter form below it."""
    main = soup.select_one("#primary") or soup.body or soup
    text = " ".join(main.get_text(" ").split())
    return text.split("Schrijf je in voor onze nieuwsbrief")[0].strip()


def scrape_general_info() -> dict:
    faq = parse_faq(fetch_page(GENERAL_FAQ_URL))
    subsidy = page_text(fetch_page(SUBSIDY_URL))
    if subsidy:
        faq.append({"vraag": "Subsidie, jongerentarief en vergoeding via het UWV (pagina Subsidie aanvragen)",
                    "antwoord": subsidy})
    if not faq:
        raise ValueError("no questions found on the general pages")
    return {
        "name": GENERAL_FAQ,
        "category": GENERAL_FAQ,
        "level": "Beginner",
        "prerequisites": None,
        "description": "Algemene veelgestelde vragen over UNLP",
        "price": None,
        "duration": None,
        "certification": None,
        "url": GENERAL_FAQ_URL,
        "offers": [],
        "upcoming_schedule": None,
        "faq": faq,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--ingest",
        action="store_true",
        help="Actually write results into the database. Without this flag, only prints.",
    )
    args = parser.parse_args()

    results = []
    gone = []
    for category, courses in COURSE_URLS.items():
        for name, url in courses:
            print(f"Scraping: {name} ({url})")
            try:
                data = scrape_course(name, url, category)
                results.append(data)
                print(f"  prerequisites:      {data['prerequisites']!r}")
                print(f"  duration:           {data['duration']!r}")
                print(f"  certification:      {data['certification']!r}")
                print(f"  faq:                {len(data['faq'])} vragen")
                print(f"  price:              {data['price']!r}")
                print(f"  upcoming_schedule:  {data['upcoming_schedule']!r}")
                print(f"  offers found:       {len(data['offers'])}")
                print(f"  description:        {(data['description'] or '')[:80]!r}...")
            except PageGone as e:
                print(f"  GONE (page offline, course will be removed): {e}")
                gone.append(name)
            except Exception as e:
                # Temporary failure: the course keeps its last data. The advisor
                # stops offering it after it misses two nightly runs
                # (see fetch_courses in app/prompts.py).
                print(f"  FAILED: {e}")
            time.sleep(1)

    print(f"Scraping: algemene vragen ({GENERAL_FAQ_URL}, {SUBSIDY_URL})")
    try:
        general = scrape_general_info()
        results.append(general)
        print(f"  faq:                {len(general['faq'])} vragen")
    except Exception as e:
        # Like a course: the previous version stays until the next run.
        print(f"  FAILED: {e}")

    print(f"\nScraped {len(results)} course pages.")
    if gone:
        print(f"Pages offline: {', '.join(gone)}")

    if not args.ingest:
        print("\nRun with --ingest to write these into the database once the output above looks right.")
        return

    from app.scripts.ingest_courses import DATABASE_URL
    import psycopg
    from psycopg.types.json import Jsonb

    with psycopg.connect(DATABASE_URL) as conn:
        with conn.cursor() as cur:
            if gone:
                # Schedules and chunks go with them (ON DELETE CASCADE).
                cur.execute("DELETE FROM courses WHERE name = ANY(%s);", (gone,))
                print(f"Removed {cur.rowcount} offline course(s) from the database.")

            for course in results:
                if isinstance(course["price"], str):
                    course["price"] = parse_price_str(course["price"])
                cur.execute(
                    """
                    INSERT INTO courses (name, category, level, prerequisites, description,
                                          price, duration, next_start_date, url, upcoming_schedule,
                                          certification, faq)
                    VALUES (%(name)s, %(category)s, %(level)s, %(prerequisites)s, %(description)s,
                            %(price)s, %(duration)s, NULL, %(url)s, %(upcoming_schedule)s,
                            %(certification)s, %(faq)s)
                    ON CONFLICT (name) DO UPDATE SET
                        category = EXCLUDED.category,
                        level = EXCLUDED.level,
                        prerequisites = EXCLUDED.prerequisites,
                        description = EXCLUDED.description,
                        price = EXCLUDED.price,
                        duration = EXCLUDED.duration,
                        url = EXCLUDED.url,
                        upcoming_schedule = EXCLUDED.upcoming_schedule,
                        certification = EXCLUDED.certification,
                        faq = EXCLUDED.faq,
                        updated_at = now()
                    RETURNING id;
                    """,
                    {**course, "faq": Jsonb(course.get("faq") or [])},
                )
                course_id = cur.fetchone()[0]
                # Embeddings are no longer used; clear any left from older runs.
                cur.execute("DELETE FROM course_chunks WHERE course_id = %s;", (course_id,))
                cur.execute("DELETE FROM course_schedules WHERE course_id = %s;", (course_id,))

                for offer in course.get("offers", []):
                    cur.execute(
                        """
                        INSERT INTO course_schedules (course_id, location, start_date, trainer, variant,
                                                       price, enrollment_url, availability_status)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s);
                        """,
                        (course_id, offer["location"], offer["start_date"], offer["trainer"],
                         offer["variant"], offer["price"], offer["enrollment_url"],
                         offer["availability_status"]),
                    )

        conn.commit()

    print(f"Ingested {len(results)} courses into the database.")


if __name__ == "__main__":
    main()