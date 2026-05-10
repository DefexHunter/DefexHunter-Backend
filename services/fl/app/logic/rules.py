import skfuzzy.control as ctrl


def get_handmade_rules(
        d: ctrl.Antecedent,
        s: ctrl.Antecedent,
        sc: ctrl.Antecedent,
        r: ctrl.Consequent,
) -> list[ctrl.Rule]:
    return [

        # GROUP 1 — Security dominance (absolute priority)
        ctrl.Rule(sc['very_high'], r['very_high']),
        ctrl.Rule(sc['high'], r['high']),

        # GROUP 2 — Defect dominance (primary driver after security)
        ctrl.Rule(d['very_high'], r['very_high']),
        ctrl.Rule(d['high'], r['high']),

        # Defect + moderate context
        ctrl.Rule(d['high'] & s['medium'], r['high']),
        ctrl.Rule(d['very_high'] & sc['medium'], r['very_high']),
        ctrl.Rule(d['very_high'] & s['medium'], r['high']),

        # GROUP 3 — Severity influence
        ctrl.Rule(s['very_high'], r['very_high']),
        ctrl.Rule(s['high'] & d['high'], r['high']),
        ctrl.Rule(s['high'] & d['medium'], r['medium']),

        # GROUP 4 — Medium zone (balanced behavior)
        ctrl.Rule(d['medium'], r['medium']),
        ctrl.Rule(d['medium'] & s['medium'], r['medium']),
        ctrl.Rule(d['medium'] & sc['medium'], r['medium']),
        ctrl.Rule(d['low'] & sc['medium'], r['medium']),
        ctrl.Rule(d['high'] & s['low'] & sc['low'], r['medium']),

        # GROUP 5 — Low-risk anchoring
        ctrl.Rule(d['low'], r['low']),
        ctrl.Rule(d['low'] & s['low'] & (sc['low'] | sc['very_low']), r['low']),
        ctrl.Rule(
            d['medium'] & (s['low'] | s['very_low']) & (sc['low'] | sc['very_low']),
            r['low']
        ),

        # GROUP 6 — Very-low safe baseline
        ctrl.Rule(d['very_low'] & (s['very_low'] | s['low']) & (sc['very_low'] | sc['low']), r['very_low']),

        # GROUP 7 — Safety fallback (guarantee no dead zones)
        ctrl.Rule(d['medium'], r['medium']),
        ctrl.Rule(sc['medium'], r['medium']),

        # Defect is negligible but severity is noticeable — not totally safe
        ctrl.Rule(d['very_low'] & s['medium'], r['low']),

        # High severity is a real signal even when defects are rare
        ctrl.Rule(d['very_low'] & s['high'], r['medium']),
    ]
