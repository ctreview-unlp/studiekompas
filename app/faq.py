"""
Course FAQs: the `course_faq` tool the advisor model can call to look up
the frequently asked questions on a course's page.

The FAQs together are far larger than the rest of the course data, and
their answers differ per course, so they are not in the system prompt.
The prompt only says which courses have them; the model fetches one
course's FAQ when a visitor asks something the course data doesn't cover.
"""

import psycopg

# Name under which the scraper stores UNLP's general FAQ and subsidy page
# (questions not about one course), so this tool can look them up as well.
GENERAL_FAQ = "Algemeen"

COURSE_FAQ_TOOL = {
    "name": "course_faq",
    "description": (
        "Haal de veelgestelde vragen en antwoorden op van de informatiepagina van één "
        "opleiding, bijvoorbeeld over toelating, groepsgrootte, studiebelasting, betaling, "
        "lunch, een gemiste dag inhalen, reviewen (de opleiding opnieuw volgen) of terugbetaling. Gebruik dit als de bezoeker iets "
        "over een opleiding vraagt wat niet in de opleidingsgegevens staat. Met de naam "
        f"\"{GENERAL_FAQ}\" haal je de algemene veelgestelde vragen van UNLP op, over "
        "bijvoorbeeld betalen in termijnen, vergoeding door de werkgever of het UWV, "
        "subsidie, het jongerentarief, belastingaftrek, annuleren en certificaten."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "course": {
                "type": "string",
                "description": (
                    "Naam van de opleiding, exact zoals in de lijst met opleidingen, "
                    f"of \"{GENERAL_FAQ}\" voor de algemene vragen."
                ),
            },
        },
        "required": ["course"],
    },
}


def fetch_faq(database_url: str, course: str) -> list[dict] | None:
    """The FAQ of the named course, or None if there is no such course."""
    with psycopg.connect(database_url) as conn:
        row = conn.execute(
            "SELECT faq FROM courses WHERE lower(name) = lower(%s);", (course.strip(),)
        ).fetchone()
    return (row[0] or []) if row else None


def faq_result(course: str, faq: list[dict] | None) -> tuple[str, bool]:
    """The tool result for the model, and whether it is an error."""
    if faq is None:
        return f"Onbekende opleiding: {course}. Gebruik de naam exact zoals in de lijst.", True
    if not faq:
        return f"Bij {course} staan geen veelgestelde vragen op de website.", False
    return "\n\n".join(f"Vraag: {q['vraag']}\nAntwoord: {q['antwoord']}" for q in faq), False
