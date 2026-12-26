import datetime
import unittest

from termine import build_ics, parse_anzeiger_text, parse_table, short_title


class ParseAnzeigerTest(unittest.TestCase):
    SAMPLE = "\n".join([
        "Montag:              Hl. Johannes",
        "14.12.2026      Eish    18:00    Gebetskreis",
        "Dienstag:            Dienstag der 3. Adventswoche",
        "15.12.2026      Erdw    16:30    Engelamt",
        "                                  Fortsetzung mit",
        "                                  Pfarrverbands-",
        "                                  mitgliedern",
        "20.12.2026      Kbgh     8:30    Eucharistiefeier – f. Anton",
        "                                  Kreitmair",
        "                Gbgh    10:00    Eucharistiefeier",
        "24.12.2026      Arnb    16:00    Kinderchristfeier             Kbgh 16:00 Kinderchristfeier",
        "                Wels    16:00    Kinderchristfeier",
        "Lesungen: Joh 1,1-18",
    ])

    def test_only_kleinberghofen_with_continuations(self):
        events = [e for e in parse_anzeiger_text(self.SAMPLE)
                  if e["location"] == "Kleinberghofen"]
        self.assertEqual(events, [
            {"date": "2026-12-20", "time": "08:30", "location": "Kleinberghofen",
             "title": "Eucharistiefeier – f. Anton Kreitmair"},
            {"date": "2026-12-24", "time": "16:00", "location": "Kleinberghofen",
             "title": "Kinderchristfeier"},
        ])

    def test_hyphen_join_and_headers(self):
        events = parse_anzeiger_text(self.SAMPLE)
        erdweg = [e for e in events if e["location"] == "Erdweg"][0]
        self.assertEqual(erdweg["title"], "Engelamt Fortsetzung mit Pfarrverbandsmitgliedern")
        self.assertFalse(any("Lesungen" in e["title"] for e in events))


class ParseTableTest(unittest.TestCase):
    SAMPLE = "\n".join([
        "            Pfarrverband Erdweg",
        "                                    Patrozinium und Dorffest 2027",
        "Ort                Datum u. Uhrzeit           weitere Infos",
        "Hirtlbach          So 10.01.2027, 10 Uhr      Patrozinium St. Valentin",
        "Kleinberghofen     So 14.02.2027, 08:30 Uhr   Anna-Naßl-Gedenktag",
        "Eisenhofen         So 20.06.2027, 10 Uhr      Patrozinium St. Alban",
        "                                              Beisammensein beim Wirt",
        "Kleinberghofen     So 07.11.2027, 10 Uhr      Patrozinium St. Martin",
    ])

    def test_only_kleinberghofen(self):
        events = [e for e in parse_table(self.SAMPLE)
                  if e["location"] == "Kleinberghofen"]
        self.assertEqual(events, [
            {"date": "2027-02-14", "time": "08:30", "location": "Kleinberghofen",
             "title": "Anna-Naßl-Gedenktag"},
            {"date": "2027-11-07", "time": "10:00", "location": "Kleinberghofen",
             "title": "Patrozinium St. Martin"},
        ])

    def test_continuation_line(self):
        events = parse_table(self.SAMPLE)
        eisenhofen = [e for e in events if e["location"] == "Eisenhofen"][0]
        self.assertEqual(eisenhofen["title"], "Patrozinium St. Alban Beisammensein beim Wirt")


class ShortTitleAndIcsTest(unittest.TestCase):
    def test_short_title(self):
        self.assertEqual(
            short_title("Eucharistiefeier – f. Ehefrau Magdalena Kreppold (Kreppold)"),
            "Eucharistiefeier",
        )
        self.assertEqual(
            short_title("Wort-Gottes-Feier (mit Kommunionausteilung) – f. Anton"),
            "Wort-Gottes-Feier",
        )
        self.assertEqual(
            short_title("Eucharistiefeier mit Jahresabschluss – f. Louis Brand"),
            "Jahresabschluss",
        )
        self.assertEqual(short_title("Weggottesdienst „Ich bin getauft“"), "Weggottesdienst")
        self.assertEqual(short_title("Eucharistiefeier, anschl. Pfarrfest"),
                         "Pfarrfestgottesdienst")

    def test_build_ics_filters_past_and_escapes(self):
        events = [
            {"date": "2026-12-20", "time": "08:30", "location": "Kleinberghofen",
             "title": "Alt"},
            {"date": "2027-01-31", "time": "10:00", "location": "Kleinberghofen",
             "title": "Vorstellungsgottesdienst; mit, Kuchen", "summary": "Test; Titel, x"},
        ]
        ics = build_ics(events, today=datetime.date(2026, 12, 27))
        self.assertNotIn("Alt", ics)
        self.assertIn("DTSTART:20270131T090000Z", ics)
        self.assertIn("SUMMARY:Test\\; Titel\\, x", ics)
        self.assertTrue(ics.endswith("END:VCALENDAR\r\n"))


if __name__ == "__main__":
    unittest.main()
