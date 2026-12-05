from pathlib import Path

from cu_scraper import find_term_codes, parse_grades_page

FIXTURES = Path(__file__).parent / "fixtures"


def test_parse_grades_page_extracts_student_identity():
    html = (FIXTURES / "grades_page.html").read_text()
    student_name, student_number, info, _, _, _ = parse_grades_page(html)

    assert student_name == "John Doe"
    assert student_number == "100000000"
    assert info == {"studentnumber": "100000000", "studentname": "John Doe"}


def test_parse_grades_page_extracts_all_courses():
    html = (FIXTURES / "grades_page.html").read_text()
    _, _, _, courses, _, _ = parse_grades_page(html)

    assert len(courses) == 14


def test_parse_grades_page_extracts_course_fields():
    html = (FIXTURES / "grades_page.html").read_text()
    _, _, _, courses, _, _ = parse_grades_page(html)

    first = courses[0]
    assert first["crn"] == "30001"
    assert first["subject"] == "CHEM"
    assert first["course"] == "1101"
    assert first["section"] == "A"
    assert first["coursetitle"] == "Chemistry for Engineering Students"
    assert first["campus"] == "Main Campus"
    assert first["finalgrade"] == "A+"
    assert first["attempted"] == "0.500"
    assert first["earned"] == "0.500"
    assert first["gpahours"] == "0.500"
    assert first["qualitypoints"] == "6.00"


def test_parse_grades_page_handles_full_grade_scale():
    html = (FIXTURES / "grades_page.html").read_text()
    _, _, _, courses, _, _ = parse_grades_page(html)

    grades = [c["finalgrade"] for c in courses]
    assert grades == [
        "A+", "A", "A-", "B+", "B", "B-",
        "C+", "C", "C-", "D+", "D", "D-",
        "F", "SAT",
    ]


def test_parse_grades_page_extracts_failed_course():
    html = (FIXTURES / "grades_page.html").read_text()
    _, _, _, courses, _, _ = parse_grades_page(html)

    failed = next(c for c in courses if c["finalgrade"] == "F")
    assert failed["subject"] == "PHIL"
    assert failed["earned"] == "0.000"
    assert failed["attempted"] == "0.500"


def test_parse_grades_page_accepts_withdrawn_grade():
    html = (FIXTURES / "grades_page.html").read_text().replace(">SAT<", ">WNR<")
    _, _, _, courses, _, unknown = parse_grades_page(html)

    assert "WNR" in [c["finalgrade"] for c in courses]
    assert unknown == set()


def test_parse_grades_page_collects_unknown_grade_without_raising():
    html = (FIXTURES / "grades_page.html").read_text().replace(">SAT<", ">ZZZ<")
    _, _, _, courses, _, unknown = parse_grades_page(html)

    assert unknown == {"ZZZ"}
    assert len(courses) == 14


def test_parse_grades_page_extracts_program():
    html = (FIXTURES / "grades_page.html").read_text()
    _, _, _, _, program, _ = parse_grades_page(html)

    assert program["currentprogram"] == "Bachelor of Engineering"
    assert program["level"] == "Undergraduate"
    assert program["program"] == "Software Engineering"
    assert program["major"] == "Software Engineering"
    assert program["concentration"] == "Co-operative Option"
    assert program["academicstanding"] == "No Assessment"


def test_find_term_codes_reads_dropdown():
    html = '<select name="term_in"><option value="202630">Fall 2026</option><option value="202610">Winter 2026</option></select>'
    assert find_term_codes(html) == ["202630", "202610"]


def test_find_term_codes_single_term_hidden_input():
    html = '<title>Final Grades</title><input type="hidden" name="term_in" value="202630">'
    assert find_term_codes(html) == ["202630"]


def test_find_term_codes_single_term_link():
    html = '<title>Final Grades</title><a href="bwskotrn.P_ViewTermTran?term_in=202630">Transcript</a>'
    assert find_term_codes(html) == ["202630"]


def test_find_term_codes_single_term_heading():
    html = "<title>Final Grades</title><div class='staticheaders'>Fall 2026</div>"
    assert find_term_codes(html) == ["202630"]


def test_find_term_codes_nothing_found():
    assert find_term_codes("<title>Something else</title><p>No terms here</p>") == []
