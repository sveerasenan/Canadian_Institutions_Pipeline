"""Debug Wikipedia page structure v3 - find province sub-pages."""
import httpx
from bs4 import BeautifulSoup

headers = {"User-Agent": "CanadianInstitutionsPipeline/1.0 (debug)"}

# Step 1: find all province sub-pages from main listing page
r = httpx.get("https://en.wikipedia.org/wiki/List_of_museums_in_Canada",
              headers=headers, timeout=30, follow_redirects=True)
soup = BeautifulSoup(r.text, "lxml")

# Find the "By province" section
section = soup.find(id="By_province_and_territory")
print("By_province_and_territory section:", bool(section))
if section:
    parent_h2 = section.parent if section.name == "span" else section
    print("  Parent tag:", parent_h2.name)
    # Find all links after this heading
    content_div = soup.find("div", class_="mw-parser-output")
    if content_div:
        in_section = False
        for tag in content_div.children:
            if hasattr(tag, "name"):
                if tag.name == "h2" and tag.find(id="By_province_and_territory"):
                    in_section = True
                    continue
                if in_section and tag.name == "h2":
                    break
                if in_section and tag.name in ("ul", "ol", "p", "div"):
                    for a in tag.find_all("a", href=True):
                        href = a["href"]
                        text = a.get_text(strip=True)
                        if "museum" in href.lower() or "museum" in text.lower():
                            print(f"  Link: {text!r} -> {href}")

# Step 2: fetch Manitoba subpage directly
print()
print("=== Fetching Manitoba subpage ===")
r2 = httpx.get("https://en.wikipedia.org/wiki/List_of_museums_in_Manitoba",
               headers=headers, timeout=30, follow_redirects=True)
soup2 = BeautifulSoup(r2.text, "lxml")
print("Manitoba page status:", r2.status_code)
headings = soup2.find_all(["h2","h3"])
print("Headings:", [h.get_text(strip=True) for h in headings[:10]])

# Find list items
items = soup2.find_all("li")
print(f"Total <li> items: {len(items)}")
for li in items[:10]:
    links = li.find_all("a", href=True)
    if links:
        name = li.get_text(strip=True)
        print(f"  {name[:80]}")


