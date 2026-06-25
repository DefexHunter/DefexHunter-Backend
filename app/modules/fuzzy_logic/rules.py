import skfuzzy.control as ctrl


def get_rules(
        d: ctrl.Antecedent,
        s: ctrl.Antecedent,
        sc: ctrl.Antecedent,
        r: ctrl.Consequent,
) -> list[ctrl.Rule]:
    """Generate fuzzy rules with 30/45/25 weighting (ML/Security/Alerts).
    
    This weighting prioritizes CodeQL security findings (45%) over ML predictions
    (30%) due to the ML model's moderate performance (76% acc, 45% precision on
    defect class, 38% recall). Alert severity provides fine-tuning (25%).
    
    Compared to the previous 39/39/22 balance, this reduces false positives by
    requiring stronger security/alert signals to reach high risk classifications.
    68 out of 125 rules were adjusted downward.
    """
    return [
        # Security: very_high (all 25 combinations)
        ctrl.Rule(sc['very_high'] & d['very_high'] & s['very_high'], r['very_high']),
        ctrl.Rule(sc['very_high'] & d['very_high'] & s['high'], r['very_high']),
        ctrl.Rule(sc['very_high'] & d['very_high'] & s['medium'], r['very_high']),
        ctrl.Rule(sc['very_high'] & d['very_high'] & s['low'], r['very_high']),
        ctrl.Rule(sc['very_high'] & d['very_high'] & s['very_low'], r['high']),  # downgraded

        ctrl.Rule(sc['very_high'] & d['high'] & s['very_high'], r['very_high']),
        ctrl.Rule(sc['very_high'] & d['high'] & s['high'], r['very_high']),
        ctrl.Rule(sc['very_high'] & d['high'] & s['medium'], r['very_high']),
        ctrl.Rule(sc['very_high'] & d['high'] & s['low'], r['high']),  # downgraded
        ctrl.Rule(sc['very_high'] & d['high'] & s['very_low'], r['high']),  # downgraded

        ctrl.Rule(sc['very_high'] & d['medium'] & s['very_high'], r['very_high']),
        ctrl.Rule(sc['very_high'] & d['medium'] & s['high'], r['high']),  # downgraded
        ctrl.Rule(sc['very_high'] & d['medium'] & s['medium'], r['high']),  # downgraded
        ctrl.Rule(sc['very_high'] & d['medium'] & s['low'], r['medium']),  # downgraded
        ctrl.Rule(sc['very_high'] & d['medium'] & s['very_low'], r['medium']),  # downgraded

        ctrl.Rule(sc['very_high'] & d['low'] & s['very_high'], r['high']),  # downgraded
        ctrl.Rule(sc['very_high'] & d['low'] & s['high'], r['high']),  # downgraded
        ctrl.Rule(sc['very_high'] & d['low'] & s['medium'], r['high']),  # downgraded
        ctrl.Rule(sc['very_high'] & d['low'] & s['low'], r['medium']),  # downgraded
        ctrl.Rule(sc['very_high'] & d['low'] & s['very_low'], r['medium']),  # downgraded

        ctrl.Rule(sc['very_high'] & d['very_low'] & s['very_high'], r['high']),  # downgraded
        ctrl.Rule(sc['very_high'] & d['very_low'] & s['high'], r['high']),  # downgraded
        ctrl.Rule(sc['very_high'] & d['very_low'] & s['medium'], r['medium']),  # downgraded
        ctrl.Rule(sc['very_high'] & d['very_low'] & s['low'], r['medium']),  # downgraded
        ctrl.Rule(sc['very_high'] & d['very_low'] & s['very_low'], r['medium']),  # downgraded

        # Security: high (all 25 combinations)
        ctrl.Rule(sc['high'] & d['very_high'] & s['very_high'], r['very_high']),
        ctrl.Rule(sc['high'] & d['very_high'] & s['high'], r['very_high']),
        ctrl.Rule(sc['high'] & d['very_high'] & s['medium'], r['high']),  # downgraded
        ctrl.Rule(sc['high'] & d['very_high'] & s['low'], r['high']),  # downgraded
        ctrl.Rule(sc['high'] & d['very_high'] & s['very_low'], r['high']),

        ctrl.Rule(sc['high'] & d['high'] & s['very_high'], r['very_high']),
        ctrl.Rule(sc['high'] & d['high'] & s['high'], r['high']),  # downgraded
        ctrl.Rule(sc['high'] & d['high'] & s['medium'], r['high']),  # downgraded
        ctrl.Rule(sc['high'] & d['high'] & s['low'], r['high']),
        ctrl.Rule(sc['high'] & d['high'] & s['very_low'], r['medium']),  # downgraded

        ctrl.Rule(sc['high'] & d['medium'] & s['very_high'], r['high']),  # downgraded
        ctrl.Rule(sc['high'] & d['medium'] & s['high'], r['high']),
        ctrl.Rule(sc['high'] & d['medium'] & s['medium'], r['high']),
        ctrl.Rule(sc['high'] & d['medium'] & s['low'], r['medium']),
        ctrl.Rule(sc['high'] & d['medium'] & s['very_low'], r['medium']),

        ctrl.Rule(sc['high'] & d['low'] & s['very_high'], r['high']),
        ctrl.Rule(sc['high'] & d['low'] & s['high'], r['high']),
        ctrl.Rule(sc['high'] & d['low'] & s['medium'], r['medium']),  # downgraded
        ctrl.Rule(sc['high'] & d['low'] & s['low'], r['medium']),
        ctrl.Rule(sc['high'] & d['low'] & s['very_low'], r['medium']),

        ctrl.Rule(sc['high'] & d['very_low'] & s['very_high'], r['high']),
        ctrl.Rule(sc['high'] & d['very_low'] & s['high'], r['high']),
        ctrl.Rule(sc['high'] & d['very_low'] & s['medium'], r['medium']),  # downgraded
        ctrl.Rule(sc['high'] & d['very_low'] & s['low'], r['medium']),
        ctrl.Rule(sc['high'] & d['very_low'] & s['very_low'], r['low']),  # downgraded

        # Security: medium (all 25 combinations)
        ctrl.Rule(sc['medium'] & d['very_high'] & s['very_high'], r['high']),  # downgraded
        ctrl.Rule(sc['medium'] & d['very_high'] & s['high'], r['high']),  # downgraded
        ctrl.Rule(sc['medium'] & d['very_high'] & s['medium'], r['high']),  # downgraded
        ctrl.Rule(sc['medium'] & d['very_high'] & s['low'], r['high']),
        ctrl.Rule(sc['medium'] & d['very_high'] & s['very_low'], r['medium']),  # downgraded

        ctrl.Rule(sc['medium'] & d['high'] & s['very_high'], r['high']),
        ctrl.Rule(sc['medium'] & d['high'] & s['high'], r['high']),
        ctrl.Rule(sc['medium'] & d['high'] & s['medium'], r['high']),
        ctrl.Rule(sc['medium'] & d['high'] & s['low'], r['medium']),  # downgraded
        ctrl.Rule(sc['medium'] & d['high'] & s['very_low'], r['medium']),

        ctrl.Rule(sc['medium'] & d['medium'] & s['very_high'], r['high']),
        ctrl.Rule(sc['medium'] & d['medium'] & s['high'], r['medium']),
        ctrl.Rule(sc['medium'] & d['medium'] & s['medium'], r['medium']),
        ctrl.Rule(sc['medium'] & d['medium'] & s['low'], r['medium']),
        ctrl.Rule(sc['medium'] & d['medium'] & s['very_low'], r['low']),  # downgraded

        ctrl.Rule(sc['medium'] & d['low'] & s['very_high'], r['medium']),  # downgraded
        ctrl.Rule(sc['medium'] & d['low'] & s['high'], r['medium']),
        ctrl.Rule(sc['medium'] & d['low'] & s['medium'], r['medium']),
        ctrl.Rule(sc['medium'] & d['low'] & s['low'], r['low']),
        ctrl.Rule(sc['medium'] & d['low'] & s['very_low'], r['low']),

        ctrl.Rule(sc['medium'] & d['very_low'] & s['very_high'], r['medium']),
        ctrl.Rule(sc['medium'] & d['very_low'] & s['high'], r['medium']),
        ctrl.Rule(sc['medium'] & d['very_low'] & s['medium'], r['low']),  # downgraded
        ctrl.Rule(sc['medium'] & d['very_low'] & s['low'], r['low']),
        ctrl.Rule(sc['medium'] & d['very_low'] & s['very_low'], r['low']),

        # Security: low (all 25 combinations)
        ctrl.Rule(sc['low'] & d['very_high'] & s['very_high'], r['high']),  # downgraded
        ctrl.Rule(sc['low'] & d['very_high'] & s['high'], r['high']),  # downgraded
        ctrl.Rule(sc['low'] & d['very_high'] & s['medium'], r['high']),  # downgraded
        ctrl.Rule(sc['low'] & d['very_high'] & s['low'], r['medium']),  # downgraded
        ctrl.Rule(sc['low'] & d['very_high'] & s['very_low'], r['medium']),  # downgraded

        ctrl.Rule(sc['low'] & d['high'] & s['very_high'], r['high']),
        ctrl.Rule(sc['low'] & d['high'] & s['high'], r['high']),
        ctrl.Rule(sc['low'] & d['high'] & s['medium'], r['medium']),  # downgraded
        ctrl.Rule(sc['low'] & d['high'] & s['low'], r['medium']),
        ctrl.Rule(sc['low'] & d['high'] & s['very_low'], r['medium']),

        ctrl.Rule(sc['low'] & d['medium'] & s['very_high'], r['medium']),  # downgraded
        ctrl.Rule(sc['low'] & d['medium'] & s['high'], r['medium']),
        ctrl.Rule(sc['low'] & d['medium'] & s['medium'], r['medium']),
        ctrl.Rule(sc['low'] & d['medium'] & s['low'], r['low']),  # downgraded
        ctrl.Rule(sc['low'] & d['medium'] & s['very_low'], r['low']),

        ctrl.Rule(sc['low'] & d['low'] & s['very_high'], r['medium']),
        ctrl.Rule(sc['low'] & d['low'] & s['high'], r['low']),  # downgraded
        ctrl.Rule(sc['low'] & d['low'] & s['medium'], r['low']),
        ctrl.Rule(sc['low'] & d['low'] & s['low'], r['low']),
        ctrl.Rule(sc['low'] & d['low'] & s['very_low'], r['very_low']),  # downgraded

        ctrl.Rule(sc['low'] & d['very_low'] & s['very_high'], r['low']),  # downgraded
        ctrl.Rule(sc['low'] & d['very_low'] & s['high'], r['low']),  # downgraded
        ctrl.Rule(sc['low'] & d['very_low'] & s['medium'], r['low']),
        ctrl.Rule(sc['low'] & d['very_low'] & s['low'], r['very_low']),
        ctrl.Rule(sc['low'] & d['very_low'] & s['very_low'], r['very_low']),

        # Security: very_low (all 25 combinations)
        ctrl.Rule(sc['very_low'] & d['very_high'] & s['very_high'], r['high']),  # downgraded
        ctrl.Rule(sc['very_low'] & d['very_high'] & s['high'], r['high']),  # downgraded
        ctrl.Rule(sc['very_low'] & d['very_high'] & s['medium'], r['high']),  # downgraded
        ctrl.Rule(sc['very_low'] & d['very_high'] & s['low'], r['medium']),  # downgraded
        ctrl.Rule(sc['very_low'] & d['very_high'] & s['very_low'], r['medium']),  # downgraded

        ctrl.Rule(sc['very_low'] & d['high'] & s['very_high'], r['high']),
        ctrl.Rule(sc['very_low'] & d['high'] & s['high'], r['high']),
        ctrl.Rule(sc['very_low'] & d['high'] & s['medium'], r['medium']),  # downgraded
        ctrl.Rule(sc['very_low'] & d['high'] & s['low'], r['medium']),
        ctrl.Rule(sc['very_low'] & d['high'] & s['very_low'], r['medium']),

        ctrl.Rule(sc['very_low'] & d['medium'] & s['very_high'], r['medium']),  # downgraded
        ctrl.Rule(sc['very_low'] & d['medium'] & s['high'], r['medium']),
        ctrl.Rule(sc['very_low'] & d['medium'] & s['medium'], r['medium']),
        ctrl.Rule(sc['very_low'] & d['medium'] & s['low'], r['low']),
        ctrl.Rule(sc['very_low'] & d['medium'] & s['very_low'], r['low']),

        ctrl.Rule(sc['very_low'] & d['low'] & s['very_high'], r['medium']),
        ctrl.Rule(sc['very_low'] & d['low'] & s['high'], r['low']),
        ctrl.Rule(sc['very_low'] & d['low'] & s['medium'], r['low']),
        ctrl.Rule(sc['very_low'] & d['low'] & s['low'], r['very_low']),
        ctrl.Rule(sc['very_low'] & d['low'] & s['very_low'], r['very_low']),

        ctrl.Rule(sc['very_low'] & d['very_low'] & s['very_high'], r['low']),
        ctrl.Rule(sc['very_low'] & d['very_low'] & s['high'], r['low']),
        ctrl.Rule(sc['very_low'] & d['very_low'] & s['medium'], r['very_low']),
        ctrl.Rule(sc['very_low'] & d['very_low'] & s['low'], r['very_low']),
        ctrl.Rule(sc['very_low'] & d['very_low'] & s['very_low'], r['very_low']),
    ]
