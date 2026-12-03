"""The simulated KYC provider (Admin -> Integration Hub -> Simulated systems -> "KYC provider") - answers a KYC lookup
the way India's registries do, so a prospect's or consumer's details can be filled from the provider in a demo:

  business  GSTIN (GSTN taxpayer search), PAN (business PAN), CIN (MCA company master data)
  person    Aadhaar (DigiLocker / offline e-KYC), PAN, voter ID, driving licence, passport - with the contact details of
            the person's CKYC record

The same number always answers with the same company or person (seeded from the number), so a demo is repeatable.
A number ending in 0000 has no record (404) - "not found" can be shown too. Nothing here is real data.

Called only through the Integration Hub (operation KYC_LOOKUP on the stub_kyc connection) - swapping it for a real
provider is that connection's base URL and the operation's path; crm_core/kyc_service.py doesn't change.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import random
import uuid
from typing import Any

PROVIDER = "Simulated KYC (GSTN · MCA · DigiLocker · CKYC)"

# GST state code -> (state, MCA abbreviation, [(city, district, PIN, [localities])])
STATES: dict[str, tuple[str, str, list[tuple[str, str, str, list[str]]]]] = {
    "29": ("Karnataka", "KA", [("Bengaluru", "Bengaluru Urban", "5600", ["Koramangala", "Indiranagar", "Whitefield", "HSR Layout", "Jayanagar", "Hebbal"]),
                               ("Mysuru", "Mysuru", "5700", ["Vijayanagar", "Kuvempunagar", "Saraswathipuram"]),
                               ("Mangaluru", "Dakshina Kannada", "5750", ["Kadri", "Bejai", "Hampankatta"])]),
    "27": ("Maharashtra", "MH", [("Mumbai", "Mumbai Suburban", "4000", ["Andheri East", "Powai", "Bandra Kurla Complex", "Lower Parel"]),
                                 ("Pune", "Pune", "4110", ["Hinjewadi", "Baner", "Kharadi", "Viman Nagar"])]),
    "07": ("Delhi", "DL", [("New Delhi", "South Delhi", "1100", ["Saket", "Nehru Place", "Okhla Phase II", "Vasant Kunj"])]),
    "33": ("Tamil Nadu", "TN", [("Chennai", "Chennai", "6000", ["Guindy", "T. Nagar", "Velachery", "Sholinganallur"]),
                                ("Coimbatore", "Coimbatore", "6410", ["RS Puram", "Peelamedu"])]),
    "21": ("Odisha", "OR", [("Bhubaneswar", "Khordha", "7510", ["Patia", "Saheed Nagar", "Chandrasekharpur"]),
                            ("Cuttack", "Cuttack", "7530", ["Buxi Bazaar", "College Square"])]),
    "36": ("Telangana", "TG", [("Hyderabad", "Hyderabad", "5000", ["HITEC City", "Gachibowli", "Banjara Hills", "Madhapur"])]),
    "24": ("Gujarat", "GJ", [("Ahmedabad", "Ahmedabad", "3800", ["Prahlad Nagar", "SG Highway", "Navrangpura"])]),
    "19": ("West Bengal", "WB", [("Kolkata", "Kolkata", "7000", ["Salt Lake Sector V", "Park Street", "New Town"])]),
    "32": ("Kerala", "KL", [("Kochi", "Ernakulam", "6820", ["Kakkanad", "Edappally", "Vyttila"])]),
    "09": ("Uttar Pradesh", "UP", [("Noida", "Gautam Buddh Nagar", "2013", ["Sector 62", "Sector 18", "Sector 125"])]),
    "06": ("Haryana", "HR", [("Gurugram", "Gurugram", "1220", ["Cyber City", "Sohna Road", "Golf Course Road"])]),
    "08": ("Rajasthan", "RJ", [("Jaipur", "Jaipur", "3020", ["Malviya Nagar", "C-Scheme", "Vaishali Nagar"])]),
}
_ABBR = {abbr: code for code, (_, abbr, _) in STATES.items()}
# driving licence / voter ID region letters -> GST state code
_REGION = {"KA": "29", "MH": "27", "DL": "07", "TN": "33", "OD": "21", "OR": "21", "TS": "36", "TG": "36", "GJ": "24", "WB": "19",
           "KL": "32", "UP": "09", "HR": "06", "RJ": "08"}

_WORDS = {
    "A": ["Aravali", "Akshar", "Amrit"], "B": ["Bharat", "Brahmaputra", "Bluepeak"], "C": ["Cauvery", "Chola", "Crescent"],
    "D": ["Deccan", "Dhruv", "Diamond"], "E": ["Everest", "Eastline", "Ekam"], "F": ["Fortune", "Falcon"], "G": ["Godavari", "Ganga", "Greenfield"],
    "H": ["Himalaya", "Harmony", "Horizon"], "I": ["Indus", "Infinity", "Ira"], "J": ["Jyoti", "Jupiter"], "K": ["Kaveri", "Konark", "Kalinga"],
    "L": ["Lotus", "Lakshya"], "M": ["Malabar", "Mahanadi", "Meridian"], "N": ["Narmada", "Navya", "Nilgiri"], "O": ["Orbit", "Omkar"],
    "P": ["Pinnacle", "Prithvi", "Pragati"], "Q": ["Quantum", "Quest"], "R": ["Riddhi", "Rajhans", "Redwood"], "S": ["Sahyadri", "Satpura", "Shakti"],
    "T": ["Tapti", "Trident", "Tejas"], "U": ["Udaan", "Unity"], "V": ["Vindhya", "Vayu", "Vedanta"], "W": ["Westwind", "Wavelength"],
    "X": ["Xenon"], "Y": ["Yamuna", "Yashas"], "Z": ["Zenith", "Zephyr"],
}
_TRADES = [("Infotech", "Information technology services", "62011"), ("Logistics", "Freight and logistics", "52291"),
           ("Pharma", "Pharmaceutical manufacturing", "21001"), ("Textiles", "Textile manufacturing", "13111"),
           ("Retail", "Retail trade", "47190"), ("Healthcare", "Hospitals and clinics", "86100"), ("Foods", "Food processing", "10799"),
           ("Engineering", "Engineering services", "71100"), ("Hospitality", "Hotels and resorts", "55101"), ("Finserv", "Financial services", "64990"),
           ("Education", "Education and training", "85491"), ("Steel", "Steel products", "24109")]
_FIRST_F = ["Priya", "Ananya", "Kavya", "Sneha", "Ishita", "Meera", "Aditi", "Pooja", "Riya", "Lakshmi", "Swati", "Nandini"]
_FIRST_M = ["Rahul", "Arjun", "Vikram", "Rohan", "Aditya", "Karthik", "Siddharth", "Manish", "Sandeep", "Rajesh", "Amit", "Suresh"]
_LAST = ["Sharma", "Iyer", "Reddy", "Patel", "Nair", "Mohanty", "Gupta", "Rao", "Menon", "Das", "Kulkarni", "Singh", "Mishra", "Banerjee"]
_STREETS = ["MG Road", "Residency Road", "Station Road", "Ring Road", "Main Road", "Temple Street", "Lake View Road", "Park Avenue"]
# PAN 4th letter -> (company type as the party page lists it, MCA suffix)
_CONSTITUTION = {"C": ("Private Limited", "Private Limited"), "F": ("LLP", "LLP"), "P": ("Proprietorship", ""), "G": ("Government", ""),
                 "T": ("NGO / Trust", "Trust"), "A": ("Partnership", "& Associates"), "H": ("Partnership", "HUF")}
_TURNOVER = ["Under ₹1 Cr", "₹1-10 Cr", "₹10-100 Cr", "₹100-500 Cr", "₹500 Cr+"]
_EMPLOYEES = ["1-10", "11-50", "51-200", "201-1000", "1001-5000", "5000+"]
_TYPES = {"gstin": "GSTIN", "pan": "PAN", "cin": "CIN", "aadhaar": "Aadhaar", "voter_id": "Voter ID", "driving_licence": "Driving licence",
          "passport": "Passport"}
BUSINESS_TYPES = ("gstin", "pan", "cin")
PERSON_TYPES = ("aadhaar", "pan", "voter_id", "driving_licence", "passport")


def _rng(id_number: str) -> random.Random:
    return random.Random(int(hashlib.sha256(id_number.upper().encode()).hexdigest()[:16], 16))


def _stamp() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def mask(id_type: str, number: str) -> str:
    n = number.upper()
    if id_type == "aadhaar":
        return f"XXXX XXXX {n[-4:]}"
    if len(n) <= 6:
        return n
    keep = 4 if id_type in ("gstin", "cin") else 2
    return n[:keep] + "*" * (len(n) - keep - 4) + n[-4:]


def _address(r: random.Random, state_code: str) -> dict[str, str]:
    state, _, cities = STATES[state_code]
    city, district, pin, localities = r.choice(cities)
    locality = r.choice(localities)
    return {"line1": f"{r.randint(1, 450)}, {r.choice(['', 'Ground Floor, ', '2nd Floor, ', '4th Floor, '])}{r.choice(_STREETS)}".replace(", ,", ","),
            "line2": locality, "locality": locality, "city": city, "district": district, "state": state,
            "pincode": f"{pin}{r.randint(1, 99):02d}", "country": "India"}


def _mobile(r: random.Random) -> str:
    return f"+91 {r.choice('6789')}{r.randint(0, 9999):04d}{r.randint(0, 99999):05d}"


def _gst_check(body: str) -> str:
    """The GSTIN check character (mod-36 Luhn)."""
    chars = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    total = 0
    for i, c in enumerate(body):
        v = chars.index(c) * (2 if i % 2 else 1)
        total += v // 36 + v % 36
    return chars[(36 - total % 36) % 36]


def _business(r: random.Random, id_type: str, number: str) -> dict[str, Any]:
    n = number.upper()
    if id_type == "gstin":
        state_code, pan = n[:2], n[2:12]
    elif id_type == "cin":
        state_code = _ABBR.get(n[6:8], r.choice(list(STATES)))
        pan = "".join(r.choice("ABCDEFGHIJKLMNOPQRSTUVWXYZ") for _ in range(3)) + "C" + r.choice("ABCDEFGHKLMNPRSTV") + f"{r.randint(1000, 9999)}" + r.choice("ABCDEFGHIJKLMNOPQRSTUVWXYZ")
    else:
        state_code, pan = r.choice(list(STATES)), n
    if state_code not in STATES:
        state_code = r.choice(list(STATES))
    kind = pan[3] if len(pan) == 10 else "C"
    company_type, suffix = _CONSTITUTION.get(kind, ("Private Limited", "Private Limited"))
    if kind == "C" and r.random() < 0.25:
        company_type, suffix = "Public Limited", "Limited"
    word = r.choice(_WORDS.get(pan[4] if len(pan) == 10 else "S", _WORDS["S"]))
    trade, nature, nic = r.choice(_TRADES)
    trade_name = f"{word} {trade}"
    legal = f"{trade_name} {suffix}".strip()
    year = int(n[8:12]) if id_type == "cin" and n[8:12].isdigit() else r.randint(1994, 2021)
    registered = dt.date(year, r.randint(1, 12), r.randint(1, 28))
    gstin = n if id_type == "gstin" else (lambda b: b + _gst_check(b))(f"{state_code}{pan}1Z")
    cin = n if id_type == "cin" else (f"{r.choice('UL')}{nic}{STATES[state_code][1]}{year}{'PTC' if suffix == 'Private Limited' else 'PLC'}{r.randint(100000, 999999)}"
                                      if company_type in ("Private Limited", "Public Limited") else "")
    first, last = r.choice(_FIRST_F + _FIRST_M), r.choice(_LAST)
    domain = trade_name.lower().replace(" ", "") + r.choice([".in", ".com", ".co.in"])
    return {
        "kind": "business", "legalName": legal, "tradeName": trade_name, "constitution": company_type, "registrationDate": registered.isoformat(),
        "gstin": gstin, "pan": pan, "cin": cin, "status": "Active", "taxpayerType": "Regular", "natureOfBusiness": nature,
        "address": _address(r, state_code), "website": f"www.{domain}",
        "contact": {"name": f"{first} {last}", "designation": r.choice(["Director", "Managing Director", "CFO", "Head - IT", "Partner"]),
                    "email": f"{first.lower()}.{last.lower()}@{domain}", "mobile": _mobile(r)},
        "turnoverBand": r.choice(_TURNOVER[1:]), "employeesBand": r.choice(_EMPLOYEES[1:5]),
    }


def _person(r: random.Random, id_type: str, number: str) -> dict[str, Any]:
    n = number.upper()
    female = r.random() < 0.5
    first, last = r.choice(_FIRST_F if female else _FIRST_M), r.choice(_LAST)
    if id_type == "pan" and len(n) == 10:
        last = next((x for x in _LAST if x[0] == n[4]), last)
    region = _REGION.get(n[:2]) if id_type == "driving_licence" else None
    state_code = region or r.choice(list(STATES))
    today = dt.date.today()
    dob = dt.date(today.year - r.randint(21, 68), r.randint(1, 12), r.randint(1, 28))
    return {
        "kind": "person", "name": {"first": first, "last": last, "full": f"{first} {last}"}, "dateOfBirth": dob.isoformat(),
        "gender": "Female" if female else "Male", "address": _address(r, state_code), "fatherOrSpouse": f"{r.choice(_FIRST_M)} {last}",
        "contact": {"mobile": _mobile(r), "email": f"{first.lower()}.{last.lower()}{r.randint(1, 99)}@{r.choice(['gmail.com', 'outlook.com', 'yahoo.co.in'])}"},
        "ckycNumber": f"{r.randint(10, 99)}{r.randint(0, 10**12 - 1):012d}", "photoOnRecord": True,
    }


def answer(request: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    """POST /kyc/v1/verify {"idType", "idNumber", "segment", "consent"} -> the record, or 404 / 400 / 403."""
    id_type = str(request.get("idType") or request.get("id_type") or "").strip().lower()
    number = str(request.get("idNumber") or request.get("id_number") or "").replace(" ", "").replace("-", "").strip().upper()
    segment = str(request.get("segment") or "").upper()
    request_id = uuid.uuid4().hex[:12].upper()
    if not (request.get("consent") is True or str(request.get("consent")).lower() == "true"):
        return 403, {"requestId": request_id, "status": "CONSENT_REQUIRED", "message": "The customer's consent for this KYC lookup is required"}
    if id_type not in _TYPES or not number:
        return 400, {"requestId": request_id, "status": "BAD_REQUEST", "message": f"Unsupported idType '{id_type}'"}
    business = id_type in ("gstin", "cin") or (id_type == "pan" and len(number) == 10 and number[3] != "P" and segment != "B2C")
    if id_type == "pan" and len(number) == 10 and segment == "B2C" and number[3] != "P":
        return 422, {"requestId": request_id, "status": "WRONG_HOLDER", "message": "This PAN belongs to a business, not a person"}
    if number.endswith("0000"):
        return 404, {"requestId": request_id, "status": "NOT_FOUND", "message": f"No record for this {_TYPES[id_type]}",
                     "idType": id_type, "idNumberMasked": mask(id_type, number)}
    r = _rng(f"{id_type}:{number}")
    entity = _business(r, id_type, number) if business else _person(r, id_type, number)
    source = {"gstin": "GSTN taxpayer search", "cin": "MCA21 company master data", "aadhaar": "DigiLocker (UIDAI e-KYC) + CKYC",
              "pan": "Protean PAN verification" + ("" if business else " + CKYC"), "voter_id": "ECI electoral roll + CKYC",
              "driving_licence": "Sarathi (MoRTH) + CKYC", "passport": "Passport Seva + CKYC"}[id_type]
    return 200, {"requestId": request_id, "provider": PROVIDER, "status": "VERIFIED", "source": source, "idType": id_type,
                 "idNumberMasked": mask(id_type, number), "matchScore": round(0.93 + r.random() * 0.069, 3), "verifiedAt": _stamp(),
                 "entity": entity, "@type": "KycRecord"}
