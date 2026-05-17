import skfuzzy.control as ctrl


def get_rules(
    defect: ctrl.Antecedent,
    severity: ctrl.Antecedent,
    security: ctrl.Antecedent,
    risk: ctrl.Consequent,
) -> list[ctrl.Rule]:
    return [
        # Group 1: security dominance
        ctrl.Rule(security["very_high"], risk["very_high"]),
        ctrl.Rule(security["high"], risk["high"]),

        # Group 2: defect dominance
        ctrl.Rule(defect["very_high"], risk["very_high"]),
        ctrl.Rule(defect["high"], risk["high"]),
        ctrl.Rule(defect["high"] & severity["medium"], risk["high"]),
        ctrl.Rule(defect["very_high"] & security["medium"], risk["very_high"]),
        ctrl.Rule(defect["very_high"] & severity["medium"], risk["high"]),

        # Group 3: severity influence
        ctrl.Rule(severity["very_high"], risk["very_high"]),
        ctrl.Rule(severity["high"] & defect["high"], risk["high"]),
        ctrl.Rule(severity["high"] & defect["medium"], risk["medium"]),

        # Group 4: medium zone
        ctrl.Rule(defect["medium"], risk["medium"]),
        ctrl.Rule(defect["medium"] & severity["medium"], risk["medium"]),
        ctrl.Rule(defect["medium"] & security["medium"], risk["medium"]),
        ctrl.Rule(defect["low"] & security["medium"], risk["medium"]),
        ctrl.Rule(defect["high"] & severity["low"] & security["low"], risk["medium"]),

        # Group 5: low-risk anchoring
        ctrl.Rule(defect["low"], risk["low"]),
        ctrl.Rule(
            defect["low"] & severity["low"] & (security["low"] | security["very_low"]),
            risk["low"],
        ),
        ctrl.Rule(
            defect["medium"]
            & (severity["low"] | severity["very_low"])
            & (security["low"] | security["very_low"]),
            risk["low"],
        ),

        # Group 6: very-low baseline
        ctrl.Rule(
            defect["very_low"]
            & (severity["very_low"] | severity["low"])
            & (security["very_low"] | security["low"]),
            risk["very_low"],
        ),

        # Group 7: fallback and edge handling
        ctrl.Rule(security["medium"], risk["medium"]),
        ctrl.Rule(defect["very_low"] & severity["medium"], risk["low"]),
        ctrl.Rule(defect["very_low"] & severity["high"], risk["medium"]),
    ]
