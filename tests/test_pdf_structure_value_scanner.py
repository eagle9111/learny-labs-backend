import pytest
import pymupdf
from app.shared.tools.document_tool import _analyze_pdf_structure, _format_study_map, _extract_pdf_content


def _create_mock_pdf_bytes(pages_data: list[str]) -> bytes:
    """Helper to generate an in-memory PDF with specified text per page."""
    import os
    doc = pymupdf.open()
    ar_font = "/usr/share/fonts/truetype/noto/NotoSansArabic-Bold.ttf"
    has_ar_font = os.path.exists(ar_font)

    for text in pages_data:
        page = doc.new_page()
        if text:
            if has_ar_font and any("\u0600" <= c <= "\u06ff" for c in text):
                page.insert_text((50, 100), text, fontfile=ar_font, fontname="noto-ar", fontsize=12)
            else:
                page.insert_text((50, 100), text, fontsize=12)
    pdf_bytes = doc.tobytes()
    doc.close()
    return pdf_bytes


def test_analyze_pdf_structure_skips_blank_cover_and_copyright():
    """
    Simulates a typical academic textbook:
    - Page 1: Cover ("Calculus Early Transcendentals")
    - Page 2: Blank ("")
    - Page 3: Copyright page ("Copyright © 2024. All rights reserved. ISBN 978-0-123456-78-9. Published by Pearson...")
    - Page 4: Table of Contents ("Table of Contents: Chapter 1...")
    - Page 5: Chapter 1: Introduction to Functions & Limits (Exercises & Lessons)
    """
    mock_pages = [
        "Calculus 10th Edition",                                                          # Page 1: Cover
        "   \n\n  2  \n  ",                                                               # Page 2: Blank with page number
        "All rights reserved. Copyright © 2024 by Academic Press. ISBN 978-1-2345-6789-0. Cataloging-in-Publication Data. Printed in the United States of America. No part of this publication may be reproduced without prior written permission.", # Page 3: Copyright
        "Table of Contents\nChapter 1: Limits\nChapter 2: Derivatives",                   # Page 4: TOC
        "Chapter 1: Limits and Continuity\nExercise 1.1: Calculate the limit as x -> 0 of sin(x)/x. Problem 2: Evaluate the derivative f'(x) for f(x) = 3x^2 + 5x.", # Page 5: Substantive content
        "Section 1.2: Limit Laws and Theorems\nTheorem 1: Squeeze Theorem\nPractice Exercises: Solve limits 1 to 10."                                               # Page 6: Substantive content
    ]
    pdf_bytes = _create_mock_pdf_bytes(mock_pages)
    doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")

    struct = _analyze_pdf_structure(doc)
    doc.close()

    assert struct["total_pages"] == 6
    assert 2 in struct["blank_pages"]
    assert any(p == 1 for p, _ in struct["cover_pages"])
    assert any(p == 3 for p, _ in struct["copyright_pages"])
    assert any(p == 4 for p, _ in struct["front_matter_pages"])

    # First valuable page MUST automatically jump to Page 5!
    assert struct["first_valuable_page"] == 5
    assert any(p == 5 for p, _ in struct["exercise_pages"])


def test_extract_pdf_content_auto_advances_to_valuable_content():
    """Verify that when start_page is 1, content automatically extracts starting on the first real study page."""
    mock_pages = [
        "Physics Fundamentals Cover",                                                      # Page 1
        "",                                                                               # Page 2
        "Copyright © 2024. All rights reserved. ISBN 978-0-1111-2222-3. Printed in USA.",  # Page 3
        "Chapter 1: Kinematics\nExercise 1: An object moves with velocity v(t) = 4t + 2."  # Page 4
    ]
    pdf_bytes = _create_mock_pdf_bytes(mock_pages)

    # Calling without explicit start page (defaults to 1)
    extracted = _extract_pdf_content(pdf_bytes, "physics.pdf", query="", start_page=1, end_page=4)

    # Must navigate directly to actual substantive content on Page 4 without burning tokens
    assert "Chapter 1: Kinematics" in extracted
    assert "Exercise 1: An object moves with velocity" in extracted

    # When explicitly querying for an overview, it returns the structured study map
    overview = _extract_pdf_content(pdf_bytes, "physics.pdf", query="overview", start_page=1, end_page=4)
    assert "First Substantive Study Page: Page 4" in overview


