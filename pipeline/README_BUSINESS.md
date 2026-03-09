# Canadian Cultural Institutions — Contact Data Tool
### User Guide for Business Users

---

## What Does This Tool Do?

This tool automatically builds a contact list of Canadian cultural institutions —  
museums, art galleries, heritage sites, zoos, aquariums, botanical gardens, archives,  
and more — for any Canadian province or territory.

For each institution it collects:

| Field | What it means |
|---|---|
| **Institution Name** | Official name of the museum, gallery, or site |
| **Category / Subcategory** | Type of institution (e.g. Museum → Aviation Museum) |
| **Contact First & Last Name** | A named staff contact found on the institution's website |
| **Designation / Title** | Their job title (e.g. Executive Director, General Manager) |
| **Direct Email** | Their individual email address, or the institution's general contact email |
| **Phone Number** | Main phone number (with extension if found) |
| **Website** | Official website URL |
| **Facebook Page** | Official Facebook page URL |
| **Latitude / Longitude** | Geographic coordinates |
| **Status** | Data quality rating: Gold, Silver, or Bronze (see below) |
| **Comments** | Additional emails, phone numbers, or secondary staff found |

---

## Status Ratings Explained

Every record receives one of three status ratings based on how much contact information was found:

| Status | Meaning | Best for |
|---|---|---|
| 🥇 **Gold** | Has a named contact person **AND** a direct email address | Cold outreach, personalised email campaigns |
| 🥈 **Silver** | Has a Facebook page URL (but no named contact or no email) | Social media outreach |
| 🥉 **Bronze** | Institution found, but limited contact information available | Awareness / further manual research |

---

## How to Launch the App

1. Open a terminal window (Command Prompt or PowerShell)
2. Navigate to the project folder
3. Run:
   ```
   streamlit run ui/app.py
   ```
4. Your web browser will open automatically at `http://localhost:8501`

---

## Step-by-Step: Running the Pipeline

### Step 1 — Choose a Province

In the **left sidebar**, select the Canadian province or territory you want data for  
(e.g. Nova Scotia, Ontario, British Columbia).

---

### Step 2 — Choose Categories

Select which types of institutions to include. By default **all categories** are selected:

- Museums
- Art Galleries
- Zoos & Aquariums
- Botanical Gardens
- Archives
- Heritage Sites
- Hospitality
- Commerce
- Tour Operators

Deselect any categories you don't need to reduce the number of results and speed up the run.

---

### Step 3 — Choose Data Source

| Option | When to use it |
|---|---|
| **OpenStreetMap (Overpass)** *(default)* | Museums, galleries, heritage sites — free, no billing required |
| **Google Places API** | Hospitality, restaurants, tour operators — richer phone/address data but has usage costs |

---

### Step 4 — Review Options

| Toggle | What it does | Recommendation |
|---|---|---|
| **Use cached API responses** | Reuses data fetched in the last 24 hours to save time | Keep **ON** unless you need fully fresh data |
| **Skip website enrichment** | Skips visiting each institution's website | Only turn **ON** for a quick preview — contact data will be minimal |
| **Supplement with Wikipedia** | Fills in institutions that aren't on OpenStreetMap | Keep **ON** for smaller provinces |
| **Enable LLM enrichment** | Uses AI to improve category classification and contact extraction | Optional — requires an API key |
| **Test mode (first 30 records only)** | Limits results to 30 institutions | Use when testing settings before a full run |

---

### Step 5 — Click ▶ Run Pipeline

A progress bar will show:
1. **Fetching** data from OpenStreetMap or Google Places
2. **De-duplicating** records
3. **Enriching** — visiting each institution's website to find contact details
4. **Exporting** — building the final list

---

### Step 6 — Review and Download Results

Once complete, the screen shows:

- **Summary metrics** — total institutions found, broken down by Gold / Silver / Bronze
- **Category breakdown chart** — visual count by institution type
- **Results table** — the full list with all contact fields, filterable by status, category, and whether a website was found
- **Download buttons:**
  - ⬇️ **Download Full CSV** — all results
  - ⬇️ **Download Filtered CSV** — only what's currently visible after filters

The CSV is also **automatically saved** to the `output/` folder with a timestamp  
(e.g. `Nova_Scotia_20260308_143022.csv`).

---

## Understanding the CSV Output

The downloaded CSV file contains one row per institution with these columns:

| Column | Description |
|---|---|
| `museum_name` | Institution name |
| `category` | Primary category (e.g. Museum, Art Gallery) |
| `subcategory1` / `subcategory2` | More specific type (e.g. Aviation Museum) |
| `contact_first_name` | First name of the contact person |
| `contact_last_name` | Last name of the contact person |
| `designation` | Job title (e.g. Executive Director, Curator) |
| `direct_email` | Email address |
| `phone_number` | Phone number |
| `phone_extension` | Extension number, if any |
| `full url of Website with http` | Website URL |
| `facebook_url` | Facebook page URL |
| `website_available` | Yes / No |
| `latitude` / `longitude` | Geographic coordinates |
| `status` | Gold / Silver / Bronze |
| `llm_enhanced` | Yes if AI enrichment was used |
| `comments` | Additional contacts, phone numbers, or secondary staff |

---

## Tips for Best Results

**Getting more Gold records:**
- Leave **website enrichment ON** — this is how names and emails are found
- Enable **Wikipedia supplement** for provinces with fewer OSM entries
- Run with **all categories selected** first, then filter in the results table

**Reducing run time:**
- Turn on **Use cached API responses** (valid for 24 hours)
- Use **Test mode** to check your settings quickly before a full run
- Deselect categories you don't need (e.g. exclude Hospitality if only researching museums)

**Cleaning the data:**
- Filter the results table to **Gold** status for the highest-quality outreach list
- The **Comments** column may contain secondary staff names / extra email addresses worth reviewing manually

---

## Frequently Asked Questions

**Q: Why does some contact information show as blank?**  
A: Not all institutions publish staff names or email addresses on their websites. The tool can only collect what is publicly available. Institutions with no findable email will be rated Silver (if a Facebook page was found) or Bronze.

**Q: Why does the same institution appear more than once?**  
A: The tool includes an automatic de-duplication step. However, if two sources use slightly different names or coordinates, a duplicate may occasionally slip through. You can remove duplicates in Excel after downloading.

**Q: Should I use OpenStreetMap or Google Places?**  
A: For cultural institutions (museums, galleries, archives, heritage sites), use **OpenStreetMap** — it has better coverage and is free. For commercial establishments (hotels, restaurants, tour operators), **Google Places** has richer contact data.

**Q: What does "cached API responses" mean?**  
A: The tool saves a copy of data it has already downloaded. If you run the same province again within 24 hours, it reuses that saved copy rather than downloading everything fresh — making it much faster. Clear the cache (sidebar → 🗑️ Clear Cache) if you want completely fresh data.

**Q: Is the AI enrichment (LLM) necessary?**  
A: No. The tool collects contact information by visiting websites directly without AI. The AI option is an optional extra that can sometimes improve category classification. It requires an API key and may add a few minutes to the run.

---

## Support

If results look incorrect for a specific institution, or a website is not being read properly,  
please share the institution name and its website URL with the technical team for investigation.
