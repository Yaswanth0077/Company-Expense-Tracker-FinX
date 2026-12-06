"""Fictional source vocabulary and company profile."""

# Monthly INR budget and employee count. Headcount totals 250.
DEPARTMENTS = {
    "Engineering": (1_500_000, 65),
    "Human Resources": (600_000, 19),
    "Marketing": (800_000, 24),
    "Sales": (700_000, 27),
    "IT Infrastructure": (1_000_000, 32),
    "Operations": (900_000, 56),
    "Finance": (400_000, 14),
    "Administration": (300_000, 13),
}

# Two description phrases per split, followed by a typical invoice weight.
EXPENSES = {
    "Payroll": (("regular staff disbursement", "employee bank transfer",
                 "monthly compensation credit", "net staff earnings",
                 "scheduled wage settlement", "staff pay run"), 1),
    "Software and Licenses": (("seat renewal", "developer workspace access",
                              "annual editor entitlement", "team account extension",
                              "per-user access charge", "design suite activation"), 2.4),
    "Cloud and Infrastructure": (("compute hours and snapshots", "regional traffic charges",
                                  "object storage usage", "managed cluster capacity",
                                  "hosted workload meter", "database replica runtime"), 4.2),
    "Marketing and Advertising": (("sponsored placement", "launch campaign creative",
                                   "paid search impressions", "conference media placement",
                                   "audience retargeting run", "promoted demo registrations"), 2.8),
    "Travel and Transportation": (("client visit rail fare", "airport transfer reimbursement",
                                    "return fare for site visit", "overnight stay for rollout",
                                    "intercity field trip", "onsite workshop commute"), 1.1),
    "Office Supplies": (("printer refill and labels", "desk stationery order",
                         "binders and packing tape", "whiteboard marker refill",
                         "paper stock replenishment", "meeting room consumables"), 0.5),
    "Rent and Utilities": (("workspace lease installment", "electricity meter settlement",
                             "floor occupancy charge", "water service bill",
                             "premises lease payment", "building power invoice"), 5.0),
    "Professional Services": (("external contract review", "independent controls assessment",
                               "consultant milestone invoice", "outside counsel retainer",
                               "advisor workshop fee", "third-party compliance review"), 3.5),
    "Training and Development": (("certification exam voucher", "team skills workshop",
                                  "technical course enrollment", "coaching session fee",
                                  "exam prep cohort", "staff learning pass"), 1.5),
    "Equipment and Hardware": (("replacement workstation", "monitor and dock shipment",
                               "network switch replacement", "field laptop refresh",
                               "rack component order", "replacement endpoint kit"), 3.0),
    "Employee Benefits": (("group medical cover premium", "wellness reimbursement",
                           "staff insurance installment", "meal allowance settlement",
                           "fitness claim reimbursement", "dependent cover charge"), 1.2),
    "Miscellaneous": (("small incidental reimbursement", "courier correction fee",
                       "unplanned service adjustment", "rounding correction invoice",
                       "one-off processing charge", "replacement access badge"), 0.6),
}

PRIORITIES = {
    "Engineering": ("Software and Licenses", "Equipment and Hardware", "Training and Development"),
    "Human Resources": ("Employee Benefits", "Training and Development", "Professional Services"),
    "Marketing": ("Marketing and Advertising", "Software and Licenses", "Travel and Transportation"),
    "Sales": ("Travel and Transportation", "Marketing and Advertising", "Software and Licenses"),
    "IT Infrastructure": ("Cloud and Infrastructure", "Equipment and Hardware", "Software and Licenses"),
    "Operations": ("Professional Services", "Rent and Utilities", "Travel and Transportation"),
    "Finance": ("Professional Services", "Software and Licenses", "Training and Development"),
    "Administration": ("Rent and Utilities", "Office Supplies", "Miscellaneous"),
}

REVENUE = {
    "Managed Services": ("support coverage invoice", "managed account retainer", "service acceptance payment"),
    "Software Revenue": ("annual workspace seats", "enterprise access renewal", "product rollout invoice"),
    "Consulting Revenue": ("integration milestone", "delivery acceptance receipt", "implementation deposit"),
}

# Each style appears in exactly one NLP partition.
DESCRIPTION_STYLES = (
    ("{item} for {project}", "Booked against {project}: {item}",
     "{ref} | {item}", "{item}; cleared by {vendor}"),
    ("{project} signed off on {item}", "{vendor} billed us for {item}",
     "Please reconcile {ref} for {item}", "For the {project} workstream — {item}"),
    ("Accounts note: {item}, posted to {project}", "{item} was logged under {ref}",
     "Checked {vendor}'s charge for {item}", "Closeout entry for {project}: {item}"),
)
PROJECTS = ("Atlas migration", "Orchid rollout", "Meridian release", "Cedar pilot",
            "Harbor onboarding", "Slate upgrade", "Quill support", "Indigo launch",
            "Juniper close", "Lattice refresh", "Beacon handover", "Saffron sprint")
VENDOR_ROOTS = ("Avenquill", "Bramblevex", "Cindervale", "Dovemint", "Elmvara",
                "Fablecrest", "Glimmercairn", "Hushgrove", "Ivorymere", "Jadefen",
                "Kestrelune", "Larkspire", "Morrowfen", "Nyxgrove", "Orbinest")
VENDOR_ENDINGS = ("Bridge", "Yard", "Works", "Point", "Square", "Lane", "House",
                  "Guild", "Field", "Circle", "Partners", "Collective", "Studio")
