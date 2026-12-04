"""Text banks for the synthetic review/tip generator. All content is fictional."""

from __future__ import annotations

# Aspect snippets by quality level. "{dish}" is filled with a dish from the place's menu.
ASPECT_SNIPPETS: dict[str, dict[str, list[str]]] = {
    "taste": {
        "good": [
            "The {dish} tastes properly home-style, not oily at all.",
            "Really tasty {dish}, reminds me of food at home.",
            "Flavour is on point, the {dish} is fresh every time I go.",
            "Delicious {dish}, the sambar is the best around campus.",
        ],
        "ok": [
            "Taste is okay, nothing special. {dish} is decent on most days.",
            "The {dish} is average, sometimes a bit too salty.",
        ],
        "bad": [
            "The {dish} was bland and felt stale, like it was made in the morning.",
            "Too oily, the {dish} tasted of reused oil.",
            "Taste has gone down a lot this semester, {dish} was disappointing.",
        ],
    },
    "hygiene": {
        "good": [
            "Kitchen is visible and spotless, they use RO filtered water.",
            "Very clean place, staff wear caps and gloves.",
            "Hygiene is excellent, never had any stomach issues in a whole semester.",
        ],
        "ok": [
            "Hygiene is okay for the price, tables could be cleaner.",
            "Place is a bit cramped but kitchen looked reasonably clean.",
        ],
        "bad": [
            "Saw a cockroach near the counter, hygiene is really bad.",
            "Got a stomach upset twice after eating here, avoid if you have a weak stomach.",
            "Found a hair in my food and the plates smell of soap. Dirty place.",
            "Kitchen is unclean and flies everywhere, never again.",
        ],
    },
    "portion": {
        "good": [
            "Portion is generous, unlimited rice and refill of sambar.",
            "Very filling, one plate is enough for lunch and dinner skip, lol.",
        ],
        "ok": [
            "Quantity is fine for one person, no refills though.",
        ],
        "bad": [
            "Portion is too small, not enough for a hungry hosteller.",
            "Small plate for the price, had to order a second one.",
        ],
    },
    "value": {
        "good": [
            "Very affordable, totally worth it on a student budget.",
            "Great value for money, cheap and filling.",
        ],
        "ok": [
            "Price is fair, not the cheapest but okay.",
        ],
        "bad": [
            "Overpriced for what you get.",
            "They hiked the price by Rs 20 this year, getting expensive for students.",
        ],
    },
    "service": {
        "good": [
            "Aunty is super friendly and remembers your order.",
            "Fast service even during the lunch rush, staff are polite.",
        ],
        "ok": [
            "Service is a bit slow at peak hours but okay.",
        ],
        "bad": [
            "Staff were rude when I asked for less spice.",
            "Very slow service, waited 40 minutes during lunch break.",
        ],
    },
}

OPENERS = ["", "Went here with my hostel friends. ", "Been coming here since first year. ",
           "Tried it after a senior suggested it. ", "Ordered on a Sunday. ", ""]

JAIN_SNIPPETS = [
    "They make a separate Jain thali with no onion, no garlic and no potato. Very reliable.",
    "As a Jain student this is one of the few places where I trust the no onion garlic food.",
    "Jain food is available, just tell them at the counter. Strictly satvik preparation.",
]
LATE_NIGHT_SNIPPETS = [
    "Lifesaver during exam week, open late after 11 PM.",
    "Open till late night, perfect after library hours.",
    "Good late-night option when hostel mess is closed.",
]
MESS_SNIPPETS = [
    "Monthly plan is worth it if you eat both meals here regularly.",
    "Mess plan saves a lot compared to eating outside every day.",
    "Menu repeats a lot in the monthly mess, gets boring by week three.",
]
TIFFIN_SNIPPETS = [
    "Tiffin is delivered on time to the PG, packed well in steel boxes.",
    "Delivery came late twice this month, otherwise food is homely.",
]
CANTEEN_SNIPPETS = [
    "Very crowded between classes, go before 12:30.",
    "Quick snacks between lectures, cheap and decent.",
]

TIPS_GENERIC = [
    "Senior tip: go before 1 PM, the good curries finish fast.",
    "Senior tip: ask for the student discount if you show your ID card.",
    "Senior tip: Sunday menu is the best, special items only that day.",
    "Senior tip: pay monthly in cash before the 5th, they give a small discount.",
    "Senior tip: they accept UPI, but the network inside is bad, so keep cash.",
]
TIPS_JAIN = [
    "Senior tip: for Jain food, inform them by 7 PM so they prepare the dinner separately.",
]
TIPS_LATE = [
    "Senior tip: after 11 PM only maggi, dosa and tea are available.",
]

# Name parts for the randomly generated places (fictional).
NAME_PREFIX = ["Sri", "Shree", "New", "Hotel", "Amma's", "Raju's", "Green", "Annapurna",
               "Udupi", "Andhra", "Mangalore", "Delhi", "Punjabi", "Chettinad", "Malabar"]
NAME_CORE = {
    "restaurant": ["Bhavan", "Kitchen", "Dhaba", "Grand", "Meals", "Biryani House", "Darshini"],
    "mess": ["Mess", "Home Mess", "Bhojanalaya", "Annadhana Mess", "Students Mess"],
    "tiffin": ["Tiffins", "Dabba Service", "Home Tiffin", "Lunchbox"],
    "canteen": ["Canteen", "Food Court", "Snack Corner"],
    "cafe": ["Cafe", "Chai Point", "Juice & Snacks", "Coffee House"],
}

DISHES = {
    "veg": [("Veg thali", 80), ("Masala dosa", 50), ("Idli vada", 40), ("Chapati meals", 70),
            ("Veg pulao", 70), ("Paneer butter masala with roti", 130), ("Curd rice", 50),
            ("Rajma chawal", 80), ("Veg maggi", 45), ("Filter coffee", 20)],
    "jain": [("Jain thali", 95), ("Jain dal khichdi", 70), ("Jain paneer roti", 110),
             ("Jain sandwich", 60)],
    "egg": [("Egg fried rice", 90), ("Egg curry with chapati", 85), ("Bread omelette", 45)],
    "non_veg": [("Chicken biryani", 160), ("Fish curry meals", 140), ("Chicken roll", 90),
                ("Kerala parotta with chicken curry", 130), ("Mutton biryani", 260)],
}
