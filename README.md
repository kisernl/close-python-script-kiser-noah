# Close CRM CSV Import & State Revenue Report

This script takes a spreadsheet of company and contact information, cleans up any bad data, uploads everything into your [Close](https://close.com) CRM account, and then produces a revenue summary report broken down by US state.

---

## How to Run the Script

### What You Need

1. **Python 3.10 or newer** -- check by opening a terminal and typing `python3 --version`. If you don't have Python, download it from [python.org](https://www.python.org/downloads/).
2. **A Close API key** -- found in your Close account under **Settings > Developer > API Keys**.

### First-Time Setup

Open a terminal, navigate to this project folder, and run the following commands:

```bash
# 1. Create an isolated Python environment (keeps things tidy)
python3 -m venv venv

# 2. Activate the environment
#    On Mac / Linux:
source venv/bin/activate
#    On Windows:
venv\Scripts\activate

# 3. Install the two required packages:
#    - closeio: the official Close API client, lets the script talk to your Close account
#    - python-dotenv: reads your API key from the .env file so it stays private
pip install closeio python-dotenv
```

Next, open (or create) the `.env` file in a text editor and paste in your Close API key:

```
CLOSE_API_KEY=your_api_key_here
```

### Running the Script

Every time you want to run the script, activate the virtual environment first, then run the script with a start date and end date. Dates use the format **DD.MM.YYYY** (day.month.year):

```bash
source venv/bin/activate                         # Mac / Linux
python import_to_close.py 01.01.1960 31.12.2025
```

The dates tell the script which range of company founding dates to include in the final report.

---

## How the Script Works

### Eliminating Invalid Data

Real-world data can be messy. The script inspects every field in every row and throws out invalid data, while keeping as much valid data as possible. Here's how each field is handled:

**Company name** is used to group contacts into leads. If a row has no company name but does have valid contact data (a name, email, or phone), the contact is still imported -- Close will automatically create a new lead named after the contact. Rows with no company name and no valid contact data at all are skipped.

**Email addresses** are checked against a standard email format (something@domain.com). The script catches problems like:
- Missing the `@` sign entirely (e.g. `kswinnertonnnydailynews.com`)
- Garbled domain names with invalid characters (e.g. `jkener4@sakura.ne.??jp`)
- Incomplete domains with no extension (e.g. `rblakesleew@elegantthemes`)

When a single cell contains multiple emails separated by commas, semicolons, or line breaks, the script splits them apart and checks each one individually. Valid emails are kept; invalid ones are discarded.

**Phone numbers** must contain at least 7 digits to be considered real. The script strips out non-phone characters first (like the emoji in `📞 +62-445-430-0381`), then counts the remaining digits. This catches entries like `unknown` (not a number at all) and `+123` (too few digits to be a real phone number).

**Contact names** with inconsistent capitalization are cleaned up. For example, `PaTrIzIo pEdDeRsEn` becomes `Patrizio Peddersen`. The script is careful to preserve titles like "Mr." and "Dr." and suffixes like "IV".

**Company Founded** must be a recognizable date. The script handles both padded formats (`17.05.1987`) and unpadded ones (`8.6.1987`). If a date can't be parsed at all, it's left blank rather than guessing.

**Company Revenue** has dollar signs and commas stripped so the number can be used in math. Both `$1234567.89` and `$1,234,567.89` are handled. If the value can't be read as a number, it's left blank.

The script prints a message every time it discards a piece of data, so you can review exactly what was cleaned up and why.

### Grouping Contacts into Leads

In Close, a "lead" represents a company, and each lead can have multiple "contacts" (people) attached to it. The CSV should have one row per contact, and many rows can belong to the same company.

The script groups contacts by company name. It collects all rows that share the same company name and bundles their contacts together under a single lead. For example, the 5 CSV rows for "Digitube" become one Digitube lead with 5 contacts nested inside it.

Contacts that have no company name are handled separately. These are sent to Close as standalone contacts, and Close automatically creates a new lead for each one, using the contact's name as the lead name. This ensures no valid contact data is lost, even if the company field is missing.

Company-level information (founded date, revenue, US state) is taken from the first row encountered for each company, since these values are the same across all rows for a given company.

### Setting Up Custom Fields

Close stores extra data (like founding date, revenue, and state) using "custom fields." Before importing, the script checks your Close account to see whether these fields already exist. If they don't, the script creates them automatically so the data has somewhere to go.

### Importing into Close (with Duplicate Detection)

The script is safe to run multiple times. Before creating each lead, it searches your Close account for an existing lead with the same company name. If the lead already exists, the script checks whether each contact is already present before adding it. Contacts are matched using a three-tier system:

1. **Email address** -- the most reliable way to identify a person. If a contact's email already exists on the lead, that contact is skipped.
2. **Contact name** -- used when a contact has no email address. If a contact with the same name already exists on the lead, it's skipped.
3. **Phone number** -- a last resort, used only when a contact has no email and no name. This prevents anonymous phone-only contacts from being added twice, while avoiding false matches between different people who share an office phone number.

You'll see output like this:

```
  Created lead: Digitube (5 contact(s))
  Lead 'Blogpad' already exists — all contacts already present, skipped
  Lead 'Jazzy' already exists — added 2 new contact(s)
```

### Finding Leads by Date Range

After the import is complete, the script looks at every company's founding date and keeps only those that fall within the date range you specified when running the script. Companies with no founding date are excluded from the report since there's no way to know if they belong in the range.

### Segmenting by State and Generating the Report

The filtered companies are sorted into groups by their US state. For each state, the script calculates:

- **Total number of leads** -- a simple count of how many companies are in that state.
- **The lead with most revenue** -- the script compares the revenue of every company in the state and picks the one with the highest value.
- **Total revenue** -- all company revenues in that state added together.
- **Median revenue** -- the revenues are sorted from lowest to highest, and the middle value is picked. This gives a better sense of the "typical" company than an average would, since a single very large or very small company won't skew it.

Companies that have no revenue value or no state are left out of the report, since they can't contribute meaningful data to any state's calculations.

The report is saved as a CSV file with the date range in the filename (e.g. `state_revenue_report_01.01.1960_31.12.2025.csv`).


---

## Troubleshooting

| Problem | Solution |
|---------|----------|
| `command not found: python` | Try `python3` instead of `python`, or install Python from [python.org](https://www.python.org/downloads/) |
| `CLOSE_API_KEY not found` | Make sure the `.env` file exists in the project folder and contains your API key |
| `ModuleNotFoundError: No module named 'closeio_api'` | Activate the virtual environment first: `source venv/bin/activate` |
| API errors during import | Check that your API key is valid and has write permissions in Close |
