"""
Close CRM CSV Import & State Revenue Report Script

Imports companies and contacts from a CSV file into Close CRM,
then queries leads by a founded-date range and generates a
state-by-state revenue summary CSV.

Usage:
    python import_to_close.py <start_date> <end_date>
    Dates in DD.MM.YYYY format, e.g.:
    python import_to_close.py 01.01.1960 31.12.2000
"""

import csv
import os
import re
import sys
from collections import defaultdict
from datetime import datetime
from statistics import median

from closeio_api import Client
from dotenv import load_dotenv

# ── Constants ────────────────────────────────────────────────────────────────

CSV_FILE = "YOUR_DATA.csv"
OUTPUT_FILE_TEMPLATE = "state_revenue_report_{start}_{end}.csv"
DATE_FORMAT = "%d.%m.%Y"

# Regex for a basic email validation: local@domain.tld with no special chars
EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")

# Phone must have at least 7 digits after stripping formatting characters
PHONE_MIN_DIGITS = 7


# ── Validation helpers ───────────────────────────────────────────────────────


def validate_email(raw: str) -> str | None:
    """Return the email if it passes basic validation, else None."""
    email = raw.strip()
    if not email:
        return None
    if EMAIL_RE.match(email):
        return email
    return None


def validate_phone(raw: str) -> str | None:
    """Return the phone string if it looks valid, else None."""
    phone = raw.strip()
    if not phone:
        return None
    # Discard entries that are clearly not phone numbers
    if phone.lower() == "unknown":
        return None
    # Strip emoji and other non-phone characters (keep +, digits, dashes, spaces, parens)
    cleaned = re.sub(r"[^\d+\-() ]", "", phone)
    # Must have enough digits to be a real phone number
    digit_count = sum(c.isdigit() for c in cleaned)
    if digit_count < PHONE_MIN_DIGITS:
        return None
    return cleaned


def split_multi_value(raw: str, separators: str = "\n,;") -> list[str]:
    """Split a field that may contain multiple values separated by newlines, commas, or semicolons."""
    pattern = f"[{re.escape(separators)}]"
    return [part.strip() for part in re.split(pattern, raw) if part.strip()]


def normalize_name(name: str) -> str:
    """
    Normalize contact names:
    - Convert random casing (e.g. 'PaTrIzIo pEdDeRsEn') to title case
    - Preserve honorifics like Mr., Dr., and suffixes like IV, III
    """
    if not name:
        return name
    # Title-case the whole string first
    result = name.strip().title()
    # Fix Roman numeral suffixes that title() may have lowered
    parts = result.split()
    roman_numerals = {"Ii": "II", "Iii": "III", "Iv": "IV", "Vi": "VI"}
    parts = [roman_numerals.get(p, p) for p in parts]
    return " ".join(parts)


def parse_date(raw: str) -> datetime | None:
    """Parse a date in D.M.YYYY or DD.MM.YYYY format. Returns None on failure."""
    raw = raw.strip()
    if not raw:
        return None
    try:
        return datetime.strptime(raw, DATE_FORMAT)
    except ValueError:
        pass
    # Try flexible parsing for single-digit day/month (e.g. '8.6.1987')
    try:
        parts = raw.split(".")
        if len(parts) == 3:
            day, month, year = int(parts[0]), int(parts[1]), int(parts[2])
            return datetime(year, month, day)
    # known bug: no logic to handle a date with abbreviated year (e.g. '1.3.25')
    except (ValueError, IndexError):
        pass
    return None


def parse_revenue(raw: str) -> float | None:
    """Parse a revenue string like '$1,234,567.89' or '$1234567.89'. Returns None on failure."""
    raw = raw.strip()
    if not raw:
        return None
    # Strip dollar sign and commas
    cleaned = raw.replace("$", "").replace(",", "")
    try:
        return float(cleaned)
    except ValueError:
        return None

# this helper function takes the parsed revenue and displays it once again in revenue format (used in csv report script creates)
def format_revenue(amount: float) -> str:
    """Format a revenue float as '$X,XXX,XXX.XX'."""
    return f"${amount:,.2f}"


# ── CSV Parsing ──────────────────────────────────────────────────────────────