def test_format_study_map_guidance():
    struct = {
        "total_pages": 10,
        "blank_pages": [2],
        "cover_pages": [(1, "Algebra 1")],
        "copyright_pages": [(3, "All rights reserved")],
        "first_valuable_page": 4,
        "exercise_pages": [(5, "Exercise 1.1")],
        "high_value_pages": [(4, "Chapter 1")],
        "toc": []
    }
    study_map = _format_study_map(struct, "test.pdf")
    assert "First Substantive Study Page: Page 4" in study_map
    assert "Never display blank, cover, copyright, or off-topic pages" in study_map


def test_super_intelligence_skips_off_topic_pages_and_explains_reason():
    """
    Simulates the exact user request:
    - Active session: Mathematics / Calculus
    - Page 1: Cover
    - Page 2: Blank
    - Page 3: Bible verses / theological dedication
    - Page 4: Math lesson (Limits & Continuity)
    - Page 5: Arabic literary poetry passage (unrelated to math)
    - Page 6: Arabic historical commentary (unrelated to math)
    - Page 7: Math calculus problems (Derivatives & problem set)
    """
    mock_pages = [
        "Mathematics & Calculus Manual",                                                    # Page 1: Cover
        "",                                                                                # Page 2: Blank
        "Holy Bible scripture quotations. Dedicated to our ancestors and faith. In memory.", # Page 3: Off-topic dedication
        "Chapter 1: Limits\nCalculate lim x->0 sin(x)/x. Definition: A function f(x) is continuous at x = c if...", # Page 4: Math content
        "هذا النص مأخوذ من ديوان الشعر العربي القديم ويتناول قصائد الغزل والمديح في العصر الأموي ولا يحتوي على أي معادلات.", # Page 5: Arabic literature
        "مقدمة نقدية حول تاريخ الأدب العربي وتطور القافية والأوزان الشعرية عبر العصور المختلفة.",                   # Page 6: Arabic commentary
        "Section 2: Derivatives & Differential Calculus\nFind the derivative of f(x) = 3x^4 - 2x^3 + 5x - 1.\nProblem 2: Evaluate the integral of (6x^2 + 4x) dx." # Page 7: Math exercises
    ]
    pdf_bytes = _create_mock_pdf_bytes(mock_pages)
    doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")

    # Analyze with subject_context="Calculus Mathematics"
    struct = _analyze_pdf_structure(doc, subject_context="Calculus Mathematics")
    doc.close()

    assert struct["total_pages"] == 7
    assert 2 in struct["blank_pages"]
    assert any(p == 1 for p, _ in struct["cover_pages"])
    # Pages 5 and 6 must be identified as off-topic!
    assert any(p == 5 for p, _ in struct["off_topic_pages"])
    assert any(p == 6 for p, _ in struct["off_topic_pages"])
    # Valuable pages must only be Pages 4 and 7!
    assert struct["valuable_pages"] == [4, 7]
    assert struct["first_valuable_page"] == 4

    # Now verify extraction when advancing:
    # If the user asks to continue from Page 5, scanner MUST skip 5 & 6 and jump straight to Page 7!
    extracted = _extract_pdf_content(
        pdf_bytes,
        "math_textbook.pdf",
        query="",
        start_page=5,
        end_page=7,
        subject_context="Calculus Mathematics"
    )

    # Must contain the token-lean navigation note
    assert "Navigation: Jumped directly to Page 7" in extracted
    assert "Page 5" in extracted
    assert "Page 6" in extracted
    assert "Inform student in 1 brief sentence why you jumped directly to Page 7" in extracted
    # Must contain the actual math problems from Page 7
    assert "Section 2: Derivatives & Differential Calculus" in extracted
    assert "Find the derivative of f(x) = 3x^4" in extracted


def test_preserves_image_based_and_diagrammatic_pages():
    """Verify that pages with visual drawings or diagrams are preserved as valuable, even with sparse text."""
    doc = pymupdf.open()
    p1 = doc.new_page()
    p1.insert_text((50, 50), "Geometry Diagram", fontsize=12)
    # Add vector drawings to simulate a geometry triangle/circle figure
    shape = p1.new_shape()
    shape.draw_line((50, 100), (200, 100))
    shape.draw_line((200, 100), (125, 200))
    shape.draw_line((125, 200), (50, 100))
    shape.draw_circle((125, 130), 30)
    shape.draw_rect((60, 110, 80, 130))
    shape.finish(color=(0, 0, 1), fill=(0.9, 0.9, 1))
    shape.commit()

    struct = _analyze_pdf_structure(doc, subject_context="Geometry")
    doc.close()

    assert struct["total_pages"] == 1
    assert 1 not in struct["blank_pages"]
    assert struct["valuable_pages"] == [1]
    assert struct["first_valuable_page"] == 1

