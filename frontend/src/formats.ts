/** Basic format checks for what people type in - the same rules the server runs on save
 * (backend/app/crm_core/contact_format.py), so a form can say what's wrong while you type.
 * The server still decides. Each check returns why the value is wrong ("must be ...") or null. */

const PHONE_HINT = "a phone number of 7 to 15 digits, e.g. +91 98450 12345";
const MOBILE_HINT = "a 10-digit mobile number starting with 6, 7, 8 or 9 (e.g. 98450 12345), or an international number starting with +";

export const FORMATS: Record<string, [RegExp, string]> = {
  gstin: [/^(?:0[1-9]|[1-3][0-9]|9[79])[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$/, "a valid 15-character GSTIN"],
  pan: [/^[A-Z]{5}[0-9]{4}[A-Z]$/, "a valid PAN (e.g. ABCDE1234F)"],
  cin: [/^[LU][0-9]{5}[A-Z]{2}[0-9]{4}[A-Z]{3}[0-9]{6}$/, "a valid 21-character CIN"],
  pincode: [/^[1-9][0-9]{5}$/, "a valid 6-digit PIN code"],
  postal: [/^[A-Z0-9][A-Z0-9 -]{1,8}[A-Z0-9]$/, "a valid postal code (3 to 10 letters or digits)"],
  mobile: [/^(\+91[ -]?)?[6-9][0-9]{9}$/, "a valid 10-digit mobile number"],
  aadhaar: [/^[2-9][0-9]{11}$/, "a valid 12-digit Aadhaar number"],
  email: [/^[^@\s]+@[^@\s]+\.[^@\s]+$/, "a valid email address"],
  website: [/^(https?:\/\/)?([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}(:[0-9]{1,5})?([/?#][^\s]*)?$/i, "a valid website address"],
  ifsc: [/^[A-Z]{4}0[A-Z0-9]{6}$/, "a valid IFSC code (e.g. SBIN0001234)"],
  passport: [/^[A-Z][0-9]{7}$/, "a valid passport number (a letter and 7 digits, e.g. K1234567)"],
  voter_id: [/^[A-Z]{3}[0-9]{7}$/, "a valid voter ID (3 letters and 7 digits, e.g. ABC1234567)"],
  driving_licence: [/^[A-Z]{2}[0-9]{13}$/, "a valid driving licence number (e.g. KA01 20110012345)"],
};
const COMPACT = new Set(["gstin", "pan", "cin", "pincode", "aadhaar", "ifsc", "passport", "voter_id", "driving_licence"]);
const INDIA_ONLY = new Set(["gstin", "pan", "cin", "pincode"]);

const KEY_KINDS: Record<string, string> = {
  email: "email", contact_email: "email", billing_email: "email", alternate_email: "email",
  phone: "phone", contact_phone: "phone", alternate_phone: "phone", landline: "phone", office_phone: "phone",
  mobile: "mobile", mobile_number: "mobile", msisdn: "msisdn", whatsapp: "mobile", whatsapp_number: "mobile",
  contact_mobile: "mobile", alternate_mobile: "mobile",
  postal_code: "postal_code", pincode: "postal_code", pin_code: "postal_code", zip: "postal_code", zip_code: "postal_code",
  tax_id: "gstin", gstin: "gstin", gst_number: "gstin", gst: "gstin",
  pan: "pan", pan_number: "pan", registration_number: "cin", cin: "cin",
  aadhaar: "aadhaar", aadhaar_number: "aadhaar", ifsc: "ifsc", ifsc_code: "ifsc",
  website: "website", web_site: "website",
  date_of_birth: "dob", dob: "dob", birth_date: "dob",
  first_name: "person_name", last_name: "person_name", middle_name: "person_name", contact_name: "person_name",
  id_number: "id_number", name: "name",
};
const ID_TYPES: Record<string, string> = {
  aadhaar: "aadhaar", pan: "pan", passport: "passport", "voter id": "voter_id", voter_id: "voter_id", epic: "voter_id",
  "driving licence": "driving_licence", "driving license": "driving_licence", driving_licence: "driving_licence", dl: "driving_licence",
};

const text = (v: unknown) => String(v ?? "").trim();
const digitsOf = (v: string) => v.replace(/\D/g, "");

export const isIndia = (country: unknown) => ["", "india", "in", "ind", "bharat", "+91", "91"].includes(text(country).toLowerCase());

function indianNational(t: string, digits: string): string | null {
  let national: string;
  if (t.startsWith("+91")) national = digits.slice(2);
  else if (digits.startsWith("0091")) national = digits.slice(4);
  else return null;
  return national.length === 11 && national.startsWith("0") ? national.slice(1) : national;
}

export function phoneProblem(value: unknown): string | null {
  const t = text(value);
  if (!t) return null;
  const digits = digitsOf(t);
  if (!/^\+?\(?[0-9][0-9 ().-]*[0-9]$/.test(t) || (t.match(/\+/g) ?? []).length > 1)
    return `must be ${PHONE_HINT} - only digits, spaces, dashes, brackets and a leading +`;
  if (digits.length < 7 || digits.length > 15) return `must be ${PHONE_HINT} (it has ${digits.length} digits)`;
  if (new Set(digits).size === 1) return "is not a real phone number";
  const national = indianNational(t, digits);
  if (national !== null && (national.length !== 10 || national[0] === "0")) return "must have 10 digits after +91, e.g. +91 98450 12345";
  return null;
}

export function mobileProblem(value: unknown): string | null {
  const problem = phoneProblem(value);
  const t = text(value);
  if (problem || !t) return problem;
  const digits = digitsOf(t);
  let national = indianNational(t, digits);
  if (national === null) {
    if (t.startsWith("+") || digits.startsWith("00")) return null; // another country's number
    national = digits.length === 12 && digits.startsWith("91") ? digits.slice(2) : digits.length === 11 && digits.startsWith("0") ? digits.slice(1) : digits;
  }
  return national.length !== 10 || !"6789".includes(national[0]) ? `must be ${MOBILE_HINT}` : null;
}

export function emailProblem(value: unknown): string | null {
  const t = text(value);
  if (!t) return null;
  const at = t.lastIndexOf("@");
  const local = at < 0 ? "" : t.slice(0, at);
  const domain = at < 0 ? "" : t.slice(at + 1);
  const ok = at > 0 && t.length <= 254 && local.length <= 64
    && /^[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+(?:\.[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+)*$/.test(local)
    && /^(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,63}$/.test(domain);
  return ok ? null : "must be an email address, e.g. name@company.com";
}

export function formatProblem(name: string, value: unknown): string | null {
  const [pattern, what] = FORMATS[name];
  let t = text(value);
  if (!t) return null;
  if (COMPACT.has(name)) t = t.replace(/[\s-]/g, "").toUpperCase();
  else if (name === "postal") t = t.toUpperCase();
  if (name === "email") return emailProblem(t) ? `must be ${what}` : null;
  if (!pattern.test(t) || (name === "aadhaar" && new Set(t).size === 1)) return `must be ${what}`;
  return null;
}

export function dobProblem(value: unknown): string | null {
  const t = text(value);
  if (!t) return null;
  const born = /^\d{4}-\d{2}-\d{2}/.test(t) ? new Date(`${t.slice(0, 10)}T00:00:00`) : null;
  if (!born || Number.isNaN(born.getTime())) return "must be a date (YYYY-MM-DD)";
  const today = new Date();
  if (born > today) return "cannot be in the future";
  if ((today.getTime() - born.getTime()) / 86_400_000 > 120 * 366) return "is more than 120 years ago";
  return null;
}

export function personNameProblem(value: unknown): string | null {
  const t = text(value);
  if (t && !/^[\p{L}\p{M}]+(?:[ .'-]+[\p{L}\p{M}]+)*\.?$/u.test(t)) return "must contain only letters, spaces, dots, apostrophes and hyphens";
  if (t.length > 100) return "is too long (at most 100 characters)";
  return null;
}

export function nameProblem(value: unknown): string | null {
  const t = text(value);
  if (t && !/[\p{L}\p{N}]/u.test(t)) return "must contain letters or digits";
  if (t.length > 200) return "is too long (at most 200 characters)";
  return null;
}

/** The check a field gets from its key and the record around it (segment, country, ID type). */
export function kindFor(key: string, context: Record<string, unknown> = {}): string | null {
  const k = key.trim().toLowerCase();
  let kind: string | null = KEY_KINDS[k] ?? null;
  if (!kind) kind = k.endsWith("_email") ? "email" : k.endsWith("_msisdn") ? "msisdn" : k.endsWith("_mobile") ? "mobile" : k.endsWith("_phone") ? "phone" : null;
  if (kind === "phone" && k === "phone" && text(context.segment).toUpperCase() === "B2C") return "mobile";
  if (kind === "postal_code") return isIndia(context.country) ? "pincode" : "postal";
  if (kind && INDIA_ONLY.has(kind) && !isIndia(context.country)) return null;
  if (kind === "id_number") return ID_TYPES[text(context.id_type).toLowerCase()] ?? null;
  return kind;
}

export function problem(kind: string, value: unknown): string | null {
  switch (kind) {
    case "email": return emailProblem(value);
    case "phone": return phoneProblem(value);
    case "mobile": return mobileProblem(value);
    case "msisdn": {
      const d = digitsOf(text(value));
      return d.length === 10 || (d.length === 12 && d.startsWith("91")) || text(value).startsWith("+91") ? mobileProblem(value) : phoneProblem(value);
    }
    case "dob": return dobProblem(value);
    case "person_name": return personNameProblem(value);
    case "name": return nameProblem(value);
    default: return FORMATS[kind] ? formatProblem(kind, value) : null;
  }
}

/** Why the value of this field is wrong, from its key (and data type), or null. */
export function fieldProblem(key: string, value: unknown, context: Record<string, unknown> = {}, dataType?: string): string | null {
  if (value === null || value === undefined || typeof value === "boolean" || typeof value === "object" || !text(value)) return null;
  const kind = kindFor(key, context) ?? (dataType === "email" ? "email" : dataType === "phone" ? "phone" : null);
  return kind ? problem(kind, value) : null;
}