# ATTN: This helper function is hardcoded to use the column titles from the sample data
def parse_csv(filepath: str) -> tuple[dict, list[dict]]:
    """
    Read the CSV file and group contacts by company name.

    Returns a tuple of:
      - leads dict: {company_name: {contacts, founded, revenue, state}}
      - standalone_contacts list: contacts from rows with no company name
        (Close will auto-create a lead named after the contact)
    """
    leads = defaultdict(lambda: {"contacts": [], "founded": None, "revenue": None, "state": None})
    standalone_contacts = []

    with open(filepath, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row_num, row in enumerate(reader, start=2):  # start=2 because row 1 is the header
            company = row.get("Company", "").strip()

            # ── Contact-level fields ──
            contact_name = normalize_name(row.get("Contact Name", "").strip())

            # Parse and validate emails (may be multi-value)
            raw_emails = row.get("Contact Emails", "").strip()
            valid_emails = []
            if raw_emails:
                for raw_email in split_multi_value(raw_emails):
                    validated = validate_email(raw_email)
                    if validated:
                        # limitation: hardcoded type as office in this script
                        valid_emails.append({"email": validated, "type": "office"})
                    else:
                        print(f"  Row {row_num}: Discarded invalid email: {raw_email}")

            # Parse and validate phones (may be multi-value)
            raw_phones = row.get("Contact Phones", "").strip()
            valid_phones = []
            if raw_phones:
                for raw_phone in split_multi_value(raw_phones, separators="\n"):
                    validated = validate_phone(raw_phone)
                    if validated:
                        valid_phones.append({"phone": validated, "type": "office"})
                    else:
                        print(f"  Row {row_num}: Discarded invalid phone: {raw_phone.strip()}")

            # Build the contact dict (needs at least a name, email, or phone)
            contact = {}
            if contact_name:
                contact["name"] = contact_name
            if valid_emails:
                contact["emails"] = valid_emails
            if valid_phones:
                contact["phones"] = valid_phones

            if not contact:
                label = company if company else "unknown"
                print(f"  Row {row_num}: No valid contact data for {label} — skipped")
                continue

            # If there's no company name, this contact will be posted standalone
            # and Close will auto-create a lead named after the contact
            if not company:
                standalone_contacts.append(contact)
                print(f"  Row {row_num}: No company name — will create lead from contact name")
                continue

            lead = leads[company]

            # ── Company-level fields (note: takes from first row seen) ──
            if lead["founded"] is None:
                lead["founded"] = parse_date(row.get("custom.Company Founded", ""))
            if lead["revenue"] is None:
                lead["revenue"] = parse_revenue(row.get("custom.Company Revenue", ""))
            if lead["state"] is None:
                state = row.get("Company US State", "").strip()
                if state:
                    lead["state"] = state

            lead["contacts"].append(contact)

    return dict(leads), standalone_contacts


# ── Close API Custom Fields & Import ─────────────────────────────────────────

# Custom field definitions to create in Close (name -> type)
CUSTOM_FIELD_DEFS = {
    "Company Founded": "text",
    "Company Revenue": "text",
    "Company US State": "text",
}


def ensure_custom_fields(api: Client) -> dict:
    """
    Ensure required custom fields exist in Close. Creates any that are missing.
    Returns a mapping of field name -> 'custom.cf_xxxxx' key for use in payloads.
    """
    # Fetch existing lead custom fields
    resp = api.get("custom_field/lead")
    existing = {f["name"]: f["id"] for f in resp.get("data", [])}

    field_keys = {}
    for field_name, field_type in CUSTOM_FIELD_DEFS.items():
        if field_name in existing:
            field_keys[field_name] = f"custom.{existing[field_name]}"
            print(f"  Custom field '{field_name}' already exists")
        else:
            # Create the custom field
            new_field = api.post("custom_field/lead", data={
                "name": field_name,
                "type": field_type,
            })
            field_keys[field_name] = f"custom.{new_field['id']}"
            print(f"  Created custom field '{field_name}' -> {new_field['id']}")

    return field_keys


def get_existing_contact_identifiers(lead_resp: dict) -> set:
    """
    Build a set of identifiers (lowercase emails and names) from a lead's
    existing contacts, used to detect duplicates.
    """
    identifiers = set()
    for contact in lead_resp.get("contacts", []):
        # Add all email addresses
        for email_obj in contact.get("emails", []):
            identifiers.add(email_obj["email"].lower())
        # Add the contact name as a fallback identifier
        name = (contact.get("name") or "").strip().lower()
        if name:
            identifiers.add(name)
        # For contacts with no name and no email, track phone digits
        # so phone-only contacts can still be deduplicated
        has_emails = bool(contact.get("emails"))
        if not name and not has_emails:
            for phone_obj in contact.get("phones", []):
                digits = re.sub(r"\D", "", phone_obj.get("phone", ""))
                if digits:
                    identifiers.add(f"phone:{digits}")
    return identifiers


def contact_is_duplicate(contact: dict, existing_ids: set) -> bool:
    """Check if a contact already exists on a lead by email or name."""
    # Check emails first (most reliable identifier)
    for email_obj in contact.get("emails", []):
        if email_obj["email"].lower() in existing_ids:
            return True
    # Fall back to name matching if the contact has no emails
    if not contact.get("emails"):
        name = (contact.get("name") or "").strip().lower()
        if name and name in existing_ids:
            return True
    # Last resort: match by phone for contacts with no name and no email
    if not contact.get("emails") and not (contact.get("name") or "").strip():
        for phone_obj in contact.get("phones", []):
            digits = re.sub(r"\D", "", phone_obj.get("phone", ""))
            if digits and f"phone:{digits}" in existing_ids:
                return True
    return False


def import_leads(api: Client, leads: dict, field_keys: dict, standalone_contacts: list[dict] | None = None) -> list[dict]:
    """
    Import leads (with nested contacts) into Close via the API.
    Checks for existing leads by name to avoid duplicates. For leads that
    already exist, only new contacts are added. Standalone contacts (no company)
    are posted individually and Close auto-creates a lead for each.
    Returns a list of lead response objects.
    """
    if standalone_contacts is None:
        standalone_contacts = []
    results = []

    for company_name, lead_data in leads.items():
        try:
            # Check if a lead with this name already exists
            search = api.get("lead", params={
                "query": f'name:"{company_name}"',
                "_fields": "id,display_name,contacts",
                "_limit": 1,
            })
            existing_leads = search.get("data", [])

            if existing_leads:
                # Lead already exists — only add contacts that aren't already on it
                existing_lead = existing_leads[0]
                lead_id = existing_lead["id"]
                existing_ids = get_existing_contact_identifiers(existing_lead)

                new_contacts = [
                    c for c in lead_data["contacts"]
                    if not contact_is_duplicate(c, existing_ids)
                ]

                if new_contacts:
                    for contact in new_contacts:
                        contact["lead_id"] = lead_id
                        api.post("contact", data=contact)
                    print(f"  Lead '{company_name}' already exists — added {len(new_contacts)} new contact(s)")
                else:
                    print(f"  Lead '{company_name}' already exists — all contacts already present, skipped")

                results.append(existing_lead)
                continue

            # Lead doesn't exist — create it with all contacts
            payload = {
                "name": company_name,
                "contacts": lead_data["contacts"],
            }

            # Add custom fields using their API field IDs
            if lead_data["founded"]:
                payload[field_keys["Company Founded"]] = lead_data["founded"].strftime(DATE_FORMAT)
            if lead_data["revenue"] is not None:
                payload[field_keys["Company Revenue"]] = format_revenue(lead_data["revenue"])
            if lead_data["state"]:
                payload[field_keys["Company US State"]] = lead_data["state"]

            resp = api.post("lead", data=payload)
            results.append(resp)
            contact_count = len(lead_data["contacts"])
            print(f"  Created lead: {company_name} ({contact_count} contact(s))")

        except Exception as e:
            print(f"  ERROR processing lead '{company_name}': {e}")

    # Import standalone contacts (rows with no company name)
    # Close will auto-create a lead named after the contact
    for contact in standalone_contacts:
        contact_name = contact.get("name", "unnamed")
        try:
            resp = api.post("contact", data=contact)
            print(f"  Created standalone contact: {contact_name} (Close auto-created lead)")
        except Exception as e:
            print(f"  ERROR creating standalone contact '{contact_name}': {e}")

    return results


# ── Date Range Filtering & Report ────────────────────────────────────────────


def filter_leads_by_date(leads: dict, start: datetime, end: datetime) -> dict:
    """Filter the parsed leads dict to only those founded within [start, end]."""
    filtered = {}
    for name, data in leads.items():
        if data["founded"] and start <= data["founded"] <= end:
            filtered[name] = data
    return filtered


def generate_state_report(leads: dict, output_path: str):
    """
    Group filtered leads by US State and write a CSV report with:
    - State name
    - Total number of leads in that state
    - Lead with the most revenue
    - Total revenue
    - Median revenue
    """
    # Group leads by state
    state_data = defaultdict(list)
    for name, data in leads.items():
        state = data.get("state")
        if not state:
            continue  # Skip leads with no state
        revenue = data.get("revenue")
        if revenue is None:
            continue  # Skip leads with no revenue for the report
        state_data[state].append({"name": name, "revenue": revenue})

    # Build report rows
    rows = []
    for state, state_leads in sorted(state_data.items()):
        total_leads = len(state_leads)
        revenues = [lead["revenue"] for lead in state_leads]
        top_lead = max(state_leads, key=lambda x: x["revenue"])
        total_revenue = sum(revenues)
        median_revenue = median(revenues)

        rows.append({
            "US State": state,
            "Total number of leads": total_leads,
            "The lead with most revenue": top_lead["name"],
            "Total revenue": format_revenue(total_revenue),
            "Median revenue": format_revenue(median_revenue),
        })

    # Write CSV output
    fieldnames = [
        "US State",
        "Total number of leads",
        "The lead with most revenue",
        "Total revenue",
        "Median revenue",
    ]
    with open(output_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)

    print(f"\nReport written to {output_path} ({len(rows)} states)")


# ── Main ─────────────────────────────────────────────────────────────────────


def main():
    # Validate command-line arguments
    if len(sys.argv) != 3:
        print(f"Usage: python {sys.argv[0]} <start_date> <end_date>")
        print("  Dates in DD.MM.YYYY format, e.g.: python import_to_close.py 01.01.1960 31.12.2000")
        sys.exit(1)

    start_date = parse_date(sys.argv[1])
    end_date = parse_date(sys.argv[2])
    if not start_date or not end_date:
        print("Error: Invalid date format. Use DD.MM.YYYY (e.g. 01.01.1960)")
        sys.exit(1)

    print(f"Date range: {start_date.strftime(DATE_FORMAT)} to {end_date.strftime(DATE_FORMAT)}\n")

    # Load API key from .env
    load_dotenv()
    api_key = os.getenv("CLOSE_API_KEY")
    if not api_key:
        print("Error: CLOSE_API_KEY not found in .env file")
        sys.exit(1)

    api = Client(api_key)

    # Step 1: Parse and validate CSV data
    print("Parsing CSV file...")
    leads, standalone_contacts = parse_csv(CSV_FILE)
    print(f"Parsed {len(leads)} leads and {len(standalone_contacts)} standalone contact(s) from CSV\n")

    # Step 2: Ensure custom fields exist in Close
    print("Setting up custom fields...")
    field_keys = ensure_custom_fields(api)
    print()

    # Step 3: Import leads and standalone contacts into Close
    print("Importing leads to Close...")
    import_leads(api, leads, field_keys, standalone_contacts)
    print(f"\nImport complete.\n")

    # Step 4: Filter leads by founded date range (from local csv data)
    filtered = filter_leads_by_date(leads, start_date, end_date)
    print(f"Found {len(filtered)} leads founded between "
          f"{start_date.strftime(DATE_FORMAT)} and {end_date.strftime(DATE_FORMAT)}\n")

    # Step 5: Generate state revenue report (from local csv data)
    output_file = OUTPUT_FILE_TEMPLATE.format(
        start=start_date.strftime(DATE_FORMAT),
        end=end_date.strftime(DATE_FORMAT),
    )
    if filtered:
        generate_state_report(filtered, output_file)
    else:
        print("No leads matched the date range — no report generated.")


if __name__ == "__main__":
    main()
