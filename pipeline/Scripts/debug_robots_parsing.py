"""Debug robots.txt parsing in detail."""

from urllib.robotparser import RobotFileParser
import httpx

robots_url = "https://www.jhcwc.org/robots.txt"

# Fetch robots.txt manually
client = httpx.Client(timeout=10)
response = client.get(robots_url)
robots_text = response.text
client.close()

print("=== First 1000 chars of robots.txt ===")
print(robots_text[:1000])
print("\n=== Testing with urllib.robotparser ===\n")

# Test 1: Using rp.read()
rp1 = RobotFileParser(robots_url)
rp1.read()

test_url = "https://www.jhcwc.org/"
test_agent = "CanadianInstitutionsPipeline/1.0 (educational data project; contact: pipeline@example.com)"

result1 = rp1.can_fetch(test_agent, test_url)
print(f"Using rp.read():")
print(f"  can_fetch('{test_agent[:40]}...', '{test_url}'): {result1}")

# Test 2: Using rp.parse() with splitlines
rp2 = RobotFileParser()
rp2.parse(robots_text.splitlines())

result2 = rp2.can_fetch(test_agent, test_url)
print(f"\nUsing rp.parse(splitlines()):")
print(f"  can_fetch('{test_agent[:40]}...', '{test_url}'): {result2}")

# Test 3: Check specific rules
print("\n=== Checking disallowed paths ===")
test_paths = [
    "https://www.jhcwc.org/",
    "https://www.jhcwc.org/index.html",
    "https://www.jhcwc.org/wp-admin/",
]

for path in test_paths:
    result = rp2.can_fetch(test_agent, path)
    print(f"  {path}: {result}")
