import pycountry

def get_all_countries():
    """
    Returns list of all global countries formatted without emojis for enterprise UI.
    Priority educational curriculums are placed at the top.
    """
    countries = []

    priority_map = {
        "saudi": "Saudi Arabia (المنهج السعودي)",
        "egyptian": "Egypt (المنهج المصري)",
        "emirati": "United Arab Emirates (المنهج الإماراتي)",
        "american": "United States (American Curriculum)",
        "british": "United Kingdom (British Curriculum)"
    }

    # Add priority curriculum countries first
    for code, name in priority_map.items():
        countries.append({
            "code": code,
            "name": name,
            "label": name
        })

    try:
        sorted_countries = sorted(list(pycountry.countries), key=lambda c: c.name)
        for c in sorted_countries:
            code = getattr(c, "alpha_2", "").lower()
            name = getattr(c, "name", "")
            
            # Skip if already added in priority list
            if code in ["sa", "eg", "ae", "us", "gb"]:
                continue

            countries.append({
                "code": code,
                "name": name,
                "label": name
            })
    except Exception:
        pass

    return countries
